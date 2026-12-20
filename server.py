from __future__ import annotations

import base64
import collections
import datetime as dt
import difflib
import json
import re
import socket
import ssl
import threading
import time
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from certs import ensure_certificates
from director import Decision, DirectorEngine, parse_vote_options, summarize_hp
from ocr_worker import WindowsOcrWorker

BASE_DIR = Path(__file__).resolve().parent
CONFIG_PATH = BASE_DIR / "config.json"

DASHBOARD_HTML = """<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width,initial-scale=1" />
  <title>哈基米 · 鼠疫2 Twitch 导演台</title>
  <style>
    :root {
      --bg: #121318;
      --card: #1b1d25;
      --border: #2c3040;
      --text: #eceef6;
      --muted: #98a0b8;
      --accent: #a78bfa;
      --good: #34d399;
      --bad: #f87171;
      --warn: #fbbf24;
    }
    * { box-sizing: border-box; }
    body {
      margin: 0; padding: 20px; background: var(--bg); color: var(--text);
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", "Microsoft YaHei", sans-serif;
    }
    .wrap { max-width: 920px; margin: 0 auto; display: grid; gap: 14px; }
    .card { background: var(--card); border: 1px solid var(--border); border-radius: 12px; padding: 16px; }
    h1 { margin: 0 0 6px; font-size: 20px; }
    .sub { color: var(--muted); font-size: 13px; }
    .row { display: flex; flex-wrap: wrap; gap: 10px; align-items: center; }
    .pill { padding: 4px 10px; border-radius: 999px; font-size: 12px; background: #262a38; }
    .pill.ok { color: var(--good); border: 1px solid #1f5f49; }
    .pill.off { color: var(--muted); border: 1px solid var(--border); }
    button, select {
      background: #262a38; color: var(--text); border: 1px solid var(--border);
      border-radius: 8px; padding: 7px 14px; font-size: 14px; cursor: pointer;
    }
    button:hover { border-color: var(--accent); }
    button.vote { font-weight: 700; min-width: 58px; }
    button.active { background: #3b2d63; border-color: var(--accent); }
    pre {
      margin: 8px 0 0; padding: 10px; background: #101218; border-radius: 8px;
      white-space: pre-wrap; word-break: break-word; font-size: 13px; color: #d6dcf0;
      min-height: 44px;
    }
    .log { display: grid; gap: 8px; max-height: 360px; overflow-y: auto; }
    .entry { padding: 10px 12px; border-radius: 8px; background: #14161e; border-left: 3px solid var(--accent); }
    .entry .meta { font-size: 12px; color: var(--muted); margin-bottom: 4px; }
    .tag { font-weight: 700; color: var(--accent); margin-right: 6px; }
    .bad { color: var(--bad); }
    .good { color: var(--good); }
    .hp-bars { display: flex; flex-wrap: wrap; gap: 8px; margin-top: 8px; }
    .hp-bar { flex: 1 1 130px; background: #101218; border-radius: 8px; padding: 8px; }
    .bar-bg { height: 8px; border-radius: 99px; background: #262a38; overflow: hidden; margin-top: 5px; }
    .bar-fill { height: 100%; background: var(--good); transition: width .2s; }
    .bar-fill.low { background: var(--bad); }
    .bar-fill.mid { background: var(--warn); }
  </style>
</head>
<body>
  <div class="wrap">
    <div class="card">
      <h1>哈基米 · 鼠疫2 Twitch 导演台</h1>
      <div class="sub">本地假 Twitch 后端 + Windows OCR + 血条像素检测（零显存、正式服安全）</div>
      <div class="row" style="margin-top:12px;">
        <span id="ircStatus" class="pill off">游戏 IRC：未连接</span>
        <span id="ocrStatus" class="pill ok">OCR：初始化中</span>
        <span id="streakInfo" class="pill off">连坑：0</span>
        <span id="frameInfo" class="pill off">帧数：0</span>
      </div>
    </div>

    <div class="card">
      <div class="row" style="justify-content:space-between;">
        <div class="row">
          <button id="toggleAuto" onclick="toggleAuto()">自动决断：开启</button>
          <select id="personality" onchange="changePersonality()">
            <option value="mischievous">调皮哈基米（默认）</option>
            <option value="merciful">心软猫猫</option>
            <option value="cruel">黑心导演</option>
            <option value="chaos">纯疯猫随机</option>
          </select>
        </div>
        <div class="row">
          <span class="sub">手动拍板：</span>
          <button class="vote" onclick="sendVote('#A')">#A</button>
          <button class="vote" onclick="sendVote('#B')">#B</button>
          <button class="vote" onclick="sendVote('#C')">#C</button>
          <button class="vote" onclick="sendVote('#D')">#D</button>
          <button class="vote" onclick="sendVote('#E')">#E</button>
        </div>
      </div>
    </div>

    <div class="card">
      <div class="sub">队伍血条状态：<span id="hpSummary">未知</span></div>
      <div id="hpBars" class="hp-bars"></div>
      <div class="sub" style="margin-top:12px;">最近一次 OCR 原文</div>
      <pre id="ocrText">（还没收到投票截图）</pre>
    </div>

    <div class="card">
      <div class="sub" style="margin-bottom:8px;">最近决断记录</div>
      <div id="history" class="log"><div class="sub">暂时还没有投票记录</div></div>
    </div>
  </div>
<script>
  let currentEnabled = true;
  async function refresh() {
    try {
      const r = await fetch('/api/status');
      const s = await r.json();
      currentEnabled = s.director_enabled;
      const irc = document.getElementById('ircStatus');
      irc.textContent = s.irc_clients > 0 ? `游戏 IRC：已连 ${s.irc_clients} 个 (${s.irc_channels.join(',')})` : '游戏 IRC：等待连接';
      irc.className = 'pill ' + (s.irc_clients > 0 ? 'ok' : 'off');
      document.getElementById('ocrStatus').textContent = `OCR：${s.ocr_language}`;
      document.getElementById('streakInfo').textContent = `连坑：${s.bad_streak} | 连救：${s.good_streak}`;
      document.getElementById('frameInfo').textContent = `收到帧：${s.frames_received}`;
      const btn = document.getElementById('toggleAuto');
      btn.textContent = `自动决断：${s.director_enabled ? '开启' : '暂停'}`;
      btn.className = s.director_enabled ? 'active' : '';
      document.getElementById('personality').value = s.personality;
      document.getElementById('hpSummary').textContent = s.last_hp_summary;
      document.getElementById('ocrText').textContent = s.last_ocr_text || '（还没收到投票截图）';

      const hpWrap = document.getElementById('hpBars');
      hpWrap.innerHTML = '';
      if (s.last_hp_bars && s.last_hp_bars.length) {
        s.last_hp_bars.forEach((b, i) => {
          const pct = Math.round(Math.max(0, Math.min(1, b.ratio)) * 100);
          const cls = b.down || pct < 35 ? 'low' : (pct < 70 ? 'mid' : '');
          hpWrap.innerHTML += `<div class="hp-bar"><div class="sub">P${i+1} ${b.down ? '倒地/危' : pct + '%'}</div><div class="bar-bg"><div class="bar-fill ${cls}" style="width:${pct}%"></div></div></div>`;
        });
      }

      const hist = document.getElementById('history');
      if (s.history.length) {
        hist.innerHTML = s.history.map(item => `
          <div class="entry">
            <div class="meta">${item.time} · ${item.source} · ${item.hp_summary}</div>
            <div><span class="tag">${item.choice}</span>${item.comment}</div>
            <div class="sub" style="margin-top:4px;">${item.reason}</div>
          </div>
        `).join('');
      }
    } catch (e) {}
  }
  async function sendVote(tag) {
    await fetch('/api/vote', {
      method: 'POST', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({vote: tag})
    });
    refresh();
  }
  async function toggleAuto() {
    await fetch('/api/config', {
      method: 'POST', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({enabled: !currentEnabled})
    });
    refresh();
  }
  async function changePersonality() {
    const p = document.getElementById('personality').value;
    await fetch('/api/config', {
      method: 'POST', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({personality: p})
    });
    refresh();
  }
  refresh();
  setInterval(refresh, 1500);
</script>
</body>
</html>
"""


