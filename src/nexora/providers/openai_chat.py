"""OpenAI-compatible Chat Completions: Ollama, LM Studio, Gemini, OpenRouter, vLLM, llama.cpp..."""

from __future__ import annotations

from ..actions import TOOLS, Action, ActionResult, json_mode_instructions, parse_args
from .base import IMAGE_PLACEHOLDER, Observation, Provider, Turn


def chat_tools() -> list[dict]:
    return [
        {"type": "function", "function": {"name": t["name"], "description": t["description"],
                                          "parameters": t["parameters"]}}
        for t in TOOLS
    ]


class OpenAIChatProvider(Provider):
    def __init__(self, *, api_key: str | None, base_url: str = "", client=None, **kw):
        super().__init__(**kw)
        if client is None:
            from openai import OpenAI

            # Local servers ignore the key but the SDK requires a non-empty one.
            client = OpenAI(api_key=api_key or "not-needed", base_url=base_url or None, timeout=180)
        self.client = client
        system = self.system_prompt
        if self.tool_mode != "tools":
            system += "\n\n" + json_mode_instructions()
        self.messages: list[dict] = [{"role": "system", "content": system}]

    def _user_message(self, text: str, obs: Observation) -> dict:
        return {
            "role": "user",
            "content": [
                {"type": "text", "text": text},
                {"type": "image_url", "image_url": {"url": obs.data_url}},
            ],
        }

    def _prune_images(self) -> None:
        seen = 0
        for msg in reversed(self.messages):
            if msg.get("role") != "user" or not isinstance(msg.get("content"), list):
                continue
            for i, part in enumerate(msg["content"]):
                if part.get("type") == "image_url":
                    seen += 1
                    if seen > self.keep_screenshots:
                        msg["content"][i] = {"type": "text", "text": IMAGE_PLACEHOLDER}

    def _call(self) -> Turn:
        self._prune_images()
        kwargs: dict = {}
        if self.tool_mode == "tools":
            kwargs["tools"] = chat_tools()
        resp = self.client.chat.completions.create(
            model=self.model, messages=self.messages, temperature=self.temperature, **kwargs
        )
        msg = resp.choices[0].message
        turn = Turn(text=msg.content or "")
        stored: dict = {"role": "assistant", "content": msg.content or ""}
        calls = getattr(msg, "tool_calls", None) or []
        if calls:
            stored["tool_calls"] = []
            for i, c in enumerate(calls):
                call_id = c.id or f"call_{len(self.messages)}_{i}"
                stored["tool_calls"].append(
                    {"id": call_id, "type": "function",
                     "function": {"name": c.function.name, "arguments": c.function.arguments or "{}"}}
                )
                turn.actions.append(Action(c.function.name, parse_args(c.function.arguments), call_id))
        self.messages.append(stored)
        if not turn.actions and turn.text:
            turn.actions = self.actions_from_text(turn.text)
        usage = getattr(resp, "usage", None)
        if usage is not None:
            turn.input_tokens = getattr(usage, "prompt_tokens", 0) or 0
            turn.output_tokens = getattr(usage, "completion_tokens", 0) or 0
        return turn

    def first_step(self, task: str, obs: Observation) -> Turn:
        self.messages.append(self._user_message(f"Task: {task}\n\n{obs.text()}", obs))
        return self._call()

    def next_step(self, results: list[ActionResult], obs: Observation, user_note: str = "") -> Turn:
        text_results = []
        for r in results:
            if r.action.call_id and not r.action.call_id.startswith("json_"):
                self.messages.append({"role": "tool", "tool_call_id": r.action.call_id, "content": r.as_text()})
            else:
                text_results.append(f"{r.action.describe()} -> {r.as_text()}")
        text = "Current screen after your actions."
        if text_results:
            text = "Results:\n" + "\n".join(text_results) + "\n\n" + text
        if user_note:
            text = f"User says: {user_note}\n\n" + text
        self.messages.append(self._user_message(f"{text}\n\n{obs.text()}", obs))
        return self._call()
