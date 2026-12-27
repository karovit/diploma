"""Free-only remote planning. The API never receives files or solver output."""
import json
import os
from pathlib import Path
import re
import ssl
from tempfile import NamedTemporaryFile
from threading import Lock
from typing import Literal
from urllib.error import HTTPError
from urllib.request import HTTPSHandler, Request, build_opener

from pydantic import ValidationError

from fem.materials import Input, examples
from fem.studies import Refinement, Sweep
from .provider import apply
from .schemas import Action, Clarify, Experiment

ENV_FILE = Path(__file__).resolve().parents[1] / ".env"
ENDPOINT = "https://openrouter.ai/api/v1/chat/completions"
MODEL = "openrouter/free"
INVALID = "OpenRouter не вернул одну корректную команду. Уточните задачу или выберите локальный режим."


_settings_lock = Lock()
_KEY = re.compile(r"sk-or-[a-zA-Z0-9_-]{1,500}")


def save_key(payload):
    """Never return the key, even when the input or local file is invalid."""
    try:
        body = json.loads(payload)
    except (ValueError, RecursionError):
        raise ValueError("Проверьте формат запроса.") from None
    if (not isinstance(body, dict) or set(body) != {"key"} or
            not isinstance(body["key"], str) or not _KEY.fullmatch(body["key"].strip())):
        raise ValueError("Вставьте API-ключ OpenRouter целиком. Он начинается с sk-or-.")
    if "OPENROUTER_API_KEY" in os.environ:
        raise ValueError("Ключ задан в окружении сервера. Уберите переменную перед сменой ключа.")
    with _settings_lock:
        temp = None
        try:
            if ENV_FILE.is_symlink():
                raise OSError
            old = ENV_FILE.read_text(encoding="utf-8-sig") if ENV_FILE.exists() else ""
            lines = [line for line in old.splitlines()
                     if not re.match(r"^\s*OPENROUTER_API_KEY\s*=", line)]
            lines.append("OPENROUTER_API_KEY=" + body["key"].strip())
            with NamedTemporaryFile("w", dir=ENV_FILE.parent, prefix=".env.", encoding="utf-8",
                                    delete=False) as file:
                temp = Path(file.name)
                file.write("\n".join(lines) + "\n")
            temp.replace(ENV_FILE)
        except (OSError, UnicodeError):
            raise ValueError("Не удалось сохранить ключ в локальном файле .env.") from None
        finally:
            if temp is not None:
                temp.unlink(missing_ok=True)


def api_key():
    value = os.getenv("OPENROUTER_API_KEY")
    if value is None:
        try:
            for line in ENV_FILE.read_text(encoding="utf-8-sig").splitlines():
                name, sep, raw = line.partition("=")
                if sep and name.strip() == "OPENROUTER_API_KEY":
                    value = raw.strip().strip("\"'")
                    break
        except (OSError, UnicodeError):
            return None
    if value and _KEY.fullmatch(value.strip()):
        return value.strip()
    return None


class Empty(Input):
    pass


class Changes(Input):
    model: Literal["plate", "plate_hole", "beam"] | None = None
    length_mm: float | None = None
    height_mm: float | None = None
    diameter_mm: float | None = None
    thickness_mm: float | None = None
    force_N: float | None = None
    E_MPa: float | None = None
    nu: float | None = None


class Solve(Changes):
    compare: bool = False


class Range(Input):
    parameter: Literal["diameter_mm", "length_mm", "height_mm", "thickness_mm",
                       "force_N", "E_MPa", "nu"]
    start: float
    stop: float
    step: float


class Convergence(Input):
    levels: int = 5
    tolerance: float = 2
    factor: float = 1.5


class Question(Input):
    reason: Literal["units", "ambiguous", "unsupported"]


FUNCTIONS = {
    "get_current_model": (Empty, "Показать параметры текущей формы"),
    "get_history": (Empty, "Список последних расчётов"),
    "get_result": (Empty, "Прочитать результат без нового расчёта"),
    "compare_results": (Empty, "Сравнить два готовых расчёта"),
    "help": (Empty, "Показать доступные команды"),
    "preview_case": (Changes, "Подготовить схему без расчёта"),
    "solve_case": (Solve, "Рассчитать. compare=true для сравнения с предыдущим"),
    "run_sweep": (Range, "Серия для текущей формы, до 10 значений включительно"),
    "check_convergence": (Convergence, "Сходимость текущей формы, tolerance в процентах"),
    "clarify": (Question, "Неоднозначность, пропущены единицы или задача не поддерживается"),
}
TOOLS = [{"type": "function", "function": {
    "name": name, "description": description, "parameters": schema.model_json_schema()
}} for name, (schema, description) in FUNCTIONS.items()]

