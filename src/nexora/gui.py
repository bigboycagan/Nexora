"""A small always-on-top command bar (tkinter, no extra dependencies)."""

from __future__ import annotations

import queue
import sys
import threading
import tkinter as tk
from tkinter import messagebox, simpledialog, ttk

from . import __version__
from .agent import Agent
from .config import PRESETS, Settings, store_api_key
from .executor import Executor
from .screen import ScreenCapturer, exclude_window_from_capture, make_dpi_aware

BG = "#15171c"
FG = "#e8e8ea"
MUTED = "#8b8f99"
ACCENT = "#4f8cff"
WARN = "#ffb020"


def pretty_hotkey(spec: str) -> str:
    """'<ctrl>+<alt>+<space>' -> 'Ctrl+Alt+Space'"""
    return "+".join(p.strip("<>").capitalize() for p in spec.split("+"))


class App:
    def __init__(self, settings: Settings):
        make_dpi_aware()
        self.settings = settings
        self.root = tk.Tk()
        self.root.title("Nexora")
        self.root.attributes("-topmost", True)
        self.root.configure(bg=BG)
        self.root.resizable(False, False)
        self._ui_queue: queue.Queue = queue.Queue()
        self.agent: Agent | None = None
        self.worker: threading.Thread | None = None
        self.recorder = None
        self._build()
        self._place()
        self.root.after(50, self._pump)
        self.root.after(300, self._hide_from_capture)
        self._start_hotkeys()

    # ---------------------------------------------------------------- layout
    def _build(self) -> None:
        r = self.root
        top = tk.Frame(r, bg=BG, padx=10, pady=8)
        top.pack(fill="x")
        self.entry = tk.Entry(top, width=52, bg="#22252d", fg=FG, insertbackground=FG, relief="flat",
                              font=("Segoe UI", 11))
        self.entry.pack(side="left", ipady=6, padx=(0, 6))
        self.entry.bind("<Return>", lambda e: self.submit())
        self.entry.focus_set()
        self.go_btn = self._button(top, "Go", self.submit, ACCENT)
        self.mic_btn = self._button(top, "🎤 Hold", None)
        self.mic_btn.bind("<ButtonPress-1>", lambda e: self._mic_down())
        self.mic_btn.bind("<ButtonRelease-1>", lambda e: self._mic_up())
        self.stop_btn = self._button(top, "■ Stop", self.stop, "#d9534f")
        self._button(top, "⚙", self.open_settings)

        self.banner = tk.Frame(r, bg=WARN, padx=10, pady=6)
        self.banner_label = tk.Label(self.banner, bg=WARN, fg="#111", font=("Segoe UI", 10, "bold"),
                                     wraplength=520, justify="left")
        self.banner_label.pack(side="left", fill="x", expand=True)
        self.banner_yes = tk.Button(self.banner, text="Go ahead", relief="flat")
        self.banner_no = tk.Button(self.banner, text="Cancel", relief="flat")

        self.status = tk.Label(r, text=self._idle_text(), bg=BG, fg=MUTED, anchor="w", padx=12,
                               font=("Segoe UI", 9))
        self.status.pack(fill="x")
        self.log_box = tk.Text(r, height=8, bg="#101216", fg=FG, relief="flat", font=("Consolas", 9),
                               wrap="word", padx=8, pady=6, state="disabled")
        self.log_box.pack(fill="both", padx=10, pady=(2, 10))

    def _button(self, parent, text, cmd, color="#2c3039"):
        b = tk.Button(parent, text=text, command=cmd, bg=color, fg="white", activebackground=color,
                      relief="flat", padx=10, pady=4, font=("Segoe UI", 10), cursor="hand2")
        b.pack(side="left", padx=2)
        return b

    def _place(self) -> None:
        self.root.update_idletasks()
        w = self.root.winfo_reqwidth()
        x = (self.root.winfo_screenwidth() - w) // 2
        self.root.geometry(f"+{x}+12")

    def _idle_text(self) -> str:
        s = self.settings
        return (f"v{__version__} · {s.provider} · {s.effective_model} · "
                f"{pretty_hotkey(s.hotkey_summon)} focus · {pretty_hotkey(s.hotkey_stop)} stop · "
                "mouse to a screen corner = emergency stop")

    def _hide_from_capture(self) -> None:
        if sys.platform == "win32":
            try:
                hwnd = int(self.root.wm_frame(), 16)
                exclude_window_from_capture(hwnd)
            except Exception:
                pass

    # ---------------------------------------------------------------- plumbing
    def _pump(self) -> None:
        try:
            while True:
                fn = self._ui_queue.get_nowait()
                fn()
        except queue.Empty:
            pass
        self.root.after(50, self._pump)

    def ui(self, fn) -> None:
        """Run fn on the Tk thread."""
        self._ui_queue.put(fn)

    def log(self, text: str) -> None:
        def append():
            self.log_box.configure(state="normal")
            self.log_box.insert("end", text + "\n")
            self.log_box.see("end")
            self.log_box.configure(state="disabled")
            first = text.splitlines()[0] if text else ""
            self.status.configure(text=first[:140], fg=FG)
        self.ui(append)

    def _start_hotkeys(self) -> None:
        try:
            from pynput import keyboard

            def summon():
                self.ui(lambda: (self.root.deiconify(), self.root.lift(), self.entry.focus_force()))

            self._hotkeys = keyboard.GlobalHotKeys({
                self.settings.hotkey_summon: summon,
                self.settings.hotkey_stop: self.stop,
            })
            self._hotkeys.daemon = True
            self._hotkeys.start()
        except Exception as e:
            self.log(f"(global hotkeys unavailable: {e})")

    # ---------------------------------------------------------------- actions
    def submit(self) -> None:
        text = self.entry.get().strip()
        if not text:
            return
        self.entry.delete(0, "end")
        if self.worker and self.worker.is_alive() and self.agent:
            self.agent.add_note(text)
            self.log(f"(note for the agent: {text})")
            return
        self.start_task(text)

    def start_task(self, task: str) -> None:
        s = self.settings
        if PRESETS[s.provider]["key_env"] and not s.api_key():
            messagebox.showwarning("Nexora", f"No API key for '{s.provider}'. Add one in ⚙ Settings.")
            return
        try:
            executor = Executor(ask_user=self._ask_user_blocking, action_delay=s.action_delay)
            capturer = ScreenCapturer(monitor=s.monitor, max_side=s.screenshot_max_side)
            self.agent = Agent(s, executor, capturer, confirm=self._confirm_blocking, on_log=self.log)
        except Exception as e:
            messagebox.showerror("Nexora", str(e))
            return

        def work():
            outcome = self.agent.run(task)
            self.ui(lambda: self.status.configure(
                text=f"{outcome.summary[:120]}  ({outcome.steps} steps, {outcome.seconds:.0f}s)",
                fg=FG if outcome.success else WARN))
            if s.speak_replies and outcome.summary:
                from .voice import speak

                speak(outcome.summary)

        self.worker = threading.Thread(target=work, daemon=True)
        self.worker.start()

    def stop(self) -> None:
        if self.agent:
            self.agent.stop()
            self.log("(stopping…)")

    # Called from the worker thread: show a banner and wait for the user.
    def _confirm_blocking(self, desc: str, mode: str, seconds: float) -> bool:
        decision = {"ok": mode == "countdown"}
        done = threading.Event()

        def finish(ok: bool):
            if done.is_set():
                return
            decision["ok"] = ok
            done.set()
            self.banner.pack_forget()

        def show():
            self.banner_yes.configure(command=lambda: finish(True))
            self.banner_no.configure(command=lambda: finish(False))
            self.banner_yes.pack(side="right", padx=2)
            self.banner_no.pack(side="right", padx=2)
            self.banner.pack(fill="x", after=self.root.winfo_children()[0])
            self.root.lift()
            if mode == "countdown":
                tick(int(seconds))
            else:
                self.banner_label.configure(text=f"Allow this action?\n{desc}")

        def tick(n: int):
            if done.is_set():
                return
            if n <= 0:
                finish(True)
                return
            self.banner_label.configure(text=f"In {n}s: {desc}")
            self.root.after(1000, lambda: tick(n - 1))

        self.ui(show)
        while not done.wait(0.1):
            if self.agent and self.agent.stop_event.is_set():
                self.ui(lambda: finish(False))
        return decision["ok"]

    def _ask_user_blocking(self, question: str) -> str:
        box: dict = {}
        done = threading.Event()

        def ask():
            box["a"] = simpledialog.askstring("Nexora asks", question, parent=self.root) or ""
            done.set()

        self.ui(ask)
        done.wait()
        return box["a"]

    # ---------------------------------------------------------------- voice
    def _mic_down(self) -> None:
        try:
            from .voice import Recorder

            self.recorder = Recorder()
            self.recorder.start()
            self.mic_btn.configure(bg="#d9534f")
            self.status.configure(text="Listening… release to send", fg=FG)
        except Exception as e:
            self.recorder = None
            self.status.configure(text=f'Voice needs: pip install "nexora[voice]"  ({e})', fg=WARN)

    def _mic_up(self) -> None:
        if not self.recorder:
            return
        self.mic_btn.configure(bg="#2c3039")
        wav = self.recorder.stop()
        self.recorder = None
        self.status.configure(text="Transcribing…", fg=MUTED)
        s = self.settings

        def work():
            try:
                from .voice import Transcriber

                key = s.api_key() if s.provider == "openai" else None
                text = Transcriber(s.stt, s.stt_model, s.language, api_key=key).transcribe(wav)
            except Exception as e:
                self.log(f"(speech-to-text failed: {e})")
                return
            if text:
                self.ui(lambda: (self.entry.delete(0, "end"), self.entry.insert(0, text), self.submit()))

        threading.Thread(target=work, daemon=True).start()

    # ---------------------------------------------------------------- settings
    def open_settings(self) -> None:
        SettingsDialog(self.root, self.settings, on_save=self._settings_saved)

    def _settings_saved(self) -> None:
        self.status.configure(text=self._idle_text(), fg=MUTED)

    def run(self) -> None:
        self.root.mainloop()


