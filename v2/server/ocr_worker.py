from __future__ import annotations

import json
import queue
import subprocess
import tempfile
import threading
from pathlib import Path

_PS_SCRIPT = r"""
$ErrorActionPreference = 'Stop'
[Console]::InputEncoding = [System.Text.Encoding]::UTF8
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8

Add-Type -AssemblyName System.Runtime.WindowsRuntime
[void][Windows.Storage.StorageFile, Windows.Storage, ContentType=WindowsRuntime]
[void][Windows.Storage.Streams.IRandomAccessStream, Windows.Storage.Streams, ContentType=WindowsRuntime]
[void][Windows.Graphics.Imaging.BitmapDecoder, Windows.Graphics.Imaging, ContentType=WindowsRuntime]
[void][Windows.Graphics.Imaging.SoftwareBitmap, Windows.Graphics.Imaging, ContentType=WindowsRuntime]
[void][Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType=WindowsRuntime]
[void][Windows.Media.Ocr.OcrResult, Windows.Foundation, ContentType=WindowsRuntime]
[void][Windows.Globalization.Language, Windows.Foundation, ContentType=WindowsRuntime]

$asTaskGeneric = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
})[0]

function Await($WinRtTask, $ResultType) {
    $asTask = $asTaskGeneric.MakeGenericMethod($ResultType)
    $netTask = $asTask.Invoke($null, @($WinRtTask))
    $netTask.Wait(-1) | Out-Null
    return $netTask.Result
}

$engine = $null
foreach ($tag in @('zh-Hans-CN', 'zh-Hans', 'en-US')) {
    $lang = New-Object Windows.Globalization.Language($tag)
    if ([Windows.Media.Ocr.OcrEngine]::IsLanguageSupported($lang)) {
        $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage($lang)
        if ($null -ne $engine) { break }
    }
}
if ($null -eq $engine) {
    $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
}
if ($null -eq $engine) {
    throw "No Windows.Media.Ocr language pack available."
}

$ready = @{ ready = $true; language = $engine.RecognizerLanguage.LanguageTag } | ConvertTo-Json -Compress
[Console]::Out.WriteLine($ready)
[Console]::Out.Flush()

while ($null -ne ($line = [Console]::In.ReadLine())) {
    if ($line -eq '__EXIT__') { break }
    if ([string]::IsNullOrWhiteSpace($line)) { continue }
    $stream = $null
    try {
        $req = $line | ConvertFrom-Json
        $path = [string]$req.path
        $file = Await ([Windows.Storage.StorageFile]::GetFileFromPathAsync($path)) ([Windows.Storage.StorageFile])
        $stream = Await ($file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
        $decoder = Await ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
        $bitmap = Await ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
        $result = Await ($engine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])

        $lines = @()
        foreach ($l in $result.Lines) {
            $minY = 999999.0
            $minX = 999999.0
            $maxX = 0.0
            $words = @()
            foreach ($w in $l.Words) {
                $wx = [double]$w.BoundingRect.X
                $wr = $wx + [double]$w.BoundingRect.Width
                $words += @{
                    text = $w.Text
                    x = [Math]::Round($wx, 1)
                    cx = [Math]::Round(($wx + $wr) / 2.0, 1)
                    y = [Math]::Round($w.BoundingRect.Y, 1)
                    width = [Math]::Round($wr - $wx, 1)
                }
                if ($w.BoundingRect.Y -lt $minY) { $minY = [double]$w.BoundingRect.Y }
                if ($wx -lt $minX) { $minX = $wx }
                if ($wr -gt $maxX) { $maxX = $wr }
            }
            $cx = if ($maxX -ge $minX) { ($minX + $maxX) / 2.0 } else { $minX }
            $lines += @{
                text = $l.Text
                words = @($words)
                x = [Math]::Round($minX, 1)
                cx = [Math]::Round($cx, 1)
                y = [Math]::Round($minY, 1)
            }
        }
        $lines = $lines | Sort-Object { $_.y }, { $_.x }
        $resp = @{
            ok = $true
            text = $result.Text
            width = $bitmap.PixelWidth
            height = $bitmap.PixelHeight
            lines = @($lines)
        } | ConvertTo-Json -Compress -Depth 7
    } catch {
        $resp = @{
            ok = $false
            error = $_.Exception.Message
            text = ''
            lines = @()
        } | ConvertTo-Json -Compress -Depth 4
    } finally {
        if ($null -ne $bitmap) { $bitmap.Dispose(); $bitmap = $null }
        if ($null -ne $stream) { $stream.Dispose() }
    }
    [Console]::Out.WriteLine($resp)
    [Console]::Out.Flush()
}
"""


