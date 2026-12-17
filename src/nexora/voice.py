"""Push-to-talk voice input and optional spoken replies.

Install with:  pip install "nexora[voice]"
Local speech-to-text uses faster-whisper (runs on CPU or an NVIDIA GPU, no internet needed).
"""

from __future__ import annotations

import io
import threading
import wave

SAMPLE_RATE = 16000


class Recorder:
    def __init__(self):
        import sounddevice  # noqa: F401  (fail early if voice extras are missing)

        self._frames: list = []
        self._stream = None
        self._lock = threading.Lock()

    def start(self) -> None:
        import sounddevice as sd

        self._frames = []

        def cb(indata, frames, t, status):
            with self._lock:
                self._frames.append(indata.copy())

        self._stream = sd.InputStream(samplerate=SAMPLE_RATE, channels=1, dtype="int16", callback=cb)
        self._stream.start()

    def stop(self) -> bytes:
        """Stop recording and return 16 kHz mono WAV bytes."""
        import numpy as np

        if self._stream is not None:
            self._stream.stop()
            self._stream.close()
            self._stream = None
        with self._lock:
            audio = np.concatenate(self._frames) if self._frames else np.zeros((0, 1), dtype="int16")
        buf = io.BytesIO()
        with wave.open(buf, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(SAMPLE_RATE)
            w.writeframes(audio.tobytes())
        return buf.getvalue()


class Transcriber:
    def __init__(self, mode: str = "local", model: str = "small", language: str = "", api_key: str | None = None):
        self.mode = mode
        self.model_name = model
        self.language = language or None
        self.api_key = api_key
        self._model = None

    def _local(self):
        if self._model is None:
            from faster_whisper import WhisperModel

            try:
                self._model = WhisperModel(self.model_name, device="cuda", compute_type="float16")
            except Exception:
                self._model = WhisperModel(self.model_name, device="cpu", compute_type="int8")
        return self._model

    def transcribe(self, wav: bytes) -> str:
        if self.mode == "off":
            return ""
        if self.mode == "openai":
            from openai import OpenAI

            model = self.model_name if self.model_name not in ("tiny", "base", "small", "medium") else \
                "gpt-4o-mini-transcribe"
            f = io.BytesIO(wav)
            f.name = "speech.wav"
            kwargs = {"language": self.language} if self.language else {}
            res = OpenAI(api_key=self.api_key).audio.transcriptions.create(model=model, file=f, **kwargs)
            return (res.text or "").strip()
        segments, _ = self._local().transcribe(io.BytesIO(wav), language=self.language, vad_filter=True)
        return " ".join(s.text.strip() for s in segments).strip()


def speak(text: str) -> None:
    try:
        import pyttsx3

        engine = pyttsx3.init()
        engine.say(text)
        engine.runAndWait()
    except Exception:
        pass
