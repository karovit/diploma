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


class Case(Load):
    name: Literal["plate", "plate_hole", "beam"]
    mesh: MeshSpec
    clamp_left: bool = Field(default=False, exclude_if=lambda value: not value)

    @model_validator(mode="after")
    def validate_shape(self):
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
