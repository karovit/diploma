"""End-to-end installation check with an exact plane-stress solution (N, mm, MPa)."""

import gmsh
import numpy as np
from skfem import (
    Basis, ElementTriP2, ElementVector, FacetBasis, LinearForm, MeshTri,
    asm, condense, solve,
)
from skfem.models.elasticity import linear_elasticity


def rectangle(length, height):
    gmsh.initialize()
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        gmsh.model.add("installation_check")
        gmsh.model.occ.addRectangle(0, 0, 0, length, height)
        gmsh.model.occ.synchronize()
        gmsh.option.setNumber("Mesh.MeshSizeMax", height / 5)
        gmsh.model.mesh.generate(2)
        tags, xyz, _ = gmsh.model.mesh.getNodes()
        _, connectivity = gmsh.model.mesh.getElementsByType(2)
    finally:
        gmsh.finalize()

    # Gmsh node tags need not be consecutive or ordered.
    order = np.argsort(tags)
    indices = order[np.searchsorted(tags[order], connectivity)]
    np.testing.assert_array_equal(tags[indices], connectivity)
    mesh = MeshTri(xyz.reshape(-1, 3)[:, :2].T.copy(), indices.reshape(-1, 3).T.copy())
    return mesh.with_boundaries({
        "left": lambda x: np.isclose(x[0], 0),
        "right": lambda x: np.isclose(x[0], length),
        "bottom": lambda x: np.isclose(x[1], 0),
        "top": lambda x: np.isclose(x[1], height),
    })


def test_plate_tension():
    length, height, thickness = 500.0, 200.0, 3.0
    young, nu, force = 70000.0, 0.33, 10000.0
    mesh = rectangle(length, height)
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
