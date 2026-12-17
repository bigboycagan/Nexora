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
from .widgets import IconButton, NeonPanel, Orb

BAR_WIDTH = 780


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
    notice = Signal(str)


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

        self.mic_btn = IconButton("mic", theme.MAGENTA, tooltip="🎤")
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
        b.notice.connect(lambda s: self._status(s, theme.AMBER))
        self.input.returnPressed.connect(self.submit)
        self.send_btn.clicked.connect(self.submit)
        self.stop_btn.clicked.connect(self.stop)
        self.gear_btn.clicked.connect(self.open_settings)
        self.min_btn.clicked.connect(self.showMinimized)
        self.close_btn.clicked.connect(QApplication.quit)
        self.mic_btn.pressed.connect(self._mic_down)
        self.mic_btn.released.connect(self._mic_up)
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
            executor = Executor(ask_user=self._ask_blocking, action_delay=s.action_delay)
            capturer = ScreenCapturer(monitor=s.monitor, max_side=s.screenshot_max_side)
            self.agent = Agent(s, executor, capturer, confirm=self._confirm_blocking, on_log=self.bridge.log.emit)
        except Exception as e:
            self._status(str(e), theme.RED)
            return
        self._collapse_timer.stop()
        self.feed.clear()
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
        self.summon()
        if mode == "countdown":
            self._countdown_total = self._countdown_left = max(0.5, seconds)
            self._prompt_desc = desc
            self._countdown_tick()
            self._countdown_timer.start()
        else:
            self.orb.progress = 0
            self.prompt_label.setText(f"<b>{t('confirm_ask')}</b><br>{html.escape(desc)}")
        self._relayout()

    def _countdown_tick(self) -> None:
        self.orb.progress = 1 - self._countdown_left / self._countdown_total
        n = int(self._countdown_left + 0.999)
        self.prompt_label.setText(f"<b>{t('confirm_in', n=n)}</b><br>{html.escape(self._prompt_desc)}")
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

    # ------------------------------------------------------------ voice
    def _mic_down(self) -> None:
        try:
            from ..voice import Recorder

            self.recorder = Recorder()
            self.recorder.start()
            self.mic_btn.active = True
            self._prev_state = self.orb.state
            self._set_state("listening")
        except Exception:
            self.recorder = None
            self._status(t("voice_missing"), theme.AMBER)

    def _mic_up(self) -> None:
        if not self.recorder:
            return
        self.mic_btn.active = False
        wav = self.recorder.stop()
        self.recorder = None
        self._set_state("thinking" if self._busy() else "idle")
        self._status(t("transcribing") + "…", theme.TEXT)
        s = self.settings

        def work():
            try:
                from ..voice import Transcriber

                key = s.api_key() if s.provider == "openai" else None
                text = Transcriber(s.stt, s.stt_model, s.language, api_key=key).transcribe(wav)
            except Exception as e:
                self.bridge.notice.emit(f"STT: {e}")
                return
            self.bridge.transcript.emit(text)

        threading.Thread(target=work, daemon=True).start()

    def _on_transcript(self, text: str) -> None:
        if not self._busy():
            self._set_state("idle")
        if text:
            self.input.setText(text)
            self.submit()

    # ------------------------------------------------------------ hotkeys & settings
    def _start_hotkeys(self) -> None:
        try:
            from pynput import keyboard

            self._hotkeys = keyboard.GlobalHotKeys({
                self.settings.hotkey_summon: self.bridge.summon.emit,
                self.settings.hotkey_stop: self.bridge.stop.emit,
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
    return app.exec()