def load_config() -> dict[str, Any]:
    return json.loads(CONFIG_PATH.read_text(encoding="utf-8"))


class MockTwitchIRCServer:
    """Minimal IRC server compatible with Vermintide 2 / trepz/vermintwitch."""

    def __init__(self, bind_host: str, port: int, vote_repeat: int = 1) -> None:
        self.bind_host = bind_host
        self.port = port
        self.vote_repeat = max(1, int(vote_repeat))
        self._lock = threading.Lock()
        self._clients: list[tuple[socket.socket, str]] = []  # (conn, "#channel")
        self._rat_num = 0
        self._sock: socket.socket | None = None
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind((self.bind_host, self.port))
        sock.listen(16)
        sock.settimeout(0.5)
        self._sock = sock
        self._thread = threading.Thread(target=self._accept_loop, name="MockIRC", daemon=True)
        self._thread.start()

    def _accept_loop(self) -> None:
        assert self._sock is not None
        while not self._stop.is_set():
            try:
                conn, addr = self._sock.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            conn.settimeout(1.0)
            with self._lock:
                self._clients.append((conn, "#rat"))
            print(f"[IRC] 游戏已连接: {addr[0]}:{addr[1]}")
            threading.Thread(
                target=self._read_loop,
                args=(conn, addr),
                daemon=True,
            ).start()

    def _read_loop(self, conn: socket.socket, addr: tuple[str, int]) -> None:
        buf = b""
        try:
            while not self._stop.is_set():
                try:
                    data = conn.recv(4096)
                except socket.timeout:
                    continue
                if not data:
                    break
                buf += data
                while b"\n" in buf:
                    raw_line, buf = buf.split(b"\n", 1)
                    line = raw_line.decode("utf-8", errors="ignore").strip()
                    if not line:
                        continue
                    if line.upper().startswith("PING"):
                        token = line[4:].strip()
                        pong = f"PONG {token}\r\n" if token else "PONG\r\n"
                        try:
                            conn.sendall(pong.encode("utf-8"))
                        except OSError:
                            return
                    elif line.upper().startswith("JOIN "):
                        m = re.match(r"JOIN\s+(#[A-Za-z0-9_]+)", line, flags=re.IGNORECASE)
                        if m:
                            chan = m.group(1)
                            with self._lock:
                                self._clients = [
                                    (c, chan if c is conn else ch)
                                    for c, ch in self._clients
                                ]
                            print(f"[IRC] {addr[0]} 加入频道 {chan}")
        except OSError:
            pass
        finally:
            with self._lock:
                self._clients = [(c, ch) for c, ch in self._clients if c is not conn]
            try:
                conn.close()
            except OSError:
                pass
            print(f"[IRC] 游戏已断开: {addr[0]}:{addr[1]}")

    def send_vote(self, vote: str) -> int:
        clean = vote.strip().upper()
        if not clean.startswith("#"):
            clean = f"#{clean}"
        sent = 0
        dead: list[socket.socket] = []
        with self._lock:
            for conn, chan in self._clients:
                ok = True
                for _ in range(self.vote_repeat):
                    msg = f":Rat{self._rat_num}!rat{self._rat_num}@user.tmi.twitch.tv PRIVMSG {chan} :{clean}\r\n"
                    self._rat_num = (self._rat_num + 1) % 51
                    try:
                        conn.sendall(msg.encode("utf-8"))
                    except OSError:
                        ok = False
                        break
                if ok:
                    sent += 1
                else:
                    dead.append(conn)
            if dead:
                self._clients = [(c, ch) for c, ch in self._clients if c not in dead]
        return sent

    def status(self) -> tuple[int, list[str]]:
        with self._lock:
            chans = sorted({ch for _, ch in self._clients})
            return len(self._clients), chans

    def close(self) -> None:
        self._stop.set()
        if self._sock:
            try:
                self._sock.close()
            except OSError:
                pass
        with self._lock:
            for conn, _ in self._clients:
                try:
                    conn.close()
                except OSError:
                    pass
            self._clients.clear()


