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
from time import monotonic
import uuid
import webbrowser
from urllib.parse import unquote

from pydantic import ValidationError

from agent.agent import Assistant
from agent.memory import Memory
from agent.connections import public_config, save_profile
from agent.schemas import Message
from agent.tools import Tools
from fem.materials import Case
from fem import studies, cad
from fem.meshing import MeshSpec, quality_spec
from fem.geometry import Geometry

ROOT = Path(__file__).resolve().parent
RUNS = ROOT/"runs"/"interactive"
GRIDS = ROOT/"runs"/"grids"
STUDIES = ROOT/"runs"/"experiments"
LOCK = threading.Lock()
ACTIVE = None
FILES = {"case.json", "summary.json", "view.json", "checks.csv", "report.png", "fields.npz"}


def worker_env():
    env = dict(os.environ, MPLCONFIGDIR=str(ROOT/".venv"/"mpl-cache"))
    env.pop("OPENAI_API_KEY", None)
    env.pop("OPENROUTER_API_KEY", None)
    env.pop("DIPLOMA_CONNECTIONS", None)
    return env


def mesh_preview(payload):
    spec = MeshSpec.model_validate_json(payload)
    if not LOCK.acquire(blocking=False):
        raise ValueError("Дождитесь завершения текущего расчёта.")
    try:
        result = subprocess.run([sys.executable, "-m", "fem.mesh_view"], cwd=ROOT,
                                input=spec.model_dump_json().encode(), stdout=subprocess.PIPE,
                                env=worker_env(), timeout=45, check=True)
        return json.loads(result.stdout)
    except (subprocess.SubprocessError, json.JSONDecodeError):
        raise ValueError("Не удалось построить сетку. Проверьте размеры и шаг.") from None
    finally:
        LOCK.release()


def agent_grid(spec):
    data = save_grid(mesh_preview(spec.model_dump_json().encode()))
    return data["id"], data["metrics"]


def save_grid(data):
    key = uuid.uuid4().hex
    data["id"] = key
    GRIDS.mkdir(parents=True, exist_ok=True)
    (GRIDS/f"{key}.json").write_text(json.dumps(data, allow_nan=False, separators=(",", ":")))
    return data


