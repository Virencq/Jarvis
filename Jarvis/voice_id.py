"""Lightweight owner-only voice identification for Jarvis (optional ONNX).

Uses WeSpeaker ResNet34 (VoxCeleb, CC BY 4.0) via onnxruntime + numpy (~26 MB model).
No PyTorch, no Whisper, no Rust. Strips silent frames before embedding so trailing
pause silence does not dilute the speaker similarity score.
"""

from __future__ import annotations

import hashlib
import logging
import os
from functools import lru_cache
from pathlib import Path

log = logging.getLogger("jarvis.voice_id")

SR = 16000
MIN_SECONDS = 0.6
URL = (
    "https://huggingface.co/Wespeaker/wespeaker-voxceleb-resnet34-LM"
    "/resolve/main/voxceleb_resnet34_LM.onnx"
)
SHA256 = "7bb2f06e9df17cdf1ef14ee8a15ab08ed28e8d0ef5054ee135741560df2ec068"

LINES = [
    "Jarvis, what is the weather like today?",
    "Jarvis, open Notepad and tell me the time.",
    "Jarvis, set a timer for ten minutes.",
]


def _dir() -> Path:
    home = Path(os.environ.get("JARVIS_HOME") or (Path.home() / ".jarvis"))
    return home / "voiceid"


def model_path() -> Path:
    return _dir() / "voxceleb_resnet34_LM.onnx"


def print_path() -> Path:
    return _dir() / "owner.npy"


def is_installed() -> bool:
    try:
        import numpy  # noqa: F401
        import onnxruntime  # noqa: F401

        return True
    except ImportError:
        return False


def ensure_model() -> bool:
    """Download and verify the cached ONNX model if missing or corrupted."""
    import requests

    target = model_path()
    try:
        if target.exists():
            if hashlib.sha256(target.read_bytes()).hexdigest() == SHA256:
                return True
            log.warning("Cached voice model checksum mismatch; re-downloading.")
            target.unlink()
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_suffix(".part")
        with requests.get(URL, stream=True, timeout=120) as r:
            r.raise_for_status()
            h = hashlib.sha256()
            with open(tmp, "wb") as f:
                for chunk in r.iter_content(chunk_size=65536):
                    if chunk:
                        f.write(chunk)
                        h.update(chunk)
        if h.hexdigest() != SHA256:
            tmp.unlink(missing_ok=True)
            log.warning("Downloaded voice model failed checksum check.")
            return False
        tmp.replace(target)
        return True
    except Exception as exc:
        log.warning("Voice model download failed: %s", exc)
        return False


@lru_cache(maxsize=1)
def _mel_bank():
    import numpy as np

    def mel(f):
        return 1127.0 * np.log(1.0 + np.asarray(f) / 700.0)

    edges = np.linspace(mel(20.0), mel(SR / 2), 82)
    bins = mel(np.arange(256) * SR / 512)
    lo, mid, hi = edges[:-2, None], edges[1:-1, None], edges[2:, None]
    up = (bins - lo) / (mid - lo)
    down = (hi - bins) / (hi - mid)
    return np.maximum(0.0, np.minimum(up, down))


def fbank(audio):
    """(frames, 80) mean-normalized log-mel filterbank features (Kaldi/WeSpeaker)."""
    import numpy as np

    x = audio.astype(np.float64) * 32768.0
    n = 1 + (len(x) - 400) // 160
    frames = x[np.arange(400)[None, :] + 160 * np.arange(n)[:, None]]
    frames -= frames.mean(axis=1, keepdims=True)
    frames[:, 1:] -= 0.97 * frames[:, :-1].copy()
    frames[:, 0] *= 0.03
    window = (0.5 - 0.5 * np.cos(2 * np.pi * np.arange(400) / 399)) ** 0.85
    power = np.abs(np.fft.rfft(frames * window, 512)) ** 2
    feats = np.log(np.maximum(power[:, :256] @ _mel_bank().T, 1.19e-7))
    return (feats - feats.mean(axis=0)).astype(np.float32)


def _voiced_audio(audio):
    """Keep voiced 20 ms frames (+/-1 frame pad) so trailing silence does not dilute embeddings."""
    import numpy as np

    n_frames = len(audio) // 320
    if n_frames < 5:
        return audio
    frames = audio[: n_frames * 320].reshape(n_frames, 320)
    rms = np.sqrt((frames.astype(np.float64) ** 2).mean(axis=1))
    peak = float(rms.max())
    if peak <= 0.0:
        return audio
    mask = rms > 0.12 * peak
    padded = mask.copy()
    padded[1:] |= mask[:-1]
    padded[:-1] |= mask[1:]
    kept = frames[padded].reshape(-1)
    return kept if len(kept) >= int(0.5 * SR) else audio


def _speech_seconds(audio) -> float:
    import numpy as np

    n_frames = len(audio) // 320
    if n_frames == 0:
        return 0.0
    frames = audio[: n_frames * 320].reshape(n_frames, 320)
    rms = np.sqrt((frames.astype(np.float64) ** 2).mean(axis=1))
    peak = float(rms.max())
    return float((rms > 0.15 * peak).sum() * 0.02) if peak > 0 else 0.0


@lru_cache(maxsize=1)
def _session():
    import onnxruntime as ort

    return ort.InferenceSession(str(model_path()), providers=["CPUExecutionProvider"])


def embed(audio):
    import numpy as np

    voiced = _voiced_audio(audio)
    out = _session().run(None, {"feats": fbank(voiced)[None]})[0][0]
    return out / np.linalg.norm(out)


def _load_owner():
    import numpy as np

    p = print_path()
    return np.load(p) if p.exists() else None


def active() -> bool:
    return is_installed() and model_path().exists() and print_path().exists()


def enroll(clips: list) -> None:
    """Average unit embeddings across enrollment clips and save owner.npy atomically."""
    import numpy as np

    mean = np.mean([embed(c) for c in clips], axis=0)
    unit = (mean / np.linalg.norm(mean)).astype(np.float32)
    target = print_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_suffix(".npy.tmp")
    with open(tmp, "wb") as f:
        np.save(f, unit)
    tmp.replace(target)


def forget() -> bool:
    p = print_path()
    existed = p.exists()
    p.unlink(missing_ok=True)
    return existed


def audio_data_to_float(audio_data):
    """Convert speech_recognition.AudioData to 16 kHz mono float32 numpy array."""
    import numpy as np

    raw = audio_data.get_raw_data(convert_rate=SR, convert_width=2)
    return np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0


def verify(audio, threshold: float = 0.3) -> tuple[bool, float | None, float]:
    """Fail-closed owner check returning (accepted, similarity, voiced_seconds)."""
    if not active():
        return False, None, 0.0
    try:
        secs = _speech_seconds(audio)
        if secs < MIN_SECONDS:
            log.info("Voice ID rejected: clip too short (%.2fs < %.2fs)", secs, MIN_SECONDS)
            return False, None, secs
        owner = _load_owner()
        if owner is None:
            return False, None, secs
        sim = float(embed(audio) @ owner)
        ok = sim >= float(threshold)
        log.info("Voice ID score %.2f (threshold %.2f, %.2fs, ok=%s)", sim, threshold, secs, ok)
        return ok, sim, secs
    except Exception as exc:
        log.warning("Voice ID error: %s", exc)
        return False, None, 0.0


def verify_audio_data(audio_data, threshold: float = 0.3) -> tuple[bool, float | None, float]:
    return verify(audio_data_to_float(audio_data), threshold=threshold)
