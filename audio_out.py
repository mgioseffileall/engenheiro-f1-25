"""Saída de áudio: fala (edge-tts) e bipes, tocados no dispositivo configurado.

- Um stream de saída fica aberto o tempo todo (modo callback, que funciona em
  todas as APIs do Windows, inclusive WDM-KS), alimentado por um buffer FIFO.
- A voz toca enquanto o MP3 ainda está chegando do edge-tts (streaming), e as
  próximas frases já são pedidas em paralelo.
- interrupt() esvazia o buffer e descarta a fila: o som para na hora.
"""
import asyncio
import collections
import logging
import queue
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Callable

import edge_tts
import miniaudio
import numpy as np
import sounddevice as sd

log = logging.getLogger("audio")
_FIM = object()  # marca de fim do MP3 na fila


def list_output_devices() -> list[str]:
    linhas = []
    for i, d in enumerate(sd.query_devices()):
        if d["max_output_channels"] > 0:
            api = sd.query_hostapis(d["hostapi"])["name"]
            linhas.append(f"[{i}] {d['name']}  ({api})")
    return linhas


def _candidates(name_part: str) -> list:
    """Saídas cujo nome contém name_part, na ordem de preferência de API (None = padrão)."""
    if not name_part:
        return [None]
    if name_part.isdigit():
        return [int(name_part)]
    preferencia = ["Windows WASAPI", "MME", "Windows DirectSound", "Windows WDM-KS"]
    achados = []
    for i, d in enumerate(sd.query_devices()):
        if d["max_output_channels"] > 0 and name_part.lower() in d["name"].lower():
            api = sd.query_hostapis(d["hostapi"])["name"]
            achados.append((preferencia.index(api) if api in preferencia else 9, i))
    if not achados:
        log.warning("Dispositivo de áudio '%s' não encontrado; usando o padrão do Windows.", name_part)
        return [None]
    return [i for _, i in sorted(achados)]


class _QueueSource(miniaudio.StreamableSource):
    """Entrega ao decodificador de MP3 os bytes que vão chegando do edge-tts."""

    def __init__(self, q: queue.Queue):
        self.q = q
        self.buf = b""
        self.done = False

    def read(self, num_bytes: int) -> bytes:
        # Espera só até ter ALGUM dado; não segura o decodificador esperando encher o pedido.
        while not self.buf and not self.done:
            self._take(self.q.get())
        while len(self.buf) < num_bytes and not self.done:
            try:
                self._take(self.q.get_nowait())
            except queue.Empty:
                break
        out, self.buf = self.buf[:num_bytes], self.buf[num_bytes:]
        return out

    def _take(self, item) -> None:
        if item is _FIM:
            self.done = True
        else:
            self.buf += item


