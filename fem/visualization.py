"""Print-ready plane-stress results, no averaging across element interfaces."""
import matplotlib
matplotlib.use("Agg")
from matplotlib import pyplot as plt, colors, patheffects
from matplotlib.patches import Circle, Rectangle
from matplotlib.collections import LineCollection
from matplotlib.ticker import FuncFormatter
import numpy as np

INK, MUTED, TEAL, RED = "#132f46", "#48647a", "#00796e", "#cc4d26"
NAMES = {"cad": "Плоская деталь STEP", "plate": "Растяжение пластины", "plate_hole": "Пластина с отверстием",
         "beam": "Изгиб консольной балки"}
LABELS = {"sigma_xx": "Продольное напряжение  σₓₓ", "sigma_yy": "Поперечное напряжение  σᵧᵧ",
          "tau_xy": "Касательное напряжение  τₓᵧ", "mises": "Напряжение по Мизесу"}


def num(v):
    return f"{v:.4g}".replace(".", ",")


def frame(ax, s):
    g = s.case.mesh.geometry
    ax.set_aspect("equal")
    ax.set_xlim(-.045*g.length_mm, 1.115*g.length_mm)
    ax.set_ylim(-.065*g.height_mm, 1.065*g.height_mm)
    ax.axis("off")


def outline(ax, s, color=INK, ls="solid"):
    mesh = s.mesh
    xy = mesh.p.T[mesh.facets[:, mesh.boundary_facets()].T]
    ax.add_collection(LineCollection(xy, colors=color, lw=.75, linestyles=ls, zorder=3))


def setup(ax, s):
    frame(ax, s)
    g = s.case.mesh.geometry
    length, h = g.length_mm, g.height_mm
    bending = s.case.name == "beam"
    ax.add_collection(LineCollection(s.mesh.p.T[s.mesh.facets.T], colors="#a9c0cd", lw=.25))
    outline(ax, s)
    if s.case.edges:
        for name, color in ((s.case.edges.fixed, TEAL), (s.case.edges.loaded, RED)):
            facets = s.mesh.facets[:, s.mesh.boundaries[name]]
            ax.add_collection(LineCollection(s.mesh.p.T[facets.T], colors=color, lw=3, zorder=4))
        return
    ax.plot([0, 0], [0, h], color=TEAL, lw=3, zorder=4)
    if not bending and not s.case.clamp_left:
        ax.scatter(0, 0, marker="^", color=TEAL, s=60, zorder=5, clip_on=False)
    if s.case.force_N:
        for y in np.linspace(.08*h, .92*h, 5 if not bending else 3):
            if bending:
                ax.annotate("", (length*1.025, y-.26*h), (length*1.025, y+.075*h),
                            arrowprops=dict(arrowstyle="-|>", color=RED, lw=1.5),
                            annotation_clip=False)
            else:
                ax.annotate("", (1.09*length, y), (length, y),
                            arrowprops=dict(arrowstyle="-|>", color=RED, lw=1.5))


def bar(fig, rect, artist, ticks):
    ax = fig.add_axes(rect)
    cb = fig.colorbar(artist, cax=ax, orientation="horizontal", ticks=ticks)
    cb.outline.set_visible(False)
    ax.xaxis.set_major_formatter(FuncFormatter(lambda x, _: num(x)))
    ax.tick_params(labelsize=9, colors=MUTED, length=2)


def stress(ax, s, key):
    # Duplicate vertices for each element so discontinuities survive plotting.
    xy = s.mesh.p.T[s.mesh.t.T].reshape(-1, 2)
    values = s.fields[key].ravel()
    lo, hi = values.min(), values.max()
    limit = max(abs(lo), abs(hi))
    uniform = hi-lo < max(1e-10, 1e-8*limit)
    if uniform:
        value = float(np.mean(values)) if limit > 1e-10 else 0.
        values = np.full_like(values, value)
        norm = colors.Normalize(value-1, value+1)
        cmap = colors.ListedColormap(["#19847c" if value else "#c6d7e3"])
        ticks = [value]
    elif lo < 0 < hi:
        norm = colors.TwoSlopeNorm(0, vmin=lo, vmax=hi)
        cmap, ticks = "RdBu_r", [lo, 0, hi]
    else:
        norm = colors.Normalize(lo, hi)
        cmap, ticks = "inferno", np.linspace(lo, hi, 4)
    artist = ax.tripcolor(*xy.T, np.arange(values.size).reshape(-1, 3), values,
                          shading="gouraud", cmap=cmap, norm=norm)
    outline(ax, s)
    return artist, ticks


