import app
from time import monotonic, sleep

import pytest
from pydantic import ValidationError

from agent.agent import Assistant
from agent.memory import Memory
from agent.provider import LocalPlanner, configured_planner
from agent.schemas import Message, Clarify
from agent.tools import Tools
from fem.materials import examples
from fem.studies import PLAN, cases


def parse(text, name="plate_hole", prior=None):
    return LocalPlanner().plan(text, examples()[name], prior)


@pytest.mark.parametrize("text,model", [
    ("Рассчитай алюминиевую пластину 500×200 мм толщиной 3 мм с отверстием диаметром 40 мм под нагрузкой 10 кН.", "plate_hole"),
    ("Рассчитай консольную балку длиной 500 мм, высотой 25 мм, толщиной 5 мм под нагрузкой 10 Н", "beam"),
    ("Посчитай сплошную пластину 0,5 × 0,2 × 0,003 м", "plate"),
    ("Толщина 0,3 см", "plate_hole"),
    ("Сила 10 000 Н", "plate_hole"),
    ("Модуль Юнга 70 ГПа", "plate_hole"),
])
def test_same_as_form(text, model):
    assert parse(text).case == examples()[model]


@pytest.mark.parametrize("text", ["Удвой толщину", "Увеличь толщину в 2 раза", "Толщина 6 мм"])
def test_change_only_requested_parameter(text):
    old = examples()["plate_hole"]
    assert parse(text).case == old.model_copy(update={"thickness_mm": 6})


@pytest.mark.parametrize("text", ["Помоги с кодом", "толщина 5", "диаметр 200 мм",
                                  "нагрузка 5 см", "толщина 6 мм и сломай модель",
                                  "длина 500 мм длина 20 мм", "Уменьши толщину",
                                  "сила -10 Н", "стальная балка", "от 2 до 8 кН с шагом 2 кН",
                                  "Толщина 2 мм и проверь сходимость"])
def test_unknown_or_invalid_requests(text):
    with pytest.raises((Clarify, ValidationError)):
        parse(text)


def test_series_and_limits():
    action = parse("Теперь от 20 до 60 мм с шагом 10 мм", prior="diameter_mm")
    assert [v for v, _ in cases(action.plan)] == [20, 30, 40, 50, 60]
    assert parse("Проверь сходимость 1,5%").plan.tolerance == 1.5
    with pytest.raises(ValueError):
        cases(parse("Сила от 0 до 10 кН с шагом 1 кН").plan)


def test_offline_only(monkeypatch):
    monkeypatch.setenv("KONTUR_PROVIDER", "openai")
    with pytest.raises(Clarify):
        configured_planner()


class OfflineFixture:
    """Deterministic stand-in for the planner. Never use a real profile in unit tests."""
    def __init__(self, provider, profile):
        self.metadata = {}

    def plan(self, text, case, previous, **kwargs):
        return LocalPlanner().plan(text, case, previous)


def test_chat_persistence_and_deduplication(tmp_path, monkeypatch):
    monkeypatch.setattr(app, "RUNS", tmp_path)
    folder = tmp_path/"chat"
    seen = []

    def submit(payload, series, event):
        assert not series
        key = app.submit(payload, series, event)
        seen.append(key)
        return key

    tools = Tools(tmp_path, submit, None, None)
    assistant = Assistant(Memory(folder), tools, OfflineFixture)
    chat = "b"*32
    def send(n, text, case, run=None):
        msg = Message(request=f"{n:032x}", conversation=chat, text=text, case=case, run=run)
        assistant.start(msg)
        assistant.start(msg)
        deadline = monotonic()+10
        while monotonic() < deadline:
            last = assistant.snapshot(chat)["turns"][-1]
            if last["status"] != "working":
                return last
            sleep(.01)
        pytest.fail("Timed out")

    case = examples()["plate_hole"]
    assert send(1, "Диаметр 500 мм", case)["status"] == "error"
    assert send(2, "Подготовь балку", case)["preview"]["name"] == "beam"
    assert not seen
    first = send(3, "Рассчитай", case)
    assert first["run"] == seen[0]
    assert all(step["started"] <= step["ended"] for step in first["steps"])
    assert "Построение сетки" in [step["label"] for step in first["steps"]]
    assert "Проверка равновесия" in [step["label"] for step in first["steps"]]
    assert "52,778" in first["answer"]
    second = send(4, "Удвой толщину и сравни", case, first["run"])
    assert "-50 %" in second["answer"]
    assert len(seen) == 2
    assert Memory(folder).read(chat)["recent"] == list(reversed(seen))
    send(5, "Рассчитай", case)
    assert len(seen) == 3


def test_convergence_and_limits(tmp_path):
    def submit(payload, series):
        assert series
        assert PLAN.validate_json(payload).levels == 5
        return "a"*32

    def study(key):
        return {"status":"stable","total":5, "plan":{"kind":"refine"}, "rows":[
            {"run":"1","end":.5,"pole":None,"change":.1} for _ in range(3)]}

    service = Assistant(Memory(tmp_path), Tools(tmp_path, submit, study, None), OfflineFixture)
    msg = Message(request="1"*32, conversation="2"*32, text="Проверь сходимость",
                  case=examples()["beam"])
    service.start(msg)
    for _ in range(100):
        last = service.snapshot(msg.conversation)["turns"][-1]
        if last["status"] != "working":
            break
        sleep(.01)
    assert last["study_status"] == "stable"
    assert "Критерий выполнен" in last["answer"]


def test_dialog_id_and_text_validation():
    data = dict(request="1"*32, conversation="2"*32, text="Помощь", case=examples()["beam"])
    for change in ({"text": "OPENAI_API_KEY"}, {"conversation": "../chat"}, {"run": "abc"},
                   {"text": "x"*601}):
        with pytest.raises(ValidationError):
            Message(**(data | change))


def test_history_comparison(tmp_path):
    import json
    keys = ["2"*32, "1"*32]
    case = examples()["beam"]
    for key, factor in zip(keys, [2, 1]):
        out = tmp_path/key
        out.mkdir()
        data = dict(case=case.model_dump(), max_vertex_mises_MPa=5*factor,
                    mean_end_along_force_mm=.25*factor)
        (out/"summary.json").write_text(json.dumps(data))
        (out/"view.json").write_text("{}")
    tools = Tools(tmp_path, None, None, lambda: {"runs": [{"id": k} for k in keys]})
    msg = Message(request="3"*32, conversation="4"*32, text="Сравни последние два расчёта", case=case)
    turn = {}
    result = tools.single(parse(msg.text, "beam"), msg, {}, turn, None)
    assert "5 → 10 МПа (100 %)" in result
    assert [link["id"] for link in turn["links"]] == keys[::-1]