class AudioOut:
    def __init__(self, device_name: str, voice: str, rate: str):
        self.voice = voice
        self.rate = rate
        self._fifo: collections.deque = collections.deque()  # blocos float32 ou ("marca", callback)
        self._atual = np.zeros(0, np.float32)
        self._lock = threading.Lock()
        self._abrir_saida(device_name)
        self._q: queue.Queue = queue.Queue()
        self._pool = ThreadPoolExecutor(max_workers=3, thread_name_prefix="tts")
        self._gen = 0  # incrementa a cada interrupt(); itens antigos são descartados
        threading.Thread(target=self._worker, name="audio", daemon=True).start()

    def _abrir_saida(self, device_name: str) -> None:
        erro = None
        for dev in _candidates(device_name):
            info = sd.query_devices(dev, "output")
            api = sd.query_hostapis(info["hostapi"])["name"]
            sr = int(info["default_samplerate"])
            try:
                stream = sd.OutputStream(device=dev, samplerate=sr, channels=1, dtype="float32",
                                         latency="low", callback=self._callback)
                stream.start()
            except Exception as e:
                log.info("Saída [%s] via %s não abriu (%s); tentando a próxima.", dev, api, str(e)[:60])
                erro = e
                continue
            self.device, self.sr, self._stream = dev, sr, stream
            log.info("Saída de áudio: [%s] %s via %s a %d Hz", dev, info["name"], api, sr)
            return
        raise RuntimeError(f"nenhuma saída de áudio '{device_name}' abriu: {erro}")

    # --- callback do driver: copia do FIFO para a placa; silêncio se vazio ---
    def _callback(self, outdata, frames, t, status):
        out = outdata[:, 0]
        n = 0
        marcas = []
        with self._lock:
            while n < frames:
                if self._atual.size == 0:
                    if not self._fifo:
                        break
                    item = self._fifo.popleft()
                    if isinstance(item, tuple):
                        marcas.append(item[1])
                        continue
                    self._atual = item
                k = min(frames - n, self._atual.size)
                out[n:n + k] = self._atual[:k]
                self._atual = self._atual[k:]
                n += k
        out[n:] = 0
        for cb in marcas:  # "a voz começou a tocar"
            try:
                cb()
            except Exception:
                pass

    # --- API pública (não bloqueia) ---
    def say(self, text: str, on_start: Callable[[], None] | None = None) -> None:
        mp3_q: queue.Queue = queue.Queue()
        self._pool.submit(self._fetch, text, mp3_q)  # já começa a baixar a voz
        self._q.put((self._gen, "say", (text, mp3_q, on_start)))

    def beep(self, freq: float = 880.0, dur_s: float = 0.12) -> None:
        self._q.put((self._gen, "beep", (freq, dur_s)))

    def interrupt(self) -> None:
        self._gen += 1
        with self._lock:
            self._fifo.clear()
            self._atual = np.zeros(0, np.float32)

    def wait_idle(self, timeout: float = 30.0) -> None:
        fim = time.time() + timeout
        while time.time() < fim and (self._q.unfinished_tasks > 0 or self._fifo or self._atual.size):
            time.sleep(0.05)

    # --- interno ---
    def _push(self, item, gen: int) -> bool:
        if gen != self._gen:
            return False
        with self._lock:
            self._fifo.append(item)
        return True

    def _worker(self) -> None:
        while True:
            gen, kind, arg = self._q.get()
            try:
                if gen != self._gen:
                    continue  # descartado por interrupt()
                if kind == "beep":
                    freq, dur = arg
                    t = np.arange(int(self.sr * dur)) / self.sr
                    fade = np.minimum(1, np.minimum(t, dur - t) / 0.01)  # evita estalo
                    self._push((0.3 * np.sin(2 * np.pi * freq * t) * fade).astype(np.float32), gen)
                elif kind == "say":
                    self._decode_stream(*arg, gen=gen)
            except Exception:
                log.exception("Falha no áudio (%s)", kind)
            finally:
                self._q.task_done()

    def _decode_stream(self, text: str, mp3_q: queue.Queue, on_start, gen: int) -> None:
        pcm = miniaudio.stream_any(_QueueSource(mp3_q), source_format=miniaudio.FileFormat.MP3,
                                   output_format=miniaudio.SampleFormat.FLOAT32,
                                   nchannels=1, sample_rate=self.sr, frames_to_read=1024)
        primeiro = True
        for bloco in pcm:
            if primeiro:
                primeiro = False
                if on_start and not self._push(("marca", on_start), gen):
                    return
            if not self._push(np.frombuffer(bloco, dtype=np.float32).copy(), gen):
                return

    def _fetch(self, text: str, mp3_q: queue.Queue) -> None:
        """Baixa o MP3 do edge-tts em pedaços e coloca na fila (roda no pool)."""
        t0 = time.perf_counter()
        try:
            asyncio.run(self._fetch_async(text, mp3_q, t0))
        except Exception:
            log.exception("Falha no edge-tts: '%s'", text)
        finally:
            mp3_q.put(_FIM)

    async def _fetch_async(self, text: str, mp3_q: queue.Queue, t0: float) -> None:
        com = edge_tts.Communicate(text, self.voice, rate=self.rate)
        primeiro = True
        async for chunk in com.stream():
            if chunk["type"] == "audio":
                if primeiro:
                    primeiro = False
                    log.info("TTS 1º pedaço em %.0f ms: '%s'", (time.perf_counter() - t0) * 1000, text)
                mp3_q.put(chunk["data"])
