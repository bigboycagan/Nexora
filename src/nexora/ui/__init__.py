"""Nexora's desktop interface (Qt / PySide6)."""


def run_gui(settings) -> int:
    from .app import run_gui as _run

    return _run(settings)