class MockTwitchAPIServer:
    """Minimal HTTPS api.twitch.tv responder matching trepz/vermintwitch."""

    def __init__(self, bind_host: str, port: int, cert_path: Path, key_path: Path, user_id: str = "420", login: str = "rat") -> None:
        self.bind_host = bind_host
        self.port = port
        self.body = json.dumps(
            {"data": [{"id": str(user_id), "login": str(login), "user_login": str(login)}]},
            separators=(",", ":"),
        ).encode("utf-8")
        self._ssl_ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        self._ssl_ctx.load_cert_chain(certfile=str(cert_path), keyfile=str(key_path))
        self._sock: socket.socket | None = None
        self._stop = threading.Event()

    def start(self) -> None:
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind((self.bind_host, self.port))
        sock.listen(16)
        sock.settimeout(0.5)
        self._sock = sock
        threading.Thread(target=self._accept_loop, name="MockAPI", daemon=True).start()

    def _accept_loop(self) -> None:
        assert self._sock is not None
        while not self._stop.is_set():
            try:
                raw_conn, addr = self._sock.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            threading.Thread(
                target=self._handle_conn,
                args=(raw_conn, addr),
                daemon=True,
            ).start()

    def _handle_conn(self, raw_conn: socket.socket, addr: tuple[str, int]) -> None:
        raw_conn.settimeout(3.0)
        try:
            with self._ssl_ctx.wrap_socket(raw_conn, server_side=True) as tls:
                tls_ver = tls.version() or "?"
                data = b""
                try:
                    # Drain HTTP request headers so client does not receive a TCP RST.
                    while b"\r\n\r\n" not in data and len(data) < 16384:
                        chunk = tls.recv(4096)
                        if not chunk:
                            break
                        data += chunk
                except socket.timeout:
                    pass
                if not data:
                    print(f"[API] {addr[0]} ({tls_ver}) 握手完成但未发请求即断开", flush=True)
                    return
                req_line = data.split(b"\r\n", 1)[0].decode("utf-8", errors="replace")
                header = (
                    "HTTP/1.1 200 OK\r\n"
                    f"Content-Length: {len(self.body)}\r\n"
                    "Content-Type: application/json; charset=utf-8\r\n"
                    "Connection: close\r\n\r\n"
                ).encode("ascii")
                tls.sendall(header + self.body)
                print(f"[API] {addr[0]} ({tls_ver}) {req_line} -> 200 OK", flush=True)
        except (ssl.SSLError, OSError) as exc:
            print(f"[API] TLS 握手/连接异常 ({addr[0]}): {exc}", flush=True)
        finally:
            try:
                raw_conn.close()
            except OSError:
                pass

    def close(self) -> None:
        self._stop.set()
        if self._sock:
            try:
                self._sock.close()
            except OSError:
                pass


