"""Only validated model and study requests reach the existing application services."""
from dataclasses import dataclass
import json
from pathlib import Path
from typing import Callable

from fem import studies
from .schemas import Clarify

NAMES = {"plate": "Сплошная пластина", "beam": "Консольная балка",
         "plate_hole": "Пластина с отверстием"}
HELP = """Команды для открытой модели
• Покажи параметры
• Подготовь балку 500×25×5 мм сила 10 Н
• Рассчитай
• Толщина 4 мм
• Удвой силу и сравни
• Сила от 1 до 5 кН с шагом 1 кН
• Проверь сходимость 2%
• Покажи результат
• Покажи историю
• Сравни последние два расчёта
При смене модели недостающие значения берутся из учебного примера. Размеры задавайте в мм, см или м, силу в Н или кН, модуль Юнга в МПа или ГПа."""


def fmt(x):
    return "—" if x is None else f"{x:.6g}".replace(".", ",")


def describe(c):
    g = c.mesh.geometry
    parts = [NAMES[c.name], f"{fmt(g.length_mm)} × {fmt(g.height_mm)} × {fmt(c.thickness_mm)} мм"]
    if g.diameter_mm:
        parts.append(f"Ø {fmt(g.diameter_mm)} мм")
    if c.clamp_left and c.name != "beam":
        parts.append("Заделка слева")
    direction = "вниз" if c.name == "beam" else "вправо"
    grid = fmt(c.mesh.bulk_mm) + (" / " + fmt(c.mesh.hole_mm) if c.mesh.hole_mm else "")
    return " · ".join(parts) + (f"\nСила {fmt(c.force_N)} Н {direction}. E = {fmt(c.material.E_MPa)} МПа, "
                                f"ν = {fmt(c.material.nu)}. Шаг {grid} мм.")


def summary_text(s):
    end = "Прогиб торца" if s["case"]["name"] == "beam" else "Удлинение"
    text = (f"{end} {fmt(s['mean_end_along_force_mm'])} мм. "
            f"Пик по Мизесу {fmt(s['max_vertex_mises_MPa'])} МПа.")
    if "hole" in s:
        m = s["hole"]
        text += (f"\nСреднее σₓₓ в полюсах {fmt(m['pole_mean_MPa'])} МПа. "
                 f"Kₜ по полному сечению {fmt(m['Kt_gross'])}.")
    elif s["case"]["name"] == "beam":
        text += "\nПик у заделки чувствителен к сетке."
    return text


def compare(a, b):
    if a["case"]["name"] != b["case"]["name"]:
        raise Clarify("Выберите два расчёта одного типа в разделе «История».")
    lines = ["Предыдущий → текущий"]
    for label, key, unit in (("Пик по Мизесу", "max_vertex_mises_MPa", "МПа"),
                             ("Перемещение торца", "mean_end_along_force_mm", "мм")):
        v, w = a[key], b[key]
        change = f" ({fmt((w-v)/abs(v)*100)} %)" if v else ""
        lines.append(f"{label} {fmt(v)} → {fmt(w)} {unit}{change}")
    if "hole" in a:
        lines.append(f"Kₜ {fmt(a['hole']['Kt_gross'])} → {fmt(b['hole']['Kt_gross'])}")
    return "\n".join(lines)


