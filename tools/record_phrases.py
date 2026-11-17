"""Grava você lendo frases fixas, para comparar modelos de transcrição na sua voz real.

Uso: python tools/record_phrases.py
Salva em logs/asr_teste/NN.wav + frases.txt (texto esperado de cada arquivo).
"""
import msvcrt
import os
import sys
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from asr import save_wav  # noqa: E402
from config import config  # noqa: E402
from mic import MicRecorder  # noqa: E402

FRASES = [
    "Como estão os pneus?",
    "Qual o gap para o carro da frente?",
    "Qual o gap para o carro de trás?",
    "Quantas voltas aguenta esse pneu?",
    "Devo parar agora? Qual pneu?",
    "Quanto falta para o segundo colocado?",
    "Vai chover?",
    "Como está o combustível?",
    "Faço o undercut no Norris?",
    "Tem safety car?",
]


def enter(msg: str) -> None:
    while msvcrt.kbhit():  # descarta Enters apertados antes
        msvcrt.getwch()
    input(msg)


def main() -> None:
    pasta = config.log_dir / "asr_teste"
    pasta.mkdir(parents=True, exist_ok=True)
    mic = MicRecorder(config.mic_device)
    linhas = []
    print(f"\nVou mostrar {len(FRASES)} frases. Para cada uma: Enter, leia a frase em voz normal, Enter.\n")
    for n, frase in enumerate(FRASES, 1):
        print(f'[{n}/{len(FRASES)}]  "{frase}"')
        enter("   Enter para começar a falar...")
        mic.start()
        enter("   falando... Enter para parar")
        audio = mic.stop()
        arq = pasta / f"{n:02d}.wav"
        save_wav(arq, audio)
        linhas.append(f"{arq.name}\t{frase}")
        print(f"   salvo ({audio.size / 16000:.1f} s)\n")
    (pasta / "frases.txt").write_text("\n".join(linhas), encoding="utf-8")
    print(f"Pronto! Gravações em {pasta}")


if __name__ == "__main__":
    main()