class DirectorState:
    def __init__(self, cfg: dict[str, Any], irc: MockTwitchIRCServer, ocr: WindowsOcrWorker) -> None:
        self.cfg = cfg
        self.irc = irc
        self.ocr = ocr
        d_cfg = cfg.get("director", {})
        self.enabled: bool = bool(d_cfg.get("enabled", True))
        self.vote_cooldown_sec: float = float(d_cfg.get("vote_cooldown_sec", 12.0))
        self.min_options: int = int(d_cfg.get("min_options", 2))
        self.engine = DirectorEngine(
            personality=str(d_cfg.get("personality", "mischievous")),
            llm_cfg=d_cfg.get("llm", {}),
        )
        self.lock = threading.Lock()
        self.frames_received = 0
        self.last_ocr_text = ""
        self.last_hp_summary = "未知（还没收到血条数据）"
        self.last_hp_bars: list[dict[str, Any]] = []
        self.last_vote_time = 0.0
        self.last_vote_sig = ""
        self.history: collections.deque[dict[str, Any]] = collections.deque(maxlen=30)

    def _record(self, decision: Decision, delivered: int) -> dict[str, Any]:
        entry = {
            "time": dt.datetime.now().strftime("%H:%M:%S"),
            "choice": decision.choice,
            "reason": decision.reason,
            "comment": decision.comment,
            "source": decision.source,
            "hp_summary": decision.team_hp_summary,
            "options": decision.options,
            "delivered": delivered,
        }
        self.history.appendleft(entry)
        print(f"[DIRECTOR] {decision.choice} ({decision.source}) | {decision.comment} | {decision.reason} | 推给 {delivered} 个客户端")
        return entry

    def manual_vote(self, tag: str) -> dict[str, Any]:
        clean = tag.strip().upper()
        if not clean.startswith("#"):
            clean = f"#{clean}"
        if clean not in {"#A", "#B", "#C", "#D", "#E"}:
            raise ValueError("vote 必须是 #A ~ #E")
        sent = self.irc.send_vote(clean)
        with self.lock:
            dec = Decision(
                choice=clean,
                reason="手动控制台按钮拍板",
                comment=f"人工插手了！强行指定 {clean}。",
                source="manual",
                options=[],
                team_hp_summary=self.last_hp_summary,
            )
            return self._record(dec, sent)

    def process_ocr_and_decide(
        self,
        ocr_lines: list[dict[str, Any]] | None,
        raw_text: str,
        hp_stats: dict[str, Any] | None,
        send_to_irc: bool = True,
        force: bool = False,
    ) -> dict[str, Any]:
        _, _, hp_summary = summarize_hp(hp_stats)
        options = parse_vote_options(ocr_lines, raw_text)
        sig = "|".join(f"{o.tag}:{o.text}" for o in options)

        with self.lock:
            if raw_text:
                self.last_ocr_text = raw_text
            if hp_stats:
                self.last_hp_summary = hp_summary
                bars = hp_stats.get("bars")
                self.last_hp_bars = bars if isinstance(bars, list) else []

            if not self.enabled and not force:
                return {"acted": False, "reason": "导演自动决断已暂停", "options_count": len(options)}

            if len(options) < self.min_options:
                return {"acted": False, "reason": f"未识别到足够选项（{len(options)}/{self.min_options}）", "options_count": len(options)}

            now = time.monotonic()
            if not force:
                same_window = max(self.vote_cooldown_sec * 3, 40.0)
                if self.last_vote_sig and (now - self.last_vote_time) < same_window:
                    sim = difflib.SequenceMatcher(None, sig, self.last_vote_sig).ratio()
                    s_cur = set(re.sub(r"[#A-E:|，,。！!\s]", "", sig))
                    s_prev = set(re.sub(r"[#A-E:|，,。！!\s]", "", self.last_vote_sig))
                    jaccard = (len(s_cur & s_prev) / len(s_cur | s_prev)) if (s_cur and s_prev) else 0.0
                    if sig == self.last_vote_sig or sim >= 0.72 or jaccard >= 0.70:
                        return {"acted": False, "reason": "同一轮投票已决断过", "options_count": len(options)}
                if (now - self.last_vote_time) < self.vote_cooldown_sec:
                    return {"acted": False, "reason": "冷却中", "options_count": len(options)}

            decision = self.engine.decide(options, hp_stats)
            delivered = self.irc.send_vote(decision.choice) if send_to_irc else 0
            self.last_vote_time = now
            self.last_vote_sig = sig
            entry = self._record(decision, delivered)
            return {"acted": True, "decision": entry}

    def snapshot(self) -> dict[str, Any]:
        irc_count, irc_chans = self.irc.status()
        with self.lock:
            return {
                "irc_clients": irc_count,
                "irc_channels": irc_chans,
                "ocr_language": self.ocr.language,
                "director_enabled": self.enabled,
                "personality": self.engine.personality,
                "vote_cooldown_sec": self.vote_cooldown_sec,
                "bad_streak": self.engine.bad_streak,
                "good_streak": self.engine.good_streak,
                "frames_received": self.frames_received,
                "last_ocr_text": self.last_ocr_text,
                "last_hp_summary": self.last_hp_summary,
                "last_hp_bars": self.last_hp_bars,
                "history": list(self.history),
            }


