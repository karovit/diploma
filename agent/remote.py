"""Remote planning. The API never receives files or solver output."""
import json
from pathlib import Path
import re
import ssl
from typing import Literal
from urllib.error import HTTPError
from urllib.request import HTTPSHandler, Request, build_opener

from pydantic import ValidationError

from fem.materials import Input, examples
from fem.studies import Refinement, Sweep
from .provider import apply, quality_case
from .connections import connection
from .schemas import Action, Clarify, Experiment

INVALID = "Модель не вернула один корректный вызов инструмента. Уточните задачу или смените модель."


class Empty(Input):
    pass


class MeshRequest(Input):
    density: Literal["coarse", "standard", "fine"] = "standard"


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
    "build_quality_mesh": (MeshRequest, "Построить сетку с контролем формы, углов и отношения сторон без расчёта МКЭ. По умолчанию standard."),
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


def tool_definitions(imported):
    tools = []
    for name, (schema, description) in FUNCTIONS.items():
        params = schema.model_json_schema()
        if imported:
            fields = params["properties"]
            for key in ("model", "length_mm", "height_mm", "diameter_mm"):
                fields.pop(key, None)
            if name == "run_sweep":
                fields["parameter"]["enum"] = ["thickness_mm", "force_N", "E_MPa", "nu"]
        tools.append({"type": "function", "function": {
            "name": name, "description": description, "parameters": params}})
    return tools


TOOLS = tool_definitions(False)
CAD_TOOLS = tool_definitions(True)

PROMPT = """Ты выбираешь одну функцию для учебного МКЭ. Вызови ровно одну функцию.
Не пиши ответ, код или результаты. Работай с текущей формой. Передавай только явно
изменённые поля. Сохраняй геометрию текущей детали. Если запрошена другая
геометрия, вызови clarify с причиной unsupported.
Размеры L × H × t переводи в мм, силу в Н, модуль Юнга в МПа, nu безразмерный.
Относительные изменения переводи в абсолютные значения по текущей форме.
При просьбе показать или подготовить схему без расчёта выбери preview_case.
Не меняй тип, нагрузку, закрепления или материал по догадке. Если нет единиц,
есть противоречие, несколько операций или задача вне возможностей, вызови clarify.
Для построения, оптимизации, улучшения сетки выбери build_quality_mesh. Не запускай решение или проверку сходимости без явной просьбы.
Для cad сохраняй текущую форму, не меняй длину и высоту.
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
            "unsupported": "Я работаю с открытой деталью. Для изменения геометрии выберите другой STEP.",
        }[args.reason])
    if name == "build_quality_mesh":
        return Action(tool=name, case=quality_case(case, args.density))
    if name == "run_sweep":
        return Experiment(tool=name, plan=Sweep(kind="sweep", case=case, **args.model_dump()))
    if name == "check_convergence":
        return Experiment(tool=name, plan=Refinement(kind="refine", case=case, **args.model_dump()))
    if isinstance(args, Changes):
        if case.edges and args.model:
            raise Clarify("Геометрия задана файлом STEP. Для замены выберите другой файл.")
        updates = args.model_dump(exclude_none=True, exclude={"model", "compare"})
        template = bool(args.model and args.model != case.name)
        base = examples()[args.model] if template else case
        return Action(tool=name, case=apply(base, updates), template=template,
                      compare=isinstance(args, Solve) and args.compare,
                      parameter=next(iter(updates)) if len(updates) == 1 else None)
    return Action(tool=name, case=case)


def request_plan(payload, profile=None):
    endpoint, model, key = connection(profile)
    payload = dict(payload, model=model)
    if not key:
        raise Clarify("Добавьте API-ключ в настройках и повторите запрос.")
    req = Request(endpoint, data=json.dumps(payload).encode(), headers={"Content-Type": "application/json"})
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
            401: "Сервис отклонил ключ. Проверьте настройки и статус ключа.",
            402: "Проверьте баланс и доступ к выбранной модели.",
            403: "Сервис запретил запрос. Проверьте доступ и настройки конфиденциальности.",
            404: "Проверьте адрес API и идентификатор модели.",
            429: "Достигнут лимит API. Повторите позже или выберите локальный режим.",
        }
        raise Clarify(messages.get(exc.code, f"Сервис вернул ошибку HTTP {exc.code}. Повторите позже.")) from None
    except OSError:
        raise Clarify("Нет соединения с API. Проверьте интернет или выберите локальный режим.") from None
    except (ValueError, RecursionError):
        raise Clarify(INVALID) from None
    if not isinstance(response, dict) or "error" in response:
        raise Clarify(INVALID)
    return response


def token_usage(usage):
    """Keep only counts reported by the API, including on invalid tool calls."""
    if not isinstance(usage, dict):
        return {}
    counts = {}
    for name, keys in (("tokens", ("total_tokens",)),
                       ("input_tokens", ("prompt_tokens", "input_tokens")),
                       ("output_tokens", ("completion_tokens", "output_tokens"))):
        for key in keys:
            value = usage.get(key)
            if type(value) is int and 0 <= value < 2**52:
                counts[name] = value
                break
    if "input_tokens" in counts and "output_tokens" in counts:
        counts.setdefault("tokens", counts["input_tokens"] + counts["output_tokens"])
    return counts


class RemotePlanner:
    def __init__(self, profile=None):
        self.profile = profile
        self.metadata = {}

    def plan(self, text, case, parameter=None):
        context = {"text": text, "case": case.model_dump(), "previous": parameter}
        context["case"]["mesh"]["geometry"].pop("asset", None)
        grid_only = (re.search(r"сетк[ау]\b|сеточн|\bmesh\b", text, re.I)
                     and not re.search(r"сходим|рассчитай|реши\b|выполни расч[её]т|converg|\bsolve\b", text, re.I))
        tools = CAD_TOOLS if case.edges else TOOLS
        if grid_only:
            tools = [t for t in tools if t["function"]["name"] in ("build_quality_mesh", "clarify")]
        response = request_plan({
            "tools": tools, "tool_choice": "auto", "max_tokens": 1500,
            "messages": [{"role": "system", "content": PROMPT},
                         {"role": "user", "content": json.dumps(context, ensure_ascii=False)}],
        }, self.profile)
        model = response.get("model")
        if isinstance(model, str) and re.fullmatch(r"[\w./:-]{1,128}", model) and "sk-" not in model:
            self.metadata["model"] = model
        self.metadata.update(token_usage(response.get("usage")))
        action = decode(response, case)
        if grid_only and action.tool != "build_quality_mesh":
            raise Clarify("Ожидалась команда построения сетки. Расчёт не запущен.")
        return action
