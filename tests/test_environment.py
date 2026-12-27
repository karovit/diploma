"""End-to-end installation check with an exact plane-stress solution (N, mm, MPa)."""

import numpy as np
from skfem import (
    Basis, ElementTriP2, ElementVector, FacetBasis, LinearForm,
    asm, condense, solve,
)
from skfem.models.elasticity import linear_elasticity

from fem.geometry import Geometry
from fem.meshing import MeshSpec, generate_mesh


def test_plate_tension():
    length, height, thickness = 500.0, 200.0, 3.0
    young, nu, force = 70000.0, 0.33, 10000.0
    geometry = Geometry(length_mm=length, height_mm=height)
    mesh = generate_mesh(MeshSpec(geometry=geometry, bulk_mm=height / 5))
    sides = list(mesh.boundaries.values())
    assert all(len(side) > 0 for side in sides)
    np.testing.assert_array_equal(np.sort(np.concatenate(sides)), mesh.boundary_facets())

    element = ElementVector(ElementTriP2())
    basis = Basis(mesh, element)
    edge = FacetBasis(mesh, element, facets=mesh.boundaries["right"])
    lam = young * nu / (1 - nu**2)
    mu = young / (2 * (1 + nu))
    stiffness = thickness * asm(linear_elasticity(lam, mu), basis)

    @LinearForm
    def traction(v, w):
        return force / height * v[0]

    load = asm(traction, edge)
    left_x = basis.get_dofs("left").all(["u^1"])
    origin = np.flatnonzero(np.all(np.isclose(mesh.p, 0), axis=0))
    assert origin.size == 1
    fixed = np.r_[left_x, basis.nodal_dofs[1, origin]]
    u = solve(*condense(stiffness, load, D=fixed))

    strain = force / (height * thickness * young)
    ux, uy = basis.split_indices()
    np.testing.assert_allclose(u[ux], strain * basis.doflocs[0, ux], atol=1e-10)
    np.testing.assert_allclose(u[uy], -nu * strain * basis.doflocs[1, uy], atol=1e-10)
    reaction = (stiffness @ u - load)[left_x].sum()
    np.testing.assert_allclose(reaction, -force, rtol=1e-8)
    right_x = basis.get_dofs("right").all(["u^1"])
    print(f"{mesh.nelements} triangles, {basis.N} DOF, "
          f"extension {u[right_x].mean():.9f} mm, reaction {reaction:.5f} N")
