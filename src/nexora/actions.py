"""The action vocabulary the model can use, in one provider-neutral place.

Each tool is described once here; the provider modules translate these
definitions into OpenAI / Anthropic / OpenAI-compatible tool formats.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any

_RISKY = {
    "type": "boolean",
    "description": (
        "true if this action has consequences that are hard to undo: sending a message or email, "
        "posting, deleting, purchasing/paying, submitting a form, changing account or system settings."
    ),
}
_XY = {
    "x": {"type": "integer", "description": "X in screenshot pixels"},
    "y": {"type": "integer", "description": "Y in screenshot pixels"},
}

TOOLS: list[dict[str, Any]] = [
    {
        "name": "click",
        "description": "Click at a point on the screenshot.",
        "parameters": {
            "type": "object",
            "properties": {
                **_XY,
                "button": {"type": "string", "enum": ["left", "right", "middle"]},
                "clicks": {"type": "integer", "description": "1 = single, 2 = double click"},
                "risky": _RISKY,
            },
            "required": ["x", "y"],
        },
    },
    {
        "name": "click_element",
        "description": (
            "Click a UI element by its [id] from the accessibility element list. "
            "Prefer this over click when the target is in the list: it is faster and more precise."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "id": {"type": "integer"},
                "button": {"type": "string", "enum": ["left", "right", "middle"]},
                "clicks": {"type": "integer"},
                "risky": _RISKY,
            },
            "required": ["id"],
        },
    },
    {
        "name": "type_text",
        "description": "Type text at the current keyboard focus. Supports any Unicode (e.g. Turkish characters).",
        "parameters": {
            "type": "object",
            "properties": {
                "text": {"type": "string"},
                "press_enter": {"type": "boolean", "description": "Press Enter after typing"},
                "risky": _RISKY,
            },
            "required": ["text"],
        },
    },
    {
        "name": "press_keys",
        "description": (
            "Press a key or a key combination, e.g. ['enter'], ['ctrl','s'], ['alt','tab'], ['win'], "
            "['ctrl','shift','esc']. Key names follow pyautogui (enter, esc, tab, backspace, delete, up, "
            "down, left, right, home, end, pageup, pagedown, f1..f12, win, ctrl, alt, shift)."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "keys": {"type": "array", "items": {"type": "string"}},
                "risky": _RISKY,
            },
            "required": ["keys"],
        },
    },
    {
        "name": "scroll",
        "description": "Scroll the mouse wheel at a point.",
        "parameters": {
            "type": "object",
            "properties": {
                **_XY,
                "direction": {"type": "string", "enum": ["up", "down", "left", "right"]},
                "amount": {"type": "integer", "description": "Wheel notches, default 5"},
            },
            "required": ["x", "y", "direction"],
        },
    },
    {
        "name": "drag",
        "description": "Drag with the left mouse button from one point to another.",
        "parameters": {
            "type": "object",
            "properties": {
                "x1": {"type": "integer"},
                "y1": {"type": "integer"},
                "x2": {"type": "integer"},
                "y2": {"type": "integer"},
            },
            "required": ["x1", "y1", "x2", "y2"],
        },
    },
    {
        "name": "move_mouse",
        "description": "Move the mouse pointer (e.g. to reveal a hover menu).",
        "parameters": {"type": "object", "properties": {**_XY}, "required": ["x", "y"]},
    },
    {
        "name": "open_app",
        "description": (
            "Open an application, file, folder or URL by name via the Start menu / shell, "
            "e.g. 'notepad', 'Spotify', 'https://example.com'."
        ),
        "parameters": {
            "type": "object",
            "properties": {"name": {"type": "string"}},
            "required": ["name"],
        },
    },
    {
        "name": "wait",
        "description": "Wait for the screen to update (loading, animations).",
        "parameters": {
            "type": "object",
            "properties": {"seconds": {"type": "number", "description": "0.5 - 10"}},
            "required": ["seconds"],
        },
    },
    {
        "name": "ask_user",
        "description": "Ask the user a question when you need information or a decision only they can give.",
        "parameters": {
            "type": "object",
            "properties": {"question": {"type": "string"}},
            "required": ["question"],
        },
    },
    {
        "name": "done",
        "description": "Finish the task. Call this when the task is complete or cannot be completed.",
        "parameters": {
            "type": "object",
            "properties": {
                "summary": {"type": "string", "description": "Short message for the user"},
                "success": {"type": "boolean"},
            },
            "required": ["summary"],
        },
    },
]

TOOL_NAMES = {t["name"] for t in TOOLS}

# Words that make an action risky even if the model forgot to flag it.
_RISKY_WORDS = re.compile(
    r"\b(send|gönder|post|paylaş|delete|sil|remove|kaldır|buy|satın|purchase|pay|öde|order|sipariş|"
    r"submit|onayla|confirm|transfer|format|uninstall|empty recycle)\b",
    re.IGNORECASE,
)


@dataclass
class Action:
    name: str
    args: dict[str, Any] = field(default_factory=dict)
    call_id: str = ""

    def describe(self) -> str:
        a = {k: v for k, v in self.args.items() if k != "risky"}
        return f"{self.name}({', '.join(f'{k}={v!r}' for k, v in a.items())})"

    def is_risky(self, element_label: str = "") -> bool:
        if self.args.get("risky"):
            return True
        if self.name == "press_keys":
            keys = [str(k).lower() for k in self.args.get("keys", [])]
            if "delete" in keys and "shift" in keys:  # permanent delete in Explorer
                return True
        if self.name == "click_element" and element_label and _RISKY_WORDS.search(element_label):
            return True
        return False


@dataclass
class ActionResult:
    action: Action
    ok: bool
    output: str = ""

    def as_text(self) -> str:
        return ("ok" if self.ok else "error") + (f": {self.output}" if self.output else "")


def parse_args(raw: str | dict | None) -> dict[str, Any]:
    if raw is None or raw == "":
        return {}
    if isinstance(raw, dict):
        return raw
    try:
        val = json.loads(raw)
        return val if isinstance(val, dict) else {}
    except json.JSONDecodeError:
        return {}


_JSON_BLOCK = re.compile(r"```(?:json)?\s*(\{.*?\})\s*```", re.DOTALL)


def parse_json_actions(text: str) -> list[Action]:
    """Parse actions from a plain-text reply (for models without tool calling).

    Accepts ```json {"actions": [{"name": "click", "args": {...}}]}``` or a bare JSON object,
    or a single {"name": ..., "args": ...} object.
    """
    candidates = _JSON_BLOCK.findall(text or "")
    if not candidates:
        start, end = (text or "").find("{"), (text or "").rfind("}")
        if start != -1 and end > start:
            candidates = [text[start : end + 1]]
    for cand in candidates:
        try:
            data = json.loads(cand)
        except json.JSONDecodeError:
            continue
        items = data.get("actions") if isinstance(data, dict) and "actions" in data else [data]
        out = []
        for i, item in enumerate(items or []):
            if not isinstance(item, dict):
                continue
            name = item.get("name") or item.get("action") or item.get("tool")
            if name not in TOOL_NAMES:
                continue
            args = item.get("args") or item.get("arguments") or {
                k: v for k, v in item.items() if k not in ("name", "action", "tool")
            }
            out.append(Action(name=name, args=parse_args(args), call_id=f"json_{i}"))
        if out:
            return out
    return []


def json_mode_instructions() -> str:
    lines = [
        "Reply with your reasoning in one short sentence, then a JSON block like:",
        '```json\n{"actions": [{"name": "click", "args": {"x": 100, "y": 200}}]}\n```',
        "Available actions and their args:",
    ]
    for t in TOOLS:
        props = ", ".join(t["parameters"]["properties"].keys())
        lines.append(f"- {t['name']}({props}): {t['description']}")
    return "\n".join(lines)
