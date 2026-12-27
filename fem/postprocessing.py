"""P2 gradients are affine in each straight triangle. Keep one-sided values."""
import numpy as np
from skfem import Basis


def vertex_fields(basis, u, material):
    # Evaluate in reference vertices instead of averaging neighbouring stresses.
    sampling = Basis(basis.mesh, basis.elem,
                     quadrature=(np.array([[0., 1., 0.], [0., 0., 1.]]), np.ones(3)/6))
    grad = sampling.interpolate(u).grad
    ex, ey = grad[0, 0], grad[1, 1]
    gamma = grad[1, 0] + grad[0, 1]
    lam, mu = material.lame
    sx = 2*mu*ex + lam*(ex+ey)
    sy = 2*mu*ey + lam*(ex+ey)
    tau = mu*gamma
    vm = np.sqrt(sx**2 + sy**2 - sx*sy + 3*tau**2)
    fields = dict(eps_xx=ex, eps_yy=ey, gamma_xy=gamma, sigma_xx=sx,
                  sigma_yy=sy, tau_xy=tau, mises=vm)
    if not all(np.isfinite(f).all() for f in fields.values()):
        raise ArithmeticError("Некорректные значения полей")
    return fields


def boundary_xx(solution, name):
    """Positions (edge, endpoint, xy) and sigma_xx (edge, endpoint)."""
    mesh = solution.mesh
    edges = mesh.boundaries[name]
    cells = mesh.f2t[0, edges]
    nodes = mesh.facets[:, edges].T
    local = (mesh.t[:, cells].T[:, None, :] == nodes[:, :, None]).argmax(axis=2)
    return mesh.p.T[nodes], solution.fields["sigma_xx"][cells[:, None], local]


def midspan(solution, side):
    points, stress = boundary_xx(solution, side)
    x = points[:, :, 0]
    half = solution.case.mesh.geometry.length_mm/2
    mask = (x.min(axis=1) <= half + 1e-9) & (x.max(axis=1) >= half - 1e-9)
    t = (half - x[mask, 0]) / (x[mask, 1] - x[mask, 0])
    return float(np.mean(stress[mask, 0]*(1-t) + stress[mask, 1]*t))


def hole_metrics(solution):
    g = solution.case.mesh.geometry
    points, stress = boundary_xx(solution, "hole_1")
    values = {}
    for key, dy in (("top", 1), ("bottom", -1)):
        target = [g.length_mm/2, (g.height_mm + dy*g.diameter_mm)/2]
        selected = stress[np.linalg.norm(points-target, axis=-1) < 1e-7]
        if len(selected) != 2:
            raise ValueError("Контрольная точка отверстия не найдена на двух рёбрах")
        values[key] = selected.tolist()
    top, bottom = (float(np.mean(x)) for x in values.values())
    peak = (top + bottom)/2
    force, t = solution.case.force_N, solution.case.thickness_mm
    gross = force/(g.height_mm*t)
    net = force/((g.height_mm-g.diameter_mm)*t)
    return dict(sides_MPa=values, top_MPa=top, bottom_MPa=bottom, pole_mean_MPa=peak,
                contour_max_xx_MPa=float(stress.max()), nominal_gross_MPa=gross,
                nominal_net_MPa=net, Kt_gross=peak/gross if gross else None,
                Kt_net=peak/net if net else None)
