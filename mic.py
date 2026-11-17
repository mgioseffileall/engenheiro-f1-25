"""Microfone sempre aberto; guarda o áudio só entre start() e stop().

Manter o stream aberto evita o atraso de 1-2 s do headset Bluetooth ao trocar
para o modo de chamada (HFP) no começo de cada fala.
"""
import logging
import threading

import numpy as np
import sounddevice as sd

log = logging.getLogger("mic")
TARGET_SR = 16000  # taxa usada pelo Whisper


def _candidates(name_part: str) -> list:
    """Dispositivos de entrada cujo nome contém name_part, na ordem de preferência de API.
    WDM-KS fica por último, mas é o que funciona quando o Windows bloqueia os outros caminhos."""
    if not name_part:
        return [None]
    if name_part.isdigit():
        return [int(name_part)]
    preferencia = ["Windows WASAPI", "MME", "Windows DirectSound", "Windows WDM-KS"]
    achados = []
    for i, d in enumerate(sd.query_devices()):
        nome = d["name"].replace("\n", " ").lower()
        if d["max_input_channels"] > 0 and name_part.lower() in nome:
            api = sd.query_hostapis(d["hostapi"])["name"]
            achados.append((preferencia.index(api) if api in preferencia else 9, i))
    if not achados:
        log.warning("Microfone '%s' não encontrado; usando o padrão do Windows.", name_part)
        return [None]
    return [i for _, i in sorted(achados)]


def list_input_devices() -> list[str]:
    return [f"[{i}] {d['name']}  ({sd.query_hostapis(d['hostapi'])['name']})"
            for i, d in enumerate(sd.query_devices()) if d["max_input_channels"] > 0]


def probe_inputs(filtro: str = "") -> None:
    """Tenta abrir cada microfone por 2 s e mostra se abriu e o nível do som (fale durante o teste)."""
    import time
    for i, d in enumerate(sd.query_devices()):
        if d["max_input_channels"] <= 0 or (filtro and filtro.lower() not in d["name"].lower()):
            continue
        api = sd.query_hostapis(d["hostapi"])["name"]
        niveis = []
        try:
            s = sd.InputStream(device=i, samplerate=int(d["default_samplerate"]), channels=1, dtype="float32",
                               callback=lambda ind, f, t, st: niveis.append(float(np.abs(ind).max())))
            s.start()
            time.sleep(2)
            s.stop()
            s.close()
            nivel = max(niveis) if niveis else 0.0
            print(f"[{i}] OK     nível {nivel:.3f} {'(SOM!)' if nivel > 0.02 else '(silêncio)'} | {d['name']} ({api})")
        except Exception as e:
            print(f"[{i}] FALHOU {str(e)[:60]} | {d['name']} ({api})")


class MicRecorder:
    def __init__(self, device_name: str):
        self._lock = threading.Lock()
        self._chunks: list[np.ndarray] = []
        self._recording = False
        ultimo_erro = None
        for dev in _candidates(device_name):
            info = sd.query_devices(dev, "input")
            api = sd.query_hostapis(info["hostapi"])["name"]
            sr = int(info["default_samplerate"])
            try:
                stream = sd.InputStream(device=dev, samplerate=sr, channels=1,
                                        dtype="float32", callback=self._callback)
                stream.start()
            except Exception as e:
                log.info("Microfone [%s] via %s não abriu (%s); tentando o próximo.", dev, api, str(e)[:60])
                ultimo_erro = e
                continue
            self.device, self.sr, self._stream = dev, sr, stream
            log.info("Microfone: [%s] %s via %s a %d Hz (sempre aberto)",
                     dev, info["name"].replace("\n", " "), api, sr)
            return
        raise RuntimeError(f"nenhum microfone '{device_name}' abriu: {ultimo_erro}")

    def _callback(self, indata, frames, t, status):
        if self._recording:
            with self._lock:
                self._chunks.append(indata[:, 0].copy())

    def start(self) -> None:
        with self._lock:
            self._chunks = []
            self._recording = True

    def stop(self) -> np.ndarray:
        """Para a gravação e devolve o áudio mono float32 a 16 kHz."""
        with self._lock:
            self._recording = False
            audio = np.concatenate(self._chunks) if self._chunks else np.zeros(0, np.float32)
            self._chunks = []
        if self.sr != TARGET_SR and audio.size:
            n = int(audio.size * TARGET_SR / self.sr)
            audio = np.interp(np.linspace(0, audio.size - 1, n), np.arange(audio.size), audio).astype(np.float32)
        return audio
