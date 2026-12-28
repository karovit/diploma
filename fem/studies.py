"""Study plans and stopping rules independent of the web interface."""
import csv
from datetime import datetime, timezone
from decimal import Decimal
import json
from pathlib import Path
from typing import Annotated, Literal

from pydantic import Field, TypeAdapter, ValidationError

from .materials import Case, Input


class Sweep(Input):
    kind: Literal["sweep"]
    case: Case
    parameter: Literal["diameter_mm", "length_mm", "height_mm", "thickness_mm",
                       "force_N", "E_MPa", "nu"]
    start: float
    stop: float
    step: float


class Refinement(Input):
    kind: Literal["refine"]
    case: Case
    factor: float = Field(gt=1, le=4)
    tolerance: float = Field(gt=0, le=100)
    levels: int = Field(ge=3, le=5)


PLAN = TypeAdapter(Annotated[Sweep | Refinement, Field(discriminator="kind")])


def sweep_cases(plan):
    if plan.case.edges and plan.parameter in ("length_mm", "height_mm", "diameter_mm"):
        raise ValueError("Изменяйте нагрузку, материал или толщину импортированной детали.")
    if plan.parameter == "diameter_mm" and plan.case.name != "plate_hole":
        raise ValueError("Диаметр можно менять только у пластины с отверстием.")
    a, b, step = (Decimal(str(x)) for x in (plan.start, plan.stop, plan.step))
    if not step or a == b or (b-a)*step < 0:
        raise ValueError("Нужны различные границы и ненулевой шаг в сторону конца диапазона.")
    intervals = (b-a)/step
    if intervals > 9:
        raise ValueError("Допускается до 10 точек. Увеличьте шаг.")
    if intervals != int(intervals):
        raise ValueError("Подберите шаг, при котором конечное значение входит в серию.")
    cases = []
    for i in range(int(intervals)+1):
        value = float(a + i*step)
        data = plan.case.model_dump()
        for group in (data, data["material"], data["mesh"]["geometry"]):
            if plan.parameter in group:
                group[plan.parameter] = value
                break
        try:
            cases.append((value, Case.model_validate(data)))
        except ValidationError as exc:
            msg = exc.errors()[0]["msg"].removeprefix("Value error, ")
            if not any("а" <= c <= "я" for c in msg.lower()):
                msg = "Проверьте допустимые значения параметра."
            raise ValueError(f"Точка {i+1} ({value:g}). {msg}") from exc
    return cases


def refine_cases(plan):
    # Validate each new level only when needed. Later levels may exceed the
    # resource budget even if convergence has already been achieved.
    for i in range(plan.levels):
        data = plan.case.model_dump()
        mesh = data["mesh"]
        for key in ("bulk_mm", "hole_mm"):
            if mesh[key] is not None:
                mesh[key] /= plan.factor**i
        try:
            yield mesh["bulk_mm"], Case.model_validate(data)
        except ValidationError as exc:
            raise ValueError("Следующая сетка превышает ограничения. Уменьшите коэффициент сгущения.") from exc


def cases(plan):
    if plan.kind == "sweep":
        return sweep_cases(plan)
    if not plan.case.force_N:
        raise ValueError("Для проверки сходимости задайте ненулевую силу.")
    return refine_cases(plan)


def metrics(summary):
    hole = summary.get("hole", {})
    mesh = summary["mesh"]
    spec = summary["case"]["mesh"]
    return dict(mises=summary["max_vertex_mises_MPa"], displacement=summary["max_nodal_displacement_mm"],
                end=summary["mean_end_along_force_mm"], kt=hole.get("Kt_gross"),
                net=hole.get("Kt_net"), pole=hole.get("pole_mean_MPa"),
                dof=summary["dof"], triangles=mesh["triangles"], seconds=summary.get("elapsed_s"),
                bulk=spec["bulk_mm"], local=spec["hole_mm"])


def add_change(row, previous, tolerance):
    # Compare the same physical observable, never the corner peak at a clamp.
    key = "pole" if row["pole"] is not None else "end"
    q = row[key]
    if previous is None:
        return
    diff = abs(q - previous[key])
    row["change"] = 100*diff/abs(q) if q else None
    row["finer"] = row["dof"] > previous["dof"]
    row["stable"] = row["finer"] and diff <= 1e-9 + tolerance/100*abs(q)


def now():
    return datetime.now(timezone.utc).isoformat()


def save(folder, state):
    tmp = folder/"experiment.tmp"
    tmp.write_text(json.dumps(state, ensure_ascii=False, allow_nan=False, indent=2))
    tmp.replace(folder/"experiment.json")


def export_csv(folder, state):
    keys = ["x", "bulk", "local", "triangles", "dof", "mises", "displacement", "end",
            "pole", "kt", "net", "change", "seconds", "run", "error"]
    with (folder/"series.csv").open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.writer(stream, delimiter=";")
        writer.writerow([state["plan"].get("parameter", "bulk_mm"), "Общий шаг, мм",
                         "Шаг у отверстия, мм", "Элементы", "DOF", "Макс. Мизес, МПа",
                         "Макс. |u|, мм", "Среднее по силе, мм", "Полюса σxx, МПа",
                         "Kt gross", "Kt net", "Изменение, %", "Время МКЭ, с", "ID расчёта", "Ошибка"])
        for row in state["rows"]:
            writer.writerow([row.get(k) for k in keys])


def begin(folder: Path, plan):
    points = cases(plan)
    state = dict(id=folder.name, created=now(), plan=plan.model_dump(), rows=[],
                 total=len(points) if plan.kind == "sweep" else plan.levels, status="running")
    folder.mkdir(parents=True)
    save(folder, state)
    return state, points


def execute(folder, state, points, solve):
    rows, plan = state["rows"], state["plan"]
    refining = plan["kind"] == "refine"
    try:
        for value, case in points:
            if (folder/"stop").exists():
                state["status"] = "cancelled"
                break
            try:
                key, summary = solve(case)
            except ValueError as exc:
                rows.append(dict(x=value, error=str(exc)))
                if refining:
                    state.update(status="failed", message=str(exc))
                    break
            else:
                row = dict(x=value, run=key, **metrics(summary))
                if refining:
                    add_change(row, rows[-1] if rows else None, plan["tolerance"])
                rows.append(row)
                if refining and row.get("stable") and rows[-2].get("stable"):
                    state["status"] = "stable"
                    break
            save(folder, state)
        else:
            if refining:
                state["status"] = "limit"
            else:
                successes = sum("run" in r for r in rows)
                state["status"] = "done" if successes == len(rows) else ("partial" if successes else "failed")
    except ValueError as exc:
        state.update(status="failed", message=str(exc))
    except Exception:
        state.update(status="failed", message="Внутренняя ошибка. Проверьте терминал сервера.")
        raise
    finally:
        state["finished"] = now()
        export_csv(folder, state)
        save(folder, state)
