import json

import numpy as np
import pytest

from fem.interactive import calculate
from fem.materials import examples


@pytest.mark.parametrize("name", ["plate", "beam", "plate_hole"])
def test_interactive_output(name, tmp_path):
    case = examples()[name]
    calculate(case, tmp_path)
    data = json.loads((tmp_path/"view.json").read_text())
    summary = json.loads((tmp_path/"summary.json").read_text())
    assert summary == data["summary"]
    assert summary["case"] == case.model_dump()
    assert len(data["xy"]) == len(data["uv"]) == summary["dof"]
    assert len(data["tri"]) == 3*summary["mesh"]["triangles"]
    assert len(data["fine"]) == 4*len(data["tri"])
    assert max(data["fine"]) < len(data["xy"])//2
    with np.load(tmp_path/"fields.npz") as archive:
        for key in ("sigma_xx", "sigma_yy", "tau_xy", "mises"):
            assert len(data["values"][key]) == len(data["tri"])
            np.testing.assert_array_equal(data["values"][key], archive[key].ravel())
        np.testing.assert_array_equal(data["uv"], archive["displacement_mm"].T.ravel())
    assert name in (tmp_path/"checks.csv").read_text()
    assert (tmp_path/"report.png").read_bytes().startswith(b"\x89PNG")


def test_mesh_without_solve(monkeypatch, tmp_path):
    import app
    monkeypatch.setattr(app, "RUNS", tmp_path)
    spec = examples()["plate_hole"].mesh
    view = app.mesh_preview(spec.model_dump_json().encode())
    assert len(view["tri"]) == view["metrics"]["triangles"]*3
    assert len(view["xy"]) == view["metrics"]["nodes"]*2
    assert max(view["tri"]) < view["metrics"]["nodes"]
    assert not list(tmp_path.iterdir())
