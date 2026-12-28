"""Provider contract tests. No live account, network or API quota required."""
from io import BytesIO
import json
from time import monotonic, sleep
from urllib.error import HTTPError

import pytest
from pydantic import ValidationError

from agent import remote as api, connections as config
from agent.agent import Assistant
from agent.memory import Memory
from agent.provider import configured_planner
from agent.schemas import Clarify, Message
from agent.tools import Tools
from fem.materials import examples
from fem.studies import cases


@pytest.fixture(autouse=True)
def isolated(monkeypatch, tmp_path):
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    monkeypatch.setattr(config, "ENV_FILE", tmp_path/".env")
    monkeypatch.setattr(api, "build_opener", lambda *args: pytest.fail("Unexpected HTTP request"))


def response(tool, **args):
    call = {"type": "function", "function": {"name": tool, "arguments": json.dumps(args)}}
    return {"model": "test/model:free", "usage": {"total_tokens": 124},
            "choices": [{"message": {"tool_calls": [call]}, "finish_reason": "tool_calls"}]}


def test_api_only_and_config_reload(monkeypatch):
    case = examples()["beam"]
    msg = Message(request="1"*32, conversation="2"*32, text="Покажи параметры", case=case)
    assert msg.provider == "api" and isinstance(configured_planner(msg.provider), api.RemotePlanner)
    with pytest.raises(ValidationError):
        Message.model_validate(msg.model_dump() | {"provider": "local"})
    with pytest.raises(Clarify, match="API-ключ"):
        api.RemotePlanner().plan(msg.text, case)
    config.ENV_FILE.write_text("# test\nOPENROUTER_API_KEY='sk-or-test-local'\n")
    assert config.connection()[2] == "sk-or-test-local"
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-test-env")
    assert config.connection()[2] == "sk-or-test-env"
    with pytest.raises(ValidationError):
        Message.model_validate(msg.model_dump() | {"provider": "paid"})
    with pytest.raises(ValidationError):
        Message.model_validate(msg.model_dump() | {"text": "OPENROUTER_API_KEY=private"})


def test_fresh_profile_requires_explicit_destination():
    current = config.public_config()["profiles"][0]
    assert current["url"] == current["model"] == ""
    assert not current["configured"]
    config.save_profile(profile(id=current["id"]))
    assert config.connection()[0] == "https://api.example.org/v1/chat/completions"


def test_legacy_chat(tmp_path, monkeypatch):
    secret = "sk-or-fake-test"
    monkeypatch.setenv("OPENROUTER_API_KEY", secret)
    sent = []

    class Fake:
        def open(self, req, timeout):
            sent.append(req)
            assert req.full_url == "https://openrouter.ai/api/v1/chat/completions"
            assert req.get_header("Authorization") == "Bearer "+secret
            assert 0 < timeout <= 60
            data = json.loads(req.data)
            assert data["model"] == "openrouter/free" and "models" not in data
            assert secret not in req.data.decode()
            assert set(json.loads(data["messages"][-1]["content"])) == {"text", "case", "previous", "project"}
            assert {t["function"]["name"] for t in data["tools"]} == set(api.FUNCTIONS)
            return BytesIO(json.dumps(response("preview_case", model="beam", force_N=15)).encode())

    monkeypatch.setattr(api, "build_opener", lambda *args: Fake())
    service = Assistant(Memory(tmp_path), Tools(tmp_path, None, None, None))
    msg = Message(request="1"*32, conversation="2"*32, case=examples()["plate"],
                  provider="api", text="Хочу увидеть схему балки с силой 15 Н")
    service.start(msg)
    service.start(msg)
    deadline = monotonic()+5
    while monotonic() < deadline:
        snapshot = service.snapshot(msg.conversation)
        turn = snapshot["turns"][-1]
        if turn["status"] != "working":
            break
        sleep(.01)
    assert turn["status"] == "done"
    assert turn["preview"] == examples()["beam"].model_dump() | {"force_N": 15}
    assert turn["model"] == "test/model:free" and turn["tokens"] == 124
    assert secret not in json.dumps(snapshot)
    assert len(sent) == 1


def test_usage_reports_only_known_counts():
    assert api.token_usage({"prompt_tokens": 108, "completion_tokens": 16}) == {
        "input_tokens": 108, "output_tokens": 16, "tokens": 124}
    assert api.token_usage({"input_tokens": 99, "output_tokens": 0, "total_tokens": 102}) == {
        "input_tokens": 99, "output_tokens": 0, "tokens": 102}
    assert api.token_usage({"prompt_tokens": True, "completion_tokens": -1, "total_tokens": "1"}) == {}
    assert api.token_usage(None) == {}


def test_usage_survives_invalid_tool_call(monkeypatch):
    monkeypatch.setattr(api, "request_plan", lambda *args: {"choices": [], "usage": {"total_tokens": 90}})
    planner = api.RemotePlanner()
    with pytest.raises(Clarify):
        planner.plan("Параметры", examples()["plate"])
    assert planner.metadata["tokens"] == 90