def import_step(payload, filename=""):
    if not payload.lstrip().startswith(b"ISO-10303-21;"):
        raise ValueError("Выберите файл STEP или STP с одной плоской гранью.")
    if not LOCK.acquire(blocking=False):
        raise ValueError("Дождитесь завершения расчёта.")
    try:
        key = uuid.uuid4().hex
        folder = cad.directory(key)
        folder.mkdir(parents=True)
        (folder/"source.step").write_bytes(payload)
        result = subprocess.run([sys.executable, "-m", "fem.cad", key], cwd=ROOT, env=worker_env(),
                                timeout=45, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if result.returncode:
            error = folder/"error.txt"
            raise ValueError(error.read_text() if error.exists() else "Не удалось обработать STEP.")
        data = json.loads((folder/"preview.json").read_bytes())
        data["filename"] = Path(filename).name[:255] or "Деталь STEP"
        (folder/"preview.json").write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")))
        return data
    except subprocess.TimeoutExpired:
        raise ValueError("Превышено время импорта STEP.") from None
    finally:
        LOCK.release()


def run_worker(out, event):
    args = [sys.executable, "-m", "fem.interactive", str(out)]
    if not event:
        return subprocess.run(args, cwd=ROOT, env=worker_env(), timeout=90)
    path = out/"progress.jsonl"
    sent = 0
    deadline = monotonic() + 90
    with subprocess.Popen(args + ["--progress"], cwd=ROOT, env=worker_env()) as proc:
        try:
            while True:
                finished = proc.poll() is not None
                if path.exists():
                    lines = path.read_bytes().split(b"\n")[:-1]
                    for line in lines[sent:]:
                        event(*json.loads(line))
                        sent += 1
                if finished:
                    return proc
                if monotonic() >= deadline:
                    raise subprocess.TimeoutExpired(args, 90)
                try:
                    proc.wait(timeout=.07)
                except subprocess.TimeoutExpired:
                    pass
        finally:
            if proc.poll() is None:
                proc.kill()


def worker(case, event=None):
    key = uuid.uuid4().hex
    out = RUNS/key
    out.mkdir(parents=True)
    (out/"case.json").write_text(case.model_dump_json(indent=2))
    try:
        proc = run_worker(out, event)
    except subprocess.TimeoutExpired:
        raise ValueError("Превышено 90 секунд. Увеличьте шаг сетки.") from None
    if proc.returncode:
        if (out/"error.txt").exists():
            raise ValueError((out/"error.txt").read_text())
        raise ValueError("Решатель остановлен. Проверьте размеры модели и шаг сетки.")
    return key, json.loads((out/"summary.json").read_text())


def background(folder, state, points):
    global ACTIVE
    try:
        studies.execute(folder, state, points, worker)
    finally:
        ACTIVE = None
        LOCK.release()


def submit(payload, series, event=None):
    global ACTIVE
    request = studies.PLAN.validate_json(payload) if series else Case.model_validate_json(payload)
    if not LOCK.acquire(blocking=False):
        raise ValueError("Уже идёт расчёт. Дождитесь его завершения.")
    started = False
    try:
        if not series:
            return worker(request, event)[0]
        folder = STUDIES/uuid.uuid4().hex
        state, points = studies.begin(folder, request)
        ACTIVE = folder.name
        threading.Thread(target=background, args=(folder, state, points), daemon=True).start()
        started = True
        return folder.name
    finally:
        if not started:
            ACTIVE = None
            LOCK.release()


def experiment(path):
    result = json.loads(path.read_text())
    if result["status"] == "running" and result["id"] != ACTIVE:
        result["status"] = "interrupted"
    return result


def history():
    runs, groups = [], []
    for path in STUDIES.glob("*/experiment.json"):
        if re.fullmatch("[a-f0-9]{32}", path.parent.name):
            groups.append(experiment(path))
    for path in RUNS.glob("*/summary.json"):
        if not re.fullmatch("[a-f0-9]{32}", path.parent.name) or not (path.parent/"view.json").is_file():
            continue
        try:
            summary = json.loads(path.read_text())
            runs.append(dict(id=path.parent.name, case=summary["case"], created=summary["created"],
                             **studies.metrics(summary)))
        except (KeyError, ValueError):
            continue
    for items in (runs, groups):
        items.sort(key=lambda item: item["created"], reverse=True)
    return dict(runs=runs, studies=groups)


ASSISTANT = Assistant(
    Memory(ROOT/"runs"/"conversations"),
    Tools(RUNS, submit, lambda key: experiment(STUDIES/key/"experiment.json"), history, agent_grid),
)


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
        conversation = re.fullmatch(r"/agent/([0-9a-f]{32})", route)
        if conversation:
            return self.reply(ASSISTANT.snapshot(conversation[1]))
        chats = re.fullmatch(r"/chats/([0-9a-f]{32})", route)
        if chats:
            return self.reply(ASSISTANT.memory.chats(chats[1]))
        if route == "/agent/config":
            try:
                return self.reply(public_config())
            except ValueError as exc:
                return self.reply({"error": str(exc)}, 422)
        if route == "/history":
            return self.reply(history())
        download = None
        grid = re.fullmatch(r"/grid/([a-f0-9]{32})", route)
        if grid:
            path = GRIDS/f"{grid[1]}.json"
            if not path.is_file():
                return self.reply({"error": "Сохранённая сетка не найдена."}, 404)
            return self.send_data(path.read_bytes(), "application/json")
        imported = re.fullmatch(r"/cad/([a-f0-9]{32})", route)
        if imported:
            path = cad.directory(imported[1])/"preview.json"
            if not path.is_file():
                return self.reply({"error": "Исходная деталь STEP не найдена."}, 404)
            return self.send_data(path.read_bytes(), "application/json")
        study = re.fullmatch(r"/study/([a-f0-9]{32})/(experiment.json|series.csv)", route)
        if study:
            path = STUDIES/study[1]/study[2]
            if path.name == "experiment.json" and path.is_file():
                return self.reply(experiment(path))
            download = "series.csv"
        elif route in ("/", "/style.css", "/main.js", "/mesh.js", "/interface.js", "/plot.js", "/orbit.js", "/studies.js", "/studies.css", "/agent.js", "/agent.css"):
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
        stop = re.fullmatch(r"/study/([a-f0-9]{32})/stop", self.path)
        uploading = self.path == "/cad"
        if not self.local() or self.headers.get_content_type() != ("application/octet-stream" if uploading else "application/json"):
            return self.send_error(403)
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= (5_000_000 if uploading else 16384):
                return self.send_error(413)
            payload = self.rfile.read(length)
            if uploading:
                return self.reply(import_step(payload, unquote(self.headers.get("X-Geometry-Name", ""))))
            if self.path == "/settings/key":
                if not self.headers.get("Origin") or self.headers.get("X-Diploma") != "settings":
                    return self.send_error(403)
                save_profile(payload)
                return self.reply(public_config())
            if self.path == "/mesh":
                return self.reply(save_grid(mesh_preview(payload)))
            if self.path == "/mesh/quality":
                spec = quality_spec(Geometry.model_validate_json(payload))
                return self.reply(save_grid(mesh_preview(spec.model_dump_json().encode())))
            if self.path == "/workspace":
                return self.reply(Case.model_validate_json(payload).model_dump())
            if self.path == "/agent":
                msg = Message.model_validate_json(payload)
                ASSISTANT.start(msg)
                return self.reply({"id": msg.request}, 202)
            if stop and stop[1] == ACTIVE:
                (STUDIES/stop[1]/"stop").touch()
                return self.reply({"stopping": True})
            if self.path not in ("/solve", "/study"):
                return self.reply({"error": "Расчёт уже завершён."}, 409)
            self.reply({"id": submit(payload, self.path == "/study")})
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
