"""Tiny translation table for the interface (Turkish and English)."""

from __future__ import annotations

import locale

STRINGS = {
    "placeholder": {"en": "What should I do?", "tr": "Ne yapayım?"},
    "placeholder_running": {"en": "Add a note for the agent…", "tr": "Ajana not ekle…"},
    "idle": {"en": "Ready", "tr": "Hazır"},
    "thinking": {"en": "Thinking", "tr": "Düşünüyor"},
    "acting": {"en": "Acting", "tr": "Uyguluyor"},
    "listening": {"en": "Listening — release to send", "tr": "Dinliyorum — bırakınca gönderirim"},
    "transcribing": {"en": "Transcribing", "tr": "Yazıya çeviriyorum"},
    "stopping": {"en": "Stopping…", "tr": "Durduruluyor…"},
    "confirm_in": {"en": "Running in {n}s", "tr": "{n} sn içinde çalışacak"},
    "confirm_ask": {"en": "Allow this action?", "tr": "Bu işleme izin veriyor musun?"},
    "allow": {"en": "Allow", "tr": "İzin ver"},
    "cancel": {"en": "Cancel", "tr": "İptal"},
    "ask_title": {"en": "Nexora asks", "tr": "Nexora soruyor"},
    "send": {"en": "Send", "tr": "Gönder"},
    "no_key": {"en": "No API key for '{p}'. Open settings to add one.",
               "tr": "'{p}' için API anahtarı yok. Ayarlardan ekle."},
    "voice_missing": {"en": 'Voice needs: pip install "nexora[voice]"',
                      "tr": 'Ses için: pip install "nexora[voice]"'},
    "steps": {"en": "{n} steps · {s:.0f}s", "tr": "{n} adım · {s:.0f} sn"},
    "note_added": {"en": "Note sent to the agent", "tr": "Not ajana iletildi"},
    "hint": {"en": "{summon} summon · {voice} talk · {stop} stop · mouse to a corner = emergency stop",
             "tr": "{summon} çağır · {voice} konuş · {stop} durdur · fare köşeye = acil durdurma"},
    "listening_short": {"en": "Listening", "tr": "Dinliyorum"},
    "didnt_hear": {"en": "I didn't catch that", "tr": "Duyamadım"},
    "confirm_short": {"en": "Allow: {d}?", "tr": "İzin: {d}?"},
    # settings
    "settings": {"en": "Settings", "tr": "Ayarlar"},
    "provider": {"en": "Provider", "tr": "Sağlayıcı"},
    "model": {"en": "Model", "tr": "Model"},
    "base_url": {"en": "Base URL", "tr": "Sunucu adresi"},
    "api_key": {"en": "API key", "tr": "API anahtarı"},
    "api_key_hint": {"en": "Stored in Windows Credential Manager. Leave empty to keep the current key.",
                     "tr": "Windows Kimlik Bilgisi Yöneticisi'nde saklanır. Boş bırakırsan mevcut anahtar kalır."},
    "tool_mode": {"en": "Action format", "tr": "Eylem biçimi"},
    "approval": {"en": "Risky actions", "tr": "Riskli işlemler"},
    "a11y": {"en": "Use accessibility tree", "tr": "Erişilebilirlik ağacını kullan"},
    "stt": {"en": "Speech-to-text", "tr": "Konuşmayı yazıya çevirme"},
    "voice_lang": {"en": "Voice language", "tr": "Ses dili"},
    "speak": {"en": "Speak replies aloud", "tr": "Cevapları sesli oku"},
    "ui_lang": {"en": "Interface language", "tr": "Arayüz dili"},
    "auto": {"en": "Automatic", "tr": "Otomatik"},
    "waiting_approval": {"en": "Waiting for your approval", "tr": "Onayını bekliyorum"},
    "save": {"en": "Save", "tr": "Kaydet"},
    "save_failed": {"en": "Could not save: {e}", "tr": "Kaydedilemedi: {e}"},
}

_lang = "en"


def detect_language(pref: str = "") -> str:
    if pref in ("tr", "en"):
        return pref
    try:
        loc = (locale.getlocale()[0] or "").lower()
    except Exception:
        loc = ""
    return "tr" if loc.startswith("tr") or "turkish" in loc else "en"


def set_language(lang: str) -> None:
    global _lang
    _lang = lang if lang in ("tr", "en") else "en"


def t(key: str, **kw) -> str:
    entry = STRINGS.get(key, {})
    text = entry.get(_lang) or entry.get("en") or key
    return text.format(**kw) if kw else text
