"""Input contracts for small-strain isotropic plane stress."""
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, PositiveFloat, TypeAdapter, model_validator

from .meshing import MeshSpec


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, allow_inf_nan=False, strict=True)


class Material(Input):
    E_MPa: PositiveFloat
    nu: float = Field(gt=-1, lt=0.5)

    @property
    def lame(self):
        return (self.E_MPa * self.nu / (1 - self.nu**2),
                self.E_MPa / (2 * (1 + self.nu)))


class Load(Input):
    material: Material
    thickness_mm: PositiveFloat
    force_N: float = Field(ge=0)


class EdgeConditions(Input):
    fixed: str
    loaded: str
    direction: Literal["x", "-x", "y", "-y"]


class Case(Load):
    name: Literal["plate", "plate_hole", "beam", "cad"]
    edges: EdgeConditions | None = Field(default=None, exclude_if=lambda v: v is None)
    mesh: MeshSpec
    clamp_left: bool = Field(default=False, exclude_if=lambda value: not value)

    @model_validator(mode="after")
    def validate_shape(self):
        asset = self.mesh.geometry.asset
        if (self.name == "cad") != bool(asset) or bool(self.edges) != bool(asset):
            raise ValueError("Для STEP укажите закрепление и нагруженную кромку.")
        if asset:
            from .cad import metadata
            edges = metadata(asset)["edges"]
            if (not self.clamp_left or self.edges.fixed == self.edges.loaded
                    or not {self.edges.fixed, self.edges.loaded} <= edges.keys()):
                raise ValueError("Выберите две разные кромки для заделки и силы.")
        if (self.name == "plate_hole") != bool(self.mesh.geometry.diameter_mm):
            raise ValueError("Отверстие предусмотрено только в задаче plate_hole")
        return self


def examples(folder=Path("examples")):
    meshes = TypeAdapter(dict[str, MeshSpec]).validate_json((folder/"meshes.json").read_bytes())
    loads = TypeAdapter(dict[str, Load]).validate_json((folder/"loads.json").read_bytes())
    if meshes.keys() != loads.keys() or set(loads) != {"plate", "plate_hole", "beam"}:
        raise ValueError("В обоих файлах должны быть plate, plate_hole, beam")
    return {key: Case(name=key, mesh=meshes[key], **load.model_dump())
            for key, load in loads.items()}
