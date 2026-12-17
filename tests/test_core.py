from types import SimpleNamespace as NS

import pytest
from PIL import Image

from nexora.actions import Action, parse_json_actions
from nexora.agent import Agent
from nexora.config import Settings
from nexora.executor import Executor, normalize_key
from nexora.providers.anthropic_provider import AnthropicProvider
from nexora.providers.base import IMAGE_PLACEHOLDER, Observation, Turn
from nexora.providers.openai_chat import OpenAIChatProvider
from nexora.providers.openai_responses import OpenAIResponsesProvider
from nexora.screen import Frame, fit_scale
from nexora.uia import Element


# ---------------------------------------------------------------- helpers
class FakeCapturer:
    def __init__(self, w=1000, h=500, scale=0.5, left=0, top=0):
        self.args = (w, h, scale, left, top)
        self.grabs = 0

    def grab(self):
        self.grabs += 1
        w, h, scale, left, top = self.args
        return Frame(Image.new("RGB", (w, h), "white"), left, top, scale)


class ScriptedProvider:
    def __init__(self, turns):
        self.turns = list(turns)
        self.results_seen = []

    def first_step(self, task, obs):
        return self.turns.pop(0)

    def next_step(self, results, obs, user_note=""):
        self.results_seen.append(results)
        return self.turns.pop(0)


def obs():
    return Observation("AAAA", "image/jpeg", 100, 50, elements_text="[1] Button 'OK' @(10,10)")


def settings(**kw):
    s = Settings(provider="ollama", use_accessibility=False, action_delay=0)
    for k, v in kw.items():
        setattr(s, k, v)
    return s


# ---------------------------------------------------------------- parsing
def test_parse_json_block():
    text = 'Clicking OK.\n```json\n{"actions": [{"name": "click", "args": {"x": 5, "y": 6}}, ' \
           '{"name": "type_text", "args": {"text": "merhaba ğüşıöç"}}]}\n```'
    acts = parse_json_actions(text)
    assert [a.name for a in acts] == ["click", "type_text"]
    assert acts[1].args["text"] == "merhaba ğüşıöç"


def test_parse_bare_and_flat_objects():
    assert parse_json_actions('{"name": "done", "args": {"summary": "ok"}}')[0].name == "done"
    assert parse_json_actions('{"action": "wait", "seconds": 2}')[0].args == {"seconds": 2}
    assert parse_json_actions("no json here") == []
    assert parse_json_actions('{"name": "rm_rf", "args": {}}') == []


def test_risky_detection():
    assert Action("click", {"x": 1, "y": 1, "risky": True}).is_risky()
    assert not Action("click", {"x": 1, "y": 1}).is_risky()
    assert Action("click_element", {"id": 3}).is_risky("Button Send")
    assert Action("click_element", {"id": 3}).is_risky("Button Gönder")
    assert not Action("click_element", {"id": 3}).is_risky("Button Open")
    assert Action("press_keys", {"keys": ["shift", "delete"]}).is_risky()


# ---------------------------------------------------------------- screen
def test_frame_mapping_roundtrip():
    f = Frame(Image.new("RGB", (1366, 768)), left=1920, top=0, scale=1366 / 2560)
    sx, sy = f.to_screen(683, 384)
    assert (sx, sy) == (1920 + 1280, 720)
    assert f.to_model(sx, sy) == (683, 384)
    # clamps out-of-range points
    assert f.to_screen(-50, 99999)[1] == round(767 / f.scale)


def test_fit_scale():
    assert fit_scale(1280, 720, 1366) == 1.0
    assert fit_scale(3840, 2160, 1920) == 0.5


def test_normalize_key():
    assert normalize_key("Return") == "enter"
    assert normalize_key("Windows") == "win"
    assert normalize_key("Page Down") == "pagedown"


