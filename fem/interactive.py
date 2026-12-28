"""Single-case worker. The local web server runs this in a separate process."""
from datetime import datetime, timezone
import json
from pathlib import Path
import sys
from time import perf_counter

import numpy as np

from .analyze import write_table
from .materials import Case
from .solver import solve_case
from .quality import quality_map
from .verification import summarize
from .visualization import report


def calculate(case: Case, out: Path, progress=None):
    started = perf_counter()
    s = solve_case(case, progress)
    if progress:
        progress("Формирование отчёта и полей")
    result = summarize(s)
    result["elapsed_s"] = perf_counter() - started
    result["created"] = datetime.now(timezone.utc).isoformat()
    fine = s.mesh.refined()
    if not np.allclose(fine.p, s.xy):
        raise ValueError("Нарушен порядок узлов P2")
    np.savez_compressed(out/"fields.npz", points_mm=s.xy, triangles=s.mesh.t,
                        displacement_mm=s.displacement, reaction_N=s.reaction, **s.fields)
    report(s, out/"report.png")
    write_table({case.name: result}, out/"checks.csv")
    (out/"summary.json").write_text(json.dumps(result, indent=2, allow_nan=False))
    # Flat arrays preserve the three independent stress samples on every element.
    data = dict(summary=result, xy=s.xy.T.ravel().tolist(), **quality_map(s.mesh),
                tri=s.mesh.t.T.ravel().tolist(), fine=fine.t.T.ravel().tolist(),
                uv=s.displacement.T.ravel().tolist(),
                values={k: v.ravel().tolist() for k, v in s.fields.items()
                        if k in ("sigma_xx", "sigma_yy", "tau_xy", "mises")})
    (out/"view.json").write_text(json.dumps(data, separators=(",", ":"), allow_nan=False))


if __name__ == "__main__":
    directory = Path(sys.argv[1])
    try:
        def notify(label):
            with (directory/"progress.jsonl").open("a", encoding="utf-8") as stream:
                stream.write(json.dumps([label, datetime.now(timezone.utc).isoformat()]) + "\n")

        calculate(Case.model_validate_json((directory/"case.json").read_bytes()), directory,
                  notify if "--progress" in sys.argv else None)
    except (ArithmeticError, ValueError) as exc:
        (directory/"error.txt").write_text(str(exc))
        sys.exit(1)
