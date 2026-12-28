"""Planar geometry in mm with stable boundary groups for examples and STEP faces."""

from math import pi

import gmsh
from pydantic import BaseModel, ConfigDict, Field, PositiveFloat, model_validator
from . import cad


class Geometry(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, allow_inf_nan=False)
    length_mm: PositiveFloat
    height_mm: PositiveFloat
    diameter_mm: PositiveFloat | None = None
    asset: str | None = Field(default=None, pattern="^[a-f0-9]{32}$", exclude_if=lambda v: v is None)

    @model_validator(mode="after")
    def validate_hole(self):
        if self.asset:
            data = cad.metadata(self.asset)
            if self.diameter_mm or self.length_mm != data["length_mm"] or self.height_mm != data["height_mm"]:
                raise ValueError("Размеры импортированной грани заданы файлом STEP.")
        if self.diameter_mm and self.diameter_mm >= min(self.length_mm, self.height_mm):
            raise ValueError("Отверстие должно целиком лежать внутри пластины")
        return self

    @property
    def area_mm2(self):
        if self.asset:
            return cad.metadata(self.asset)["area"]
        return self.length_mm * self.height_mm - pi * ((self.diameter_mm or 0) / 2)**2


def build_surface(shape: Geometry) -> dict[str, list[int]]:
    """Build one OCC surface and return its named boundary curves."""
    if shape.asset:
        return cad.build(shape.asset)
    model = gmsh.model
    occ = model.occ
    length, height = shape.length_mm, shape.height_mm
    surface = occ.addRectangle(0, 0, 0, length, height)
    if shape.diameter_mm:
        x, y, r = length / 2, height / 2, shape.diameter_mm / 2
        # Four arcs keep nodes exactly at both stress measurement points.
        center = occ.addPoint(x, y, 0)
        points = [occ.addPoint(x + dx, y + dy, 0)
                  for dx, dy in ((r, 0), (0, r), (-r, 0), (0, -r))]
        arcs = [occ.addCircleArc(points[i-1], center, points[i]) for i in range(4)]
        disk = occ.addPlaneSurface([occ.addCurveLoop(arcs)])
        pieces, _ = occ.cut([(2, surface)], [(2, disk)])
        [(dim, surface)] = pieces
        if dim != 2:
            raise ValueError("Вырез не образовал плоскую область")
        occ.remove([(0, center)])
    occ.synchronize()
    model.addPhysicalGroup(2, [surface], name="body")
    groups = {side: [] for side in ("left", "right", "bottom", "top")}
    if shape.diameter_mm:
        groups["hole_1"] = []
    for _, tag in model.getBoundary([(2, surface)], oriented=False):
        kind = model.getType(1, tag)
        if kind == "Circle" and "hole_1" in groups:
            groups["hole_1"].append(tag)
            continue
        x, y, _ = occ.getCenterOfMass(1, tag)
        sides = [side for side, distance in (
            ("left", x), ("right", length-x), ("bottom", y), ("top", height-y)
        ) if abs(distance) < 1e-7]
        if kind != "Line" or len(sides) != 1:
            raise ValueError(f"Не удалось определить границу {tag}")
        groups[sides[0]].append(tag)
    for side, curves in groups.items():
        if not curves:
            raise ValueError(f"Отсутствует граница {side}")
        model.addPhysicalGroup(1, curves, name=side)
    return groups
