"""Gravação e leitura de capturas brutas da telemetria (para testar sem o jogo).

Formato do arquivo: sequência de registros  <double tempo><uint16 tamanho><bytes do pacote>.
"""
import struct
import time
from pathlib import Path
from typing import Iterator

_REC = struct.Struct("<dH")


class CaptureWriter:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        self._f = open(path, "ab")

    def write(self, data: bytes) -> None:
        self._f.write(_REC.pack(time.time(), len(data)))
        self._f.write(data)

    def close(self) -> None:
        self._f.close()


def read_capture(path: Path) -> Iterator[tuple[float, bytes]]:
    with open(path, "rb") as f:
        while True:
            head = f.read(_REC.size)
            if len(head) < _REC.size:
                return
            t, n = _REC.unpack(head)
            data = f.read(n)
            if len(data) < n:
                return
            yield t, data
