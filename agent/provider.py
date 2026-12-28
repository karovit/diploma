"""Offline grammar. Entire commands must match before starting any calculation."""
import os
import re
from typing import Protocol

from fem.materials import Case, examples
from fem.meshing import quality_spec
from fem.studies import Refinement, Sweep
from .schemas import Action, Clarify, Experiment, Reply


class Planner(Protocol):
    metadata: dict

    def plan(self, text: str, case: Case, parameter: str | None, *,
             history=(), project=None) -> Action | Experiment | Reply: ...


NUMBER = r"-?\d+(?:\.\d+)?"
UNITS = r"(?:мм|см|м|кн|н|гпа|мпа|mm|cm|m|kn|n|gpa|mpa)"
KEYS = {
    "diameter_mm": r"диаметр(?:а|ом|у)?|[dдø]",
    "length_mm": r"длин(?:а|у|ы|ой)|[lл]",
    "height_mm": r"высот(?:а|у|ы|ой)|ширин(?:а|у|ы|ой)|h",
    "thickness_mm": r"толщин(?:а|у|ы|ой)|t",
    "force_N": r"нагрузк(?:а|у|и|ой)|сил(?:а|у|ы|ой)|f",
    "E_MPa": r"модул(?:ь|я) юнга|[еe]",
    "nu": r"коэффициент(?:а)? пуассона|ν|nu",
}
PARAM = "(?:" + "|".join(KEYS.values()) + ")"
LENGTH = {"мм": 1, "см": 10, "м": 1000, "mm": 1, "cm": 10, "m": 1000}
FORCE = {"н": 1, "кн": 1000, "n": 1, "kn": 1000}
MODULUS = {"мпа": 1, "гпа": 1000, "mpa": 1, "gpa": 1000}
GUIDE = ("Не удалось однозначно разобрать команду. Напишите, например, "
         "«Сила 500 Н», «Удвой толщину» или «Сила от 2 до 8 кН с шагом 2 кН». "
         "Для списка команд напишите «Помощь».")


def key_of(label):
    return next(k for k, pattern in KEYS.items() if re.fullmatch(pattern, label))


def convert(key, value, unit):
    if key == "nu" and not unit:
        return float(value)
    factors = FORCE if key == "force_N" else MODULUS if key == "E_MPa" else LENGTH
    if key == "nu" or unit not in factors:
        raise Clarify("Укажите значение вместе с подходящей единицей, например «сила 5 кН» "
                      "или «толщина 3 мм». Коэффициент Пуассона задаётся без единицы.")
    return float(value)*factors[unit]


def quality_case(case, density="standard"):
    spec = quality_spec(case.mesh.geometry, density)
    return case.model_copy(update={"mesh": spec})


def apply(case, updates):
    if case.edges and {"length_mm", "height_mm", "diameter_mm"} & updates.keys():
        raise Clarify("Геометрия задана файлом STEP. Для изменения контура выберите другой файл.")
    data = case.model_dump()
    for key, value in updates.items():
        if key == "diameter_mm" and case.name != "plate_hole":
            raise Clarify("В этой модели нет отверстия. Выберите пластину с отверстием.")
        for group in (data, data["material"], data["mesh"]["geometry"]):
            if key in group:
                group[key] = value
                break
    return Case.model_validate(data)


def normalize(text):
    text = text.lower().replace("ё", "е").replace("−", "-").replace("²", "2")
    text = re.sub(r"(?<=\d),(?=\d)", ".", text)
    text = re.sub(r"(?<=\d)\s+(?=\d{3}(?!\d))", "", text)
    text = " ".join(text.split()).strip(" .,!?")
    return re.sub(r"^(?:а )?(?:теперь |пожалуйста,? )", "", text)


def series(text, case, previous):
    match = re.fullmatch(
        rf"(?:(?:исследуй|измени|варьируй|серия|исследуй влияние) )?"
        rf"(?:({PARAM}) )?от ({NUMBER})\s*({UNITS})?\s*до ({NUMBER})\s*({UNITS})?"
        rf"\s*,?\s*(?:с шагом|шаг) ({NUMBER})\s*({UNITS})?", text)
    if not match:
        return None
    label, a, ua, b, ub, step, us = match.groups()
    key = key_of(label) if label else previous
    if not key:
        raise Clarify("Какой параметр менять? Например, «Сила от 2 до 8 кН с шагом 2 кН».")
    common = ub or ua or us
    plan = Sweep(kind="sweep", case=case, parameter=key,
                 start=convert(key, a, ua or common), stop=convert(key, b, ub or common),
                 step=convert(key, step, us or common))
    return Experiment(tool="run_sweep", plan=plan)


