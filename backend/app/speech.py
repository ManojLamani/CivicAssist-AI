import io
import os
from functools import lru_cache
from threading import BoundedSemaphore

import numpy as np

speech_gate = BoundedSemaphore(1)


@lru_cache
def speech_model():
    from faster_whisper import WhisperModel
    from huggingface_hub import snapshot_download

    model_path = snapshot_download(
        "Systran/faster-whisper-small",
        revision="536b0662742c02347bc0e980a01041f333bce120",
        allow_patterns=["*.json", "*.txt", "*.bin"],
    )
    return WhisperModel(
        os.getenv("WHISPER_MODEL") or model_path,
        device="cpu",
        compute_type="int8",
        cpu_threads=int(os.getenv("MODEL_THREADS", "2")),
    )


def decode_audio(data):
    import av

    if len(data) > 20 * 1024 * 1024:
        raise ValueError("Recording exceeds 20 MB")
    try:
        return _decode(data, av)
    except av.error.FFmpegError as exc:
        raise ValueError("Recording is not a supported audio file") from exc


def _decode(data, av):
    with av.open(io.BytesIO(data)) as container:
        if not container.streams.audio:
            raise ValueError("No audio stream found")
        resampler = av.AudioResampler(format="s16", layout="mono", rate=16000)
        total = 0
        chunks = []
        for frame in container.decode(container.streams.audio[0]):
            for converted in resampler.resample(frame):
                total += converted.samples
                if total > 120 * 16000:
                    raise ValueError("Recording exceeds two minutes")
                chunks.append(converted.to_ndarray().reshape(-1))
    if not chunks:
        raise ValueError("No audio samples found")
    return np.concatenate(chunks).astype(np.float32) / 32768.0


def transcribe(data, language=None):
    audio = decode_audio(data)
    if not speech_gate.acquire(timeout=1):
        raise RuntimeError("Speech service is busy")
    try:
        segments, info = speech_model().transcribe(
            audio, language=language, vad_filter=True, beam_size=3
        )
        text = " ".join(segment.text.strip() for segment in segments).strip()
        if not text:
            raise ValueError("No speech was detected")
        if len(text) > 5000:
            raise ValueError("Transcript exceeds 5000 characters")
        return {"text": text, "language": info.language}
    finally:
        speech_gate.release()
