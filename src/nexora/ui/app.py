"""Nexora's floating command bar (Qt / PySide6)."""

from __future__ import annotations

import html
import sys
import threading
import time

from PySide6.QtCore import QObject, Qt, QTimer, Signal
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from .. import __version__
from ..agent import Agent, Outcome
from ..config import PRESETS, Settings, store_api_key
from ..executor import Executor
from ..screen import ScreenCapturer, exclude_window_from_capture
from . import theme
from .i18n import detect_language, set_language, t
from .overlay import EdgeGlow
from .voice_orb import VoiceOrbWindow
from .widgets import IconButton, NeonPanel, Orb

BAR_WIDTH = 780


def _short(text: str, n: int = 40) -> str:
    text = " ".join(text.split())
    return text if len(text) <= n else text[: n - 1] + "…"


def pretty_hotkey(spec: str) -> str:
    """'<ctrl>+<alt>+<space>' -> 'Ctrl+Alt+Space'"""
    return "+".join(p.strip("<>").capitalize() for p in spec.split("+"))


STYLE = f"""
QWidget {{ color: {theme.css(theme.TEXT)}; }}
QLineEdit#command {{
    background: transparent; border: none; padding: 2px 0px;
    selection-background-color: {theme.css(theme.VIOLET, 160)};
}}
QLabel#brand {{ color: {theme.css(theme.CYAN)}; }}
QLabel#status {{ color: {theme.css(theme.MUTED)}; }}
QTextBrowser#feed {{
    background: {theme.css(theme.BG_SOFT, 150)};
    border: 1px solid {theme.css(theme.VIOLET, 60)}; border-radius: 14px; padding: 8px 10px;
}}
QScrollBar:vertical {{ background: transparent; width: 6px; margin: 4px; }}
QScrollBar::handle:vertical {{ background: {theme.css(theme.VIOLET, 120)}; border-radius: 3px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ height: 0px; }}
QWidget#promptRow {{
    background: {theme.css(theme.AMBER, 28)};
    border: 1px solid {theme.css(theme.AMBER, 140)}; border-radius: 14px;
}}
QPushButton {{
    background: {theme.css(theme.BG_SOFT)}; border: 1px solid {theme.css(theme.CYAN, 120)};
    border-radius: 12px; padding: 6px 16px;
}}
QPushButton:hover {{ background: {theme.css(theme.CYAN, 50)}; border-color: {theme.css(theme.CYAN)}; }}
QPushButton#primary {{ border-color: {theme.css(theme.AMBER)}; }}
QPushButton#primary:hover {{ background: {theme.css(theme.AMBER, 70)}; }}
QLineEdit#field, QComboBox {{
    background: {theme.css(theme.BG_SOFT)}; border: 1px solid {theme.css(theme.VIOLET, 90)};
    border-radius: 10px; padding: 6px 10px; min-width: 300px;
}}
QLineEdit#field:focus, QComboBox:focus {{ border-color: {theme.css(theme.CYAN)}; }}
QComboBox QAbstractItemView {{
    background: {theme.css(theme.BG_SOFT)}; border: 1px solid {theme.css(theme.VIOLET, 120)};
    selection-background-color: {theme.css(theme.VIOLET, 140)};
}}
QCheckBox::indicator {{
    width: 16px; height: 16px; border-radius: 5px; border: 1px solid {theme.css(theme.VIOLET, 160)};
}}
QCheckBox::indicator:checked {{ background: {theme.css(theme.CYAN)}; border-color: {theme.css(theme.CYAN)}; }}
QToolTip {{
    background: {theme.css(theme.BG_SOFT)}; color: {theme.css(theme.TEXT)};
    border: 1px solid {theme.css(theme.VIOLET, 140)}; padding: 4px 8px;
}}
"""


class Bridge(QObject):
    """Signals carry events from worker threads to the UI thread."""

    log = Signal(str)
    finished = Signal(object)
    confirm = Signal(str, str, float)
    ask = Signal(str)
    transcript = Signal(str)
    summon = Signal()
    stop = Signal()
    voice = Signal()
    notice = Signal(str)
    dodge = Signal(int, int)


