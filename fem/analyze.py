"""Run all three examples with python -m fem.analyze."""
import csv
import json
from pathlib import Path

import numpy as np

from .materials import examples
from .solver import solve_case
from .verification import refine_hole, summarize
from .visualization import hole_detail, report


def write_table(summary, path):
    with path.open("w", encoding="utf-8-sig", newline="") as file:
        writer = csv.writer(file, delimiter=";")
        writer.writerow(["Модель", "Показатель", "МКЭ", "Аналитика", "Расхождение, %"])
        for key, row in summary.items():
            for metric, check in row.get("checks", {}).items():
                writer.writerow([key, metric, check["fem"], check["reference"],
                                 check["difference_pct"]])
            if "hole" in row:
                for metric in ("top_MPa", "bottom_MPa", "Kt_gross", "Kt_net"):
                    writer.writerow([key, metric, row["hole"][metric], None, None])


def main():
    out = Path("runs/analysis")
    out.mkdir(parents=True, exist_ok=True)
    summary = {}
    for name, case in examples().items():
        s = solve_case(case)
        row = summary[name] = summarize(s)
        report(s, out/f"{name}.png")
        np.savez_compressed(out/f"{name}.npz", points_mm=s.xy, triangles=s.mesh.t,
                            displacement_mm=s.displacement, reaction_N=s.reaction, **s.fields)
        if name == "plate_hole":
            row["refinement"] = refine_hole(s)
            hole_detail(s, row, out/"hole_detail.png")
        print(f"{name}: {row['dof']} DOF, среднее перемещение по силе {s.mean_end_mm:.7g} мм")
    write_table(summary, out/"checks.csv")
    (out/"summary.json").write_text(json.dumps(summary, indent=2, allow_nan=False),
                                    encoding="utf-8")
    print("Карты, поля и сводка сохранены в", out.resolve())


if __name__ == "__main__":
    main()
