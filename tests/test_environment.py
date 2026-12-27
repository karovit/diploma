"""Exact plane-stress solution, including all P2 mid-edge nodes."""
import numpy as np

from fem.materials import Case
from fem.solver import solve_case


def test_plate_tension():
    case = Case(name="plate", force_N=10000., thickness_mm=3.,
                material={"E_MPa": 70000., "nu": 0.33},
                mesh={"geometry": {"length_mm": 500., "height_mm": 200.}, "bulk_mm": 40.})
    s = solve_case(case)
    strain = 10000/(200*3*70000)
    np.testing.assert_allclose(s.displacement[0], strain*s.xy[0], atol=1e-10)
    np.testing.assert_allclose(s.displacement[1], -0.33*strain*s.xy[1], atol=1e-10)
    for key in ("sigma_xx", "mises"):
        np.testing.assert_allclose(s.fields[key], 10000/600, atol=1e-8)
    for key in ("sigma_yy", "tau_xy"):
        np.testing.assert_allclose(s.fields[key], 0, atol=1e-8)
    np.testing.assert_allclose(s.reaction.sum(axis=1), [-10000, 0], atol=1e-7)
    print(f"{s.mesh.nelements} triangles, {s.displacement.size} DOF, "
          f"extension {s.mean_end_mm:.9f} mm, reaction {s.reaction[0].sum():.5f} N")
