"""Acesso de rede temporário ao serviço local enquanto o Windows Service é atualizado."""

import http.client
import json
import logging
import mimetypes
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parent.parent
# Interface de escuta do proxy auxiliar; definida por variável de ambiente (sem IP fixo).
LAN_HOST = os.environ.get("PRINTERS_PROXY_HOST", "127.0.0.1")
PORT = 8964
LOCAL_SERVICE = "127.0.0.1"


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        logging.info(fmt, *args)

    def proxy_api(self, method):
        length = int(self.headers.get("Content-Length", "0"))
        body = self.rfile.read(length) if length else None
        conn = http.client.HTTPConnection(LOCAL_SERVICE, PORT, timeout=10)
        try:
            conn.request(method, self.path, body=body, headers={"Content-Type": self.headers.get("Content-Type", "application/json")})
            response = conn.getresponse()
            content = response.read()
            self.send_response(response.status)
            self.send_header("Content-Type", response.getheader("Content-Type", "application/json; charset=utf-8"))
            self.send_header("Content-Length", str(len(content)))
            self.end_headers()
            self.wfile.write(content)
        finally:
            conn.close()

    def do_GET(self):
        path = urlsplit(self.path).path
        if path.startswith("/api/") or path.startswith("/data/"):
            self.proxy_api("GET")
            return
        relative = "home.html" if path == "/" else path.lstrip("/")
        target = (ROOT / "web" / relative).resolve()
        if ROOT not in target.parents or target.suffix.lower() not in {".html", ".css", ".js", ".png", ".svg", ".ico"} or not target.is_file():
            self.send_error(404)
            return
        content = target.read_bytes()
        mime = mimetypes.guess_type(str(target))[0] or "application/octet-stream"
        if mime.startswith("text/") or mime == "application/javascript":
            mime += "; charset=utf-8"
        self.send_response(200)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        self.wfile.write(content)

    def do_POST(self):
        if self.path.startswith("/api/"):
            self.proxy_api("POST")
        else:
            self.send_error(404)


if __name__ == "__main__":
    logging.basicConfig(filename=ROOT / "data" / "logs" / "portal-proxy.txt", level=logging.INFO)
    ThreadingHTTPServer((LAN_HOST, PORT), Handler).serve_forever()
