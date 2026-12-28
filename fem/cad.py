"""Import a single planar STEP face. The STEP file stays in the local project."""
import json
from pathlib import Path
import re
import sys

import gmsh

ROOT = Path(__file__).resolve().parents[1]/"runs"/"imports"


def directory(key):
    if not re.fullmatch("[a-f0-9]{32}", key):
        raise ValueError("Некорректный идентификатор STEP.")
    return ROOT/key


def metadata(key):
    try:
        return json.loads((directory(key)/"model.json").read_text())
    except OSError:
        raise ValueError("Исходный файл STEP недоступен. Загрузите его заново.") from None


def read_surface(key):
    model, occ = gmsh.model, gmsh.model.occ
    gmsh.option.setString("Geometry.OCCTargetUnit", "MM")
    shapes = occ.importShapes(str(directory(key)/"source.step"))
    occ.synchronize()
    if len(shapes) != 1 or shapes[0][0] != 2 or len(model.getEntities(2)) != 1:
        raise ValueError("Нужна одна плоская грань STEP. Объёмные тела и сборки пока не поддерживаются.")
    face = shapes[0]
    x, y, z, xmax, ymax, zmax = occ.getBoundingBox(*face)
    if model.getType(*face) != "Plane" or zmax-z > 1e-5:
        raise ValueError("Грань STEP должна лежать в плоскости, параллельной XY.")
    width, height = xmax-x, ymax-y
    area = occ.getMass(*face)
    if min(width, height) < .001 or max(width, height) > 1e6 or area <= 0:
        raise ValueError("Проверьте размеры грани STEP и единицы.")
    edges = model.getBoundary([face], oriented=False)
    if not 2 <= len(edges) <= 256:
        raise ValueError("Нужно от 2 до 256 кромок для задания нагрузки и опоры.")
    groups, info = {}, {}
    for i, (_, tag) in enumerate(edges, 1):
        name = f"edge_{i}"
        u, v, _ = occ.getCenterOfMass(1, tag)
        info[name] = dict(x=u-x, y=v-y, length=occ.getMass(1, tag), curved=model.getType(1, tag) != "Line")
        groups[name] = [tag]
    description = dict(length_mm=width, height_mm=height, area=area, edges=info, offset=[x, y])
    return groups, description


def build(key):
    groups, info = read_surface(key)
    if info != metadata(key):
        raise ValueError("Разметка STEP изменилась. Импортируйте деталь заново.")
    return groups


def inspect(key):
    from .meshing import generate_mesh, mesh_metrics, quality_spec
    from .quality import quality_map
    from .geometry import Geometry
    gmsh.initialize(readConfigFiles=False, interruptible=False)
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        gmsh.model.add("inspect")
        _, info = read_surface(key)
    finally:
        gmsh.finalize()
    folder = directory(key)
    (folder/"model.json").write_text(json.dumps(info))
    g = Geometry(length_mm=info["length_mm"], height_mm=info["height_mm"], asset=key)
    spec = quality_spec(g)
    mesh = generate_mesh(spec)
    groups = {name: mesh.facets[:, ids].T.ravel().tolist() for name, ids in mesh.boundaries.items()}
    data = dict(spec=spec.model_dump(), edges=info["edges"], groups=groups, metrics=mesh_metrics(mesh), **quality_map(mesh),
                xy=mesh.p.T.ravel().tolist(), tri=mesh.t.T.ravel().tolist())
    (folder/"preview.json").write_text(json.dumps(data, allow_nan=False))


if __name__ == "__main__":
    try:
        inspect(sys.argv[1])
    except Exception as exc:
        msg = str(exc) if isinstance(exc, ValueError) and re.search("[а-яА-Я]", str(exc)) else "Не удалось прочитать грань STEP."
        (directory(sys.argv[1])/"error.txt").write_text(msg)
        sys.exit(1)
