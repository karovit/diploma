"""Linear static plane stress. All distances in mm, forces in N."""
from dataclasses import dataclass

import numpy as np
from skfem import Basis, ElementTriP2, ElementVector, MeshTri, asm, condense, solve
from skfem.models.elasticity import linear_elasticity

from .boundary_conditions import boundary_conditions
from .materials import Case
from .meshing import generate_mesh
from .postprocessing import vertex_fields


@dataclass
class Solution:
    case: Case
    mesh: MeshTri
    xy: np.ndarray              # 2 x n, including edge midpoints
    displacement: np.ndarray    # 2 x n
    reaction: np.ndarray        # 2 x n, only constrained DOFs
    fields: dict[str, np.ndarray]  # (element, local vertex)
    mean_end_mm: float          # positive along applied force
    balance: dict[str, float]


def resultant(xy, loads):
    x, y = xy
    fx, fy = loads
    return np.array([fx.sum(), fy.sum(), x @ fy - y @ fx])


def solve_case(case: Case, progress=None) -> Solution:
    if progress:
        progress("Построение сетки")
    mesh = generate_mesh(case.mesh)
    if 2 * (mesh.nvertices + mesh.nfacets) > 250_000:
        raise ValueError("Увеличьте шаг сетки. Лимит демонстрационного расчёта 250 000 DOF")
    if progress:
        progress(f"Сборка системы · {mesh.nelements} эл.")
    basis = Basis(mesh, ElementVector(ElementTriP2()))
    stiffness = case.thickness_mm * asm(linear_elasticity(*case.material.lame), basis)
    fixed, weights = boundary_conditions(case, basis)
    load = case.force_N * weights
    if progress:
        progress("Решение системы МКЭ")
    u = solve(*condense(stiffness, load, D=fixed))
    if progress:
        progress("Проверка равновесия")
    residual = stiffness @ u - load
    reaction = np.zeros_like(load)
    reaction[fixed] = residual[fixed]
    ix = np.array(basis.split_indices())
    xy = basis.doflocs[:, ix[0]]
    fx, fy, moment = resultant(xy, (load + reaction)[ix])
    free = np.max(np.abs(residual - reaction))
    g = case.mesh.geometry
    tol = max(1e-9, case.force_N * 1e-7)
    if (not np.isfinite(u).all() or not np.isfinite(residual).all()
            or max(abs(fx), abs(fy), free, abs(moment)/max(g.length_mm, g.height_mm)) > tol):
        raise ArithmeticError("Не выполнен баланс сил, моментов или свободных степеней свободы")
    balance = dict(Fx_N=float(fx), Fy_N=float(fy), M_Nmm=float(moment), free_N=float(free))
    return Solution(case, mesh, xy, u[ix], reaction[ix], vertex_fields(basis, u, case.material),
                    float(weights @ u), balance)
