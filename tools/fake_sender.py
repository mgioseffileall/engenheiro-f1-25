"""Simula o Xbox: envia pacotes UDP falsos (só cabeçalho válido + padding) para testar o listener.

Uso: python tools/fake_sender.py [--host 127.0.0.1] [--port 20777] [--seconds 5] [--format 2025] [--button 0x4000]
"""
import argparse
import os
import socket
import struct
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from packets import HEADER_STRUCT, PACKET_SIZES  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=20777)
    ap.add_argument("--seconds", type=float, default=5)
    ap.add_argument("--format", type=int, default=2025, choices=[2025, 2026])
    ap.add_argument("--button", type=lambda s: int(s, 0), default=0,
                    help="bit do botão a simular (ex.: 0x4000); 0 = não envia BUTN")
    args = ap.parse_args()

    sizes = PACKET_SIZES[args.format]
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    frame, t0 = 0, time.time()

    def header(pid: int) -> bytes:
        return HEADER_STRUCT.pack(args.format, 25, 1, 0, 1, pid, 1234567890, time.time() - t0,
                                  frame, frame, 0, 255)

    while time.time() - t0 < args.seconds:
        for pid in (0, 1, 2, 6, 7, 10):  # tipos enviados a cada frame (aprox.)
            hdr = header(pid)
            sock.sendto(hdr + bytes(sizes[pid] - len(hdr)), (args.host, args.port))
        if args.button:
            # Simula segurar o botão por 1 s a cada 2 s (evento BUTN = id 3).
            status = args.button if (frame // 20) % 2 == 1 else 0
            ev = header(3) + b"BUTN" + struct.pack("<I", status)
            sock.sendto(ev + bytes(sizes[3] - len(ev)), (args.host, args.port))
        frame += 1
        time.sleep(0.05)  # 20 Hz
    print(f"Enviados {frame} frames para {args.host}:{args.port}")


if __name__ == "__main__":
    main()
