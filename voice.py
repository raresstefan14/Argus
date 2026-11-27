"""
voice.py — Offline speech-to-text (faster-whisper) and text-to-speech
(pyttsx3, using the system's native voices). No audio ever leaves this
machine - the whisper model downloads once on first use and then runs
fully offline.
"""

import numpy as np
import sounddevice as sd
import threading

_whisper_model = None

SAMPLE_RATE = 16000
_recording_state = {"stream": None, "frames": None, "lock": None}


def _get_whisper_model():
    global _whisper_model
    if _whisper_model is None:
        from faster_whisper import WhisperModel
        # "base" balances speed/accuracy on CPU. First run downloads the model
        # (~150MB) and caches it locally - no internet needed after that.
        _whisper_model = WhisperModel("base", device="cpu", compute_type="int8")
    return _whisper_model


def record_audio(duration: float = 5.0, samplerate: int = SAMPLE_RATE) -> np.ndarray:
    """Records from the default microphone for a fixed duration."""
    audio = sd.rec(int(duration * samplerate), samplerate=samplerate, channels=1, dtype="int16")
    sd.wait()
    return audio.flatten()


def start_recording(samplerate: int = SAMPLE_RATE) -> None:
    """Starts recording from the microphone in the background, accumulating audio
    until stop_recording_and_transcribe() is called."""
    frames = []
    lock = threading.Lock()

    def callback(indata, frame_count, time_info, status):
        with lock:
            frames.append(indata.copy())

    stream = sd.InputStream(samplerate=samplerate, channels=1, dtype="int16", callback=callback)
    stream.start()
    _recording_state["stream"] = stream
    _recording_state["frames"] = frames
    _recording_state["lock"] = lock


def stop_recording_and_transcribe(samplerate: int = SAMPLE_RATE) -> str:
    """Stops the in-progress recording and transcribes whatever was captured."""
    stream = _recording_state.get("stream")
    if stream is None:
        return ""
    stream.stop()
    stream.close()
    frames = _recording_state["frames"]
    _recording_state["stream"] = None
    if not frames:
        return ""
    audio = np.concatenate(frames, axis=0).flatten()
    return transcribe_audio(audio, samplerate)


def transcribe_audio(audio: np.ndarray, samplerate: int = SAMPLE_RATE) -> str:
    """Transcribes recorded audio to text using a local Whisper model."""
    model = _get_whisper_model()
    audio_float = audio.astype(np.float32) / 32768.0
    segments, _info = model.transcribe(audio_float, language=None)
    text = " ".join(segment.text.strip() for segment in segments)
    return text.strip()


def record_and_transcribe(duration: float = 5.0) -> str:
    audio = record_audio(duration)
    return transcribe_audio(audio)


def speak_text(text: str) -> None:
    """Reads text aloud using the system's offline TTS voices. Initializes its own
    COM apartment since this is meant to be called from a background thread on
    Windows, where SAPI5 (used by pyttsx3) requires per-thread COM initialization."""
    try:
        import pythoncom
        pythoncom.CoInitialize()
    except ImportError:
        pythoncom = None

    try:
        import pyttsx3
        engine = pyttsx3.init()
        engine.setProperty("rate", 175)
        engine.say(text)
        engine.runAndWait()
    finally:
        if pythoncom:
            pythoncom.CoUninitialize()
