"""One validated operation per message, with progress snapshots and deduplication."""
from threading import Lock, Thread
from time import sleep
from pydantic import ValidationError

from fem.studies import now
from fem.materials import Case
from .provider import configured_planner
from .context import dialogue, project, grid_metrics, remember_mesh
from .schemas import Experiment, Reply, Clarify
from .tools import study_text

TASKS = {"build_quality_mesh": "Выбор шага по геометрии",
         "inspect_mesh": "Проверка открытой сетки", "restore_mesh": "Восстановление сетки",
         "get_history": "Чтение истории", "get_result": "Чтение результата",
         "get_current_model": "Чтение параметров", "compare_results": "Сравнение двух решений",
         "preview_case": "Подготовка геометрии", "help": "Подготовка справки",
         "run_sweep": "Проверка диапазона", "check_convergence": "Проверка плана сгущения",
         "solve_case": "Проверка расчётной модели"}


def explain(error):
    if isinstance(error, ValidationError):
        msg = error.errors()[0]["msg"].removeprefix("Value error, ")
        if not any("а" <= c <= "я" for c in msg.lower()):
            return ("Проверьте входные данные. Размеры и E должны быть положительными, "
                    "сила неотрицательной, −1 < ν < 0,5. Допуск от 0 до 100 %, без нуля.")
        return msg
    return str(error)


class Assistant:
    def __init__(self, memory, tools, provider=configured_planner):
        self.memory = memory
        self.tools = tools
        self.provider = provider
        self.guard = Lock()
        self.pending = set()

    def snapshot(self, key):
        with self.guard:
            state = self.memory.read(key)
            if state["turns"] and key not in self.pending and state["turns"][-1]["status"] == "working":
                state["turns"][-1].update(status="error", answer="Сервер перезапущен. Проверьте историю перед повтором.")
            return state

    def start(self, msg):
        key = msg.conversation
        with self.guard:
            state = self.memory.read(key)
            asset = msg.case.mesh.geometry.asset
            if "asset" in state and state["asset"] != asset:
                raise ValueError("Этот диалог относится к другой детали. Начните новый чат.")
            if "asset" not in state and state["turns"]:
                # Legacy conversations could mix multiple files. Never re-send unscoped history.
                for field in ("context", "parameter", "recent"):
                    state.pop(field, None)
            state["asset"] = asset
            if any(t["id"] == msg.request for t in state["turns"]):
                return
            if key in self.pending:
                raise ValueError("Дождитесь завершения команды.")
            if state["turns"] and state["turns"][-1]["status"] == "working":
                state["turns"][-1].update(status="error", answer="Запуск прерван при перезапуске сервера.")
            state["turns"].append(dict(id=msg.request, text=msg.text, status="working",
                                       provider=msg.provider, created=now(), events=[], answer="",
                                       asset=asset, stage=msg.stage, input_case=msg.case.model_dump(),
                                       steps=[dict(label="Сбор контекста", started=now())]))
            self.memory.save(state)
            self.pending.add(key)
            Thread(target=self.process, args=(msg, state), daemon=True).start()

    def process(self, msg, state):
        turn = state["turns"][-1]

        def event(text, timestamp=None):
            timestamp = timestamp or now()
            turn["steps"][-1]["ended"] = timestamp
            turn["steps"].append(dict(label=text, started=timestamp))
            turn["events"].append(text)
            self.memory.save(state)

        try:
            previous = state.get("parameter") if state.get("context") == msg.case.model_dump() else None
            planner = self.provider(msg.provider, msg.profile)
            history = dialogue(state)
            current = project(msg, state, self.tools.runs)
            turn.update(history_messages=len(history), summary_items=len(state["summary"]),
                        input_version=current.get("mesh_version"), geometry=current.get("geometry"))
            event("Запрос к модели")
            try:
                action = planner.plan(msg.text, msg.case, previous, history=history, project=current)
            finally:
                turn.update(planner.metadata)
            if isinstance(action, Reply):
                turn.update(tool="reply", answer=action.text, status="done")
                return
            if getattr(action, "version", None) is not None:
                if action.version > len(state.get("meshes", [])):
                    raise Clarify("В диалоге нет такой версии сетки. Уточните номер.")
                item = state["meshes"][action.version-1]
                restored = Case.model_validate(action.case.model_dump() | {"mesh": item["spec"]})
                if restored.mesh.geometry != msg.case.mesh.geometry:
                    raise Clarify("Сетка принадлежит другой детали.")
                grid_metrics(self.tools.runs, item["source"], restored)
                action = action.model_copy(update={"case": restored})
            turn.update(tool=action.tool, action=action.model_dump())
            event(TASKS[action.tool])
            if isinstance(action, Experiment):
                key = self.tools.experiment(action.plan, turn, event)
                while True:
                    item = self.tools.study(key)
                    count = len(item["rows"])
                    if turn.get("progress") != count:
                        turn.update(progress=count, total=item["total"])
                        self.memory.save(state)
                    if item["status"] != "running":
                        break
                    sleep(.35)
                if item["status"] in ("stable", "done", "limit"):
                    event("Обработка результатов серии")
                turn["answer"] = study_text(item)
                turn["study_status"] = item["status"]
                if action.tool == "run_sweep":
                    state.update(parameter=action.plan.parameter, context=msg.case.model_dump())
            else:
                answer = self.tools.single(action, msg, state, turn, event)
                turn["answer"] = ("Новая модель по учебному шаблону.\n" if action.template else "")+answer
                if action.tool in ("preview_case", "solve_case", "build_quality_mesh", "restore_mesh"):
                    state.update(parameter=action.parameter or previous, context=action.case.model_dump())
                if action.case.edges and (turn.get("grid") or turn.get("run")):
                    source = turn.get("grid") or "run:"+turn["run"]
                    metrics = grid_metrics(self.tools.runs, source, action.case)
                    turn["version"] = remember_mesh(state, source, action.case, metrics)
            turn["status"] = {"failed": "error", "interrupted": "error", "cancelled": "cancelled",
                              "partial": "partial"}.get(turn.get("study_status"), "done")
        except ValueError as exc:
            turn.update(status="error", answer=explain(exc))
        except Exception:
            turn.update(status="error", answer="Операция прервана. Проверьте историю и журнал сервера.")
            raise
        finally:
            turn["steps"][-1]["ended"] = now()
            with self.guard:
                self.pending.discard(msg.conversation)
                self.memory.save(state)
