"""Turns model actions into real mouse and keyboard input."""

from __future__ import annotations

import os
import re
import sys
import time
import webbrowser
from collections.abc import Callable

from .actions import Action, ActionResult
from .screen import Frame
from .uia import Element

IS_WINDOWS = sys.platform == "win32"

KEY_ALIASES = {
    "windows": "win", "super": "win", "cmd": "win", "meta": "win", "control": "ctrl",
    "return": "enter", "escape": "esc", "del": "delete", "page_up": "pageup", "page_down": "pagedown",
    "arrowup": "up", "arrowdown": "down", "arrowleft": "left", "arrowright": "right", "spacebar": "space",
    "option": "alt", "bksp": "backspace",
}


def normalize_key(key: str) -> str:
    k = str(key).strip().lower().replace(" ", "")
    return KEY_ALIASES.get(k, k)


class Executor:
    """Runs actions. With dry_run=True nothing is sent to the OS (useful for tests and demos)."""

    def __init__(
        self,
        dry_run: bool = False,
        ask_user: Callable[[str], str] | None = None,
        action_delay: float = 0.35,
        before_pointer: Callable[[int, int], None] | None = None,
    ):
        self.dry_run = dry_run
        # Called with screen coordinates right before the mouse acts there, so the UI can move its
        # own windows out of the way (they are hidden from screenshots, so the model can't see them).
        self.before_pointer = before_pointer
        self.ask_user = ask_user or (lambda q: input(f"\n[Nexora asks] {q}\n> "))
        self.action_delay = action_delay
        self.log: list[str] = []
        if not dry_run:
            import pyautogui

            pyautogui.FAILSAFE = True  # slam the mouse into a screen corner to abort
            pyautogui.PAUSE = 0.02
            self._pg = pyautogui

    # ------------------------------------------------------------------
    def run(self, action: Action, frame: Frame, elements: dict[int, Element]) -> ActionResult:
        handler = getattr(self, f"_do_{action.name}", None)
        if handler is None:
            return ActionResult(action, False, f"unknown action '{action.name}'")
        try:
            out = handler(frame=frame, elements=elements, **_clean(action.args))
            self.log.append(action.describe())
            if action.name not in ("wait", "done", "ask_user"):
                time.sleep(0 if self.dry_run else self.action_delay)
            return ActionResult(action, True, out or "")
        except TypeError as e:
            return ActionResult(action, False, f"bad arguments: {e}")
        except Exception as e:  # pyautogui.FailSafeException included
            if type(e).__name__ == "FailSafeException":
                raise
            return ActionResult(action, False, f"{type(e).__name__}: {e}")

    # ------------------------------------------------------------------
    def _clear(self, *points: tuple[int, int]) -> None:
        if self.before_pointer:
            for x, y in points:
                self.before_pointer(int(x), int(y))

    def _click_at(self, sx: int, sy: int, button: str = "left", clicks: int = 1) -> None:
        self._clear((sx, sy))
        if self.dry_run:
            return
        self._pg.click(sx, sy, clicks=max(1, int(clicks)), interval=0.08, button=button)

    def _do_click(self, frame, elements, x, y, button="left", clicks=1):
        sx, sy = frame.to_screen(x, y)
        self._click_at(sx, sy, button, clicks)
        return f"clicked at screen ({sx},{sy})"

    def _do_click_element(self, frame, elements, id, button="left", clicks=1):
        el = elements.get(int(id))
        if el is None:
            raise ValueError(f"no element with id {id}; use click with coordinates instead")
        sx, sy = el.center
        self._click_at(sx, sy, button, clicks)
        return f"clicked {el.role} {el.name!r}"

    def _do_type_text(self, frame, elements, text, press_enter=False):
        if not self.dry_run:
            if IS_WINDOWS:
                from .winput import type_unicode

                type_unicode(text)
            elif text.isascii():
                self._pg.write(text, interval=0.005)
            else:
                _paste(text, self._pg)
            if press_enter:
                self._pg.press("enter")
        return f"typed {len(text)} chars" + (" + enter" if press_enter else "")

    def _do_press_keys(self, frame, elements, keys):
        if isinstance(keys, str):
            keys = re.split(r"[+\s]+", keys)
        keys = [normalize_key(k) for k in keys if str(k).strip()]
        if not keys:
            raise ValueError("no keys given")
        if not self.dry_run:
            if len(keys) == 1:
                self._pg.press(keys[0])
            else:
                self._pg.hotkey(*keys)
        return "pressed " + "+".join(keys)

    def _do_scroll(self, frame, elements, x, y, direction="down", amount=5):
        sx, sy = frame.to_screen(x, y)
        n = max(1, int(amount))
        self._clear((sx, sy))
        if not self.dry_run:
            self._pg.moveTo(sx, sy)
            if direction in ("up", "down"):
                self._pg.scroll(120 * n if direction == "up" else -120 * n)
            else:
                self._pg.hscroll(120 * n if direction == "right" else -120 * n)
        return f"scrolled {direction} {n}"

    def _do_drag(self, frame, elements, x1, y1, x2, y2):
        a, b = frame.to_screen(x1, y1), frame.to_screen(x2, y2)
        self._clear(a, b)
        if not self.dry_run:
            self._pg.moveTo(*a)
            self._pg.dragTo(*b, duration=0.4, button="left")
        return f"dragged {a} -> {b}"

    def _do_move_mouse(self, frame, elements, x, y):
        sx, sy = frame.to_screen(x, y)
        self._clear((sx, sy))
        if not self.dry_run:
            self._pg.moveTo(sx, sy, duration=0.1)
        return f"moved to ({sx},{sy})"

    def _do_open_app(self, frame, elements, name):
        name = str(name).strip()
        if self.dry_run:
            return f"would open {name!r}"
        if re.match(r"^[a-z][a-z0-9+.-]*://", name, re.I):
            webbrowser.open(name)
            return f"opened URL {name}"
        if IS_WINDOWS and (os.path.exists(name) or re.match(r"^[a-z]:\\", name, re.I)):
            os.startfile(name)  # type: ignore[attr-defined]
            return f"opened {name}"
        if IS_WINDOWS:
            from .winput import type_unicode

            self._pg.press("win")
            time.sleep(0.6)
            type_unicode(name)
            time.sleep(0.8)
            self._pg.press("enter")
            time.sleep(1.0)
            return f"launched {name!r} from Start"
        raise RuntimeError("open_app by name is only supported on Windows")

    def _do_wait(self, frame, elements, seconds=1.0):
        s = min(max(float(seconds), 0.2), 10.0)
        if not self.dry_run:
            time.sleep(s)
        return f"waited {s:.1f}s"

    def _do_ask_user(self, frame, elements, question):
        answer = self.ask_user(str(question))
        return f"user answered: {answer}"

    def _do_done(self, frame, elements, summary="", success=True):
        return summary


def _clean(args: dict) -> dict:
    return {k: v for k, v in args.items() if k != "risky" and v is not None}


def _paste(text: str, pg) -> None:
    try:
        import pyperclip

        pyperclip.copy(text)
        pg.hotkey("ctrl", "v")
    except Exception:
        pg.write(text)
