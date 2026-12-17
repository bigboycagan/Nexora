from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field

from ..actions import Action, ActionResult, parse_json_actions

IMAGE_PLACEHOLDER = "[older screenshot removed to save context]"


@dataclass
class Observation:
    image_b64: str
    media_type: str  # "image/jpeg" or "image/png"
    width: int
    height: int
    elements_text: str = ""
    note: str = ""

    def text(self) -> str:
        parts = [f"Screenshot {self.width}x{self.height} px. Coordinates you give are in these pixels."]
        if self.note:
            parts.append(self.note)
        if self.elements_text:
            parts.append(self.elements_text)
        return "\n\n".join(parts)

    @property
    def data_url(self) -> str:
        return f"data:{self.media_type};base64,{self.image_b64}"


@dataclass
class Turn:
    text: str = ""
    actions: list[Action] = field(default_factory=list)
    input_tokens: int = 0
    output_tokens: int = 0


class Provider(ABC):
    """One conversation with a model. Keeps its own provider-specific history."""

    def __init__(self, model: str, system_prompt: str, tool_mode: str = "tools",
                 keep_screenshots: int = 2, temperature: float = 0.2):
        self.model = model
        self.system_prompt = system_prompt
        self.tool_mode = tool_mode
        self.keep_screenshots = max(1, keep_screenshots)
        self.temperature = temperature

    @abstractmethod
    def first_step(self, task: str, obs: Observation) -> Turn: ...

    @abstractmethod
    def next_step(self, results: list[ActionResult], obs: Observation, user_note: str = "") -> Turn: ...

    # helpers -------------------------------------------------------------
    @staticmethod
    def actions_from_text(text: str) -> list[Action]:
        return parse_json_actions(text)
