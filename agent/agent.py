"""One validated operation per message, with progress snapshots and deduplication."""
from threading import Lock, Thread
from time import sleep
from pydantic import ValidationError

from fem.studies import now
from .provider import configured_planner
from .schemas import Experiment
from .tools import study_text

TASKS = {"build_quality_mesh": "Выбор шага по геометрии",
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
            if any(t["id"] == msg.request for t in state["turns"]):
                return
            if key in self.pending:
                raise ValueError("Дождитесь завершения команды.")
            if len(state["turns"]) >= 100:
                raise ValueError("В этом диалоге 100 сообщений. Начните новый диалог.")
            if state["turns"] and state["turns"][-1]["status"] == "working":
                state["turns"][-1].update(status="error", answer="Запуск прерван при перезапуске сервера.")
            state["turns"].append(dict(id=msg.request, text=msg.text, status="working",
                                       provider=msg.provider, created=now(), events=[], answer="",
                                       steps=[dict(label="Запрос к модели" if msg.provider == "api"
                                                   else "Разбор команды", started=now())]))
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
            try:
                action = planner.plan(msg.text, msg.case, previous)
            finally:
                if msg.provider == "api":
                    turn.update(planner.metadata)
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
                if action.tool in ("preview_case", "solve_case", "build_quality_mesh"):
                    state.update(parameter=action.parameter or previous, context=action.case.model_dump())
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
