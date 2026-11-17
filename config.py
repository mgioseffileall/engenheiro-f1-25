"""Configuração lida do arquivo .env (com valores padrão)."""
import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")


def _get(name: str, default: str) -> str:
    return os.getenv(name, default).strip()


@dataclass(frozen=True)
class Config:
    udp_bind_ip: str = _get("UDP_BIND_IP", "0.0.0.0")
    udp_port: int = int(_get("UDP_PORT", "20777"))
    audio_output_device: str = _get("AUDIO_OUTPUT_DEVICE", "")
    tts_voice: str = _get("TTS_VOICE", "pt-BR-AntonioNeural")
    tts_rate: str = _get("TTS_RATE", "+10%")
    log_dir: Path = BASE_DIR / _get("LOG_DIR", "logs")
    stats_interval_s: float = float(_get("STATS_INTERVAL_S", "10"))
    summary_interval_s: float = float(_get("SUMMARY_INTERVAL_S", "30"))
    button_diagnostic: bool = _get("BUTTON_DIAGNOSTIC", "1") == "1"
    ptt_button_mask: int = int(_get("PTT_BUTTON_MASK", "0"), 0)  # aceita 0x...
    # Fase 4: rádio por voz
    mic_device: str = _get("MIC_DEVICE", "")
    ptt_min_press_s: float = float(_get("PTT_MIN_PRESS_S", "0.4"))
    whisper_model: str = _get("WHISPER_MODEL", "base")
    whisper_device: str = _get("WHISPER_DEVICE", "cpu")
    whisper_compute: str = _get("WHISPER_COMPUTE", "int8")
    llm_model: str = _get("LLM_MODEL", "claude-haiku-5-5")
    llm_thinking: str = _get("LLM_THINKING", "disabled")  # disabled | adaptive
    llm_effort: str = _get("LLM_EFFORT", "low")
    system_prompt_file: Path = BASE_DIR / _get("SYSTEM_PROMPT_FILE", "prompt_sistema.txt")
    button_ignore_mask: int = int(_get("BUTTON_IGNORE_MASK", "0x1800"), 0)  # LT|RT = pedais no G920


config = Config()