class SettingsDialog(tk.Toplevel):
    def __init__(self, parent, settings: Settings, on_save):
        super().__init__(parent)
        self.title("Nexora settings")
        self.attributes("-topmost", True)
        self.settings = settings
        self.on_save = on_save
        pad = {"padx": 8, "pady": 4, "sticky": "w"}
        self.vars: dict[str, tk.Variable] = {}

        def row(r, label, widget):
            ttk.Label(self, text=label).grid(row=r, column=0, **pad)
            widget.grid(row=r, column=1, **pad)

        self.vars["provider"] = tk.StringVar(value=settings.provider)
        cb = ttk.Combobox(self, textvariable=self.vars["provider"], values=list(PRESETS), state="readonly", width=40)
        cb.bind("<<ComboboxSelected>>", lambda e: self._preset_changed())
        row(0, "Provider", cb)
        self.vars["model"] = tk.StringVar(value=settings.effective_model)
        row(1, "Model", ttk.Entry(self, textvariable=self.vars["model"], width=43))
        self.vars["base_url"] = tk.StringVar(value=settings.effective_base_url)
        row(2, "Base URL", ttk.Entry(self, textvariable=self.vars["base_url"], width=43))
        self.vars["api_key"] = tk.StringVar(value="")
        row(3, "API key", ttk.Entry(self, textvariable=self.vars["api_key"], show="•", width=43))
        ttk.Label(self, text="Saved in Windows Credential Manager. Leave empty to keep the current key.",
                  foreground="#666").grid(row=4, column=1, **pad)
        self.vars["tool_mode"] = tk.StringVar(value=settings.tool_mode)
        row(5, "Action format", ttk.Combobox(self, textvariable=self.vars["tool_mode"],
                                             values=["tools", "json"], state="readonly", width=40))
        self.vars["approval"] = tk.StringVar(value=settings.approval)
        row(6, "Risky actions", ttk.Combobox(self, textvariable=self.vars["approval"],
                                             values=["countdown", "ask", "never"], state="readonly", width=40))
        self.vars["use_accessibility"] = tk.BooleanVar(value=settings.use_accessibility)
        row(7, "Accessibility tree", ttk.Checkbutton(self, variable=self.vars["use_accessibility"]))
        self.vars["stt"] = tk.StringVar(value=settings.stt)
        row(8, "Speech-to-text", ttk.Combobox(self, textvariable=self.vars["stt"],
                                              values=["local", "openai", "off"], state="readonly", width=40))
        self.vars["language"] = tk.StringVar(value=settings.language)
        row(9, "Voice language (tr, en…)", ttk.Entry(self, textvariable=self.vars["language"], width=10))
        self.vars["speak_replies"] = tk.BooleanVar(value=settings.speak_replies)
        row(10, "Speak replies", ttk.Checkbutton(self, variable=self.vars["speak_replies"]))
        ttk.Button(self, text="Save", command=self._save).grid(row=11, column=1, sticky="e", padx=8, pady=10)

    def _preset_changed(self) -> None:
        p = PRESETS[self.vars["provider"].get()]
        self.vars["model"].set(p["model"])
        self.vars["base_url"].set(p["base_url"])
        self.vars["tool_mode"].set("tools")

    def _save(self) -> None:
        s = self.settings
        s.provider = self.vars["provider"].get()
        p = PRESETS[s.provider]
        model, base = self.vars["model"].get().strip(), self.vars["base_url"].get().strip()
        s.model = "" if model == p["model"] else model
        s.base_url = "" if base == p["base_url"] else base
        s.tool_mode = self.vars["tool_mode"].get()
        s.approval = self.vars["approval"].get()
        s.use_accessibility = bool(self.vars["use_accessibility"].get())
        s.stt = self.vars["stt"].get()
        s.language = self.vars["language"].get().strip()
        s.speak_replies = bool(self.vars["speak_replies"].get())
        key = self.vars["api_key"].get().strip()
        try:
            if key:
                store_api_key(s.provider, key)
            s.save()
        except Exception as e:
            messagebox.showerror("Nexora", f"Could not save: {e}", parent=self)
            return
        self.on_save()
        self.destroy()


def run_gui(settings: Settings) -> None:
    App(settings).run()
