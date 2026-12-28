import json

import gmsh
import pytest

from fem import cad
from fem.materials import Case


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
