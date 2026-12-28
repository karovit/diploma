import json

import gmsh
import numpy as np
import pytest
from skfem import MeshTri

import app
from agent import remote
from agent.provider import LocalPlanner, quality_case
from agent.schemas import Clarify
from agent.tools import Tools
from fem import cad
from fem.materials import Case, examples
from fem.mesh_view import preview
from fem.meshing import generate_mesh
from fem.quality import improve, mesh_metrics, quality_map
from fem.solver import solve_case
from fem.verification import summarize


def triangle(x, y):
    return MeshTri(np.array([[0., 1., x], [0., 0., y]]), np.array([[0], [1], [2]]))


def test_shape_thresholds():
    ideal = mesh_metrics(triangle(.5, np.sqrt(3)/2))
    assert ideal["passed"] and ideal["min_quality"] == pytest.approx(1)
    assert ideal["min_angle"] == pytest.approx(60)
    assert ideal["max_angle"] == pytest.approx(60)
    assert ideal["max_ratio"] == pytest.approx(1)
    bad = triangle(.8, .001)
    assert mesh_metrics(bad)["failed"] == 1
    assert quality_map(improve(bad))["bad"] == [0]
    with pytest.raises(ValueError):
        mesh_metrics(triangle(.5, -.1))


def test_quality_improves_without_moving_edges():
    mesh = MeshTri.init_sqsymmetric().oriented()
    mesh.p[:, 4] = [.15, .31]
    result = improve(mesh)
    assert mesh_metrics(result)["min_quality"] > mesh_metrics(mesh)["min_quality"]
    np.testing.assert_array_equal(result.t, mesh.t)
    np.testing.assert_array_equal(result.p[:, mesh.boundary_nodes()], mesh.p[:, mesh.boundary_nodes()])


@pytest.mark.parametrize("name", ["plate", "plate_hole", "beam"])
@pytest.mark.parametrize("density", ["coarse", "standard", "fine"])
def test_one_generation_and_consistent_metrics(name, density, monkeypatch):
    case = quality_case(examples()[name], density)
    calls = []
    original = gmsh.model.mesh.generate
    def once(dim):
        calls.append(dim)
        original(dim)
    monkeypatch.setattr(gmsh.model.mesh, "generate", once)
    grid = preview(case.mesh)
    assert calls == [2]
    assert grid["metrics"]["passed"] and grid["bad"] == []
    assert len(grid["quality"]) == grid["metrics"]["triangles"] == len(grid["tri"])//3
    assert len(grid["xy"]) == grid["metrics"]["nodes"]*2
    assert grid["spec"] == case.mesh.model_dump()
    actual = generate_mesh(case.mesh)
    np.testing.assert_array_equal(actual.p.T.ravel(), grid["xy"])
    np.testing.assert_array_equal(actual.t.T.ravel(), grid["tri"])


def test_agent_mesh_only(tmp_path, monkeypatch):
    monkeypatch.setattr(app, "GRIDS", tmp_path)
    case = examples()["plate_hole"].model_copy(update={"force_N": 0.})
    action = LocalPlanner().plan("Построй сетку с хорошими метриками качества", case)
    assert action.tool == "build_quality_mesh"
    turn, events = {}, []
    tools = Tools(tmp_path, lambda *_: pytest.fail("Unexpected solve"), None, None, app.agent_grid)
    answer = tools.single(action, None, {}, turn, events.append)
    data = json.loads((tmp_path/(turn["grid"]+".json")).read_text())
    assert len(list(tmp_path.iterdir())) == 1
    assert turn["preview"]["mesh"] == data["spec"]
    assert str(data["metrics"]["triangles"]) in answer and len(events) == 2
    assert "Все элементы" in answer and "run" not in turn


