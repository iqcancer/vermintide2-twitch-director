from __future__ import annotations

import base64
import json
import random
import socket
import ssl
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from certs import ensure_certificates
from director import DirectorEngine, parse_vote_options
from ocr_worker import WindowsOcrWorker
from server import DirectorState, MockTwitchAPIServer, MockTwitchIRCServer, make_control_handler


def make_synthetic_vote_png(out_path: Path) -> None:
    """Render a high-contrast mock Twitch vote card with Chinese + #A/#B using System.Drawing."""
    script = rf"""
Add-Type -AssemblyName System.Drawing
$bmp = New-Object System.Drawing.Bitmap(640, 260)
$g = [System.Drawing.Graphics]::FromImage($bmp)
$g.SmoothingMode = 'AntiAlias'
$g.TextRenderingHint = 'AntiAlias'
$g.Clear([System.Drawing.Color]::FromArgb(24, 24, 34))
$font = New-Object System.Drawing.Font('Microsoft YaHei', 26, [System.Drawing.FontStyle]::Bold)
$brushA = New-Object System.Drawing.SolidBrush([System.Drawing.Color]::White)
$brushPurple = New-Object System.Drawing.SolidBrush([System.Drawing.Color]::FromArgb(145, 70, 255))
$g.FillRectangle($brushPurple, 0, 0, 640, 12)
$g.DrawString('#A 召唤一只鼠巨魔', $font, $brushA, 28, 48)
$g.DrawString('#B 赐福：全队治疗药水', $font, $brushA, 28, 140)
$font.Dispose(); $brushA.Dispose(); $brushPurple.Dispose(); $g.Dispose()
$bmp.Save('{str(out_path).replace("'", "''")}', [System.Drawing.Imaging.ImageFormat]::Png)
$bmp.Dispose()
"""
    subprocess.run(
        ["powershell.exe", "-NoProfile", "-Command", script],
        check=True,
    )


def get_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