class WindowsOcrWorker:
    """Persistent Windows.Media.Ocr worker (zero VRAM, zero external dependencies)."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._proc: subprocess.Popen[str] | None = None
        self.language: str = "unknown"

    def start(self) -> None:
        with self._lock:
            self._start_locked()

    def _start_locked(self) -> None:
        if self._proc is not None and self._proc.poll() is None:
            return
        self._proc = subprocess.Popen(
            [
                "powershell.exe",
                "-NoProfile",
                "-NonInteractive",
                "-Command",
                _PS_SCRIPT,
            ],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            creationflags=subprocess.CREATE_NO_WINDOW,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
        )
        assert self._proc.stdout is not None
        self._lines = queue.Queue()
        threading.Thread(target=drain, args=(self._proc.stdout,self._lines), daemon=True).start()
        ready_line = self._read(12)
        if not ready_line:
            stderr_out = self._proc.stderr.read() if self._proc.stderr else ""
            raise RuntimeError(f"OCR worker failed to start: {stderr_line(stderr_out)}")
        info = json.loads(ready_line)
        self.language = str(info.get("language", "unknown"))

    def _read(self, seconds):
        try:
            return self._lines.get(timeout=seconds)
        except queue.Empty:
            self._proc.kill()
            self._stop_locked()
            raise TimeoutError("OCR timeout")

    def recognize_file(self, image_path: Path) -> dict:
        with self._lock:
            self._start_locked()
            assert self._proc is not None
            assert self._proc.stdin is not None
            assert self._proc.stdout is not None
            payload = json.dumps({"path": str(image_path.resolve())}, ensure_ascii=False)
            self._proc.stdin.write(payload + "\n")
            self._proc.stdin.flush()
            resp_line = self._read(4)
            if not resp_line:
                self._stop_locked()
                self._start_locked()
                assert self._proc.stdin is not None and self._proc.stdout is not None
                self._proc.stdin.write(payload + "\n")
                self._proc.stdin.flush()
                resp_line = self._read(4)
            if not resp_line:
                raise RuntimeError("OCR worker returned empty response.")
            return json.loads(resp_line)

    def recognize_bytes(self, image_bytes: bytes, suffix: str = ".png") -> dict:
        with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as tmp:
            tmp.write(image_bytes)
            tmp_path = Path(tmp.name)
        try:
            return self.recognize_file(tmp_path)
        finally:
            try:
                tmp_path.unlink(missing_ok=True)
            except OSError:
                pass

    def _stop_locked(self) -> None:
        if self._proc is None:
            return
        try:
            if self._proc.poll() is None and self._proc.stdin is not None:
                self._proc.stdin.write("__EXIT__\n")
                self._proc.stdin.flush()
                self._proc.wait(timeout=3)
        except Exception:
            try:
                self._proc.kill()
            except Exception:
                pass
        finally:
            for stream in (self._proc.stdin, self._proc.stdout, self._proc.stderr):
                if stream is not None:
                    try:
                        stream.close()
                    except Exception:
                        pass
            self._proc = None

    def close(self) -> None:
        with self._lock:
            self._stop_locked()


def stderr_line(text: str) -> str:
    return text.strip()[:400]

def drain(stream, lines):
    try:
        for line in stream:
            lines.put(line)
    finally:
        lines.put("")
