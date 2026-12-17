"""Windows UI Automation: a compact list of clickable elements in the foreground window.

Giving the model "[7] Button 'Save'" with a known position is much faster and more
reliable than asking it to find pixel coordinates in a screenshot, especially for
small local models. On non-Windows systems this module returns an empty list.
"""

from __future__ import annotations

import sys
import time
from dataclasses import dataclass

IS_WINDOWS = sys.platform == "win32"

INTERESTING = {
    "ButtonControl", "CheckBoxControl", "ComboBoxControl", "EditControl", "HyperlinkControl",
    "ListItemControl", "MenuItemControl", "RadioButtonControl", "TabItemControl", "TreeItemControl",
    "SplitButtonControl", "DocumentControl", "DataItemControl", "SliderControl", "SpinnerControl",
    "MenuBarControl", "ToolBarControl",
}


@dataclass
class Element:
    id: int
    role: str
    name: str
    left: int
    top: int
    right: int
    bottom: int
    value: str = ""

    @property
    def center(self) -> tuple[int, int]:
        return (self.left + self.right) // 2, (self.top + self.bottom) // 2

    def label(self) -> str:
        return f"{self.role} {self.name} {self.value}".strip()


def _role(ctrl) -> str:
    return ctrl.ControlTypeName.replace("Control", "")


def _collect(root, out: list, max_items: int, deadline: float, depth: int = 0, max_depth: int = 25) -> None:
    if len(out) >= max_items or time.monotonic() > deadline or depth > max_depth:
        return
    try:
        children = root.GetChildren()
    except Exception:
        return
    for ctrl in children:
        if len(out) >= max_items or time.monotonic() > deadline:
            return
        try:
            if ctrl.IsOffscreen:
                continue
            rect = ctrl.BoundingRectangle
            if rect.width() <= 1 or rect.height() <= 1:
                continue
            name = (ctrl.Name or "").strip()
            if ctrl.ControlTypeName in INTERESTING and (name or ctrl.ControlTypeName == "EditControl"):
                value = ""
                if ctrl.ControlTypeName == "EditControl":
                    try:
                        value = (ctrl.GetValuePattern().Value or "")[:60]
                    except Exception:
                        value = ""
                out.append(
                    Element(
                        id=len(out) + 1, role=_role(ctrl), name=name[:80],
                        left=rect.left, top=rect.top, right=rect.right, bottom=rect.bottom, value=value,
                    )
                )
        except Exception:
            continue
        _collect(ctrl, out, max_items, deadline, depth + 1, max_depth)


def foreground_elements(max_items: int = 120, time_budget: float = 0.8) -> tuple[str, list[Element]]:
    """Return (window title, elements) for the foreground window plus the taskbar."""
    if not IS_WINDOWS:
        return "", []
    try:
        import uiautomation as auto
    except Exception:
        return "", []
    deadline = time.monotonic() + time_budget
    out: list[Element] = []
    title = ""
    with auto.UIAutomationInitializerInThread():
        try:
            win = auto.GetForegroundControl()
            top = win.GetTopLevelControl() or win
            title = top.Name or ""
            _collect(top, out, max_items, deadline)
        except Exception:
            pass
        try:
            taskbar = auto.PaneControl(searchDepth=1, ClassName="Shell_TrayWnd")
            if taskbar.Exists(0, 0):
                _collect(taskbar, out, max_items + 30, deadline + 0.2, max_depth=6)
        except Exception:
            pass
    return title, out


def format_elements(title: str, elements: list[Element], to_model) -> str:
    """Text block for the model. `to_model` maps screen px -> screenshot px."""
    if not elements:
        return ""
    lines = [f"Foreground window: {title!r}", "Elements (use click_element with the id):"]
    for el in elements:
        x, y = to_model(*el.center)
        val = f" value={el.value!r}" if el.value else ""
        lines.append(f"[{el.id}] {el.role} {el.name!r}{val} @({x},{y})")
    return "\n".join(lines)
