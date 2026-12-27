import gmsh
import numpy as np
import pytest
from pydantic import ValidationError

from fem.geometry import Geometry
from fem.meshing import MeshSpec, generate_mesh, mesh_metrics


def spec(diameter=40, step=2):
    geom = Geometry(length_mm=500, height_mm=200, diameter_mm=diameter)
    return MeshSpec(geometry=geom, bulk_mm=16, hole_mm=step)


def edge_lengths(mesh, name):
    edges = mesh.p[:, mesh.facets[:, mesh.boundaries[name]]]
    return np.linalg.norm(edges[:, 0] - edges[:, 1], axis=0)


@pytest.mark.parametrize("height, step", [(25, 5), (200, 20)])
def test_outer_edges(height, step):
    geom = Geometry(length_mm=500, height_mm=height)
    mesh = generate_mesh(MeshSpec(geometry=geom, bulk_mm=step))
    for side, axis, value in (("left", 0, 0), ("right", 0, 500),
                              ("top", 1, height), ("bottom", 1, 0)):
        nodes = mesh.facets[:, mesh.boundaries[side]]
        np.testing.assert_allclose(mesh.p[axis, nodes], value, atol=1e-8)
        assert edge_lengths(mesh, side).sum() == pytest.approx((height, 500)[axis])
    assert mesh_metrics(mesh)["area_mm2"] == pytest.approx(geom.area_mm2)


def test_hole_refinement():
    errors = []
    for step in (4, 2, 1):
        case = spec(step=step)
        mesh = generate_mesh(case)
        nodes = np.unique(mesh.facets[:, mesh.boundaries["hole_1"]])
        points = mesh.p[:, nodes].T - [250, 100]
        np.testing.assert_allclose(np.linalg.norm(points, axis=1), 20)
        for target in ([0, 20], [0, -20]):
            assert np.any(np.all(np.isclose(points, target), axis=1))
        assert edge_lengths(mesh, "hole_1").mean() < edge_lengths(mesh, "left").mean()/2
        assert edge_lengths(mesh, "hole_1").sum() == pytest.approx(40*np.pi, rel=0.002)
        errors.append(mesh_metrics(mesh)["area_mm2"] - case.geometry.area_mm2)
        assert not gmsh.isInitialized()
    assert errors[0] > errors[1] > errors[2] > 0


@pytest.mark.parametrize("diameter,step", [(200, 2), (0, 1), (-5, 1), (40, 0),
                                          (40, None), (None, 2), (199, 2),
                                          (40, 1e-8), (float("nan"), 1)])
def test_reject_incompatible_parameters(diameter, step):
    with pytest.raises(ValidationError):
        spec(diameter, step)


def test_gmsh_cleanup(monkeypatch):
    def fail(_):
        raise RuntimeError("test failure")
    monkeypatch.setattr("fem.meshing.build_surface", fail)
    with pytest.raises(RuntimeError, match="test failure"):
        generate_mesh(spec())
    assert not gmsh.isInitialized()


def test_preview_draws_each_edge_once():
    from matplotlib.figure import Figure
    from fem.preview import draw

    mesh = generate_mesh(spec())
    axes = Figure().subplots()
    draw(axes, mesh, (0, 500, 0, 200))
    segments = np.asarray(axes.collections[0].get_segments())
    assert segments.shape == (mesh.nfacets, 2, 2)
    for endpoint in (0, 1):
        np.testing.assert_allclose(segments[:, endpoint], mesh.p[:, mesh.facets[endpoint]].T)