class CommandBar(NeonPanel):
    def __init__(self, settings: Settings):
        super().__init__(radius=28)
        self.settings = settings
        self.setWindowTitle("Nexora")
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setFixedWidth(BAR_WIDTH)

        self.bridge = Bridge()
        self.agent: Agent | None = None
        self.worker: threading.Thread | None = None
        self.recorder = None
        self.glow = EdgeGlow()
        self._prompt_event: threading.Event | None = None
        self._prompt_result: object = None
        self._countdown_left = 0.0
        self._countdown_total = 0.0
        self._last_activity = 0.0
        # compact voice mode
        self.voice_win = VoiceOrbWindow()
        self.compact = False
        self._bar_was_visible = True
        self._detector = None
        self._last_thought = ""
        self._voice_poll = QTimer(self)
        self._voice_poll.setInterval(40)
        self._voice_poll.timeout.connect(self._poll_voice)
        # windows the agent's mouse must not hit (physical pixel rects), read from the worker thread
        self._guard_rects: list[tuple[int, int, int, int]] = []
        self._dodge_event: threading.Event | None = None
        self._guard_timer = QTimer(self)
        self._guard_timer.setInterval(150)
        self._guard_timer.timeout.connect(self._update_guard_rects)
        self._guard_timer.start()

        self._build()
        self._wire()
        self._set_state("idle")

        self._countdown_timer = QTimer(self)
        self._countdown_timer.setInterval(50)
        self._countdown_timer.timeout.connect(self._countdown_tick)
        self._collapse_timer = QTimer(self)
        self._collapse_timer.setSingleShot(True)
        self._collapse_timer.timeout.connect(self._collapse_feed)
        self._start_hotkeys()

    # ------------------------------------------------------------ layout
    def _build(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(22, 16, 22, 16)
        outer.setSpacing(10)

        row = QHBoxLayout()
        row.setSpacing(10)
        self.orb = Orb(48)
        row.addWidget(self.orb)

        mid = QVBoxLayout()
        mid.setSpacing(0)
        top = QHBoxLayout()
        self.brand = QLabel("NEXORA")
        self.brand.setObjectName("brand")
        f = theme.ui_font(8, bold=True)
        f.setLetterSpacing(f.SpacingType.AbsoluteSpacing, 3.5)
        self.brand.setFont(f)
        top.addWidget(self.brand)
        self.status = QLabel()
        self.status.setObjectName("status")
        self.status.setFont(theme.ui_font(8))
        top.addWidget(self.status, 1)
        mid.addLayout(top)
        self.input = QLineEdit()
        self.input.setObjectName("command")
        self.input.setFont(theme.ui_font(14))
        self.input.setPlaceholderText(t("placeholder"))
        mid.addWidget(self.input)
        row.addLayout(mid, 1)

        self.mic_btn = IconButton("mic", theme.MAGENTA, tooltip=pretty_hotkey(self.settings.hotkey_voice))
        self.send_btn = IconButton("send", theme.CYAN, tooltip=t("send"))
        self.stop_btn = IconButton("stop", theme.RED, tooltip=pretty_hotkey(self.settings.hotkey_stop))
        self.gear_btn = IconButton("gear", theme.VIOLET, tooltip=t("settings"))
        self.min_btn = IconButton("min", theme.MUTED, size=28)
        self.close_btn = IconButton("close", theme.MUTED, size=28)
        for b in (self.mic_btn, self.send_btn, self.stop_btn, self.gear_btn):
            row.addWidget(b)
        side = QVBoxLayout()
        side.setSpacing(2)
        side.addWidget(self.close_btn)
        side.addWidget(self.min_btn)
        row.addLayout(side)
        outer.addLayout(row)

        # approval / question row
        self.prompt_row = QWidget()
        self.prompt_row.setObjectName("promptRow")
        self.prompt_row.setAttribute(Qt.WA_StyledBackground)
        pr = QHBoxLayout(self.prompt_row)
        pr.setContentsMargins(14, 8, 8, 8)
        self.prompt_label = QLabel()
        self.prompt_label.setWordWrap(True)
        self.prompt_label.setFont(theme.ui_font(10))
        pr.addWidget(self.prompt_label, 1)
        self.prompt_input = QLineEdit()
        self.prompt_input.setObjectName("field")
        pr.addWidget(self.prompt_input)
        self.prompt_no = QPushButton(t("cancel"))
        self.prompt_yes = QPushButton(t("allow"))
        self.prompt_yes.setObjectName("primary")
        pr.addWidget(self.prompt_no)
        pr.addWidget(self.prompt_yes)
        self.prompt_row.hide()
        outer.addWidget(self.prompt_row)

        self.feed = QTextBrowser()
        self.feed.setObjectName("feed")
        self.feed.setFont(theme.mono_font(9))
        self.feed.setFixedHeight(170)
        self.feed.setOpenLinks(False)
        self.feed.hide()
        outer.addWidget(self.feed)

        self.hint = QLabel(t("hint", summon=pretty_hotkey(self.settings.hotkey_summon),
                             voice=pretty_hotkey(self.settings.hotkey_voice),
                             stop=pretty_hotkey(self.settings.hotkey_stop)))
        self.hint.setObjectName("status")
        self.hint.setFont(theme.ui_font(8))
        self.hint.setAlignment(Qt.AlignCenter)
        outer.addWidget(self.hint)

    def _wire(self) -> None:
        b = self.bridge
        b.log.connect(self._on_log)
        b.finished.connect(self._on_finished)
        b.confirm.connect(self._show_confirm)
        b.ask.connect(self._show_ask)
        b.transcript.connect(self._on_transcript)
        b.summon.connect(self.summon)
        b.stop.connect(self.stop)
        b.voice.connect(self.toggle_voice)
        b.dodge.connect(self._dodge)
        self.voice_win.stop_clicked.connect(self._voice_stop_clicked)
        self.voice_win.allow_clicked.connect(lambda: self._resolve_prompt(True))
        b.notice.connect(lambda s: self._status(s, theme.AMBER))
        self.input.returnPressed.connect(self.submit)
        self.send_btn.clicked.connect(self.submit)
        self.stop_btn.clicked.connect(self.stop)
        self.gear_btn.clicked.connect(self.open_settings)
        self.min_btn.clicked.connect(self.showMinimized)
        self.close_btn.clicked.connect(QApplication.quit)
        self.mic_btn.clicked.connect(self.toggle_voice)
        self.prompt_yes.clicked.connect(lambda: self._resolve_prompt(True))
        self.prompt_no.clicked.connect(lambda: self._resolve_prompt(False))
        self.prompt_input.returnPressed.connect(lambda: self._resolve_prompt(True))

    # ------------------------------------------------------------ window behaviour
    def place(self) -> None:
        self.adjustSize()
        geo = QGuiApplication.primaryScreen().availableGeometry()
        self.move(geo.center().x() - self.width() // 2, geo.top() + 18)

    def showEvent(self, e):
        super().showEvent(e)
        exclude_window_from_capture(int(self.winId()))

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton and self.windowHandle():
            self.windowHandle().startSystemMove()

    def summon(self) -> None:
        self.showNormal()
        self.raise_()
        self.activateWindow()
        self.input.setFocus()

    def _relayout(self) -> None:
        self.adjustSize()

    def _status(self, text: str, color=None) -> None:
        c = color or theme.MUTED
        self.status.setStyleSheet(f"color: {theme.css(c)};")
        self.status.setText(text)

    def _set_state(self, state: str) -> None:
        self.orb.set_state(state)
        self.colors = theme.STATE_COLORS.get(state, theme.STATE_COLORS["idle"])
        self.intensity = 1.0 if state not in ("idle",) else 0.55
        self.glow.colors = self.colors
        running = state in ("thinking", "acting", "confirm")
        self.input.setPlaceholderText(t("placeholder_running") if running else t("placeholder"))
        labels = {"idle": t("idle"), "thinking": t("thinking") + "…", "acting": t("acting") + "…",
                  "listening": t("listening")}
        if state in labels:
            self._status(labels[state], theme.TEXT if state != "idle" else theme.MUTED)
        if state == "idle":
            s = self.settings
            self._status(f"{t('idle')} · {s.provider} · {s.effective_model} · v{__version__}")
        if self.compact and state in ("thinking", "acting"):
            text = self._last_thought or (t("thinking") if state == "thinking" else t("acting")) + "…"
            self.voice_win.set_state(state, text)

    # ------------------------------------------------------------ feed
    def _append(self, glyph: str, text: str, color) -> None:
        stamp = time.strftime("%H:%M:%S")
        safe = html.escape(text).replace("\n", "<br>")
        self.feed.append(
            f'<span style="color:{theme.css(theme.MUTED)}">{stamp}</span>&nbsp;&nbsp;'
            f'<span style="color:{theme.css(color)}">{glyph}</span>&nbsp;{safe}'
        )
        sb = self.feed.verticalScrollBar()
        sb.setValue(sb.maximum())
        if not self.feed.isVisible():
            self.feed.show()
            self._relayout()

    def _on_log(self, line: str) -> None:
        s = line.strip()
        if s.startswith("→"):
            self._append("▸", s[1:].strip(), theme.CYAN)
        elif s.startswith("•"):
            self._append("◆", s[1:].strip(), theme.GREEN)
            self._set_state("acting")
            QTimer.singleShot(700, lambda: self._busy() and self.orb.state == "acting"
                              and self._set_state("thinking"))
        elif s.startswith("!"):
            self._append("✕", s[1:].strip(), theme.RED)
        elif s.startswith("✓"):
            self._append("✓", s[1:].strip(), theme.GREEN)
        elif s.startswith("■"):
            self._append("■", s[1:].strip(), theme.AMBER)
        elif s.startswith("("):
            self._append("·", s.strip("()"), theme.MUTED)
        else:
            self._append("◇", s, theme.VIOLET)
            self._last_thought = _short(s)
            if self.compact:
                self.voice_win.set_state(self.orb.state if self.orb.state in ("thinking", "acting")
                                         else "thinking", self._last_thought)

    def _collapse_feed(self) -> None:
        if not self._busy():
            self.feed.hide()
            self.feed.clear()
            self._set_state("idle")
            self._relayout()

    # ------------------------------------------------------------ tasks
    def _busy(self) -> bool:
        return bool(self.worker and self.worker.is_alive())

    def submit(self) -> None:
        text = self.input.text().strip()
        if not text:
            return
        self.input.clear()
        if self._busy() and self.agent:
            self.agent.add_note(text)
            self._append("✎", text, theme.MAGENTA)
            return
        self.start_task(text)

    def start_task(self, task: str) -> None:
        s = self.settings
        if PRESETS[s.provider]["key_env"] and not s.api_key():
            self._status(t("no_key", p=s.provider), theme.AMBER)
            self.open_settings()
            return
        try:
            executor = Executor(ask_user=self._ask_blocking, action_delay=s.action_delay,
                                before_pointer=self._before_pointer)
            capturer = ScreenCapturer(monitor=s.monitor, max_side=s.screenshot_max_side)
            self.agent = Agent(s, executor, capturer, confirm=self._confirm_blocking, on_log=self.bridge.log.emit)
        except Exception as e:
            self._status(str(e), theme.RED)
            return
        self._collapse_timer.stop()
        self.feed.clear()
        self._last_thought = ""
        self._set_state("thinking")
        self.glow.show_on(self.screen())
        agent = self.agent

        def work():
            out = agent.run(task)
            self.bridge.finished.emit(out)

        self.worker = threading.Thread(target=work, daemon=True)
        self.worker.start()

    def _on_finished(self, out: Outcome) -> None:
        self.glow.hide()
        self._hide_prompt()
        self._set_state("done" if out.success else "error")
        if self.compact:
            self.voice_win.set_state("done" if out.success else "error", _short(out.summary, 46))
            QTimer.singleShot(3500, self._leave_compact)
        self._status(f"{out.summary[:90]}  ·  {t('steps', n=out.steps, s=out.seconds)}",
                     theme.GREEN if out.success else theme.AMBER)
        self._collapse_timer.start(15000)
        if self.settings.speak_replies and out.summary:
            from ..voice import speak

            threading.Thread(target=speak, args=(out.summary,), daemon=True).start()

    def stop(self) -> None:
        if self.agent and self._busy():
            self.agent.stop()
            self._status(t("stopping"), theme.AMBER)
            self._resolve_prompt(False)

    # ------------------------------------------------------------ prompts (approval / questions)
    def _confirm_blocking(self, desc: str, mode: str, seconds: float) -> bool:
        return bool(self._wait_prompt(lambda: self.bridge.confirm.emit(desc, mode, seconds)))

    def _ask_blocking(self, question: str) -> str:
        ans = self._wait_prompt(lambda: self.bridge.ask.emit(question))
        return ans if isinstance(ans, str) else ""

    def _wait_prompt(self, show) -> object:
        ev = threading.Event()
        self._prompt_event = ev
        self._prompt_result = None
        show()
        while not ev.wait(0.1):
            if self.agent and self.agent.stop_event.is_set():
                return None
        return self._prompt_result

    def _show_confirm(self, desc: str, mode: str, seconds: float) -> None:
        self.prompt_input.hide()
        self.prompt_yes.setText(t("allow"))
        self.prompt_no.setText(t("cancel"))
        self.prompt_row.show()
        self._set_state("confirm")
        self._status(t("waiting_approval"), theme.AMBER)
        self.glow.colors = theme.STATE_COLORS["confirm"]
        self._prompt_desc = desc
        if not self.compact:
            self.summon()
        if mode == "countdown":
            self._countdown_total = self._countdown_left = max(0.5, seconds)
            self._prompt_desc = desc
            self._countdown_tick()
            self._countdown_timer.start()
        else:
            self.orb.progress = 0
            self.prompt_label.setText(f"<b>{t('confirm_ask')}</b><br>{html.escape(desc)}")
            if self.compact:
                self.voice_win.set_state("confirm", t("confirm_short", d=_short(desc, 28)), allow=True)
        self._relayout()

    def _countdown_tick(self) -> None:
        self.orb.progress = 1 - self._countdown_left / self._countdown_total
        n = int(self._countdown_left + 0.999)
        self.prompt_label.setText(f"<b>{t('confirm_in', n=n)}</b><br>{html.escape(self._prompt_desc)}")
        if self.compact:
            self.voice_win.set_state("confirm", f"{n} · {_short(self._prompt_desc, 30)}", allow=True)
        if self._countdown_left <= 0:
            self._resolve_prompt(True)
            return
        self._countdown_left -= 0.05

    def _show_ask(self, question: str) -> None:
        self.prompt_label.setText(f"<b>{t('ask_title')}</b><br>{html.escape(question)}")
        self.prompt_input.clear()
        self.prompt_input.show()
        self.prompt_yes.setText(t("send"))
        self.prompt_row.show()
        self._set_state("confirm")
        if self.compact:  # a typed answer is needed: bring the bar back
            self.voice_win.set_state("confirm", t("ask_title") + "…")
        self.summon()
        self.prompt_input.setFocus()
        self._relayout()

    def _resolve_prompt(self, ok: bool) -> None:
        self._countdown_timer.stop()
        ev = self._prompt_event
        if ev is None:
            return
        if self.prompt_input.isVisible():
            self._prompt_result = self.prompt_input.text() if ok else ""
        else:
            self._prompt_result = ok
        self._prompt_event = None
        self._hide_prompt()
        if self._busy():
            self._set_state("thinking")
            self.glow.colors = self.colors
        ev.set()

    def _hide_prompt(self) -> None:
        self._countdown_timer.stop()
        self.orb.progress = 0
        self.prompt_row.hide()
        self._relayout()

    # ------------------------------------------------------------ voice (compact orb mode)
    def toggle_voice(self) -> None:
        if self.recorder:
            self._finish_listening()
        else:
            self._start_listening()

    def _start_listening(self) -> None:
        try:
            from ..voice import EndpointDetector, Recorder

            self.recorder = Recorder()
            self.recorder.start()
        except Exception:
            self.recorder = None
            self.summon()
            self._status(t("voice_missing"), theme.AMBER)
            return
        self._detector = EndpointDetector()
        self.mic_btn.active = True
        if not self._busy():
            self._enter_compact()
        self.voice_win.set_state("listening", t("listening_short"))
        if not self.voice_win.isVisible():
            self.voice_win.appear_near_cursor()
        self._voice_poll.start()

    def _enter_compact(self) -> None:
        if not self.compact:
            self._bar_was_visible = self.isVisible() and not self.isMinimized()
            self.compact = True
            self.hide()

    def _leave_compact(self) -> None:
        if self.recorder or self._busy():
            return
        self.voice_win.vanish()
        if self.compact:
            self.compact = False
            if self._bar_was_visible:
                self.showNormal()

    def _poll_voice(self) -> None:
        if not self.recorder:
            self._voice_poll.stop()
            return
        level = self.recorder.level
        self.voice_win.set_level(level)
        if self._detector and self._detector.feed(level, time.monotonic()):
            self._finish_listening()

    def _finish_listening(self) -> None:
        self._voice_poll.stop()
        self.mic_btn.active = False
        rec, self.recorder = self.recorder, None
        if rec is None:
            return
        wav = rec.stop()
        heard = bool(self._detector and self._detector.heard)
        self.voice_win.set_level(0)
        if not heard:
            self._voice_failed(t("didnt_hear"))
            return
        self.voice_win.set_state("transcribing", t("transcribing") + "…")

        def work():
            try:
                text = self._transcriber().transcribe(wav)
            except Exception as e:
                self.bridge.notice.emit(f"STT: {e}")
                text = ""
            self.bridge.transcript.emit(text)

        threading.Thread(target=work, daemon=True).start()

    def _transcriber(self):
        from ..voice import Transcriber

        s = self.settings
        lang = s.language or ("tr" if detect_language(s.ui_language) == "tr" else "")
        key = s.api_key() if s.provider == "openai" else None
        return Transcriber(s.stt, s.stt_model, lang, api_key=key)

    def warm_up_voice(self) -> None:
        """Prepare speech-to-text in the background so the first voice command is quick."""
        if self.settings.stt != "local":
            return

        def work():
            try:
                self._transcriber().warmup()
            except Exception:
                pass  # voice extras not installed, or offline: the mic button will explain

        threading.Thread(target=work, daemon=True).start()

    def _voice_failed(self, msg: str) -> None:
        if self._busy():
            self._set_state(self.orb.state)
            return
        self.voice_win.set_state("error", msg)
        QTimer.singleShot(1800, self._leave_compact)

    def _on_transcript(self, text: str) -> None:
        if not text:
            self._voice_failed(t("didnt_hear"))
            return
        if self._busy() and self.agent:
            self.agent.add_note(text)
            self._append("✎", text, theme.MAGENTA)
            self._set_state(self.orb.state)
            return
        self.voice_win.set_state("thinking", _short(text, 40))
        self.input.setText(text)
        self.submit()
        if not self._busy():  # task did not start (e.g. missing key)
            self._leave_compact()

    def _voice_stop_clicked(self) -> None:
        if self.recorder:
            self._voice_poll.stop()
            self.mic_btn.active = False
            self.recorder.stop()
            self.recorder = None
            self._leave_compact()
        elif self._busy():
            self.stop()
        else:
            self._leave_compact()

    # ------------------------------------------------------------ keep our windows out of the agent's way
    def _update_guard_rects(self) -> None:
        rects = []
        for w in (self, self.voice_win):
            if w.isVisible() and not w.isMinimized():
                g = w.frameGeometry()
                dpr = (w.screen() or QGuiApplication.primaryScreen()).devicePixelRatio()
                rects.append((int(g.left() * dpr), int(g.top() * dpr), int(g.right() * dpr), int(g.bottom() * dpr)))
        self._guard_rects = rects

    def _before_pointer(self, x: int, y: int) -> None:
        """Worker thread: if the agent is about to click on one of our windows, move it away first."""
        m = 12
        if not any(lf - m <= x <= r + m and tp - m <= y <= b + m for lf, tp, r, b in self._guard_rects):
            return
        ev = threading.Event()
        self._dodge_event = ev
        self.bridge.dodge.emit(x, y)
        ev.wait(0.8)

    def _dodge(self, x: int, y: int) -> None:
        for w in (self, self.voice_win):
            if not w.isVisible():
                continue
            dpr = (w.screen() or QGuiApplication.primaryScreen()).devicePixelRatio()
            lx, ly = x / dpr, y / dpr
            g = w.frameGeometry().adjusted(-12, -12, 12, 12)
            if not g.contains(int(lx), int(ly)):
                continue
            geo = (w.screen() or QGuiApplication.primaryScreen()).availableGeometry()
            if ly < geo.center().y():
                ny = geo.bottom() - w.height() - 16
            else:
                ny = geo.top() + 16
            nx = w.x()
            if w is self.voice_win:
                nx = geo.left() + 16 if lx > geo.center().x() else geo.right() - w.width() - 16
            w.move(nx, ny)
        self._update_guard_rects()
        ev = self._dodge_event
        if ev:
            QTimer.singleShot(120, ev.set)

    # ------------------------------------------------------------ hotkeys & settings
    def _start_hotkeys(self) -> None:
        try:
            from pynput import keyboard

            self._hotkeys = keyboard.GlobalHotKeys({
                self.settings.hotkey_summon: self.bridge.summon.emit,
                self.settings.hotkey_stop: self.bridge.stop.emit,
                self.settings.hotkey_voice: self.bridge.voice.emit,
            })
            self._hotkeys.daemon = True
            self._hotkeys.start()
        except Exception:
            pass

    def open_settings(self) -> None:
        dlg = SettingsDialog(self.settings, self)
        if dlg.exec():
            set_language(detect_language(self.settings.ui_language))
            self._set_state("idle")


class SettingsDialog(QDialog):
    def __init__(self, settings: Settings, parent=None):
        super().__init__(parent)
        self.settings = settings
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.Dialog | Qt.WindowStaysOnTopHint)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setStyleSheet(STYLE)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        panel = NeonPanel(radius=22)
        panel.intensity = 0.9
        lay.addWidget(panel)
        inner = QVBoxLayout(panel)
        inner.setContentsMargins(30, 24, 30, 24)

        head = QHBoxLayout()
        title = QLabel(t("settings").upper())
        f = theme.ui_font(10, bold=True)
        f.setLetterSpacing(f.SpacingType.AbsoluteSpacing, 3)
        title.setFont(f)
        title.setObjectName("brand")
        head.addWidget(title, 1)
        close = IconButton("close", theme.MUTED, size=28)
        close.clicked.connect(self.reject)
        head.addWidget(close)
        inner.addLayout(head)

        form = QFormLayout()
        form.setHorizontalSpacing(18)
        form.setVerticalSpacing(10)
        form.setLabelAlignment(Qt.AlignRight | Qt.AlignVCenter)

        def field(text=""):
            e = QLineEdit(text)
            e.setObjectName("field")
            return e

        def combo(values, current):
            c = QComboBox()
            c.addItems(values)
            c.setCurrentText(current)
            return c

        self.provider = combo(list(PRESETS), settings.provider)
        self.provider.currentTextChanged.connect(self._preset_changed)
        self.model = field(settings.effective_model)
        self.base_url = field(settings.effective_base_url)
        self.api_key = field()
        self.api_key.setEchoMode(QLineEdit.Password)
        self.api_key.setPlaceholderText("••••••••")
        self.tool_mode = combo(["tools", "json"], settings.tool_mode)
        self.approval = combo(["countdown", "ask", "never"], settings.approval)
        self.a11y = QCheckBox()
        self.a11y.setChecked(settings.use_accessibility)
        self.stt = combo(["local", "openai", "off"], settings.stt)
        self.voice_lang = field(settings.language)
        self.voice_lang.setPlaceholderText("tr")
        self.speak = QCheckBox()
        self.speak.setChecked(settings.speak_replies)
        self.ui_lang = QComboBox()
        for code, label in (("", t("auto")), ("tr", "Türkçe"), ("en", "English")):
            self.ui_lang.addItem(label, code)
        self.ui_lang.setCurrentIndex(max(0, self.ui_lang.findData(settings.ui_language)))

        hint = QLabel(t("api_key_hint"))
        hint.setObjectName("status")
        hint.setWordWrap(True)
        hint.setFont(theme.ui_font(8))
        for label, w in (
            ("provider", self.provider), ("model", self.model), ("base_url", self.base_url),
            ("api_key", self.api_key), ("", hint), ("tool_mode", self.tool_mode),
            ("approval", self.approval), ("a11y", self.a11y), ("stt", self.stt),
            ("voice_lang", self.voice_lang), ("speak", self.speak), ("ui_lang", self.ui_lang),
        ):
            lab = QLabel(t(label) if label else "")
            lab.setFont(theme.ui_font(9))
            form.addRow(lab, w)
        inner.addLayout(form)

        self.error = QLabel()
        self.error.setStyleSheet(f"color: {theme.css(theme.RED)};")
        inner.addWidget(self.error)
        btns = QHBoxLayout()
        btns.addStretch(1)
        save = QPushButton(t("save"))
        save.setObjectName("primary")
        save.clicked.connect(self._save)
        btns.addWidget(save)
        inner.addLayout(btns)

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton and self.windowHandle():
            self.windowHandle().startSystemMove()

    def _preset_changed(self, name: str) -> None:
        p = PRESETS[name]
        self.model.setText(p["model"])
        self.base_url.setText(p["base_url"])
        self.tool_mode.setCurrentText("tools")

    def _save(self) -> None:
        s = self.settings
        s.provider = self.provider.currentText()
        p = PRESETS[s.provider]
        model, base = self.model.text().strip(), self.base_url.text().strip()
        s.model = "" if model == p["model"] else model
        s.base_url = "" if base == p["base_url"] else base
        s.tool_mode = self.tool_mode.currentText()
        s.approval = self.approval.currentText()
        s.use_accessibility = self.a11y.isChecked()
        s.stt = self.stt.currentText()
        s.language = self.voice_lang.text().strip()
        s.speak_replies = self.speak.isChecked()
        s.ui_language = self.ui_lang.currentData() or ""
        try:
            key = self.api_key.text().strip()
            if key:
                store_api_key(s.provider, key)
            s.save()
        except Exception as e:
            self.error.setText(t("save_failed", e=e))
            return
        self.accept()


def run_gui(settings: Settings) -> int:
    # Qt makes the process per-monitor DPI aware itself, so screenshot and mouse pixels already agree.
    set_language(detect_language(settings.ui_language))
    app = QApplication.instance() or QApplication(sys.argv)
    app.setApplicationName("Nexora")
    app.setStyleSheet(STYLE)
    app.setFont(theme.ui_font(10))
    bar = CommandBar(settings)
    bar.show()
    bar.place()
    bar.summon()
    QTimer.singleShot(1500, bar.warm_up_voice)
    return app.exec()