def test_actions():
    case = examples()["plate_hole"]
    solve = api.decode(response("solve_case", thickness_mm=6, compare=True), case)
    assert solve.compare and solve.case == case.model_copy(update={"thickness_mm": 6})
    assert solve.parameter == "thickness_mm"
    plan = api.decode(response("run_sweep", parameter="diameter_mm", start=20, stop=60, step=10), case)
    assert len(cases(plan.plan)) == 5
    refine = api.decode(response("check_convergence", tolerance=1.5), case)
    assert refine.plan.tolerance == 1.5 and refine.plan.levels == 5


@pytest.mark.parametrize("data", [
    {}, {"choices": [{"message": {"content": "   "}}]},
    response("run_python"), response("get_result", path="file"),
    response("solve_case", thickness_mm=True), response("solve_case", diameter_mm=500),
    response("preview_case", mesh={}), response("check_convergence", levels=8),
    response("clarify", reason="units"),
    {"choices": [{"message": {"tool_calls": [{}, {}]}}]},
])
def test_reject_invalid(data):
    with pytest.raises(ValueError):
        api.decode(data, examples()["plate_hole"])


@pytest.mark.parametrize("err, match", [
    (401, "ключ"), (429, "лимит"), (503, "503"), (None, "соединения"),
])
def test_failure_sanitized(monkeypatch, err, match):
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-fake-test")

    class Fake:
        def open(self, req, timeout):
            if err:
                raise HTTPError(req.full_url, err, "private data", {}, None)
            raise TimeoutError("private data")

    monkeypatch.setattr(api, "build_opener", lambda *args: Fake())
    with pytest.raises(Clarify, match=match) as caught:
        api.request_plan({})
    assert "private" not in str(caught.value)


def profile(secret="key-example-test", **updates):
    values = dict(id="", name="Test", url="https://api.example.org/v1", model="example", key=secret)
    return json.dumps(values | updates).encode()


def test_settings_save_and_replace():
    config.ENV_FILE.write_text("# сохраняем\nOTHER=123\nOPENROUTER_API_KEY=sk-or-legacy\n")
    config.save_profile(profile())
    assert config.connection() == ("https://api.example.org/v1/chat/completions", "example", "key-example-test")
    assert config.ENV_FILE.stat().st_mode & 0o077 == 0
    assert config.connection("default")[2] == "sk-or-legacy"
    pid = config.public_config()["active"]
    config.save_profile(profile("key-replacement-test", id=pid))
    assert "OTHER=123" in config.ENV_FILE.read_text()
    assert "key-example-test" not in config.ENV_FILE.read_text()
    assert "key-replacement-test" not in str(config.public_config())
    for payload in [b'{}', profile("bad"), profile("sk-or-x\nOTHER=1"), b'invalid',
                    profile("", id=pid, url="https://new.example.org")]:
        with pytest.raises(ValueError):
            config.save_profile(payload)
        assert config.connection()[2] == "key-replacement-test"


@pytest.mark.parametrize("address", ["http://example.org", "https://user:pw@example.org", "file:///tmp",
                                     "https://example.org?token=123", "https://example.org/#abc"])
def test_invalid_connection(address):
    with pytest.raises(ValueError):
        config.save_profile(profile(url=address))


def test_custom_model_and_address(monkeypatch):
    config.save_profile(profile("no-required-prefix", model="model/v3", url="https://test.example.org/chat/completions"))
    saved = config.public_config()["active"]
    config.save_profile(profile("different-secret", name="Other", url="http://localhost:9000/v1"))

    class Fake:
        def open(self, req, timeout):
            assert req.full_url == "https://test.example.org/chat/completions"
            assert req.get_header("Authorization") == "Bearer no-required-prefix"
            assert json.loads(req.data)["model"] == "model/v3"
            return BytesIO(json.dumps(response("get_current_model")).encode())

    monkeypatch.setattr(api, "build_opener", lambda *args: Fake())
    result = configured_planner("api", saved).plan("Параметры", examples()["plate"])
    assert result.tool == "get_current_model"


def test_local_settings_http_no_key_in_response():
    from types import SimpleNamespace
    from app import Handler

    host = "127.0.0.1:8510"
    secret = "sk-or-example-local"
    payload = profile(secret)

    def send(method, path, origin):
        status = []
        handler = object.__new__(Handler)
        handler.server = SimpleNamespace(server_port=8510)
        handler.path = path
        from email.message import Message as Headers
        handler.headers = Headers()
        for k, v in {"Origin": origin, "Host": host, "X-Diploma": "settings",
                     "Content-Type": "application/json", "Content-Length": str(len(payload))}.items():
            handler.headers[k] = v
        handler.rfile = BytesIO(payload)
        handler.send_error = status.append
        handler.reply = lambda data, code=200: status.extend([code, data])
        method(handler)
        assert secret not in str(status)
        return status

    assert send(Handler.do_POST, "/settings/key", "https://example.org") == [403]
    assert not config.ENV_FILE.exists()
    assert send(Handler.do_POST, "/settings/key", "http://"+host) == [200, config.public_config()]
    assert send(Handler.do_GET, "/agent/config", "http://"+host) == [200, config.public_config()]
    assert config.connection()[2] == secret
