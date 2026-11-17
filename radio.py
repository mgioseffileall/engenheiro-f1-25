"""Rádio de equipe: segura o botão, fala, solta; a IA responde por voz.

Fluxo: PTT apertado -> bipe + grava | PTT solto -> bipe -> transcreve -> LLM (streaming)
-> fala frase a frase. Mede e registra no log o tempo de cada etapa.
"""
import logging
import threading
import time
from datetime import datetime

log = logging.getLogger("radio")


class Radio:
    def __init__(self, audio, mic, asr, engineer, state, min_press_s: float, audio_dir=None):
        self.audio_dir = audio_dir
        self.audio = audio
        self.mic = mic
        self.asr = asr
        self.engineer = engineer
        self.state = state
        self.min_press_s = min_press_s
        self._t_down = 0.0
        self._busy = threading.Lock()
        self._gen = 0  # incrementa a cada aperto: respostas de gerações antigas são canceladas

    # ---------------------------------------------------------------- PTT
    def ptt_down(self) -> None:
        self._t_down = time.perf_counter()
        self._gen += 1                  # cancela a resposta anterior (pipeline e áudio)
        self.audio.interrupt()          # corta a resposta anterior, se estiver falando
        self.mic.start()
        self.audio.beep(1000, 0.08)

    def ptt_up(self) -> None:
        segurou = time.perf_counter() - self._t_down
        audio = self.mic.stop()
        if segurou < self.min_press_s:
            log.info("Toque curto (%.2f s) ignorado", segurou)
            return
        self.audio.beep(700, 0.08)
        threading.Thread(target=self._process, args=(audio, segurou, self._gen),
                         name="radio", daemon=True).start()

    # ---------------------------------------------------------------- pipeline
    def _process(self, audio, segurou: float, gen: int) -> None:
        # A resposta anterior percebe que foi cancelada e libera o lock rapidamente.
        if not self._busy.acquire(timeout=10):
            log.warning("Resposta anterior não terminou a tempo; pergunta ignorada.")
            return
        cancelada = lambda: gen != self._gen  # noqa: E731
        try:
            if cancelada():
                return
            t0 = time.perf_counter()
            tm: dict = {"fala_s": segurou}

            texto = self.asr.transcribe(audio)
            tm["transcricao_ms"] = (time.perf_counter() - t0) * 1000
            log.info("Piloto disse: '%s'", texto)
            if self.audio_dir is not None:  # guarda a fala para avaliar a transcrição depois
                from asr import save_wav
                arq = self.audio_dir / f"pergunta_{datetime.now():%Y%m%d_%H%M%S}.wav"
                save_wav(arq, audio)
                log.info("Áudio da pergunta salvo em %s", arq)
            if cancelada():
                log.info("Pergunta cancelada (piloto apertou o rádio de novo).")
                return
            if not texto:
                self.audio.say("Não entendi, repete.")
                return

            primeiro_audio = threading.Event()

            def marca_audio():
                if not primeiro_audio.is_set():
                    tm["ate_primeiro_audio_ms"] = (time.perf_counter() - t0) * 1000
                    primeiro_audio.set()

            n = 0
            for frase in self.engineer.ask(texto, self.state.summary(), tm):
                if cancelada():  # sair do loop fecha o streaming do LLM
                    log.info("Resposta cancelada no meio (piloto apertou o rádio de novo).")
                    return
                if n == 0:
                    tm["primeira_frase_ms"] = (time.perf_counter() - t0) * 1000
                self.audio.say(frase, on_start=marca_audio)
                n += 1
            if n == 0:
                self.audio.say("Sem resposta agora.")

            if self.engineer.last_recommended:
                self.state.recommended_compound = self.engineer.last_recommended
                log.info("Composto recomendado guardado: %s", self.engineer.last_recommended)

            # Espera o primeiro áudio só para medir a latência; desiste se for cancelado.
            fim = time.perf_counter() + 15
            while not primeiro_audio.wait(timeout=0.1):
                if cancelada() or time.perf_counter() > fim:
                    return
            log.info("LATÊNCIA | fala %.1fs | transcrição %.0f ms | LLM 1º token %.0f ms | 1ª frase pronta %.0f ms"
                     " | LLM total %.0f ms | soltar->1º áudio %.0f ms",
                     tm["fala_s"], tm["transcricao_ms"], tm.get("llm_primeiro_token_ms", -1),
                     tm.get("primeira_frase_ms", -1), tm.get("llm_total_ms", -1),
                     tm.get("ate_primeiro_audio_ms", -1))
        except Exception:
            log.exception("Falha no rádio")
            self.audio.say("Rádio com problema.")
        finally:
            self._busy.release()

    # ---------------------------------------------------------------- checagem pós-pit
    def on_pit_exit(self, antes: str | None, depois: str | None) -> None:
        """Compara o pneu calçado com o recomendado e avisa por voz."""
        rec = self.state.recommended_compound
        if not depois:
            return
        calcado = depois.split(" (")[0]  # "médio (C3)" -> "médio"
        if rec is None:
            log.info("Saída do pit com %s (sem recomendação prévia)", depois)
            return
        if calcado == rec:
            self.audio.say(f"Pneu {calcado} confirmado.")
        else:
            self.audio.say(f"Atenção: saiu com {calcado}, eu tinha recomendado {rec}.")
        log.info("Checagem pós-pit: recomendado=%s calçado=%s", rec, depois)
        self.state.recommended_compound = None