def test_remote_mesh_only(monkeypatch):
    name = "build_quality_mesh"
    def fake(body, profile):
        assert {t["function"]["name"] for t in body["tools"]} == {"build_quality_mesh", "clarify"}
        call = dict(type="function", function={"name":name, "arguments":"{}"})
        return {"choices": [{"message": {"tool_calls": [call]}}]}
    monkeypatch.setattr(remote, "request_plan", fake)
    planner = remote.RemotePlanner()
    case = examples()["beam"]
    assert planner.plan("Сделай хорошую сетку", case).case.mesh.improve_quality
    name = "check_convergence"
    with pytest.raises(Clarify):
        planner.plan("Построй качественную сетку", case)


@pytest.fixture
def imported_case(tmp_path, monkeypatch):
    # Exercise the CAD importer without relying on a user's files or the network.
    monkeypatch.setattr(cad, "ROOT", tmp_path)
    key = "e"*32
    folder = cad.directory(key)
    folder.mkdir()
    gmsh.initialize(readConfigFiles=False, interruptible=False)
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        gmsh.model.add("step-test")
        occ = gmsh.model.occ
        panel = occ.addRectangle(12, 6, 3, 100, 50)
        holes = [(2, occ.addDisk(x, 31, 3, 7, 7)) for x in (42, 82)]
        occ.cut([(2, panel)], holes)
        occ.synchronize()
        gmsh.write(str(folder/"source.step"))
    finally:
        gmsh.finalize()
    cad.inspect(key)
    data = json.loads((folder/"preview.json").read_text())
    assert len(data["groups"]) == 6 and data["metrics"]["passed"]
    edges = data["edges"]
    ordered = sorted(edges, key=lambda k:edges[k]["x"])
    left, right = ordered[0], ordered[-1]
    return Case(name="cad", mesh=data["spec"], clamp_left=True,
                material=dict(E_MPa=70000, nu=.33), thickness_mm=1, force_N=100,
                edges=dict(fixed=left, loaded=right, direction="-y")), data


def test_step_quality_and_reactions(imported_case):
    case, data = imported_case
    left = case.edges.fixed
    summary = summarize(solve_case(case))
    assert summary["mesh"] == data["metrics"]
    assert summary["reaction"]["Fy_N"] == pytest.approx(case.force_N)
    assert summary["reaction"]["M_origin_Nmm"] == pytest.approx(100*case.force_N)
    assert summary["mean_end_along_force_mm"] > 0
    with pytest.raises(ValueError):
        Case.model_validate(case.model_dump() | dict(edges=dict(fixed=left, loaded=left, direction="x")))


def test_step_planners_keep_imported_geometry(imported_case, monkeypatch):
    case, _ = imported_case
    local = LocalPlanner()
    assert local.plan("Покажи схему", case).case == case
    unloaded = case.model_copy(update={"force_N": 0.})
    assert local.plan("Сила 100 Н", unloaded).case == case
    with pytest.raises(Clarify, match="нагрузку"):
        Tools(None, None, None, None).single(local.plan("Рассчитай", unloaded), None, {}, {}, None)
    with pytest.raises(Clarify, match="Заменить файл"):
        local.plan("Подготовь балку", case)
    with pytest.raises(Clarify, match="STEP"):
        local.plan("Длина 200 мм", case)

    changes = {"force_N": 200}

    def fake(body, profile):
        fields = {t["function"]["name"]: t["function"]["parameters"]["properties"]
                  for t in body["tools"]}
        for tool in ("preview_case", "solve_case"):
            assert {"model", "length_mm", "height_mm", "diameter_mm"}.isdisjoint(fields[tool])
        assert "length_mm" not in fields["run_sweep"]["parameter"]["enum"]
        call = dict(type="function", function={"name": "preview_case", "arguments": json.dumps(changes)})
        return {"choices": [{"message": {"tool_calls": [call]}}]}

    monkeypatch.setattr(remote, "request_plan", fake)
    planner = remote.RemotePlanner()
    result = planner.plan("Подготовь модель с силой 200 Н", case).case
    assert result.mesh == case.mesh and result.force_N == 200
    changes["model"] = "beam"
    with pytest.raises(Clarify, match="STEP"):
        planner.plan("Смени деталь", case)