def deformed(ax, s):
    mesh = s.mesh.refined()
    if not np.allclose(mesh.p, s.xy):
        raise ValueError("Порядок узлов визуализации не соответствует P2")
    mag = np.linalg.norm(s.displacement, axis=0)
    g = s.case.mesh.geometry
    scale = .06*g.length_mm / mag.max() if mag.max() else 1.
    p = s.xy + scale*s.displacement
    ax.set_aspect("equal")
    ax.axis("off")
    artist = ax.tripcolor(*p, mesh.t.T, mag, shading="gouraud", cmap="viridis", vmin=0,
                          vmax=mag.max() or 1)
    # One continuous dash pattern per contour, independent of mesh density.
    contours = [] if g.asset else [Rectangle((0, 0), g.length_mm, g.height_mm)]
    if g.asset:
        outline(ax, s, ls="dashed")
    if g.diameter_mm:
        contours.append(Circle((g.length_mm/2, g.height_mm/2), g.diameter_mm/2))
    for contour in contours:
        contour.set(fill=False, edgecolor=INK, linewidth=1, linestyle=(0, (5, 3)), zorder=4)
        contour.set_path_effects([patheffects.withStroke(linewidth=2.4, foreground="white")])
        ax.add_patch(contour)
    ax.add_collection(LineCollection(p.T[mesh.facets[:, mesh.boundary_facets()].T],
                                     colors=INK, lw=.65))
    ax.autoscale_view()
    return artist, np.linspace(0, mag.max(), 4) if mag.max() else [0], scale


def report(s, path):
    c = s.case
    g = c.mesh.geometry
    beam = c.name == "beam"
    fig = plt.figure(figsize=(13, 8.6 if beam else 12), facecolor="white")
    label = fig.text
    label(.05, .947, NAMES[c.name], size=22, weight="bold", color=INK)
    dims = f"{g.length_mm:g} × {g.height_mm:g} × {c.thickness_mm:g} мм"
    if g.diameter_mm:
        dims += f"   /   Ø {g.diameter_mm:g} мм"
    label(.05, .91, f"{dims}      E = {num(c.material.E_MPa/1000)} ГПа      ν = {num(c.material.nu)}"
          f"      F = {c.force_N:g} Н      {s.mesh.nelements} элементов", color=MUTED, size=11)
    for i, key in enumerate(["setup", "displacement", *LABELS]):
        left, top = .05 + .49*(i%2), .855 - .273*(i//2)
        ax = fig.add_axes([left, top-.20, .41, .182])
        rect = [left+.03, top-.218, .35, .009]
        if key == "setup":
            title = "Закрепление и распределённая нагрузка"
            setup(ax, s)
            note = "Слева заделка   ·   Справа сила вниз" if beam else "Слева заделка   ·   Справа сила вправо" if c.clamp_left else (
                "Слева uₓ = 0   ·   В нижней левой вершине uᵧ = 0")
            if c.edges:
                note = "Зелёный — заделка   ·   Красный — сила по " + c.edges.direction.upper()
            label(left, top-.225, note, color=TEAL, size=10)
        elif key == "displacement":
            artist, ticks, scale = deformed(ax, s)
            bar(fig, rect, artist, ticks)
            title = f"Перемещение |u|, мм    ·    форма ×{num(scale)}"
        else:
            frame(ax, s)
            bar(fig, rect, *stress(ax, s, key))
            title = LABELS[key] + ", МПа"
        label(left, top, title, size=12, weight="bold", color=INK)
    note = "Пунктир — исходная форма."
    if beam:
        note += " Пики у заделки зависят от сетки."
    label(.05, .02, "Напряжения в вершинах элементов без межэлементного сглаживания.  " + note,
          size=9.5, color=MUTED)
    fig.savefig(path, dpi=150)
    plt.close(fig)


def hole_detail(s, summary, path):
    g, m = s.case.mesh.geometry, summary["hole"]
    fig = plt.figure(figsize=(10, 5.8), facecolor="white")
    fig.text(.045, .90, "Концентрация напряжений", size=21, weight="bold", color=INK)
    ax = fig.add_axes([.045, .13, .5, .70])
    artist, ticks = stress(ax, s, "sigma_xx")
    x, y = g.length_mm/2, g.height_mm/2
    half = min(1.35*g.diameter_mm, x, y)
    ax.set(xlim=(x-half, x+half), ylim=(y-half, y+half), aspect="equal")
    ax.axis("off")
    ax.scatter([x,x], [y+g.diameter_mm/2, y-g.diameter_mm/2], color="white",
               edgecolor=INK, s=28, zorder=5)
    bar(fig, [.092,.1,.406,.015], artist, ticks)
    for i, (key, value) in enumerate([
        ("Среднее σₓₓ в двух точках", num(m["pole_mean_MPa"])+" МПа"),
        ("Номинальное σ по полному сечению", num(m["nominal_gross_MPa"])+" МПа"),
        ("Коэффициент концентрации Kₜ", num(m["Kt_gross"]) if m["Kt_gross"] else "—")]):
        fig.text(.56, .735-.2*i, key, color=MUTED, size=11)
        fig.text(.56, .66-.2*i, value, color=INK if i < 2 else TEAL, size=21, weight="bold")
    fig.text(.56, .13, f"Отверстие Ø {num(g.diameter_mm)} мм   ·   Шаг {num(s.case.mesh.hole_mm)} мм",
             size=10, color=MUTED)
    fig.text(.56, .08, "Цветовая шкала показывает σₓₓ в МПа", size=10, color=MUTED)
    fig.savefig(path, dpi=150)
    plt.close(fig)
