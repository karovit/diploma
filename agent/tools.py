"""Only validated model and study requests reach the existing application services."""
from dataclasses import dataclass
import json
from pathlib import Path
from typing import Callable

from fem import studies
from .context import grid_metrics, result_data
from .schemas import Clarify

NAMES = {"cad": "Деталь STEP", "plate": "Сплошная пластина", "beam": "Консольная балка",
         "plate_hole": "Пластина с отверстием"}
HELP = """Команды для открытой модели
• Покажи параметры
• Покажи схему
• Рассчитай
• Толщина 4 мм
• Удвой силу и сравни
• Сила от 1 до 5 кН с шагом 1 кН
• Проверь сходимость 2%
• Построй качественную сетку
• Оцени текущую сетку
• Верни первую сетку
• Покажи результат
• Покажи историю
• Сравни последние два расчёта
Для замены геометрии выберите другой STEP. Толщину задавайте в мм, см или м, силу в Н или кН, модуль Юнга в МПа или ГПа."""


def fmt(x):
    return "—" if x is None else f"{x:.6g}".replace(".", ",")


def describe(c):
    g = c.mesh.geometry
    parts = [NAMES[c.name], f"{fmt(g.length_mm)} × {fmt(g.height_mm)} × {fmt(c.thickness_mm)} мм"]
    if g.diameter_mm:
        parts.append(f"Ø {fmt(g.diameter_mm)} мм")
    if c.edges:
        parts.append(f"Заделка №{c.edges.fixed[5:]}, сила на №{c.edges.loaded[5:]}")
    elif c.clamp_left and c.name != "beam":
        parts.append("Заделка слева")
    direction = "вниз" if c.name == "beam" else "вправо"
    if c.edges:
        direction = "по " + c.edges.direction.upper()
    grid = fmt(c.mesh.bulk_mm) + (" / " + fmt(c.mesh.hole_mm) if c.mesh.hole_mm else "")
    return " · ".join(parts) + (f"\nСила {fmt(c.force_N)} Н {direction}. E = {fmt(c.material.E_MPa)} МПа, "
                                f"ν = {fmt(c.material.nu)}. Шаг {grid} мм.")


def summary_text(s):
    end = {"beam": "Прогиб торца", "cad": "Перемещение по силе"}.get(s["case"]["name"], "Удлинение")
    text = (f"{end} {fmt(s['mean_end_along_force_mm'])} мм. "
            f"Пик по Мизесу {fmt(s['max_vertex_mises_MPa'])} МПа.")
    if "min_vertex_mises_MPa" in s:
        text += f" Минимум по Мизесу в вершинах элементов {fmt(s['min_vertex_mises_MPa'])} МПа."
    if "hole" in s:
        m = s["hole"]
        text += (f"\nСреднее σₓₓ в полюсах {fmt(m['pole_mean_MPa'])} МПа. "
                 f"Kₜ по полному сечению {fmt(m['Kt_gross'])}.")
    elif s["case"]["name"] == "beam":
        text += "\nПик у заделки чувствителен к сетке."
    return text


