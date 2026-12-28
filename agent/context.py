"""Bounded model context. Grid and result data come from validated local artifacts."""
import json
import re

from fem import cad
from fem.meshing import MeshSpec
from .schemas import Clarify

RECENT = 6
HISTORY_CHARS = 6000


def short(value, size):
    text = " ".join(value.split())
    return text if len(text) <= size else text[:size-1] + "…"


def dialogue(state):
    """Summarize by extracting short excerpts, without another billable model call."""
    asset = state.get("asset")
    turns = [t for t in state["turns"][:-1]
             if t.get("provider") == "api" and t.get("asset") == asset
             and t.get("status") != "working" and t.get("answer")]
    recent, budget = [], HISTORY_CHARS
    for t in reversed(turns[-RECENT:]):
        question = t["text"]
        answer = short(t["answer"], 900)
        if len(question) + len(answer) > budget:
            break
        budget -= len(question) + len(answer)
        recent.append((question, answer))
    old = turns[:len(turns)-len(recent)]
    # Retain the original goal, explicit preferences and the most recent milestones.
    important = [t for t in old if re.search("запомни|всегда|никогда|предпочитаю|важно", t["text"], re.I)]
    selected = {t["id"] for t in old[:1] + important[-3:] + old[-4:]}
    state["summary"] = [
        dict(request=short(t["text"], 130), action=t.get("tool"), status=t["status"],
             answer=short(t["answer"], 95)) for t in old if t["id"] in selected]
    return [{"role": role, "content": text} for q, a in reversed(recent)
            for role, text in (("user", q), ("assistant", a))]


def result_data(runs, key, case):
    if not key:
        return None
    folder = runs/key
    try:
        data = json.loads((folder/"summary.json").read_text())
        if data["case"] != case.model_dump() or not (folder/"view.json").is_file():
            return None
        if "min_vertex_mises_MPa" not in data:
            # Older summaries have only the maximum. Use saved local vertex samples.
            fields = json.loads((folder/"view.json").read_text()).get("values", {})
            if fields.get("mises"):
                data["min_vertex_mises_MPa"] = min(fields["mises"])
        return data
    except (OSError, KeyError, ValueError):
        return None


def grid_metrics(runs, source, case, imported=None):
    if not source:
        return None
    try:
        if source.startswith("run:"):
            data = json.loads((runs/source[4:]/"summary.json").read_text())
            spec, metrics = data["case"]["mesh"], data["mesh"]
        else:
            if source == "import":
                data = imported or json.loads((cad.directory(case.mesh.geometry.asset)/"preview.json").read_text())
            else:
                data = json.loads((runs.parent/"grids"/(source+".json")).read_text())
            spec, metrics = data["spec"], data["metrics"]
        if spec == case.mesh.model_dump():
            return metrics
    except (OSError, ValueError, KeyError):
        pass
    raise Clarify("Сетка не соответствует открытой детали или шагу. Откройте её заново.")


def shape(data, case):
    edges, groups, m = data["edges"], data["groups"], data["metrics"]
    # Euler characteristic of the connected planar triangulation, V-E+F = 1-h.
    boundary = sum(len(points)//2 for points in groups.values())
    holes = 1 - m["nodes"] + (m["triangles"] + boundary)//2
    ids = list(dict.fromkeys([case.edges.fixed, case.edges.loaded, *edges]))[:12]
    return dict(area_mm2=case.mesh.geometry.area_mm2, holes=holes, edge_count=len(edges),
                edge_centres_mm={k: edges[k] for k in ids})


def remember_mesh(state, source, case, metrics):
    versions = state.setdefault("meshes", [])
    for i, item in enumerate(versions, 1):
        if item["spec"] == case.mesh.model_dump():
            item["source"] = source
            return i
    versions.append(dict(source=source, spec=case.mesh.model_dump(), triangles=metrics["triangles"],
                         min_quality=metrics["min_quality"]))
    return len(versions)


def project(msg, state, runs):
    case = msg.case
    asset = case.mesh.geometry.asset
    result = result_data(runs, msg.run, case)
    current = dict(stage=msg.stage, mesh_metrics=None, solution=None)
    if msg.field and msg.stage == "view":
        current["displayed_field"] = msg.field
    if len(state.get("turns", [])) >= 2:
        last = state["turns"][-2]
        before = last.get("input_case")
        if last.get("status") == "done" and last.get("tool") in (
                "solve_case", "preview_case", "restore_mesh", "build_quality_mesh"):
            before = last["action"]["case"]
        if before and last.get("asset") == asset:
            after = case.model_dump()
            changed = {k: before[k] for k in ("force_N", "thickness_mm", "material", "edges")
                       if k in before and before[k] != after.get(k)}
            if before["mesh"]["bulk_mm"] != case.mesh.bulk_mm:
                changed["bulk_mm"] = before["mesh"]["bulk_mm"]
            if changed:
                current["changed_since_last_turn_from"] = changed
    if result:
        current["solution"] = {k: v for k, v in result.items() if k not in ("case", "mesh", "created")}
    elif msg.run or state.get("recent"):
        current["solution_status"] = "Нет актуального результата. Прежние значения относятся к истории."
    if asset:
        data = json.loads((cad.directory(asset)/"preview.json").read_text())
        current["geometry"] = shape(data, case)
        if not state.get("meshes"):
            initial = case.model_copy(update={"mesh": MeshSpec.model_validate(data["spec"])})
            remember_mesh(state, "import", initial, data["metrics"])
        source = "run:"+msg.run if result else msg.grid
        metrics = result["mesh"] if result else grid_metrics(runs, source, case, data)
        if metrics:
            current["mesh_metrics"] = metrics
            current["mesh_version"] = remember_mesh(state, source, case, metrics)
        versions = state.get("meshes", [])
        current["saved_meshes"] = [
            dict(version=i, step_mm=v["spec"]["bulk_mm"], triangles=v["triangles"], min_quality=v["min_quality"])
            for i, v in enumerate(versions, 1) if i == 1 or i > len(versions)-8 or i == current.get("mesh_version")]
    if state.get("summary"):
        current["older_dialogue"] = state["summary"]
    return current
