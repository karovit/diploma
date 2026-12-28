"""Gmsh to scikit-fem adapter for linear geometry with named facets."""

from math import pi, sqrt

import gmsh
import numpy as np
from pydantic import BaseModel, ConfigDict, Field, PositiveFloat, model_validator
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components
from skfem import MeshTri

from . import cad
from .quality import mesh_metrics, improve
from .geometry import Geometry, build_surface


class MeshSpec(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, allow_inf_nan=False)
    geometry: Geometry
    bulk_mm: PositiveFloat
    hole_mm: PositiveFloat | None = None
    improve_quality: bool = Field(default=False, strict=True, exclude_if=lambda v: not v)

    @model_validator(mode="after")
    def check_sizes(self):
        g = self.geometry
        d = g.diameter_mm
        if bool(d) != bool(self.hole_mm):
            raise ValueError("Шаг hole_mm задаётся только для модели с отверстием")
        if d:
            gap = (min(g.length_mm, g.height_mm) - d) / 2
            if self.hole_mm > min(self.bulk_mm, gap / 2, pi * d / 16):
                raise ValueError("Уменьшите шаг у отверстия с учётом зазора и диаметра")
        # Conservative upper estimate for interactive examples, before native meshing.
        if max(g.length_mm, g.height_mm) / self.bulk_mm > 10000 or (
            g.length_mm / (self.hole_mm or self.bulk_mm)
            * (g.height_mm / (self.hole_mm or self.bulk_mm)) > 500000
        ):
            raise ValueError("Слишком мелкая сетка для демонстрационного режима")
        return self


def quality_spec(geometry, density="standard"):
    """One size prescription derived from dimensions and feature clearance."""
    scale = {"coarse": 1.4, "standard": 1., "fine": .65}[density]
    short, long = sorted((geometry.length_mm, geometry.height_mm))
    bulk = max(min(short/5, long/30)*scale, sqrt(long*short/14000))
    hole = None
    if geometry.diameter_mm:
        d = geometry.diameter_mm
        hole = min(bulk, (short-d)/5, pi*d*scale/60)
    return MeshSpec(geometry=geometry, bulk_mm=bulk, hole_mm=hole, improve_quality=True)


def _sizes(spec, groups):
    gmsh.option.setNumber("Mesh.MeshSizeMax", spec.bulk_mm)
    gmsh.option.setNumber("Mesh.MeshSizeExtendFromBoundary", 0)
    if spec.improve_quality:
        gmsh.option.setNumber("Mesh.Algorithm", 6)
        gmsh.option.setNumber("Mesh.Smoothing", 4)
    if spec.geometry.asset:
        gmsh.option.setNumber("Mesh.MinimumCirclePoints", 36)
        gmsh.option.setNumber("Mesh.MeshSizeFromCurvature", 36)
        gmsh.option.setNumber("Mesh.MeshSizeExtendFromBoundary", 1)
    if not spec.hole_mm:
        return
    fields = gmsh.model.mesh.field
    distance = fields.add("Distance")
    fields.setNumbers(distance, "CurvesList", groups["hole_1"])
    fields.setNumber(distance, "Sampling", 150)
    threshold = fields.add("Threshold")
    for key, value in {
        "InField": distance, "SizeMin": spec.hole_mm, "SizeMax": spec.bulk_mm,
        "DistMin": 2 * spec.hole_mm, "DistMax": 4 * spec.bulk_mm,
    }.items():
        fields.setNumber(threshold, key, value)
    fields.setAsBackgroundMesh(threshold)


def _transfer(groups):
    source = gmsh.model.mesh
    tags, xyz, _ = source.getNodes()
    order = np.argsort(tags)
    sorted_tags = tags[order]

    def indices(node_tags):
        pos = np.searchsorted(sorted_tags, node_tags)
        if np.any(pos >= len(tags)) or np.any(sorted_tags[pos] != node_tags):
            raise ValueError("В связности найден неизвестный узел")
        return order[pos]

    _, nodes = source.getElementsByType(2)  # Gmsh 3-node triangle
    triangles = indices(nodes).reshape(-1, 3)
    if not len(triangles) or len(np.unique(triangles)) != len(tags):
        raise ValueError("Пустая сетка или несвязанные узлы")
    xy = xyz.reshape(-1, 3)[:, :2]
    mesh = MeshTri(xy.T.copy(), triangles.T.copy()).oriented()
    facet_id = {tuple(sorted(edge)): i for i, edge in enumerate(mesh.facets.T)}
    boundaries = {}
    for name, curves in groups.items():
        ids = []
        for curve in curves:
            _, line = source.getElementsByType(1, curve)
            ids.extend(facet_id[tuple(sorted(edge))] for edge in indices(line).reshape(-1, 2))
        if not ids:
            raise ValueError(f"Пустая группа {name}")
        boundaries[name] = np.array(ids, dtype=np.int32)
    mapped = np.sort(np.concatenate(list(boundaries.values())))
    if not np.array_equal(mapped, mesh.boundary_facets()):
        raise ValueError("Разметка неполна или некоторые границы продублированы")
    return mesh.with_boundaries(boundaries)


def generate_mesh(spec: MeshSpec) -> MeshTri:
    if gmsh.isInitialized():
        raise RuntimeError("Используйте отдельный процесс или завершите текущую сессию Gmsh")
    gmsh.initialize(readConfigFiles=False, interruptible=False)
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        gmsh.model.add("component")
        groups = build_surface(spec.geometry)
        _sizes(spec, groups)
        gmsh.model.mesh.generate(2)
        if spec.improve_quality and len(gmsh.model.mesh.getElementsByType(2)[0]) > 60000:
            raise ValueError("Превышен предел 60 000 элементов. Увеличьте общий шаг.")
        mesh = _transfer(groups)
        if spec.geometry.asset:
            mesh.p[:] -= np.asarray(cad.metadata(spec.geometry.asset)["offset"])[:, None]
        if spec.improve_quality:
            mesh = improve(mesh)
    finally:
        gmsh.finalize()
    graph = coo_matrix((np.ones(mesh.nfacets), tuple(mesh.facets)),
                       shape=(mesh.nvertices, mesh.nvertices))
    if connected_components(graph, directed=False, return_labels=False) != 1:
        raise ValueError("Сетка распалась на части")
    area = mesh_metrics(mesh)["area_mm2"]
    g = spec.geometry
    # Chords enclose slightly less void area than the exact circle.
    tolerance = max(g.area_mm2 * 1e-9, 0.03 * pi * ((g.diameter_mm or 0)/2)**2)
    if g.asset:
        tolerance = .005*g.area_mm2
    if abs(area - g.area_mm2) > tolerance:
        raise ValueError("Площадь сетки не соответствует заданной геометрии")
    return mesh