# ---------------------------------------------------------------- agent loop
def test_agent_runs_until_done():
    turns = [
        Turn("Open the box", [Action("click", {"x": 10, "y": 20}, "c1"),
                              Action("type_text", {"text": "hi"}, "c2")]),
        Turn("", [Action("done", {"summary": "Bitti", "success": True}, "c3")]),
    ]
    prov = ScriptedProvider(turns)
    logs = []
    agent = Agent(settings(), Executor(dry_run=True), FakeCapturer(), confirm=lambda *a: True,
                  on_log=logs.append, provider=prov)
    out = agent.run("say hi")
    assert out.success and out.summary == "Bitti"
    assert out.actions == ["click(x=10, y=20)", "type_text(text='hi')"]
    assert [r.ok for r in prov.results_seen[0]] == [True, True]


def test_declined_risky_action_skips_rest_of_batch():
    turns = [
        Turn("", [Action("click", {"x": 1, "y": 1, "risky": True}, "a"), Action("wait", {"seconds": 1}, "b")]),
        Turn("", [Action("done", {"summary": "user said no", "success": False}, "c")]),
    ]
    prov = ScriptedProvider(turns)
    asked = []
    agent = Agent(settings(), Executor(dry_run=True), FakeCapturer(),
                  confirm=lambda d, m, s: asked.append(d) or False, on_log=lambda t: None, provider=prov)
    out = agent.run("send it")
    assert asked == ["click(x=1, y=1)"]
    first = prov.results_seen[0]
    assert not first[0].ok and "declined" in first[0].output
    assert not first[1].ok and first[1].output.startswith("skipped")
    assert not out.success


def test_click_element_uses_accessibility_center():
    clicked = []

    class Ex(Executor):
        def _click_at(self, sx, sy, button="left", clicks=1):
            clicked.append((sx, sy))

    els = [Element(1, "Button", "OK", 100, 100, 200, 140)]
    turns = [Turn("", [Action("click_element", {"id": 1}, "a")]),
             Turn("", [Action("done", {"summary": "ok"}, "b")])]
    agent = Agent(settings(use_accessibility=True), Ex(dry_run=True), FakeCapturer(), confirm=lambda *a: True,
                  on_log=lambda t: None, provider=ScriptedProvider(turns), elements_fn=lambda n: ("Win", els))
    assert agent.run("press ok").success
    assert clicked == [(150, 120)]


def test_max_steps_and_idle_turns():
    turns = [Turn("thinking", [])] * 3
    agent = Agent(settings(), Executor(dry_run=True), FakeCapturer(), confirm=lambda *a: True,
                  on_log=lambda t: None, provider=ScriptedProvider(turns))
    out = agent.run("x")
    assert not out.success and out.steps == 3

    loop = [Turn("", [Action("wait", {"seconds": 0.2}, f"w{i}")]) for i in range(10)]
    agent = Agent(settings(max_steps=4), Executor(dry_run=True), FakeCapturer(), confirm=lambda *a: True,
                  on_log=lambda t: None, provider=ScriptedProvider(loop))
    out = agent.run("x")
    assert out.steps == 4 and "4 steps" in out.summary


def test_stop_request():
    class StoppingProvider(ScriptedProvider):
        def next_step(self, results, obs, user_note=""):
            agent.stop()
            return super().next_step(results, obs, user_note)

    turns = [Turn("", [Action("wait", {"seconds": 0.2}, "a")]), Turn("", [Action("wait", {"seconds": 0.2}, "b")])]
    agent = Agent(settings(), Executor(dry_run=True), FakeCapturer(), confirm=lambda *a: True,
                  on_log=lambda t: None, provider=StoppingProvider(turns))
    assert agent.run("x").summary == "Stopped by user."


# ---------------------------------------------------------------- providers
class FakeChatClient:
    def __init__(self, replies):
        self.replies = list(replies)
        self.calls = []
        self.chat = NS(completions=NS(create=self._create))

    def _create(self, **kw):
        import copy

        self.calls.append(copy.deepcopy(kw))
        return self.replies.pop(0)


def chat_reply(content="", calls=()):
    tcs = [NS(id=i, function=NS(name=n, arguments=a)) for i, n, a in calls]
    return NS(choices=[NS(message=NS(content=content, tool_calls=tcs or None))],
              usage=NS(prompt_tokens=10, completion_tokens=2))