PROMPT = """Ты выбираешь одну функцию для учебного МКЭ. Вызови ровно одну функцию.
Не пиши ответ, код или результаты. Работай с текущей формой. Передавай только явно
изменённые поля. При смене типа model берётся учебный пример. plate — сплошная
пластина, plate_hole — одно центральное отверстие, beam — консольная балка.
Размеры L × H × t переводи в мм, силу в Н, модуль Юнга в МПа, nu безразмерный.
Относительные изменения переводи в абсолютные значения по текущей форме.
При просьбе показать или подготовить схему без расчёта выбери preview_case.
Не меняй тип, нагрузку, закрепления или материал по догадке. Если нет единиц,
есть противоречие, несколько операций или задача вне возможностей, вызови clarify.
Для продолжения серии параметр previous можно использовать, если он указан."""


def decode(response, case):
    try:
        choice, = response["choices"]
        if choice.get("finish_reason") in ("length", "error", "content_filter"):
            raise ValueError
        call, = choice["message"]["tool_calls"]
        if call["type"] != "function":
            raise ValueError
        fn = call["function"]
        name = fn["name"]
        schema, _ = FUNCTIONS[name]
        args = schema.model_validate_json(fn["arguments"])
    except (KeyError, ValueError, TypeError, AttributeError, ValidationError):
        raise Clarify(INVALID) from None

    if name == "clarify":
        raise Clarify({
            "units": "Укажите единицы размеров, нагрузки или модуля Юнга.",
            "ambiguous": "Уточните задачу. Задайте одну операцию и нужные параметры.",
            "unsupported": "Доступны пластина, пластина с отверстием и консольная балка. Напишите «Помощь».",
        }[args.reason])
    if name == "run_sweep":
        return Experiment(tool=name, plan=Sweep(kind="sweep", case=case, **args.model_dump()))
    if name == "check_convergence":
        return Experiment(tool=name, plan=Refinement(kind="refine", case=case, **args.model_dump()))
    if isinstance(args, Changes):
        updates = args.model_dump(exclude_none=True, exclude={"model", "compare"})
        template = bool(args.model and args.model != case.name)
        base = examples()[args.model] if template else case
        return Action(tool=name, case=apply(base, updates), template=template,
                      compare=isinstance(args, Solve) and args.compare,
                      parameter=next(iter(updates)) if len(updates) == 1 else None)
    return Action(tool=name, case=case)


def request_plan(payload):
    key = api_key()
    if not key:
        raise Clarify("Добавьте API-ключ OpenRouter в настройках и повторите запрос.")
    req = Request(ENDPOINT, data=json.dumps(payload).encode(), headers={"Content-Type": "application/json"})
    req.add_unredirected_header("Authorization", "Bearer " + key)
    try:
        context = ssl.create_default_context()
        # Python.org on macOS may ship without an initialized CA store.
        if not context.get_ca_certs() and Path("/etc/ssl/cert.pem").is_file():
            context.load_verify_locations("/etc/ssl/cert.pem")
        opener = build_opener(HTTPSHandler(context=context))
        with opener.open(req, timeout=45) as result:
            response = json.loads(result.read(512_000))
    except HTTPError as exc:
        messages = {
            401: "OpenRouter отклонил ключ. Проверьте настройки и статус ключа.",
            402: "OpenRouter ограничил доступ. Проверьте лимиты аккаунта. Платная модель не выбрана.",
            403: "OpenRouter запретил запрос. Проверьте доступ и настройки конфиденциальности.",
            404: "Нет подходящей бесплатной модели. Проверьте настройки провайдеров OpenRouter.",
            429: "Достигнут лимит OpenRouter. Повторите позже или выберите локальный режим.",
        }
        raise Clarify(messages.get(exc.code, f"OpenRouter вернул ошибку HTTP {exc.code}. Повторите позже.")) from None
    except OSError:
        raise Clarify("Нет соединения с OpenRouter. Проверьте интернет или выберите локальный режим.") from None
    except (ValueError, RecursionError):
        raise Clarify(INVALID) from None
    if not isinstance(response, dict) or "error" in response:
        raise Clarify(INVALID)
    return response


class OpenRouterPlanner:
    def __init__(self):
        self.metadata = {}

    def plan(self, text, case, parameter=None):
        context = {"text": text, "case": case.model_dump(), "previous": parameter}
        response = request_plan({
            "model": MODEL, "tools": TOOLS, "tool_choice": "auto", "max_tokens": 1500,
            "messages": [{"role": "system", "content": PROMPT},
                         {"role": "user", "content": json.dumps(context, ensure_ascii=False)}],
        })
        model = response.get("model")
        if isinstance(model, str) and re.fullmatch(r"[\w./:-]{1,128}", model) and "sk-" not in model:
            self.metadata["model"] = model
        usage = response.get("usage")
        if isinstance(usage, dict) and type(usage.get("total_tokens")) is int:
            self.metadata["tokens"] = usage["total_tokens"]
        return decode(response, case)
