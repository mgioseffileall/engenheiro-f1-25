"""Engenheiro de corrida com IA para F1 25 - ponto de entrada.

Uso:
    python main.py                       # rádio completo com a telemetria do Xbox
    python main.py --record              # idem, e grava os pacotes brutos em logs/ (para testes)
    python main.py --test-radio [--replay logs/captura_X.bin]
                                         # testa o rádio sem o jogo: Enter = apertar/soltar o botão
    python main.py --list-devices        # lista dispositivos de áudio (saída e microfone)
    python main.py --test-audio          # fala uma frase de teste no headset
"""
import argparse
import logging
import os
import sys
import threading
import time
from datetime import datetime
from pathlib import Path

from audio_out import AudioOut, list_output_devices
from buttons import ButtonMonitor
from capture import CaptureWriter, read_capture
from config import config
from log_setup import setup_logging
from mic import list_input_devices
from packets import parse_header
from race_state import RaceState
from udp_listener import TelemetryListener

log = logging.getLogger("main")


def log_summary_periodically(state: RaceState, interval_s: float) -> None:
    """Grava o resumo do estado no log a cada interval_s, enquanto chegam dados."""
    while True:
        time.sleep(interval_s)
        if state.has_data and time.time() - state.updated_at < 5:
            log.info("RESUMO DO ESTADO:\n%s", state.summary())


def build_radio(audio, state):
    """Carrega microfone, Whisper e LLM. Retorna None se faltar algo (o resto continua funcionando)."""
    if not os.getenv("ANTHROPIC_API_KEY"):
        log.error("ANTHROPIC_API_KEY não definida no .env: rádio por voz desligado.")
        return None
    from asr import Transcriber
    from llm import Engineer
    from mic import MicRecorder
    from radio import Radio
    try:
        mic = MicRecorder(config.mic_device)
    except Exception as e:
        log.error("Não consegui abrir o microfone '%s' (%s). Confira em Configurações > Som > Entrada "
                  "se ele aparece e a barra mexe quando você fala. Rádio por voz desligado.", config.mic_device, e)
        audio.say("Microfone indisponível.")
        return None
    asr = Transcriber(config.whisper_model, config.whisper_device, config.whisper_compute)
    eng = Engineer(config.llm_model, config.system_prompt_file, config.llm_thinking, config.llm_effort)
    log.info("LLM: %s (thinking=%s, effort=%s)", config.llm_model, config.llm_thinking, config.llm_effort)
    return Radio(audio, mic, asr, eng, state, config.ptt_min_press_s, audio_dir=config.log_dir / "audio")


def test_radio(audio, replay: Path | None) -> None:
    """Rádio sem o jogo: Enter começa a falar, Enter de novo para."""
    state = RaceState()
    if replay:
        for _, data in read_capture(replay):
            hdr = parse_header(data)
            if hdr:
                state.handle(hdr, data)
        state.updated_at = time.time()
        log.info("Estado carregado de %s:\n%s", replay, state.summary())
    radio = build_radio(audio, state)
    if radio is None:
        audio.wait_idle()
        return
    state.on_player_pit_exit.append(radio.on_pit_exit)
    print("\nTESTE DO RÁDIO. Enter = apertar o botão e falar; Enter de novo = soltar. Ctrl+C sai.\n")
    import msvcrt

    def enter(msg):
        while msvcrt.kbhit():  # descarta Enters apertados enquanto a IA respondia
            msvcrt.getwch()
        input(msg)

    while True:
        enter(">> Enter para FALAR...")
        radio.ptt_down()
        enter(">> falando... Enter para SOLTAR")
        radio.ptt_up()
        time.sleep(0.3)
        radio._busy.acquire()  # espera terminar a resposta
        radio._busy.release()
        audio.wait_idle()


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--list-devices", action="store_true", help="lista dispositivos de áudio")
    ap.add_argument("--test-audio", action="store_true", help="toca bipe + frase de teste")
    ap.add_argument("--test-mic", action="store_true", help="testa todos os microfones (fale durante o teste)")
    ap.add_argument("--test-radio", action="store_true", help="testa o rádio pelo teclado, sem o jogo")
    ap.add_argument("--replay", type=Path, help="com --test-radio: carrega o estado de uma captura")
    ap.add_argument("--record", action="store_true", help="grava os pacotes brutos em logs/captura_*.bin")
    ap.add_argument("--seconds", type=float, default=None, help="encerra após N segundos (teste)")
    args = ap.parse_args()

    if args.test_mic:
        from mic import probe_inputs
        print("Testando microfones: FALE sem parar durante o teste (2 s por dispositivo)...\n")
        probe_inputs()
        return

    if args.list_devices:
        print("SAÍDA:\n" + "\n".join(list_output_devices()))
        print("\nMICROFONE:\n" + "\n".join(list_input_devices()))
        return

    log_file = setup_logging(config.log_dir)
    log.info("Log em %s", log_file)
    audio = AudioOut(config.audio_output_device, config.tts_voice, config.tts_rate)

    if args.test_audio:
        audio.beep()
        audio.say("Teste de rádio. Engenheiro na escuta.")
        audio.wait_idle()
        return

    if args.test_radio:
        test_radio(audio, args.replay)
        return

    listener = TelemetryListener(config.udp_bind_ip, config.udp_port, config.stats_interval_s)
    if args.record:
        listener.recorder = CaptureWriter(config.log_dir / f"captura_{datetime.now():%Y%m%d_%H%M%S}.bin")
        log.info("Gravando pacotes em %s", listener.recorder.path)

    def conectado(hdr, addr):
        log.info("Telemetria conectada (origem %s)", addr[0])
        audio.say("Telemetria conectada")

    listener.on_first_packet(conectado)

    # Estado da corrida (registrado antes dos botões, para o PTT saber se está no pit lane).
    state = RaceState()
    listener.add_handler(state.handle)
    threading.Thread(target=log_summary_periodically, args=(state, config.summary_interval_s),
                     name="resumo", daemon=True).start()

    # Rádio por voz (Fase 4). Sem ele, o PTT só bipa.
    radio = build_radio(audio, state)
    if radio:
        state.on_player_pit_exit.append(radio.on_pit_exit)
        on_down, on_up = radio.ptt_down, radio.ptt_up
    else:
        on_down = lambda: audio.beep(1000, 0.1)  # noqa: E731
        on_up = lambda: audio.beep(700, 0.1)  # noqa: E731

    log.info("Botões: diagnóstico=%s, PTT=0x%08X", config.button_diagnostic, config.ptt_button_mask)
    botoes = ButtonMonitor(
        audio, config.button_diagnostic, config.ptt_button_mask,
        on_ptt_down=on_down, on_ptt_up=on_up,
        ignore_mask=config.button_ignore_mask,
        ptt_allowed=lambda: not state.player_in_pit_lane,  # Y = limitador no pit lane
    )
    listener.add_handler(botoes.handle)
    listener.run(stop_after_s=args.seconds)
    audio.wait_idle(timeout=10)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass  # Ctrl+C: sai sem traceback
        sys.exit(0)
