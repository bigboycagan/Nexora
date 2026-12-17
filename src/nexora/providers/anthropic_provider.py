"""Anthropic Messages API with Nexora's own tools (screenshots as base64 image blocks)."""

from __future__ import annotations

from ..actions import TOOLS, Action, ActionResult, json_mode_instructions
from .base import IMAGE_PLACEHOLDER, Observation, Provider, Turn


def anthropic_tools() -> list[dict]:
    return [{"name": t["name"], "description": t["description"], "input_schema": t["parameters"]} for t in TOOLS]


class AnthropicProvider(Provider):
    def __init__(self, *, api_key: str | None, base_url: str = "", client=None, max_tokens: int = 2048, **kw):
        super().__init__(**kw)
        if client is None:
            import anthropic

            client = anthropic.Anthropic(api_key=api_key, base_url=base_url or None)
        self.client = client
        self.max_tokens = max_tokens
        self.messages: list[dict] = []

    @staticmethod
    def _image(obs: Observation) -> dict:
        return {"type": "image", "source": {"type": "base64", "media_type": obs.media_type, "data": obs.image_b64}}

    def _prune_images(self) -> None:
        seen = 0
        for msg in reversed(self.messages):
            if msg["role"] != "user" or not isinstance(msg["content"], list):
                continue
            for i, part in enumerate(msg["content"]):
                if part.get("type") == "image":
                    seen += 1
                    if seen > self.keep_screenshots:
                        msg["content"][i] = {"type": "text", "text": IMAGE_PLACEHOLDER}

    def _call(self) -> Turn:
        self._prune_images()
        system = self.system_prompt
        kwargs: dict = {}
        if self.tool_mode == "tools":
            kwargs["tools"] = anthropic_tools()
        else:
            system += "\n\n" + json_mode_instructions()
        resp = self.client.messages.create(
            model=self.model, max_tokens=self.max_tokens, system=system, messages=self.messages, **kwargs
        )
        content = [b.model_dump(exclude_none=True) if hasattr(b, "model_dump") else dict(b) for b in resp.content]
        self.messages.append({"role": "assistant", "content": content})
        turn = Turn()
        texts = []
        for block in content:
            if block.get("type") == "text":
                texts.append(block.get("text", ""))
            elif block.get("type") == "tool_use":
                turn.actions.append(Action(block["name"], dict(block.get("input") or {}), block["id"]))
        turn.text = "\n".join(texts)
        if not turn.actions and turn.text:
            turn.actions = self.actions_from_text(turn.text)
        usage = getattr(resp, "usage", None)
        if usage is not None:
            turn.input_tokens = getattr(usage, "input_tokens", 0) or 0
            turn.output_tokens = getattr(usage, "output_tokens", 0) or 0
        return turn

    def first_step(self, task: str, obs: Observation) -> Turn:
        self.messages.append({"role": "user", "content": [
            {"type": "text", "text": f"Task: {task}\n\n{obs.text()}"}, self._image(obs)]})
        return self._call()

    def next_step(self, results: list[ActionResult], obs: Observation, user_note: str = "") -> Turn:
        content: list[dict] = []
        text_results = []
        for r in results:
            if r.action.call_id and not r.action.call_id.startswith("json_"):
                content.append({"type": "tool_result", "tool_use_id": r.action.call_id,
                                "content": r.as_text(), "is_error": not r.ok})
            else:
                text_results.append(f"{r.action.describe()} -> {r.as_text()}")
        text = "Current screen after your actions."
        if text_results:
            text = "Results:\n" + "\n".join(text_results) + "\n\n" + text
        if user_note:
            text = f"User says: {user_note}\n\n" + text
        content.append({"type": "text", "text": f"{text}\n\n{obs.text()}"})
        content.append(self._image(obs))
        self.messages.append({"role": "user", "content": content})
        return self._call()
