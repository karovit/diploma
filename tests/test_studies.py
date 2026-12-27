import csv
import json

import pytest

import app
from fem.materials import examples
from fem.studies import Refinement, Sweep, add_change, begin, cases, execute, sweep_cases


def sweep(**kw):
    params = dict(kind="sweep", case=examples()["plate"], parameter="thickness_mm",
                  start=1., stop=1.3, step=.1)
    return Sweep(**(params | kw))


def refine(**kw):
    params = dict(kind="refine", case=examples()["plate_hole"], factor=1.5, tolerance=2., levels=5)
    return Refinement(**(params | kw))


def test_range_and_independence():
    plan = sweep()
    assert [c.thickness_mm for _, c in cases(plan)] == [1., 1.1, 1.2, 1.3]
    assert plan.case.thickness_mm == 3
    assert [v for v, _ in cases(sweep(parameter="nu", start=.3, stop=.1, step=-.1))] == [.3, .2, .1]


@pytest.mark.parametrize("change", [dict(step=0), dict(step=-.1), dict(step=.02),
                                     dict(step=.2), dict(parameter="diameter_mm"),
                                     dict(parameter="nu"), dict(start=0, stop=.2)])
def test_invalid_series(change):
    with pytest.raises(ValueError):
        sweep_cases(sweep(**change))


def test_same_mesh_never_accepts():
    row = dict(pole=None, end=.1, dof=100)
    add_change(row, row.copy(), 2)
    assert not row["stable"]


def test_local_and_global_refinement():
    values = list(cases(refine(factor=2., levels=3)))
    assert [c.mesh.hole_mm for _, c in values] == [2., 1., .5]
    assert [h for h, _ in values] == [16., 8., 4.]


def fake(case):
    return "a"*32, dict(case=case.model_dump(), mesh={"triangles":6},
                        max_vertex_mises_MPa=100., max_nodal_displacement_mm=.5,
                        mean_end_along_force_mm=.3, dof=round(2000/case.mesh.bulk_mm),
                        elapsed_s=.1, hole=dict(Kt_gross=3, Kt_net=2.4, pole_mean_MPa=50.))


def test_convergence_early_stop(tmp_path):
    folder = tmp_path/"study"
    state, points = begin(folder, refine())
    execute(folder, state, points, fake)
    assert state["status"] == "stable" and len(state["rows"]) == 3
    assert json.loads((folder/"experiment.json").read_text()) == state
    with (folder/"series.csv").open() as stream:
        assert len(list(csv.reader(stream, delimiter=";"))) == 4


def test_partial_and_cancel(tmp_path):
    folder = tmp_path/"partial"
    state, points = begin(folder, sweep())
    def fail_second(case):
        if case.thickness_mm == 1.1:
            raise ValueError("Нет решения")
        return fake(case)
    execute(folder, state, points, fail_second)
    assert state["status"] == "partial" and len(state["rows"]) == 4
    assert state["rows"][1]["error"] == "Нет решения"
    folder = tmp_path/"stop"
    state, points = begin(folder, sweep())
    (folder/"stop").touch()
    execute(folder, state, points, fake)
    assert state["status"] == "cancelled" and not state["rows"]


def test_history_legacy_and_interrupted(tmp_path, monkeypatch):
    monkeypatch.setattr(app, "RUNS", tmp_path/"runs")
    monkeypatch.setattr(app, "STUDIES", tmp_path/"studies")
    key, info = fake(examples()["plate"])
    info["created"] = "2026-12-27"
    run = app.RUNS/key
    run.mkdir(parents=True)
    (run/"summary.json").write_text(json.dumps(info))
    (run/"view.json").write_text("{}")
    begin(app.STUDIES/("1"*32), sweep())
    data = app.history()
    assert data["runs"][0]["id"] == key
    assert data["studies"][0]["status"] == "interrupted"


@pytest.mark.parametrize("name", ["plate", "plate_hole", "beam"])
def test_real_convergence(name, tmp_path):
    from fem.solver import solve_case
    from fem.verification import summarize
    plan = refine(case=examples()[name])
    folder = tmp_path/name
    state, points = begin(folder, plan)

    def numerical(case):
        return "a"*32, summarize(solve_case(case))

    execute(folder, state, points, numerical)
    assert state["status"] == "stable"
    assert len(state["rows"]) == 3
    assert all(r["finer"] and r["change"] < 2. for r in state["rows"][1:])


def test_limit_and_zero_load(tmp_path):
    folder = tmp_path/"limit"
    state, points = begin(folder, refine(levels=3))
    def varying(case):
        key, result = fake(case)
        result["hole"]["pole_mean_MPa"] = case.mesh.bulk_mm
        return key, result
    execute(folder, state, points, varying)
    assert state["status"] == "limit"
    with pytest.raises(ValueError, match="ненулевую"):
        cases(refine(case=examples()["plate"].model_copy(update={"force_N": 0})))
