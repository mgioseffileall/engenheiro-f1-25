"""Reproduz uma captura (logs/captura_*.bin) no RaceState e imprime o resumo.

Uso: python tools/replay.py logs/captura_XXXX.bin [--every 30]
  --every N : imprime o resumo a cada N segundos de captura (0 = só no fim)
"""
import argparse
import logging
import os
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from capture import read_capture  # noqa: E402
from packets import expected_size, parse_header  # noqa: E402
from race_state import RaceState  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("arquivo", type=Path)
    ap.add_argument("--every", type=float, default=0)
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(name)s: %(message)s")

    state = RaceState()
    state.on_player_pit_exit.append(lambda a, d: print(f"*** SAÍDA DO PIT DO JOGADOR: {a} -> {d}"))
    contagem, tamanhos_errados = Counter(), Counter()
    t0 = proximo = None
    for t, data in read_capture(args.arquivo):
        hdr = parse_header(data)
        if hdr is None:
            continue
        contagem[hdr.name] += 1
        esp = expected_size(hdr.packet_format, hdr.packet_id)
        if esp is not None and esp != len(data):
            tamanhos_errados[hdr.name] += 1
        state.handle(hdr, data)
        if t0 is None:
            t0, proximo = t, t + args.every
        if args.every and t >= proximo and state.has_data:
            print(f"\n===== t+{t - t0:.0f}s =====\n{state.summary()}")
            proximo = t + args.every

    print(f"\nPacotes: {dict(contagem)}")
    print(f"Tamanhos fora da spec: {dict(tamanhos_errados) or 'nenhum'}")
    print(f"\n===== RESUMO FINAL =====\n{state.summary()}")


if __name__ == "__main__":
    main()