def assignments(text):
    """Parse named values or L × H [× t], rejecting partial or conflicting input."""
    updates = {}

    def put(key, value):
        if key in updates:
            raise Clarify("Параметр задан дважды. Оставьте одно значение для каждой величины.")
        updates[key] = value

    text = re.sub(r"^(?:размерами|размером) ", "", text)
    dims = re.match(rf"({NUMBER})\s*[×xх*]\s*({NUMBER})(?:\s*[×xх*]\s*({NUMBER}))?\s*({UNITS})\b", text)
    if dims:
        for key, v in zip(("length_mm", "height_mm", "thickness_mm"), dims.groups()[:3]):
            if v:
                put(key, convert(key, v, dims[4]))
        text = text[dims.end():]
    while text.strip(" ,;"):
        text = text.lstrip(" ,;")
        text = re.sub(r"^(?:и |при |под |с )", "", text)
        text = re.sub(r"^отверстием (?:диаметром )?", "диаметр ", text)
        pair = re.match(rf"({PARAM})\s*(?:до |равна |[=:]\s*)?({NUMBER})\s*({UNITS})?(?![а-яa-z\d.])", text)
        if not pair:
            raise Clarify(GUIDE)
        key = key_of(pair[1])
        put(key, convert(key, pair[2], pair[3]))
        text = text[pair.end():]
    return updates


class LocalPlanner:
    def plan(self, text, case, parameter=None):
        text = normalize(text)
        for tool, pattern in {
            "help": r"помощь|что (?:ты )?умеешь|команды|привет",
            "get_current_model": r"(?:покажи )?(?:текущая модель|текущую модель|параметры(?: модели)?|что задано)",
            "get_result": r"(?:покажи )?(?:результат(?:ы)?|последний расч[её]т|отчет)",
            "get_history": r"(?:покажи )?(?:историю|история|последние расчеты)",
            "compare_results": r"сравни(?: результаты| последние два расчета| с предыдущим)?",
        }.items():
            if re.fullmatch(pattern, text):
                return Action(tool=tool, case=case)
        mesh = re.fullmatch(
            r"(?:(?:подбери|сделай|построй|создай|сгенерируй|улучши|оптимизируй|перестрой) )?"
            r"(?:(качественную|хорошую|оптимальную|мелкую|крупную|густую|адаптивную) )?"
            r"сетк[ау](?: с хорошими метриками качества| высокого качества| с контролем качества)?", text)
        if mesh:
            density = {"мелкую": "fine", "густую": "fine", "крупную": "coarse"}.get(mesh[1], "standard")
            return Action(tool="build_quality_mesh", case=quality_case(case, density))
        convergence = re.fullmatch(
            rf"(?:проверь |проверить |исследуй )?сходимость(?: (?:с допуском |с точностью |до )?({NUMBER})\s*%)?", text)
        if convergence:
            tol = float(convergence[1] or 2)
            return Experiment(tool="check_convergence",
                              plan=Refinement(kind="refine", case=case, levels=5, factor=1.5, tolerance=tol))
        sweep = series(text, case, parameter)
        if sweep:
            return sweep
        preview = bool(re.match(r"^(?:подготовь|покажи схему|построй)\b", text))
        compare = bool(re.search(r" и сравни(?: результаты| с предыдущим)?$", text))
        text = re.sub(r" и сравни(?: результаты| с предыдущим)?$", "", text)
        command = re.match(r"^(рассчитай|посчитай|пересчитай|выполни расчет|подготовь|покажи схему|построй|измени|задай|установи)(?: |$)", text)
        if command:
            text = text[command.end():]
        if command and text in ("", "модель", "текущую модель") and command[1] not in ("задай","измени","установи"):
            return Action(tool="preview_case" if preview else "solve_case", case=case, compare=compare)
        target = re.match(r"^(?:(?:алюминиевую|алюминиевая) )?(?:(?:консольную |консольная )?балк[ау]|"
                          r"пластин[ау] с отверстием|(?:сплошную |прямоугольную |сплошная )?пластин[уа])\b", text)
        template = False
        if target:
            if case.edges:
                raise Clarify("Я работаю с открытой деталью. Для другой геометрии нажмите «Заменить файл».")
            model = "beam" if "балк" in target[0] else "plate_hole" if "отверсти" in text else "plate"
            if model != case.name or "алюминиев" in target[0]:
                case = examples()[model]
                template = True
            text = text[target.end():].lstrip(" ,")
            text = re.sub(r"^диаметром ", "диаметр ", text)
        mult = re.fullmatch(rf"(удвой|увеличь|уменьши) ({PARAM})(?: (вдвое|в два раза|в ({NUMBER}) раза?))?", text)
        if mult:
            key = key_of(mult[2])
            if mult[1] != "удвой" and not mult[3]:
                raise Clarify("Уточните множитель. Например, «Увеличь толщину в 2 раза».")
            factor = float(mult[4] or 2)
            if factor <= 1 or (mult[1] == "удвой" and mult[3]):
                raise Clarify("Укажите один множитель больше единицы.")
            old = {**case.model_dump(), **case.mesh.geometry.model_dump(), **case.material.model_dump()}[key]
            if old is None:
                raise Clarify("У текущей модели нет отверстия.")
            updates = {key: old/factor if mult[1]=="уменьши" else old*factor}
        else:
            text = re.sub(r"^(?:увеличь|уменьши) (?=.+ до )", "", text)
            updates = assignments(text)
        if not target and not updates:
            raise Clarify(GUIDE)
        return Action(tool="preview_case" if preview else "solve_case", case=apply(case, updates),
                      parameter=next(iter(updates)) if len(updates)==1 else None,
                      template=template, compare=compare)


def configured_planner(provider=None, profile=None) -> Planner:
    if provider is None:
        provider = os.getenv("KONTUR_PROVIDER", "api")
    if provider == "api":
        from .remote import RemotePlanner
        return RemotePlanner(profile)
    raise Clarify("Чат работает только через API.")
