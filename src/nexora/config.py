"""Settings: loaded from config.toml, environment variables and the OS keyring.

API keys are never written to config.toml. They come from an environment variable
(e.g. OPENAI_API_KEY) or from Windows Credential Manager via `keyring`.
"""

from __future__ import annotations

import os
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path

if sys.version_info >= (3, 11):
    import tomllib
else:  # pragma: no cover
    import tomli as tomllib

import tomli_w

KEYRING_SERVICE = "nexora"

# Provider presets. "kind" picks the client implementation.
PRESETS: dict[str, dict[str, str]] = {
    "openai": {
        "kind": "openai_responses",
        "model": "gpt-6.1-terra",
        "base_url": "",
        "key_env": "OPENAI_API_KEY",
    },
    "anthropic": {
        "kind": "anthropic",
        "model": "claude-sonnet-5-5",
        "base_url": "",
        "key_env": "ANTHROPIC_API_KEY",
    },
    "gemini": {
        "kind": "openai_chat",
        "model": "gemini-flash-latest",
        "base_url": "https://generativelanguage.googleapis.com/v1beta/openai/",
        "key_env": "GEMINI_API_KEY",
    },
    "openrouter": {
        "kind": "openai_chat",
        "model": "qwen/qwen3-vl-235b-a22b-instruct",
        "base_url": "https://openrouter.ai/api/v1",
        "key_env": "OPENROUTER_API_KEY",
    },
    "ollama": {
        "kind": "openai_chat",
        "model": "qwen3-vl:8b",
        "base_url": "http://localhost:11434/v1",
        "key_env": "",
    },
    "lmstudio": {
        "kind": "openai_chat",
        "model": "qwen3-vl-8b-instruct",
        "base_url": "http://localhost:1234/v1",
        "key_env": "",
    },
    "custom": {
        "kind": "openai_chat",
        "model": "",
        "base_url": "http://localhost:8000/v1",
        "key_env": "NEXORA_API_KEY",
    },
}


def config_dir() -> Path:
    if os.name == "nt":
        base = Path(os.environ.get("APPDATA", Path.home() / "AppData" / "Roaming"))
    else:
        base = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
    return base / "Nexora"


def config_path() -> Path:
    return Path(os.environ.get("NEXORA_CONFIG", config_dir() / "config.toml"))


@dataclass
class Settings:
    provider: str = "openai"
    model: str = ""  # empty = preset default
    base_url: str = ""  # empty = preset default
    # How the model is asked for actions: "tools" (native function calling) or
    # "json" (plain text JSON, for local models without tool support).
    tool_mode: str = "tools"
    max_steps: int = 40
    # Long side of the screenshot sent to the model, in pixels. Smaller = faster & cheaper.
    screenshot_max_side: int = 1366
    # How many recent screenshots stay in the conversation (older ones are dropped).
    keep_screenshots: int = 2
    # Send the accessibility (UI Automation) element list alongside the screenshot.
    use_accessibility: bool = True
    max_elements: int = 120
    # Approval for risky actions (send, delete, buy, ...):
    #   "countdown" - show a short cancellable countdown, then go
    #   "ask"       - always ask yes/no
    #   "never"     - don't ask (not recommended)
    approval: str = "countdown"
    countdown_seconds: float = 3.0
    # Pause after each action so the UI can update.
    action_delay: float = 0.35
    monitor: int = 1  # 1 = primary monitor (mss numbering)
    hotkey_summon: str = "<ctrl>+<alt>+<space>"
    hotkey_stop: str = "<ctrl>+<alt>+x"
    hotkey_voice: str = "<ctrl>+<alt>+v"  # tap to talk, stops by itself when you pause
    # Voice
    stt: str = "local"  # "local" (faster-whisper) | "openai" | "off"
    stt_model: str = "small"
    language: str = ""  # e.g. "tr"; empty = auto-detect
    speak_replies: bool = False
    ui_language: str = ""  # "tr" | "en"; empty = follow Windows
    temperature: float = 0.2
    extra: dict = field(default_factory=dict)

    # ---- derived values -------------------------------------------------
    @property
    def preset(self) -> dict[str, str]:
        if self.provider not in PRESETS:
            raise ValueError(f"Unknown provider '{self.provider}'. Choose one of: {', '.join(PRESETS)}")
        return PRESETS[self.provider]

    @property
    def kind(self) -> str:
        return self.preset["kind"]

    @property
    def effective_model(self) -> str:
        return self.model or self.preset["model"]

    @property
    def effective_base_url(self) -> str:
        return self.base_url or self.preset["base_url"]

    def api_key(self) -> str | None:
        env = self.preset.get("key_env") or ""
        if env and os.environ.get(env):
            return os.environ[env]
        if os.environ.get("NEXORA_API_KEY"):
            return os.environ["NEXORA_API_KEY"]
        try:
            import keyring

            return keyring.get_password(KEYRING_SERVICE, self.provider)
        except Exception:
            return None

    # ---- persistence ----------------------------------------------------
    @classmethod
    def load(cls, path: Path | None = None) -> Settings:
        path = path or config_path()
        data: dict = {}
        if path.exists():
            with open(path, "rb") as fh:
                data = tomllib.load(fh)
        known = {k: v for k, v in data.items() if k in cls.__dataclass_fields__}
        return cls(**known)

    def save(self, path: Path | None = None) -> Path:
        path = path or config_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "wb") as fh:
            tomli_w.dump(asdict(self), fh)
        return path


def store_api_key(provider: str, key: str) -> None:
    import keyring

    keyring.set_password(KEYRING_SERVICE, provider, key)
