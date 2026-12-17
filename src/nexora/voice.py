"""Push-to-talk voice input and optional spoken replies.

Install with:  pip install "nexora[voice]"
Local speech-to-text uses faster-whisper (runs on CPU or an NVIDIA GPU, no internet needed).
"""

from __future__ import annotations

import io
import threading
import wave

SAMPLE_RATE = 16000
_MODELS: dict = {}  # loaded faster-whisper models, shared by every Transcriber


class EndpointDetector:
    """Decides when the speaker has finished: speech was heard, then `silence` seconds of quiet.

    Levels are normalised RMS values (0..1). The noise floor adapts to the room.
    """

    def __init__(self, silence: float = 1.2, max_wait: float = 8.0, max_total: float = 45.0):
        self.silence = silence
        self.max_wait = max_wait  # give up if nothing is said
        self.max_total = max_total
        self.noise = 0.01
        self.heard = False
        self.start: float | None = None
        self.last_voice: float | None = None

    def threshold(self) -> float:
        return max(0.02, self.noise * 3.0)

    def feed(self, level: float, now: float) -> bool:
        """Feed one level reading; returns True when recording should stop."""
        if self.start is None:
            self.start = now
        if level > self.threshold():
            self.heard = True
            self.last_voice = now
        else:
            self.noise = 0.95 * self.noise + 0.05 * level
        if self.heard and self.last_voice is not None and now - self.last_voice >= self.silence:
            return True
        if not self.heard and now - self.start >= self.max_wait:
            return True
        return now - self.start >= self.max_total


class Recorder:
    def __init__(self):
        import sounddevice  # noqa: F401  (fail early if voice extras are missing)

        self._frames: list = []
        self._stream = None
        self._lock = threading.Lock()
        self.level = 0.0  # latest normalised RMS, for animations and endpointing

    def start(self) -> None:
        import numpy as np
        import sounddevice as sd

        self._frames = []

        def cb(indata, frames, t, status):
            with self._lock:
                self._frames.append(indata.copy())
            rms = float(np.sqrt(np.mean((indata.astype(np.float32) / 32768.0) ** 2))) if len(indata) else 0.0
            self.level = min(1.0, rms * 4.0)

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

    def _local(self, force_cpu: bool = False):
        """Load faster-whisper once per process: GPU if it works, else CPU."""
        from faster_whisper import WhisperModel

        key = (self.model_name, force_cpu)
        if key not in _MODELS:
            model = None
            if not force_cpu:
                try:
                    model = WhisperModel(self.model_name, device="cuda", compute_type="float16")
                except Exception:
                    model = None
            if model is None:
                model = WhisperModel(self.model_name, device="cpu", compute_type="int8")
                key = (self.model_name, True)
            _MODELS[key] = model
            _MODELS[(self.model_name, force_cpu)] = model
        return _MODELS[key]

    def _run_local(self, wav: bytes, force_cpu: bool) -> str:
        segments, _ = self._local(force_cpu).transcribe(io.BytesIO(wav), language=self.language, vad_filter=True)
        return " ".join(s.text.strip() for s in segments).strip()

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
        try:
            return self._run_local(wav, force_cpu=False)
        except Exception:
            # Typical on Windows without NVIDIA CUDA/cuDNN libraries: the GPU model loads but fails
            # on first use. Fall back to the CPU for the rest of the session.
            _MODELS.pop((self.model_name, False), None)
            _MODELS[(self.model_name, False)] = self._local(force_cpu=True)
            return self._run_local(wav, force_cpu=True)

    def warmup(self) -> None:
        """Load (and on first run download) the local model ahead of the first voice command."""
        if self.mode != "local":
            return
        import numpy as np

        silence = io.BytesIO()
        with wave.open(silence, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(SAMPLE_RATE)
            w.writeframes(np.zeros(SAMPLE_RATE // 2, dtype="int16").tobytes())
        self.transcribe(silence.getvalue())


def speak(text: str) -> None:
    try:
        import pyttsx3

        engine = pyttsx3.init()
        engine.say(text)
        engine.runAndWait()
    except Exception:
        pass
