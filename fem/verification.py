"""Independent reference formulas and a fixed-point mesh refinement study."""
from math import isclose

import numpy as np

from .meshing import MeshSpec, mesh_metrics
from .postprocessing import hole_metrics, midspan
from .solver import resultant, solve_case


def comparison(value, reference):
    return dict(fem=float(value), reference=reference,
                difference_pct=100*abs(float(value)/reference - 1) if reference else None)


def summarize(s):
    case = s.case
    g = case.mesh.geometry
    length, h = g.length_mm, g.height_mm
    t, e, force = case.thickness_mm, case.material.E_MPa, case.force_N
    rx, ry, moment = resultant(s.xy, s.reaction)
    result = dict(case=case.model_dump(), mesh=mesh_metrics(s.mesh),
                  dof=s.displacement.size, mean_end_along_force_mm=s.mean_end_mm,
                  max_nodal_displacement_mm=float(np.linalg.norm(s.displacement, axis=0).max()),
                  max_vertex_mises_MPa=float(s.fields["mises"].max()),
                  min_vertex_mises_MPa=float(s.fields["mises"].min()),
                  reaction=dict(Fx_N=float(rx), Fy_N=float(ry), M_origin_Nmm=float(moment)),
                  imbalance=s.balance)
    if case.edges or (case.name == "plate" and case.clamp_left):
        # Free lateral contraction is prevented. The uniaxial reference no longer applies.
        result["checks"] = {}
    elif case.name == "plate":
        nominal = force/(t*h)
        # Area mean of affine stress, integrated exactly by vertex average.
        a, b, c = s.mesh.p.T[s.mesh.t.T].transpose(1, 0, 2)
        weights = np.linalg.det(np.stack([b-a, c-a], axis=1))
        mean = np.average(s.fields["sigma_xx"].mean(axis=1), weights=weights)
        result["checks"] = dict(extension_mm=comparison(s.mean_end_mm, nominal*length/e),
                                sigma_xx_MPa=comparison(mean, nominal))
    elif case.name == "beam":
        inertia = t*h**3/12
        stress = force*(length/2)*(h/2)/inertia
        result["checks"] = dict(
            deflection_mm=comparison(s.mean_end_mm, force*length**3/(3*e*inertia)),
            top_midspan_MPa=comparison(midspan(s, "top"), stress),
            bottom_midspan_MPa=comparison(midspan(s, "bottom"), -stress))
    else:
        result["hole"] = hole_metrics(s)
    return result


def refine_hole(solution):
    """Three grids, ending at half the requested size. Compare the same two poles."""
    case = solution.case
    spec = case.mesh
    d = spec.geometry.diameter_mm
    if not d:
        raise ValueError("Для исследования нужно круглое отверстие")
    gap = (min(spec.geometry.length_mm, spec.geometry.height_mm)-d)/2
    can_coarsen = 2*spec.hole_mm <= min(np.pi*d/16, gap/2)
    previous = None
    rows = []
    for factor in ((2, 1, 0.5) if can_coarsen else (1, 0.75, 0.5)):
        grid = MeshSpec(geometry=spec.geometry, bulk_mm=spec.bulk_mm*factor,
                        hole_mm=spec.hole_mm*factor)
        s = solution if factor == 1 else solve_case(case.model_copy(update={"mesh": grid}))
        metrics = hole_metrics(s)
        current = metrics["pole_mean_MPa"]
        rows.append(dict(bulk_mm=grid.bulk_mm, hole_mm=grid.hole_mm, dof=s.displacement.size,
                         pole_mean_MPa=current, Kt_gross=metrics["Kt_gross"],
                         change_pct=100*abs((current-previous)/current)
                         if previous is not None and current else None,
                         stable=previous is not None and isclose(
                             current, previous, rel_tol=0, abs_tol=1e-9 + 0.02*abs(current))))
        previous = current
    return dict(levels=rows, stable_at_2pct=all(r["stable"] for r in rows[1:])
                if case.force_N else None)