@dataclass
class Tools:
    runs: Path
    submit: Callable
    study: Callable
    history: Callable

    def result(self, key):
        if not key or not (self.runs/key/"view.json").is_file():
            raise Clarify("Нет готового результата. Сначала выполните расчёт.")
        return json.loads((self.runs/key/"summary.json").read_text())

    def single(self, action, request, state, turn, event):
        c, tool = action.case, action.tool
        if tool == "help":
            return HELP
        if tool == "get_current_model":
            return describe(c)
        if tool == "preview_case":
            turn["preview"] = c.model_dump()
            return describe(c)+"\nСхема готова. Для запуска напишите «Рассчитай»."
        if tool == "get_history":
            runs = self.history()["runs"][:5]
            turn["links"] = [{"id": r["id"], "title": NAMES[r["case"]["name"]]+" · "+
                              r["id"][:6]+" · "+fmt(r["mises"])+" МПа"} for r in runs]
            return "Недавние расчёты. Указан пик по Мизесу." if runs else "Расчётов пока нет."
        if tool == "get_result":
            result = self.result(request.run)
            if result["case"] != request.case.model_dump():
                raise Clarify("Модель изменилась. Запустите расчёт для текущих параметров.")
            turn["run"] = request.run
            return summary_text(result)
        if tool == "compare_results":
            keys = list(dict.fromkeys([request.run] + state.get("recent", [])))
            keys = [k for k in keys if k]
            if "последние два" in request.text.lower():
                keys = [r["id"] for r in self.history()["runs"][:2]]
            if len(keys) < 2:
                raise Clarify("Нужны два запуска. Например, напишите «Удвой толщину и сравни».")
            a, b = keys[1], keys[0]
            turn["links"] = [{"id": k, "title": "Расчёт "+k[:6]} for k in (a, b)]
            return compare(self.result(a), self.result(b))
        if tool != "solve_case":
            raise Clarify("Инструмент недоступен.")
        previous = request.run or next(iter(state.get("recent", [])), None)
        before = self.result(previous) if action.compare else None
        if before and before["case"]["name"] != c.name:
            raise Clarify("Сравнение требует предыдущего расчёта той же модели.")
        event("Параметры проверены. Запускаю МКЭ")
        key = self.submit(c.model_dump_json().encode(), False)
        result = self.result(key)
        turn["run"] = key
        state["recent"] = list(dict.fromkeys(k for k in [key, previous] if k))[:2]
        event(f"Сетка: {result['mesh']['triangles']} элементов. Баланс сил и моментов проверен")
        return describe(c)+"\n"+(compare(before, result) if before else summary_text(result))

    def experiment(self, plan, turn, event):
        points = studies.cases(plan)
        count = len(points) if plan.kind == "sweep" else plan.levels
        event(f"План проверен. До {count} расчётов")
        key = self.submit(plan.model_dump_json().encode(), True)
        turn["study"] = key
        event("Серия запущена")
        return key


def study_text(item):
    rows = [r for r in item["rows"] if "run" in r]
    if not rows:
        return item.get("message") or "Нет завершённых расчётов."
    status = item["status"]
    prefix = {"failed": "Расчёт прерван. ", "cancelled": "Серия остановлена. ",
              "partial": "Есть неудачные точки. ", "interrupted": "Серия прервана. "}.get(status, "")
    last = rows[-1]
    if item["plan"]["kind"] == "refine":
        label = "Критерий выполнен" if status == "stable" else "Стабилизация не подтверждена"
        value = (f"σₓₓ в полюсах {fmt(last['pole'])} МПа" if last["pole"] is not None
                 else f"перемещение торца {fmt(last['end'])} мм")
        return (prefix+f"{label}. Сеток: {len(rows)}. На последней сетке {value}. "
                f"Изменение {fmt(last.get('change'))} %. Это не оценка абсолютной ошибки.")
    peak = max(rows, key=lambda r: r["mises"])
    name, unit = {"force_N": ("силе", "Н"), "diameter_mm": ("диаметре", "мм"),
                  "thickness_mm": ("толщине", "мм"), "height_mm": ("высоте", "мм"),
                  "length_mm": ("длине", "мм"), "E_MPa": ("модуле Юнга", "МПа"),
                  "nu": ("коэффициенте Пуассона", "")}[item["plan"]["parameter"]]
    return (prefix+f"Готово {len(rows)} из {item['total']}. Наибольшее напряжение по Мизесу "
            f"{fmt(peak['mises'])} МПа при {name} {fmt(peak['x'])} {unit}.")