def make_control_handler(state: DirectorState) -> type[BaseHTTPRequestHandler]:
    class ControlHandler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:
            return

        def _send_json(self, code: int, payload: dict[str, Any]) -> None:
            raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def _read_json(self) -> dict[str, Any]:
            length = int(self.headers.get("Content-Length", "0"))
            raw = self.rfile.read(length) if length > 0 else b"{}"
            return json.loads(raw.decode("utf-8"))

        def do_GET(self) -> None:
            if self.path == "/" or self.path.startswith("/?"):
                body = DASHBOARD_HTML.encode("utf-8")
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            if self.path == "/api/status":
                self._send_json(HTTPStatus.OK, state.snapshot())
                return
            self._send_json(HTTPStatus.NOT_FOUND, {"error": "not found"})

        def do_POST(self) -> None:
            try:
                if self.path == "/api/config":
                    data = self._read_json()
                    with state.lock:
                        if "enabled" in data:
                            state.enabled = bool(data["enabled"])
                        if "personality" in data and data["personality"] in {"mischievous", "merciful", "cruel", "chaos"}:
                            state.engine.personality = str(data["personality"])
                        if "vote_cooldown_sec" in data:
                            state.vote_cooldown_sec = max(2.0, float(data["vote_cooldown_sec"]))
                    self._send_json(HTTPStatus.OK, state.snapshot())
                    return

                if self.path == "/api/vote":
                    data = self._read_json()
                    entry = state.manual_vote(str(data.get("vote", "")))
                    self._send_json(HTTPStatus.OK, {"ok": True, "decision": entry})
                    return

                if self.path == "/api/simulate":
                    data = self._read_json()
                    res = state.process_ocr_and_decide(
                        ocr_lines=None,
                        raw_text=str(data.get("text", "")),
                        hp_stats=data.get("hp_stats"),
                        send_to_irc=bool(data.get("send", False)),
                        force=True,
                    )
                    self._send_json(HTTPStatus.OK, res)
                    return

                if self.path == "/api/frame":
                    data = self._read_json()
                    hp_stats = data.get("hp_stats")
                    with state.lock:
                        state.frames_received += 1
                        if hp_stats:
                            _, _, summary = summarize_hp(hp_stats)
                            state.last_hp_summary = summary
                            bars = hp_stats.get("bars")
                            state.last_hp_bars = bars if isinstance(bars, list) else []

                    img_b64 = data.get("image_b64")
                    if not img_b64:
                        self._send_json(HTTPStatus.OK, {"acted": False, "reason": "heartbeat"})
                        return

                    ext = str(data.get("ext", ".jpg"))
                    if ext not in {".jpg", ".jpeg", ".png", ".bmp"}:
                        ext = ".jpg"
                    img_bytes = base64.b64decode(img_b64)
                    ocr_res = state.ocr.recognize_bytes(img_bytes, suffix=ext)
                    if not ocr_res.get("ok"):
                        self._send_json(HTTPStatus.OK, {"acted": False, "reason": f"ocr_error: {ocr_res.get('error')}"})
                        return
                    res = state.process_ocr_and_decide(
                        ocr_lines=ocr_res.get("lines") or [],
                        raw_text=str(ocr_res.get("text", "")),
                        hp_stats=hp_stats,
                        send_to_irc=True,
                        force=False,
                    )
                    self._send_json(HTTPStatus.OK, res)
                    return

                self._send_json(HTTPStatus.NOT_FOUND, {"error": "not found"})
            except Exception as exc:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})

    return ControlHandler


