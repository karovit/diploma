"""Run python -m fem.preview from the project root to regenerate mesh previews."""

import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
from matplotlib import pyplot as plt
from matplotlib.collections import LineCollection
from matplotlib.patches import Rectangle
from pydantic import TypeAdapter

from .meshing import MeshSpec, generate_mesh, mesh_metrics

INK = "#102e42"
MUTED = "#466477"
TEAL = "#007c77"
COPPER = "#c65124"


def draw(ax, mesh, bounds, detail=False):
    ax.set_aspect("equal")
    ax.set_xlim(*bounds[:2])
    ax.set_ylim(*bounds[2:])
    ax.axis("off")
    ax.add_collection(LineCollection(mesh.p.T[mesh.facets.T], colors="#426984",
                                     linewidths=0.6 if detail else 0.36))
    for name, ids in mesh.boundaries.items():
        color = COPPER if name == "hole_1" else TEAL
        ax.add_collection(LineCollection(mesh.p.T[mesh.facets[:, ids]],
                                         colors=color, linewidths=1.5))


def overview(cases, meshes, path):
    fig = plt.figure(figsize=(12, 10.6), facecolor="white")
    label = fig.text
    label(.05, .947, "Конечно-элементные сетки", size=23, weight="bold", color=INK)
    label(.05, .912, "Плоская геометрия   /   Размеры в мм   /   Треугольные элементы",
          size=11, color=MUTED)
    rows = [("plate", "Пластина", .854, .575, .255),
            ("plate_hole", "Пластина с отверстием", .508, .23, .255),
            ("beam", "Консольная балка", .156, .047, .066)]
    for i, (key, title, top, bottom, height) in enumerate(rows, 1):
        mesh, spec = meshes[key], cases[key]
        shape = spec.geometry
        length, h = shape.length_mm, shape.height_mm
        label(.05, top, f"0{i}", size=13, color=TEAL, weight="bold")
        label(.09, top, title, size=15, color=INK, weight="bold")
        label(.95, top, f"{length:g} × {h:g} мм     ·     {mesh.nvertices} узлов     ·     "
              f"{mesh.nelements} треуг.", ha="right", size=11, color=MUTED)
        width = .595 if i < 3 else .90
        ax = fig.add_axes([.05, bottom, width, height])
        draw(ax, mesh, (-2, length+2, -1, h+1))
        if i < 3:
            cx, cy = length/2, h/2
            half = 48 if i == 2 else 54
            ax.add_patch(Rectangle((cx-half, cy-half), 2*half, 2*half, fill=False,
                                   ec=INK, lw=1.15, ls=(0, (4, 3))))
            zoom = fig.add_axes([.725, bottom+.036, .19, .215])
            draw(zoom, mesh, (cx-half, cx+half, cy-half, cy+half), detail=True)
            note = f"Общий шаг {spec.bulk_mm:g} мм"
            if spec.hole_mm:
                note = f"Ø {shape.diameter_mm:g} мм  ·  шаг у края {spec.hole_mm:g} мм"
            label(.82, bottom+.006, note, ha="center", size=10,
                  color=COPPER if i == 2 else TEAL)
        else:
            label(.05, .023, f"Шаг {spec.bulk_mm:g} мм", size=10, color=TEAL)
    fig.savefig(path, dpi=160)
    plt.close(fig)


def main():
    cases = TypeAdapter(dict[str, MeshSpec]).validate_json(
        Path("examples/meshes.json").read_text(encoding="utf-8"))
    out = Path("runs/meshes")
    out.mkdir(parents=True, exist_ok=True)
    meshes, summary = {}, {}
    for name in ("plate", "plate_hole", "beam"):
        spec = cases[name]
        m = meshes[name] = generate_mesh(spec)
        metrics = mesh_metrics(m)
        summary[name] = dict(spec=spec.model_dump(), **metrics,
                             area_exact_mm2=spec.geometry.area_mm2,
                             edges={k: len(v) for k, v in m.boundaries.items()})
        print(name, metrics)
        length, h = spec.geometry.length_mm, spec.geometry.height_mm
        fig, ax = plt.subplots(figsize=(14, max(2, 14*h/length)))
        draw(ax, m, (-2, length+2, -1, h+1), detail=True)
        fig.savefig(out / f"{name}.svg", bbox_inches="tight", pad_inches=.05)
        plt.close(fig)
    (out / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    overview(cases, meshes, out / "overview.png")


if __name__ == "__main__":
    main()