def test_openai_chat_provider_tool_flow_and_pruning():
    client = FakeChatClient([
        chat_reply(calls=[("t1", "click", '{"x": 3, "y": 4}')]),
        chat_reply(calls=[("t2", "wait", '{"seconds": 1}')]),
        chat_reply(content='```json\n{"actions":[{"name":"done","args":{"summary":"ok"}}]}\n```'),
    ])
    p = OpenAIChatProvider(api_key=None, client=client, model="m", system_prompt="sys", keep_screenshots=1)
    t = p.first_step("task", obs())
    assert t.actions[0].name == "click" and t.actions[0].args == {"x": 3, "y": 4}
    from nexora.actions import ActionResult

    t = p.next_step([ActionResult(t.actions[0], True, "clicked")], obs())
    tool_msgs = [m for m in client.calls[1]["messages"] if m["role"] == "tool"]
    assert tool_msgs == [{"role": "tool", "tool_call_id": "t1", "content": "ok: clicked"}]
    t = p.next_step([ActionResult(t.actions[0], True)], obs(), user_note="hurry")
    assert t.actions[0].name == "done"  # parsed from text fallback
    last = client.calls[2]["messages"]
    images = [part for m in last if isinstance(m.get("content"), list) for part in m["content"]
              if part["type"] == "image_url"]
    assert len(images) == 1
    assert any(part.get("text") == IMAGE_PLACEHOLDER for m in last if isinstance(m.get("content"), list)
               for part in m["content"])
    assert "User says: hurry" in last[-1]["content"][0]["text"]
    assert "tools" in client.calls[0]


def test_openai_chat_json_mode_has_no_tools():
    client = FakeChatClient([chat_reply(content='{"name": "done", "args": {"summary": "x"}}')])
    p = OpenAIChatProvider(api_key=None, client=client, model="m", system_prompt="sys", tool_mode="json")
    assert p.first_step("t", obs()).actions[0].name == "done"
    assert "tools" not in client.calls[0]
    assert "JSON block" in client.calls[0]["messages"][0]["content"]


class Block(dict):
    def model_dump(self, exclude_none=True):
        return dict(self)


def test_anthropic_provider_tool_results():
    import copy

    calls = []
    replies = [
        NS(content=[Block(type="text", text="clicking"),
                    Block(type="tool_use", id="tu1", name="click", input={"x": 1, "y": 2})],
           usage=NS(input_tokens=5, output_tokens=1)),
        NS(content=[Block(type="tool_use", id="tu2", name="done", input={"summary": "ok"})], usage=None),
    ]

    def create(**kw):
        calls.append(copy.deepcopy(kw))
        return replies.pop(0)

    p = AnthropicProvider(api_key=None, client=NS(messages=NS(create=create)), model="claude", system_prompt="s")
    t = p.first_step("task", obs())
    assert t.text == "clicking" and t.actions[0].call_id == "tu1"
    from nexora.actions import ActionResult

    t = p.next_step([ActionResult(t.actions[0], False, "boom")], obs())
    user = calls[1]["messages"][-1]["content"]
    assert user[0] == {"type": "tool_result", "tool_use_id": "tu1", "content": "error: boom", "is_error": True}
    assert user[-1]["type"] == "image"
    assert calls[0]["tools"][0]["input_schema"]["type"] == "object"


class Item(dict):
    def __getattr__(self, k):
        return self[k]

    def model_dump(self, exclude_none=True):
        return dict(self)