def run_server() -> None:
    cfg = load_config()
    s_cfg = cfg["server"]
    bind_host = str(s_cfg.get("bind_host", "0.0.0.0"))
    api_port = int(s_cfg.get("api_port", 443))
    irc_port = int(s_cfg.get("irc_port", 6667))
    control_port = int(s_cfg.get("control_port", 8765))
    adv_ip = str(s_cfg.get("advertised_ip", "127.0.0.1"))

    ca_crt, srv_crt, srv_key = ensure_certificates(BASE_DIR / "certs")
    client_ca = BASE_DIR / "client_kit" / "ca.crt"
    client_ca.parent.mkdir(parents=True, exist_ok=True)
    client_ca.write_bytes(ca_crt.read_bytes())

    ocr = WindowsOcrWorker()
    ocr.start()
    print(f"[OCR] 已预热 Windows OCR，语言: {ocr.language}")

    irc = MockTwitchIRCServer(bind_host, irc_port, vote_repeat=int(s_cfg.get("vote_repeat", 1)))
    irc.start()
    print(f"[IRC] 监听 {bind_host}:{irc_port}")

    api = MockTwitchAPIServer(
        bind_host,
        api_port,
        cert_path=srv_crt,
        key_path=srv_key,
        user_id=str(s_cfg.get("mock_user_id", "420")),
        login=str(s_cfg.get("mock_login", "rat")),
    )
    api.start()
    print(f"[API] 监听 {bind_host}:{api_port} (TLS)")

    state = DirectorState(cfg, irc, ocr)
    control = ThreadingHTTPServer((bind_host, control_port), make_control_handler(state))
    print(f"[WEB] 导演控制台: http://127.0.0.1:{control_port}/  (局域网: http://{adv_ip}:{control_port}/)")
    print("[READY] 按 Ctrl+C 停止服务。")

    try:
        control.serve_forever()
    except KeyboardInterrupt:
        print("\n正在关闭服务...")
    finally:
        control.server_close()
        api.close()
        irc.close()
        ocr.close()


if __name__ == "__main__":
    run_server()
