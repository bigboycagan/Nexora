"""The observe -> think -> act loop."""

from __future__ import annotations

import queue
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Protocol

from .actions import Action, ActionResult
from .config import Settings
from .executor import Executor
from .prompts import SYSTEM_PROMPT
from .providers import Observation, Provider, make_provider
from .screen import Frame
from .uia import Element, foreground_elements, format_elements


class Capturer(Protocol):
    def grab(self) -> Frame: ...


# confirm(description, mode, seconds) -> True to go ahead
ConfirmFn = Callable[[str, str, float], bool]


@dataclass
class Outcome:
    success: bool
    summary: str
    steps: int
    actions: list[str] = field(default_factory=list)
    input_tokens: int = 0
    output_tokens: int = 0
    seconds: float = 0.0


class StopRequested(Exception):
    pass


class Agent:
    def __init__(
        self,
        settings: Settings,
        executor: Executor,
        capturer: Capturer,
        confirm: ConfirmFn,
        on_log: Callable[[str], None] = print,
        provider: Provider | None = None,
        elements_fn: Callable[[int], tuple[str, list[Element]]] | None = None,
    ):
        self.settings = settings
        self.executor = executor
        self.capturer = capturer
        self.confirm = confirm
        self.log = on_log
        self._provider = provider
        self.elements_fn = elements_fn or (lambda n: foreground_elements(max_items=n))
        self.stop_event = threading.Event()
        self._notes: queue.Queue[str] = queue.Queue()

    # public controls ------------------------------------------------------
    def stop(self) -> None:
        self.stop_event.set()

    def add_note(self, text: str) -> None:
        """Let the user add guidance while a task runs ("no, the other file")."""
        if text.strip():
            self._notes.put(text.strip())

    # ------------------------------------------------------------------
    def _observe(self) -> tuple[Observation, Frame, dict[int, Element]]:
        frame = self.capturer.grab()
        elements: dict[int, Element] = {}
        el_text = ""
        if self.settings.use_accessibility:
            try:
                title, els = self.elements_fn(self.settings.max_elements)
                elements = {e.id: e for e in els}
                el_text = format_elements(title, els, frame.to_model)
            except Exception as e:  # accessibility is a bonus; never fail the task on it
                self.log(f"(accessibility unavailable: {e})")
        obs = Observation(
            image_b64=frame.jpeg_base64(85), media_type="image/jpeg",
            width=frame.width, height=frame.height, elements_text=el_text,
        )
        return obs, frame, elements

    def _drain_notes(self) -> str:
        notes = []
        while not self._notes.empty():
            notes.append(self._notes.get_nowait())
        return " / ".join(notes)

    def _check_stop(self) -> None:
        if self.stop_event.is_set():
            raise StopRequested()

    def run(self, task: str) -> Outcome:
        s = self.settings
        t0 = time.monotonic()
        self.stop_event.clear()
        provider = self._provider or make_provider(s, SYSTEM_PROMPT)
        out = Outcome(False, "", 0)
        results: list[ActionResult] = []
        idle_turns = 0
        try:
            obs, frame, elements = self._observe()
            self.log(f"→ {task}")
            turn = provider.first_step(task, obs)
            while True:
                self._check_stop()
                out.steps += 1
                out.input_tokens += turn.input_tokens
                out.output_tokens += turn.output_tokens
                if turn.text.strip():
                    self.log(turn.text.strip())
                if not turn.actions:
                    idle_turns += 1
                    if idle_turns >= 3:
                        out.summary = turn.text.strip() or "The model stopped without finishing."
                        break
                    note = "You did not call a tool. Continue with a tool call, or call done."
                    obs, frame, elements = self._observe()
                    turn = provider.next_step([], obs, user_note=note)
                    continue
                idle_turns = 0
                results, finished = self._execute_batch(turn.actions, frame, elements, out)
                if finished is not None:
                    out.success, out.summary = finished
                    break
                if out.steps >= s.max_steps:
                    out.summary = f"Stopped after {s.max_steps} steps without finishing."
                    break
                self._check_stop()
                obs, frame, elements = self._observe()
                turn = provider.next_step(results, obs, user_note=self._drain_notes())
        except StopRequested:
            out.summary = "Stopped by user."
        except Exception as e:
            if type(e).__name__ == "FailSafeException":
                out.summary = "Stopped: mouse moved to a screen corner (failsafe)."
            else:
                out.summary = f"Error: {type(e).__name__}: {e}"
        out.seconds = time.monotonic() - t0
        self.log(("✓ " if out.success else "■ ") + out.summary)
        return out

    def _execute_batch(self, actions: list[Action], frame: Frame, elements: dict[int, Element], out: Outcome):
        results: list[ActionResult] = []
        finished = None
        halted = ""
        for action in actions:
            if halted:
                results.append(ActionResult(action, False, f"skipped: {halted}"))
                continue
            if self.stop_event.is_set():
                halted = "stopped by user"
                results.append(ActionResult(action, False, halted))
                continue
            if action.name == "done":
                success = bool(action.args.get("success", True))
                finished = (success, str(action.args.get("summary", "")))
                results.append(ActionResult(action, True, "finished"))
                halted = "task finished"
                continue
            label = ""
            if action.name == "click_element":
                el = elements.get(_int(action.args.get("id")))
                label = el.label() if el else ""
            if self.settings.approval != "never" and action.is_risky(label):
                desc = action.describe() + (f" on {label!r}" if label else "")
                if not self.confirm(desc, self.settings.approval, self.settings.countdown_seconds):
                    results.append(ActionResult(action, False, "the user declined this action"))
                    halted = "previous action declined by user"
                    continue
            self.log(f"  • {action.describe()}")
            res = self.executor.run(action, frame, elements)
            out.actions.append(action.describe())
            results.append(res)
            if not res.ok:
                self.log(f"    ! {res.output}")
                halted = "previous action failed"
        return results, finished


def _int(v) -> int:
    try:
        return int(v)
    except (TypeError, ValueError):
        return -1
