import numpy as np
import pytest
from pydantic import ValidationError

from fem.materials import Case
from fem.solver import solve_case
from fem.verification import refine_hole, summarize


def sample(name="plate", **updates):
    beam = name == "beam"
    geometry = dict(length_mm=500, height_mm=25 if beam else 200)
    mesh = dict(geometry=geometry, bulk_mm=5 if beam else 16)
    if name == "plate_hole":
        geometry["diameter_mm"] = 40
        mesh["hole_mm"] = 2
    return Case(**(dict(name=name, mesh=mesh, material=dict(E_MPa=70000., nu=.33),
                        thickness_mm=5 if beam else 3, force_N=10 if beam else 10000) | updates))


def test_cantilever():
    s = solve_case(sample("beam"))
    r = summarize(s)
    assert s.mean_end_mm == pytest.approx(0.914285714, rel=.02)
    assert s.displacement[1, s.xy[0] == 500].mean() < 0
    assert r["reaction"]["M_origin_Nmm"] == pytest.approx(5000., rel=1e-7)
    assert r["reaction"]["Fy_N"] == pytest.approx(10., rel=1e-7)
    assert r["checks"]["top_midspan_MPa"]["fem"] == pytest.approx(4.8, rel=.02)
    assert r["checks"]["bottom_midspan_MPa"]["fem"] == pytest.approx(-4.8, rel=.02)


def test_hole_poles_and_refinement():
    s = solve_case(sample("plate_hole"))
    m = summarize(s)["hole"]
    assert m["top_MPa"] == pytest.approx(m["bottom_MPa"], rel=.01)
    assert m["Kt_gross"] == pytest.approx(3.17, rel=.03)  # regression, not exact theory
    assert m["Kt_net"] == pytest.approx(.8*m["Kt_gross"])
    assert refine_hole(s)["stable_at_2pct"]


@pytest.mark.parametrize("updates,ratio_u,ratio_s", [
    ({"force_N": 20000}, 2, 2), ({"thickness_mm": 6}, .5, .5),
    ({"material": {"E_MPa": 140000, "nu": .33}}, .5, 1)])
def test_linearity(updates, ratio_u, ratio_s):
    a, b = solve_case(sample()), solve_case(sample(**updates))
    np.testing.assert_allclose(b.displacement, a.displacement*ratio_u, atol=1e-10)
    np.testing.assert_allclose(b.fields["sigma_xx"], a.fields["sigma_xx"]*ratio_s)


def test_unloaded_hole():
    s = solve_case(sample("plate_hole", force_N=0))
    assert summarize(s)["hole"]["Kt_gross"] is None
    assert not s.displacement.any()
    assert not s.fields["mises"].any()


@pytest.mark.parametrize("bad", [{"force_N": -1}, {"thickness_mm": 0},
                                 {"material": {"E_MPa": 70000, "nu": .5}}])
def test_invalid_input(bad):
    with pytest.raises(ValidationError):
        sample(**bad)


@pytest.mark.parametrize("name", ["plate", "plate_hole"])
def test_left_clamp(name):
    s = solve_case(sample(name, clamp_left=True))
    assert not s.displacement[:, s.xy[0] == 0].any()
    result = summarize(s)
    assert result["reaction"]["Fx_N"] == pytest.approx(-10000)
    assert result["reaction"]["M_origin_Nmm"] == pytest.approx(1000000)
    assert result["case"]["clamp_left"]
    if name == "plate":
        assert not result["checks"]
    else:
        assert result["hole"]["Kt_gross"] > 1
