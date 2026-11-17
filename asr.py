"""Transcrição local com faster-whisper, em português."""
import logging
import os
import time
import wave
from pathlib import Path

import numpy as np
from faster_whisper import WhisperModel

log = logging.getLogger("asr")

# Vocabulário que ajuda o Whisper a acertar termos de corrida.
PROMPT_INICIAL = ("Rádio de equipe de Fórmula 1. Pneu macio, médio, duro, intermediário, chuva. "
                  "Box, pit stop, undercut, overcut, gap, DRS, ERS, safety car, combustível, desgaste, volta.")


def save_wav(path: Path, audio: np.ndarray, sr: int = 16000) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    pcm = (np.clip(audio, -1, 1) * 32767).astype(np.int16)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(pcm.tobytes())


def load_wav(path: Path) -> np.ndarray:
    with wave.open(str(path), "rb") as w:
        return np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).astype(np.float32) / 32768


def normalize(audio: np.ndarray) -> np.ndarray:
    """Tira o nível DC e ajusta o volume (o microfone Bluetooth costuma gravar baixo)."""
    if audio.size == 0:
        return audio
    audio = audio - float(np.mean(audio))
    pico = float(np.max(np.abs(audio)))
    return (audio * (0.9 / pico)).astype(np.float32) if pico > 1e-4 else audio


class Transcriber:
    def __init__(self, model_size: str, device: str = "cpu", compute_type: str = "int8", beam_size: int = 1):
        t0 = time.perf_counter()
        self.model = WhisperModel(model_size, device=device, compute_type=compute_type,
                                  cpu_threads=os.cpu_count() or 4)
        self.beam_size = beam_size
        log.info("Whisper '%s' carregado em %.1f s (%s/%s, beam %d)",
                 model_size, time.perf_counter() - t0, device, compute_type, beam_size)
        # Aquecimento: a primeira transcrição é sempre mais lenta.
        self.transcribe(np.zeros(16000, dtype=np.float32))

    def transcribe(self, audio: np.ndarray) -> str:
        segments, _ = self.model.transcribe(
            normalize(audio), language="pt", beam_size=self.beam_size, vad_filter=False,
            initial_prompt=PROMPT_INICIAL, condition_on_previous_text=False, without_timestamps=True,
            temperature=0.0,  # sem novas tentativas: elas chegavam a somar 3-4 s
        )
        return " ".join(s.text.strip() for s in segments).strip()
