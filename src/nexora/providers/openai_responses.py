"""OpenAI Responses API (api.openai.com). Function tools + base64 screenshots, store=False."""

from __future__ import annotations

from ..actions import TOOLS, Action, ActionResult, json_mode_instructions, parse_args
from .base import IMAGE_PLACEHOLDER, Observation, Provider, Turn


def responses_tools() -> list[dict]:
    return [
        {"type": "function", "name": t["name"], "description": t["description"], "parameters": t["parameters"]}
        for t in TOOLS
    ]


class OpenAIResponsesProvider(Provider):
    def __init__(self, *, api_key: str | None, base_url: str = "", client=None, **kw):
        super().__init__(**kw)
        if client is None:
            from openai import OpenAI

            client = OpenAI(api_key=api_key, base_url=base_url or None)
        self.client = client
        self.items: list[dict] = []

    # ------------------------------------------------------------------
    def _user_message(self, text: str, obs: Observation) -> dict:
        return {
            "role": "user",
            "content": [
                {"type": "input_text", "text": text},
                {"type": "input_image", "image_url": obs.data_url, "detail": "high"},
            ],
        }

    def _prune_images(self) -> None:
        seen = 0
        for item in reversed(self.items):
            if item.get("role") != "user" or not isinstance(item.get("content"), list):
                continue
            for i, part in enumerate(item["content"]):
                if part.get("type") == "input_image":
                    seen += 1
                    if seen > self.keep_screenshots:
                        item["content"][i] = {"type": "input_text", "text": IMAGE_PLACEHOLDER}

    def _call(self) -> Turn:
        self._prune_images()
        instructions = self.system_prompt
        kwargs: dict = {}
        if self.tool_mode == "tools":
            kwargs["tools"] = responses_tools()
            kwargs["parallel_tool_calls"] = True
        else:
            instructions += "\n\n" + json_mode_instructions()
        resp = self.client.responses.create(
            model=self.model,
            instructions=instructions,
            input=self.items,
            store=False,
            include=["reasoning.encrypted_content"],
            **kwargs,
        )
        turn = Turn()
        for item in resp.output:
            data = item.model_dump(exclude_none=True) if hasattr(item, "model_dump") else dict(item)
            self.items.append(data)
            if data.get("type") == "function_call":
                turn.actions.append(
                    Action(name=data["name"], args=parse_args(data.get("arguments")), call_id=data["call_id"])
                )
        turn.text = getattr(resp, "output_text", "") or ""
        if not turn.actions and turn.text:
            turn.actions = self.actions_from_text(turn.text)
        usage = getattr(resp, "usage", None)
        if usage is not None:
            turn.input_tokens = getattr(usage, "input_tokens", 0) or 0
            turn.output_tokens = getattr(usage, "output_tokens", 0) or 0
        return turn

    # ------------------------------------------------------------------
    def first_step(self, task: str, obs: Observation) -> Turn:
        self.items.append(self._user_message(f"Task: {task}\n\n{obs.text()}", obs))
        return self._call()

    def next_step(self, results: list[ActionResult], obs: Observation, user_note: str = "") -> Turn:
        text_results = []
        for r in results:
            if r.action.call_id and not r.action.call_id.startswith("json_"):
                self.items.append(
                    {"type": "function_call_output", "call_id": r.action.call_id, "output": r.as_text()}
                )
            else:
                text_results.append(f"{r.action.describe()} -> {r.as_text()}")
        text = "Current screen after your actions."
        if text_results:
            text = "Results:\n" + "\n".join(text_results) + "\n\n" + text
        if user_note:
            text = f"User says: {user_note}\n\n" + text
        self.items.append(self._user_message(f"{text}\n\n{obs.text()}", obs))
        return self._call()
