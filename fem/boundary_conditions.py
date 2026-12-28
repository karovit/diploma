"""Consistent nodal loads for a uniform line traction on the selected edge."""
import numpy as np
from skfem import FacetBasis, LinearForm, asm


def boundary_conditions(case, basis):
    mesh = basis.mesh
    if case.edges:
        edges = case.edges
        edge = FacetBasis(mesh, basis.elem, facets=mesh.boundaries[edges.loaded])
        length = edge.dx.sum()
        axis = int(edges.direction.endswith("y"))
        sign = -1 if edges.direction.startswith("-") else 1

        @LinearForm
        def traction(v, w):
            return sign*v[axis]/length

        return basis.get_dofs(edges.fixed).all(), asm(traction, edge)
    edge = FacetBasis(mesh, basis.elem, facets=mesh.boundaries["right"])
    bending = case.name == "beam"
    if bending or case.clamp_left:
        fixed = basis.get_dofs("left").all()
    else:
        origin, = np.flatnonzero(np.all(np.isclose(mesh.p, 0), axis=0))
        fixed = np.r_[basis.get_dofs("left").all(["u^1"]), basis.nodal_dofs[1, origin]]

    @LinearForm
    def mean_in_load_direction(v, w):
        return (-v[1] if bending else v[0]) / case.mesh.geometry.height_mm

    # The same functional gives mean end displacement, even at zero force.
    weights = asm(mean_in_load_direction, edge)
    return fixed, weights
