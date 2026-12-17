"""Command line entry point.

  nexora                      open the command bar (GUI)
  nexora "open notepad and write a haiku"
  nexora setup                choose a provider and save an API key
  nexora doctor               check that everything works
"""

from __future__ import annotations

import argparse
import getpass
import sys
import time

from . import __version__
from .config import PRESETS, Settings, config_path, store_api_key


def _confirm_console(desc: str, mode: str, seconds: float) -> bool:
    if mode == "ask":
        return input(f"\nAllow: {desc}? [y/N] ").strip().lower() in ("y", "yes", "e", "evet")
    try:
        for n in range(int(seconds), 0, -1):
            print(f"\r  ⚠ in {n}s: {desc}  (Ctrl+C to cancel) ", end="", flush=True)
            time.sleep(1)
        print()
        return True
    except KeyboardInterrupt:
        print("\n  cancelled")
        return False


def _apply_overrides(s: Settings, a: argparse.Namespace) -> Settings:
    if a.provider:
        s.provider = a.provider
        s.model = s.model if a.model else ""
        s.base_url = s.base_url if a.base_url else ""
    if a.model:
        s.model = a.model
    if a.base_url:
        s.base_url = a.base_url
    if a.json_mode:
        s.tool_mode = "json"
    if a.max_steps:
        s.max_steps = a.max_steps
    if a.approval:
        s.approval = a.approval
    if a.no_a11y:
        s.use_accessibility = False
    return s


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="nexora", description="AI computer-use agent for Windows.")
    p.add_argument("task", nargs="*", help="what to do; omit to open the GUI. Or: setup | doctor")
    p.add_argument("--provider", choices=list(PRESETS))
    p.add_argument("--model")
    p.add_argument("--base-url")
    p.add_argument("--json-mode", action="store_true", help="ask for JSON text instead of native tool calls")
    p.add_argument("--max-steps", type=int)
    p.add_argument("--approval", choices=["countdown", "ask", "never"])
    p.add_argument("--no-a11y", action="store_true", help="don't send the UI Automation element list")
    p.add_argument("--dry-run", action="store_true", help="plan actions without touching mouse/keyboard")
    p.add_argument("--version", action="version", version=f"nexora {__version__}")
    return p


def cmd_setup() -> int:
    s = Settings.load()
    print("Providers:")
    for i, (name, pr) in enumerate(PRESETS.items(), 1):
        print(f"  {i}. {name:<11} model={pr['model'] or '(you choose)'}  {pr['base_url']}")
    choice = input(f"Choose [current: {s.provider}]: ").strip()
    if choice:
        names = list(PRESETS)
        s.provider = names[int(choice) - 1] if choice.isdigit() else choice
        s.model, s.base_url = "", ""
    model = input(f"Model [{s.effective_model}]: ").strip()
    if model:
        s.model = model
    if s.provider in ("custom",):
        s.base_url = input(f"Base URL [{s.effective_base_url}]: ").strip() or s.base_url
    if PRESETS[s.provider]["key_env"]:
        key = getpass.getpass("API key (hidden, saved in Windows Credential Manager; Enter to skip): ").strip()
        if key:
            store_api_key(s.provider, key)
    if s.provider in ("ollama", "lmstudio"):
        print("Tip: if the model doesn't call tools, set tool_mode = \"json\" (or use --json-mode).")
    print(f"Saved to {s.save()}")
    return 0


def cmd_doctor(s: Settings) -> int:
    ok = True

    def check(name, fn):
        nonlocal ok
        try:
            msg = fn()
            print(f"  ✓ {name}" + (f": {msg}" if msg else ""))
        except Exception as e:
            ok = False
            print(f"  ✗ {name}: {type(e).__name__}: {e}")

    print(f"Nexora {__version__} on {sys.platform}, Python {sys.version.split()[0]}")
    print(f"Config: {config_path()}")
    print(f"Provider: {s.provider} ({s.kind}), model {s.effective_model}, {s.effective_base_url or 'default URL'}")

    def screenshot():
        from .screen import ScreenCapturer, make_dpi_aware

        make_dpi_aware()
        f = ScreenCapturer(s.monitor, s.screenshot_max_side).grab()
        return f"{f.width}x{f.height}, scale {f.scale:.2f}"

    def a11y():
        from .uia import foreground_elements

        title, els = foreground_elements(s.max_elements)
        return f"{len(els)} elements in {title!r}" if sys.platform == "win32" else "Windows only (skipped)"

    def key():
        if not PRESETS[s.provider]["key_env"]:
            return "not needed (local)"
        if not s.api_key():
            raise RuntimeError("missing. Run: nexora setup")
        return "found"

    def model():
        from .providers import make_provider

        p = make_provider(s, "Reply with the single word: ok")
        client = p.client
        if s.kind == "anthropic":
            r = client.messages.create(model=s.effective_model, max_tokens=10,
                                       messages=[{"role": "user", "content": "Say ok"}])
            return "".join(getattr(b, "text", "") for b in r.content)[:40]
        if s.kind == "openai_responses":
            return client.responses.create(model=s.effective_model, input="Say ok").output_text[:40]
        r = client.chat.completions.create(model=s.effective_model,
                                           messages=[{"role": "user", "content": "Say ok"}])
        return (r.choices[0].message.content or "")[:40]

    check("screenshot", screenshot)
    check("accessibility", a11y)
    check("API key", key)
    check("model reachable", model)
    return 0 if ok else 1


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    s = _apply_overrides(Settings.load(), args)
    words = args.task
    if words == ["setup"]:
        return cmd_setup()
    if words == ["doctor"]:
        return cmd_doctor(s)
    if not words:
        from .gui import run_gui

        run_gui(s)
        return 0

    from .agent import Agent
    from .executor import Executor
    from .screen import ScreenCapturer, make_dpi_aware

    make_dpi_aware()
    task = " ".join(words)
    agent = Agent(
        s,
        Executor(dry_run=args.dry_run, action_delay=s.action_delay),
        ScreenCapturer(monitor=s.monitor, max_side=s.screenshot_max_side),
        confirm=_confirm_console,
    )
    try:
        from pynput import keyboard

        hk = keyboard.GlobalHotKeys({s.hotkey_stop: agent.stop})
        hk.daemon = True
        hk.start()
    except Exception:
        pass
    out = agent.run(task)
    print(f"\n{out.steps} steps · {out.seconds:.1f}s · {out.input_tokens} in / {out.output_tokens} out tokens")
    return 0 if out.success else 1


def gui_main() -> None:
    from .gui import run_gui

    run_gui(Settings.load())


if __name__ == "__main__":
    sys.exit(main())
