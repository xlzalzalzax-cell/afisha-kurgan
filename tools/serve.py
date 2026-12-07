#!/usr/bin/env python3
"""Локальный сервер для разработки и проверки PWA.

    python tools/serve.py [--port 8765] [--dir app]

Отдаёт статику из app/ без кэширования, чтобы правки подхватывались сразу.
Service worker работает только по http(s), поэтому открывать app/index.html
двойным кликом (file://) можно, но без офлайн-режима и установки.
"""

from __future__ import annotations

import argparse
import functools
import http.server
import socketserver
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


class Handler(http.server.SimpleHTTPRequestHandler):
    extensions_map = {
        **http.server.SimpleHTTPRequestHandler.extensions_map,
        ".js": "text/javascript; charset=utf-8",
        ".css": "text/css; charset=utf-8",
        ".webmanifest": "application/manifest+json; charset=utf-8",
        ".json": "application/json; charset=utf-8",
        ".svg": "image/svg+xml",
        ".png": "image/png",
        ".woff2": "font/woff2",
    }

    def end_headers(self) -> None:
        self.send_header("Cache-Control", "no-store, must-revalidate")
        self.send_header("Service-Worker-Allowed", "/")
        super().end_headers()

    def log_message(self, fmt: str, *args) -> None:
        sys.stderr.write("  %s\n" % (fmt % args))


class Server(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--dir", default="app")
    ap.add_argument("--bind", default="127.0.0.1")
    args = ap.parse_args()

    directory = (ROOT / args.dir).resolve()
    if not directory.exists():
        print(f"Нет каталога: {directory}")
        return 2

    handler = functools.partial(Handler, directory=str(directory))
    with Server((args.bind, args.port), handler) as httpd:
        print(f"Афиша · Курган: http://{args.bind}:{args.port}/  (раздаётся {directory})")
        print("Ctrl+C — остановить")
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            print("\nОстановлено")
    return 0


if __name__ == "__main__":
    sys.exit(main())
