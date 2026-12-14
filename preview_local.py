#!/usr/bin/env python3
"""
Junior High Math Studio GAS — ローカルプレビューシミュレーター
================================================================
Google Apps Script の `HtmlService.createTemplateFromFile('Index').evaluate()` と
同じ `<?!= include('Filename') ?>` 展開を Python 標準ライブラリのみで再現し、
ローカルブラウザでそのまま動作確認できる開発用サーバーです。

使い方:
  python3 preview_local.py
  python3 preview_local.py --port 8801 --no-browser
"""
from __future__ import annotations

import argparse
import re
import socket
import sys
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent
GAS_DIR = ROOT_DIR / "gas"

INCLUDE_RE = re.compile(r"<\?!=\s*include\(\s*['\"]([^'\"]+)['\"]\s*\)\s*\?>")


def render_gas_template(entry_name: str = "Index", gas_dir: Path = GAS_DIR, _depth: int = 0) -> str:
    """GAS の <?!= include('...') ?> を再帰展開して完全HTML文字列を返す。"""
    if _depth > 10:
        raise RecursionError("GAS include recursion depth exceeded")
    filename = entry_name if entry_name.endswith(".html") else f"{entry_name}.html"
    target = gas_dir / filename
    if not target.exists():
        raise FileNotFoundError(f"GAS HTML partial not found: {target}")
    raw = target.read_text(encoding="utf-8")

    def _replace(match: re.Match[str]) -> str:
        inc_name = match.group(1).strip()
        return render_gas_template(inc_name, gas_dir=gas_dir, _depth=_depth + 1)

    return INCLUDE_RE.sub(_replace, raw)


class GasPreviewHandler(BaseHTTPRequestHandler):
    server_version = "GasLocalPreview/2.0"

    def log_message(self, format: str, *args) -> None:
        ts = time.strftime("%H:%M:%S")
        sys.stdout.write(f"[{ts}] {self.address_string()} - {format % args}\n")
        sys.stdout.flush()

    def do_GET(self) -> None:
        path = self.path.split("?", 1)[0]
        if path in ("/", "/index.html", "/Index.html"):
            try:
                html_bytes = render_gas_template("Index", GAS_DIR).encode("utf-8")
            except Exception as exc:
                err_bytes = f"<h1>GAS Template Error</h1><pre>{exc}</pre>".encode("utf-8")
                self.send_response(500)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(err_bytes)))
                self.end_headers()
                self.wfile.write(err_bytes)
                return

            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(html_bytes)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(html_bytes)
            return

        if path == "/favicon.ico":
            self.send_response(204)
            self.end_headers()
            return

        self.send_response(404)
        body = b"Not Found (GAS Web App serves all routes from /)"
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def pick_port(start_port: int = 8801, host: str = "127.0.0.1") -> int:
    for offset in range(50):
        port = start_port + offset
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                s.bind((host, port))
                return port
            except OSError:
                continue
    raise RuntimeError(f"ポート {start_port} 付近に空きが見つかりませんでした。")


def create_server(host: str = "127.0.0.1", port: int = 8801) -> tuple[ThreadingHTTPServer, int]:
    chosen = pick_port(port, host=host) if port != 0 else 0
    server = ThreadingHTTPServer((host, chosen), GasPreviewHandler)
    actual_port = server.server_address[1]
    return server, actual_port


def main() -> None:
    parser = argparse.ArgumentParser(description="中学数学マスタースタジオ GAS版 ローカルプレビューサーバー")
    parser.add_argument("--port", type=int, default=8801, help="待ち受けポート（既定: 8801）")
    parser.add_argument("--host", default="127.0.0.1", help="待ち受けホスト（既定: 127.0.0.1）")
    parser.add_argument("--no-browser", action="store_true", help="起動時にブラウザを自動で開かない")
    args = parser.parse_args()

    server, port = create_server(host=args.host, port=args.port)
    url = f"http://{args.host}:{port}/"

    print("=" * 68)
    print("  中学数学マスタースタジオ GAS版 — ローカルプレビュー")
    print("=" * 68)
    print(f"  プレビューURL : {url}")
    print(f"  GASソース     : {GAS_DIR}")
    print("  ※ ブラウザの localStorage で全機能が動作します（GAS公開後は自動シート同期）")
    print("  終了するには Ctrl+C を押してください。")
    print("=" * 68)

    if not args.no_browser:
        threading.Timer(0.6, lambda: webbrowser.open(url)).start()

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nプレビューサーバーを終了しました。")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
