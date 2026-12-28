import json
from time import monotonic, sleep
from uuid import uuid4

import pytest

from agent import remote
from agent.agent import Assistant
from agent.context import dialogue, project
from agent.memory import Memory
from agent.schemas import Clarify, Message, Reply
from agent.tools import Tools
from fem.materials import examples, Case
from fem.mesh_view import preview
from fem.solver import solve_case
from fem.verification import summarize


def tool(name, **args):
    call = {"type": "function", "function": {"name": name, "arguments": json.dumps(args)}}
    return {"choices": [{"message": {"tool_calls": [call]}}]}


def message(case, text, **fields):
    return Message(case=case, text=text, conversation="a"*32, request=uuid4().hex, **fields)


def send(service, msg):
    service.start(msg)
    until = monotonic()+5
    while monotonic() < until:
        turn = service.snapshot(msg.conversation)["turns"][-1]
        if turn["status"] != "working":
            return turn
        sleep(.01)
    pytest.fail("No response")


def test_chat_restart_grid_and_manual_edits(imported_case, tmp_path, monkeypatch):
    case, data = imported_case
    sent = []
    responses = [
        {"choices": [{"message": {"content": "Вижу два отверстия."}}]},
        tool("inspect_mesh"),
        tool("build_quality_mesh", density="finer"),
        tool("restore_mesh", version=1),
        tool("restore_mesh", version=40),
        tool("restore_mesh", version=1, force_N=420, solve=True),
    ]

    def fake(body, profile):
        sent.append(body)
        return responses.pop(0)

    monkeypatch.setattr(remote, "request_plan", fake)
    grids = tmp_path/"grids"
    grids.mkdir()
    runs = tmp_path/"interactive"
    builds = []
    solved = []

    def generate(spec):
        builds.append(spec)
        result = preview(spec)
        (grids/("b"*32+".json")).write_text(json.dumps(result))
        return "b"*32, result["metrics"]

    def solve(payload, series, event):
        updated = Case.model_validate_json(payload)
        solved.append(updated)
        folder = runs/("d"*32)
        folder.mkdir(parents=True)
        (folder/"summary.json").write_text(json.dumps(summarize(solve_case(updated))))
        (folder/"view.json").write_text("{}")
        return folder.name

    def restart():
        return Assistant(Memory(tmp_path/"chat"), Tools(runs, solve, None, None, generate))

    first = message(case, "Что видишь?", grid="import")
    assert send(restart(), first)["answer"] == "Вижу два отверстия."
    changed = case.model_copy(update={"force_N": 210.})
    agent = restart()
    question = message(changed, "Посмотри и оцени качество моей сетки", stage="grid", grid="import")
    second = send(agent, question)
    assert second["status"] == "done" and second["history_messages"] == 2
    assert not builds and not solved
    messages = sent[-1]["messages"]
    assert [m["role"] for m in messages] == ["system", "user", "assistant", "user"]
    assert messages[1]["content"] == first.text and messages[2]["content"] == "Вижу два отверстия."
    current = json.loads(messages[-1]["content"])
    assert current["case"]["force_N"] == 210 and current["project"]["stage"] == "grid"
    assert current["project"]["changed_since_last_turn_from"] == {"force_N": 100}
    assert current["project"]["geometry"]["holes"] == 2
    assert current["project"]["mesh_metrics"] == data["metrics"]
    assert case.mesh.geometry.asset not in str(sent) and "source.step" not in str(sent)
    assert agent.memory.chats(case.mesh.geometry.asset) == [{"id": first.conversation, "title": first.text}]
    third = send(agent, message(changed, "А теперь сделай её мельче", grid="import"))
    assert len(builds) == 1 and builds[0].bulk_mm < case.mesh.bulk_mm
    assert third["version"] == 2
    smaller = Case.model_validate(third["preview"])
    fourth = send(restart(), message(smaller, "Верни первую сетку", grid=third["grid"]))
    assert fourth["grid"] == "import" and fourth["preview"] == changed.model_dump()
    assert len(builds) == 1
    assert send(agent, message(changed, "Верни сетку 40", grid="import"))["status"] == "error"
    assert not solved
    last = send(agent, message(smaller, "Верни первую сетку и рассчитай с двойной силой", grid=third["grid"]))
    assert last["status"] == "done" and solved == [changed.model_copy(update={"force_N": 420.})]
    with pytest.raises(ValueError, match="другой детали"):
        agent.start(message(examples()["plate"], "Новый проект"))


def test_solution_invalidated_after_edit(imported_case, tmp_path):
    case, _ = imported_case
    key = "f"*32
    folder = tmp_path/key
    folder.mkdir()
    data = summarize(solve_case(case))
    (folder/"summary.json").write_text(json.dumps(data))
    (folder/"view.json").write_text("{}")
    ctx = project(message(case, "Сравни", run=key), {}, tmp_path)
    assert ctx["solution"]["min_vertex_mises_MPa"] < ctx["solution"]["max_vertex_mises_MPa"]
    assert "case" not in ctx["solution"]
    changed = case.model_copy(update={"force_N": 500.})
    stale = project(message(changed, "Сравни", run=key), {}, tmp_path)
    assert stale["solution"] is None and stale["mesh_metrics"] is None
    data.pop("min_vertex_mises_MPa")
    (folder/"summary.json").write_text(json.dumps(data))
    (folder/"view.json").write_text(json.dumps({"values": {"mises": [3, 2, 8]}}))
    assert project(message(case, "Минимум?", run=key), {}, tmp_path)["solution"]["min_vertex_mises_MPa"] == 2


def test_history_budget_and_legacy_json(tmp_path):
    key = "b"*32
    old = {"id": key, "turns": [{"text": "legacy", "answer": "old", "provider": "api"}]}
    original = tmp_path/(key+".json")
    original.write_text(json.dumps(old))
    store = Memory(tmp_path)
    state = store.read(key)
    state["asset"] = "e"*32
    for i in range(120):
        state["turns"].append(dict(id=str(i), provider="api", asset=state["asset"],
                                   text="Запомни марку" if i == 4 else str(i), answer="да", status="done"))
    messages = dialogue(state)
    assert len(messages) == 12 and messages[-2]["content"] == "118"
    assert "Запомни" in str(state["summary"]) and "legacy" not in str(state["summary"])
    assert len(state["summary"]) <= 8
    store.save(state)
    assert Memory(tmp_path).read(key) == state
    assert json.loads(original.read_text()) == old


def test_read_only_mesh_and_plain_reply(monkeypatch):
    planner = remote.RemotePlanner()
    case = examples()["beam"]
    monkeypatch.setattr(remote, "request_plan", lambda *args: tool("build_quality_mesh"))
    with pytest.raises(Clarify, match="неподходящее"):
        planner.plan("Оцени качество моей сетки", case)
    assert isinstance(remote.decode({"choices": [{"message": {"content": "Готово"}}]}, case), Reply)
    with pytest.raises(Clarify, match="лимит"):
        remote.decode({"choices": [{"finish_reason": "length", "message": {"content": "..."}}]}, case)
