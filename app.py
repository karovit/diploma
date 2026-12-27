"""Local-only desktop FEM interface. Run with .venv/bin/python app.py."""
import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import mimetypes
import os
from pathlib import Path
import re
import subprocess
import sys
import threading
import uuid
import webbrowser

from pydantic import ValidationError

from fem.materials import Case, examples

ROOT = Path(__file__).resolve().parent
RUNS = ROOT/"runs"/"interactive"
LOCK = threading.Lock()
FILES = {"case.json", "summary.json", "view.json", "checks.csv", "report.png", "fields.npz"}


def compute(case):
    if not LOCK.acquire(blocking=False):
        raise ValueError("Уже идёт расчёт. Дождитесь его завершения.")
    try:
        key = uuid.uuid4().hex
        out = RUNS/key
        out.mkdir(parents=True)
        (out/"case.json").write_text(case.model_dump_json(indent=2))
        env = dict(os.environ, MPLCONFIGDIR=str(ROOT/".venv"/"mpl-cache"))
        try:
            proc = subprocess.run([sys.executable, "-m", "fem.interactive", str(out)],
                                  cwd=ROOT, env=env, timeout=90)
        except subprocess.TimeoutExpired:
            raise ValueError("Превышено 90 секунд. Увеличьте шаг сетки.") from None
        if proc.returncode:
            if (out/"error.txt").exists():
                raise ValueError((out/"error.txt").read_text())
            raise ValueError("Решатель остановлен. Проверьте размеры модели и шаг сетки.")
        return key
    finally:
        LOCK.release()


class Handler(BaseHTTPRequestHandler):
    def local(self):
        addr = f"127.0.0.1:{self.server.server_port}"
        return self.headers.get("Host") == addr and self.headers.get("Origin", "http://"+addr) == "http://"+addr

    def send_data(self, body, mime, code=200, file=None):
        self.send_response(code)
        self.send_header("Content-Type", mime)
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'self'; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'")
        if file:
            self.send_header("Content-Disposition", f'attachment; filename="{file}"')
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def reply(self, data, status=200):
        self.send_data(json.dumps(data).encode(), "application/json", status)

    def do_GET(self):
        if not self.local():
            return self.send_error(403)
        route = self.path.split("?")[0]
        if route == "/examples":
            return self.reply({k: v.model_dump() for k, v in examples(ROOT/"examples").items()})
        download = None
        if route in ("/", "/style.css", "/main.js", "/plot.js"):
            path = ROOT/"ui"/(route[1:] or "index.html")
        else:
            match = re.fullmatch(r"/run/([a-f0-9]{32})/([a-z.]+)", route)
            if not match or match[2] not in FILES:
                return self.send_error(404)
            path = RUNS/match[1]/match[2]
            if path.name != "view.json":
                download = path.name
        if not path.is_file():
            return self.send_error(404)
        self.send_data(path.read_bytes(), mimetypes.guess_type(path)[0] or "application/octet-stream",
                       file=download)

    def do_POST(self):
        if not self.local() or self.path != "/solve" or self.headers.get_content_type() != "application/json":
            return self.send_error(403)
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= 8192:
                return self.send_error(413)
            case = Case.model_validate_json(self.rfile.read(length))
            self.reply({"id": compute(case)})
        except ValidationError as exc:
            detail = exc.errors()[0]["msg"].removeprefix("Value error, ")
            self.reply({"error": detail if re.search("[а-яА-Я]", detail) else
                        "Проверьте положительные размеры, нагрузку и свойства материала."}, 422)
        except ValueError as exc:
            self.reply({"error": str(exc)}, 422)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--open", action="store_true")
    parser.add_argument("--port", type=int, default=8510)
    args = parser.parse_args()
    with ThreadingHTTPServer(("127.0.0.1", args.port), Handler) as server:
        url = f"http://127.0.0.1:{server.server_port}/"
        print("Расчётная программа", url, "  ·  Ctrl+C для остановки", flush=True)
        if args.open:
            webbrowser.open(url)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