class TestDirectorPrototype(unittest.TestCase):
    def test_parse_chinese_and_english_options(self) -> None:
        zh = parse_vote_options(None, "#A 召唤两只刺客\n#B 赐福：治疗药水")
        self.assertEqual([o.tag for o in zh], ["#A", "#B"])
        self.assertEqual(zh[0].kind, "bad")
        self.assertEqual(zh[1].kind, "good")

        en = parse_vote_options(None, "#A A Rat Ogre spawns\n#B Healing draught for all")
        self.assertEqual([o.tag for o in en], ["#A", "#B"])
        self.assertEqual(en[0].kind, "bad")
        self.assertEqual(en[1].kind, "good")

        # Multi-line player target vote should remain neutral without mis-splitting sentences starting with 'A '
        neutral = parse_vote_options(
            [
                {"text": "#A Kerillian", "x": 10, "y": 10},
                {"text": "#B Saltzpyre", "x": 10, "y": 40},
                {"text": "#C Bardin", "x": 10, "y": 70},
            ]
        )
        self.assertEqual([o.tag for o in neutral], ["#A", "#B", "#C"])
        self.assertTrue(all(o.kind == "neutral" for o in neutral))

        # A multi-tag row followed by shared title text must not dump that text onto #D only
        mc = parse_vote_options(None, "#A #B #C #D\n治疗药水")
        self.assertEqual([(o.tag, o.text, o.kind) for o in mc], [
            ("#A", "", "neutral"),
            ("#B", "", "neutral"),
            ("#C", "", "neutral"),
            ("#D", "", "neutral"),
        ])

    def test_director_personalities(self) -> None:
        opts = parse_vote_options(None, "#A 召唤鼠巨魔\n#B 赐福：治疗药水")
        cruel = DirectorEngine(personality="cruel", rng=random.Random(42))
        self.assertEqual(cruel.decide(opts, {"bars": [{"ratio": 0.1, "down": True}]}).choice, "#A")

        merciful = DirectorEngine(personality="merciful", rng=random.Random(42))
        self.assertEqual(merciful.decide(opts, {"bars": [{"ratio": 0.2, "down": True}]}).choice, "#B")

        mischievous = DirectorEngine(personality="mischievous", rng=random.Random(1))
        d = mischievous.decide(opts, {"bars": [{"ratio": 0.95, "down": False}]})
        self.assertIn(d.choice, {"#A", "#B"})
        self.assertTrue(bool(d.comment))

    def test_end_to_end_tls_irc_ocr_and_control_api(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            ca_crt, srv_crt, srv_key = ensure_certificates(tmp_path / "certs")

            api_port = get_free_port()
            irc_port = get_free_port()
            ctrl_port = get_free_port()

            api_srv = MockTwitchAPIServer("127.0.0.1", api_port, srv_crt, srv_key)
            irc_srv = MockTwitchIRCServer("127.0.0.1", irc_port, vote_repeat=1)
            ocr = WindowsOcrWorker()
            ocr.start()
            api_srv.start()
            irc_srv.start()

            cfg = {
                "director": {
                    "enabled": True,
                    "personality": "cruel",
                    "vote_cooldown_sec": 2.0,
                    "min_options": 2,
                    "llm": {"enabled": False},
                }
            }
            state = DirectorState(cfg, irc_srv, ocr)
            ctrl_srv = ThreadingHTTPServer(("127.0.0.1", ctrl_port), make_control_handler(state))
            ctrl_thread = threading.Thread(target=ctrl_srv.serve_forever, daemon=True)
            ctrl_thread.start()

            try:
                # 1. Verify HTTPS mock api.twitch.tv with CA verification (hostname overridden to api.twitch.tv)
                ctx = ssl.create_default_context(cafile=str(ca_crt))
                with socket.create_connection(("127.0.0.1", api_port), timeout=5) as raw:
                    with ctx.wrap_socket(raw, server_hostname="api.twitch.tv") as tls:
                        tls.sendall(b"GET /helix/users HTTP/1.1\r\nHost: api.twitch.tv\r\nConnection: close\r\n\r\n")
                        resp_bytes = b""
                        while True:
                            chunk = tls.recv(4096)
                            if not chunk:
                                break
                            resp_bytes += chunk
                resp_text = resp_bytes.decode("utf-8")
                self.assertIn("200 OK", resp_text)
                self.assertIn('"login":"rat"', resp_text)

                # 2. Verify IRC PING/PONG + JOIN + receiving vote
                irc_client = socket.create_connection(("127.0.0.1", irc_port), timeout=5)
                try:
                    irc_client.settimeout(3.0)
                    irc_client.sendall(b"JOIN #testchan\r\nPING :tmi.twitch.tv\r\n")
                    pong = irc_client.recv(1024).decode("utf-8")
                    self.assertIn("PONG :tmi.twitch.tv", pong)

                    # 3. Verify Windows OCR + /api/frame auto-decision pushing #A (cruel mode picks 鼠巨魔)
                    vote_png = tmp_path / "vote.png"
                    make_synthetic_vote_png(vote_png)
                    img_b64 = base64.b64encode(vote_png.read_bytes()).decode("ascii")
                    r = requests.post(
                        f"http://127.0.0.1:{ctrl_port}/api/frame",
                        json={
                            "image_b64": img_b64,
                            "ext": ".png",
                            "hp_stats": {"bars": [{"ratio": 0.9, "down": False}, {"ratio": 0.85, "down": False}]},
                        },
                        timeout=10,
                    )
                    r.raise_for_status()
                    body = r.json()
                    self.assertTrue(body["acted"], f"Expected acted=True, got: {body}")
                    self.assertEqual(body["decision"]["choice"], "#A")
                    self.assertEqual(body["decision"]["options"][0]["text"], "召唤一只鼠巨魔")
                    self.assertEqual(body["decision"]["options"][1]["text"], "赐福：全队治疗药水")

                    irc_msg = irc_client.recv(1024).decode("utf-8")
                    self.assertIn("PRIVMSG #testchan :#A\r\n", irc_msg)

                    # 4. Verify manual vote override
                    mr = requests.post(
                        f"http://127.0.0.1:{ctrl_port}/api/vote",
                        json={"vote": "#B"},
                        timeout=5,
                    )
                    mr.raise_for_status()
                    irc_manual = irc_client.recv(1024).decode("utf-8")
                    self.assertIn("PRIVMSG #testchan :#B\r\n", irc_manual)

                    # 5. Verify dashboard HTML responds
                    dr = requests.get(f"http://127.0.0.1:{ctrl_port}/", timeout=5)
                    self.assertEqual(dr.status_code, 200)
                    self.assertIn("哈基米", dr.text)
                finally:
                    irc_client.close()
            finally:
                ctrl_srv.shutdown()
                ctrl_srv.server_close()
                api_srv.close()
                irc_srv.close()
                ocr.close()


if __name__ == "__main__":
    unittest.main(verbosity=2)