def test_openai_responses_provider():
    import copy

    calls = []
    replies = [
        NS(output=[Item(type="reasoning", id="r1", encrypted_content="xx", summary=[]),
                   Item(type="function_call", call_id="fc1", name="press_keys", arguments='{"keys":["win"]}')],
           output_text="", usage=NS(input_tokens=7, output_tokens=3)),
        NS(output=[Item(type="message", role="assistant", content=[])], output_text="All done", usage=None),
    ]

    def create(**kw):
        calls.append(copy.deepcopy(kw))
        return replies.pop(0)

    p = OpenAIResponsesProvider(api_key=None, client=NS(responses=NS(create=create)), model="gpt",
                                system_prompt="s")
    t = p.first_step("open start", obs())
    assert t.actions[0].args == {"keys": ["win"]} and t.input_tokens == 7
    from nexora.actions import ActionResult

    t = p.next_step([ActionResult(t.actions[0], True, "pressed win")], obs())
    inp = calls[1]["input"]
    assert inp[1]["type"] == "reasoning"
    assert {"type": "function_call_output", "call_id": "fc1", "output": "ok: pressed win"} in inp
    assert inp[-1]["content"][1]["type"] == "input_image"
    assert calls[0]["store"] is False and calls[0]["tools"][0]["type"] == "function"
    assert t.actions == [] and t.text == "All done"


# ---------------------------------------------------------------- config
def test_settings_roundtrip(tmp_path, monkeypatch):
    path = tmp_path / "config.toml"
    s = Settings(provider="anthropic", model="x", approval="ask")
    s.save(path)
    s2 = Settings.load(path)
    assert (s2.provider, s2.model, s2.approval, s2.effective_base_url) == ("anthropic", "x", "ask", "")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")
    assert s2.api_key() == "sk-test"
    with pytest.raises(ValueError):
        _ = Settings(provider="nope").kind


def test_presets_have_models():
    from nexora.config import PRESETS

    for name, p in PRESETS.items():
        assert p["kind"] in ("openai_responses", "openai_chat", "anthropic"), name


# ---------------------------------------------------------------- voice endpointing & pointer guard
def test_endpoint_detector():
    from nexora.voice import EndpointDetector

    d = EndpointDetector(silence=1.0, max_wait=5.0)
    t = 0.0
    for _ in range(10):  # room noise
        assert not d.feed(0.005, t)
        t += 0.05
    for _ in range(20):  # speech
        assert not d.feed(0.3, t)
        t += 0.05
    stopped = None
    for _ in range(40):  # silence
        if d.feed(0.005, t):
            stopped = t
            break
        t += 0.05
    # last speech at t=1.45, so it should stop ~1.0 s later
    assert d.heard and stopped is not None and 2.4 <= stopped <= 2.55

    quiet = EndpointDetector(max_wait=2.0)
    assert not quiet.feed(0.0, 0.0)
    assert quiet.feed(0.0, 2.1) and not quiet.heard


def test_executor_calls_pointer_guard_before_clicking():
    seen = []
    ex = Executor(dry_run=True, before_pointer=lambda x, y: seen.append((x, y)))
    f = Frame(Image.new("RGB", (100, 100)), 0, 0, 0.5)
    ex.run(Action("click", {"x": 10, "y": 20}), f, {})
    ex.run(Action("drag", {"x1": 1, "y1": 1, "x2": 5, "y2": 5}), f, {})
    ex.run(Action("type_text", {"text": "x"}), f, {})
    assert seen == [(20, 40), (2, 2), (10, 10)]


def test_transcriber_caches_model_and_falls_back_to_cpu(monkeypatch):
    import sys
    import types

    import nexora.voice as voice

    created = []

    class FakeModel:
        def __init__(self, name, device, compute_type):
            created.append(device)
            self.device = device

        def transcribe(self, audio, language=None, vad_filter=True):
            if self.device == "cuda":
                raise RuntimeError("cublas64_12.dll is not found")
            return [types.SimpleNamespace(text=" merhaba ")], None

    monkeypatch.setitem(sys.modules, "faster_whisper", types.SimpleNamespace(WhisperModel=FakeModel))
    monkeypatch.setattr(voice, "_MODELS", {})
    tr = voice.Transcriber("local", "small", "tr")
    assert tr.transcribe(b"") == "merhaba"
    assert voice.Transcriber("local", "small", "tr").transcribe(b"") == "merhaba"
    assert created == ["cuda", "cpu"]  # GPU tried once, CPU loaded once, then reused