def compare(a, b):
    if a["case"]["mesh"]["geometry"].get("asset") != b["case"]["mesh"]["geometry"].get("asset"):
        raise Clarify("Сравнивайте расчёты одной загруженной детали.")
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
    grid: Callable | None = None

    def recent_runs(self, case):
        runs = self.history()["runs"]
        if case.edges:
            return [r for r in runs if r["case"]["mesh"]["geometry"].get("asset") == case.mesh.geometry.asset]
        return runs

    def result(self, key):
        if not key or not (self.runs/key/"view.json").is_file():
            raise Clarify("Нет готового результата. Сначала выполните расчёт.")
        return json.loads((self.runs/key/"summary.json").read_text())

    def single(self, action, request, state, turn, event):
        c, tool = action.case, action.tool
        if tool == "help":
            return HELP
        if tool == "get_current_model":
            geometry = turn.get("geometry")
            if geometry:
                return (describe(c)+f"\nКромок {geometry['edge_count']}, отверстий {geometry['holes']}. "
                        f"Площадь грани {fmt(geometry['area_mm2'])} мм².")
            return describe(c)
        if tool in ("inspect_mesh", "restore_mesh"):
            source = state["meshes"][action.version-1]["source"] if action.version else request.grid
            if not action.version and request.run and result_data(self.runs, request.run, c):
                source = "run:"+request.run
            m = grid_metrics(self.runs, source, c)
            if not m:
                raise Clarify("Сетка ещё не построена. Для создания напишите «Построй сетку».")
            if action.version:
                turn.update(grid=source, preview=c.model_dump())
            title = f"Восстановлена сетка №{action.version}" if action.version else "Текущая сетка"
            return (f"{title} · {m['triangles']} элементов. Шаг {fmt(c.mesh.bulk_mm)} мм. "
                    f"Минимум Q {fmt(m['min_quality'])}, среднее {fmt(m['mean_quality'])}. "
                    f"Углы от {fmt(m['min_angle'])}° до {fmt(m['max_angle'])}°. "
                    f"Отношение сторон до {fmt(m['max_ratio'])}. Вне порогов {m['failed']}. "
                    "Сходимость напряжений по этим метрикам определить нельзя.")
        if tool == "build_quality_mesh":
            event("Построение и улучшение треугольников")
            key, m = self.grid(c.mesh)
            event("Проверка формы, углов и длин сторон")
            turn.update(grid=key, preview=c.model_dump())
            status = "Все элементы прошли проверку." if m["passed"] else f"Вне порогов — {m['failed']} эл. Они выделены красным."
            local = f", у отверстия {fmt(c.mesh.hole_mm)} мм" if c.mesh.hole_mm else ""
            return (f"Построено {m['triangles']} элементов. Шаг {fmt(c.mesh.bulk_mm)} мм{local}.\n"
                    f"Качество от {fmt(m['min_quality'])}, среднее {fmt(m['mean_quality'])}. "
                    f"Углы от {fmt(m['min_angle'])}° до {fmt(m['max_angle'])}°. "
                    f"Отношение сторон до {fmt(m['max_ratio'])}.\n{status} Расчёт прочности не запускался.")
        if tool == "preview_case":
            turn["preview"] = c.model_dump()
            return describe(c)+"\nСхема готова. Для запуска напишите «Рассчитай»."
        if tool == "get_history":
            runs = self.recent_runs(c)[:5]
            turn["links"] = [{"id": r["id"], "title": NAMES[r["case"]["name"]]+" · "+
                              r["id"][:6]+" · "+fmt(r["mises"])+" МПа"} for r in runs]
            return "Недавние расчёты. Указан пик по Мизесу." if runs else "Расчётов пока нет."
        if tool == "get_result":
            result = result_data(self.runs, request.run, request.case)
            if not result:
                raise Clarify("Нет актуального результата. Запустите расчёт для текущих параметров.")
            turn["run"] = request.run
            return summary_text(result)
        if tool == "compare_results":
            keys = list(dict.fromkeys([request.run] + state.get("recent", [])))
            keys = [k for k in keys if k]
            if "последние два" in request.text.lower():
                keys = [r["id"] for r in self.recent_runs(c)[:2]]
            if len(keys) < 2:
                raise Clarify("Нужны два запуска. Например, напишите «Удвой толщину и сравни».")
            a, b = keys[1], keys[0]
            turn["links"] = [{"id": k, "title": "Расчёт "+k[:6]} for k in (a, b)]
            return compare(self.result(a), self.result(b))
        if tool != "solve_case":
            raise Clarify("Инструмент недоступен.")
        if c.edges and not c.force_N:
            raise Clarify("Для расчёта укажите нагрузку. Например, «Сила 100 Н».")
        previous = request.run or next(iter(state.get("recent", [])), None)
        before = self.result(previous) if action.compare else None
        if before and before["case"]["name"] != c.name:
            raise Clarify("Сравнение требует предыдущего расчёта той же модели.")
        event("Запуск решателя")
        key = self.submit(c.model_dump_json().encode(), False, event)
        result = self.result(key)
        turn["run"] = key
        state["recent"] = list(dict.fromkeys(k for k in [key, previous] if k))[:2]
        event("Сравнение результатов" if before else "Подготовка ответа")
        return describe(c)+"\n"+(compare(before, result) if before else summary_text(result))

    def experiment(self, plan, turn, event):
        points = studies.cases(plan)
        count = len(points) if plan.kind == "sweep" else plan.levels
        event(f"Подготовка серии до {count} расчётов")
        key = self.submit(plan.model_dump_json().encode(), True)
        turn["study"] = key
        event("Расчёт серии")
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
