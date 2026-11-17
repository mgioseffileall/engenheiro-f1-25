"""Recebe a telemetria UDP, decodifica o cabeçalho e conta pacotes por tipo."""
import logging
import socket
import time
from collections import Counter
from typing import Callable

from packets import PacketHeader, expected_size, parse_header

log = logging.getLogger("udp")

PacketHandler = Callable[[PacketHeader, bytes], None]


class TelemetryListener:
    def __init__(self, bind_ip: str, port: int, stats_interval_s: float = 10.0):
        self.bind_ip = bind_ip
        self.port = port
        self.stats_interval_s = stats_interval_s
        self.counts: Counter = Counter()
        self.total = 0
        self.first_packet_at: float | None = None
        self._handlers: list[PacketHandler] = []
        self._on_first: list[Callable[[PacketHeader, tuple], None]] = []
        self._size_warned: set = set()
        self.recorder = None  # CaptureWriter opcional (grava os pacotes brutos)

    def add_handler(self, fn: PacketHandler) -> None:
        self._handlers.append(fn)

    def on_first_packet(self, fn: Callable[[PacketHeader, tuple], None]) -> None:
        self._on_first.append(fn)

    def _open_socket(self) -> socket.socket:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 1 << 20)
        try:
            sock.bind((self.bind_ip, self.port))
        except OSError as e:
            log.error("Não consegui abrir a porta UDP %s:%d (%s). Outro programa está usando a porta?",
                      self.bind_ip, self.port, e)
            raise
        sock.settimeout(1.0)
        log.info("Escutando UDP em %s:%d", self.bind_ip, self.port)
        return sock

    def run(self, stop_after_s: float | None = None) -> None:
        sock = self._open_socket()
        start = last_stats = time.monotonic()
        last_wait_msg = start
        try:
            while True:
                now = time.monotonic()
                if stop_after_s is not None and now - start >= stop_after_s:
                    break
                if now - last_stats >= self.stats_interval_s:
                    self._log_stats(now - last_stats)
                    last_stats = now
                if self.total == 0 and now - last_wait_msg >= 15:
                    log.info("Ainda sem pacotes... Telemetria ligada no jogo? IP/porta certos? Firewall liberado?")
                    last_wait_msg = now
                try:
                    data, addr = sock.recvfrom(4096)
                except socket.timeout:
                    continue
                self._handle(data, addr)
        except KeyboardInterrupt:
            log.info("Interrompido pelo usuário.")
        finally:
            sock.close()
            if self.recorder is not None:
                self.recorder.close()
                log.info("Captura salva em %s", self.recorder.path)
            self._log_stats(None, final=True)

    def _handle(self, data: bytes, addr: tuple) -> None:
        if self.recorder is not None:
            self.recorder.write(data)
        hdr = parse_header(data)
        if hdr is None:
            log.warning("Pacote curto demais (%d bytes) de %s", len(data), addr)
            return
        self.total += 1
        self.counts[hdr.name] += 1

        if self.first_packet_at is None:
            self.first_packet_at = time.time()
            log.info("PRIMEIRO PACOTE de %s:%d | formato=%d jogo=%d versão=%d.%02d tipo=%s carro_jogador=%d",
                     addr[0], addr[1], hdr.packet_format, hdr.game_year, hdr.game_major_version,
                     hdr.game_minor_version, hdr.name, hdr.player_car_index)
            if hdr.packet_format not in (2025, 2026):
                log.warning("Formato %d não suportado. No jogo, use UDP Format 2025.", hdr.packet_format)
            for fn in self._on_first:
                fn(hdr, addr)

        esperado = expected_size(hdr.packet_format, hdr.packet_id)
        chave = (hdr.packet_format, hdr.packet_id)
        if esperado is not None and len(data) != esperado and chave not in self._size_warned:
            self._size_warned.add(chave)
            log.warning("Tamanho inesperado: %s formato %d tem %d bytes (spec: %d)",
                        hdr.name, hdr.packet_format, len(data), esperado)

        for fn in self._handlers:
            try:
                fn(hdr, data)
            except Exception:
                log.exception("Erro no handler do pacote %s", hdr.name)

    def _log_stats(self, interval: float | None, final: bool = False) -> None:
        if self.total == 0:
            if final:
                log.info("Nenhum pacote recebido.")
            return
        detalhes = ", ".join(f"{k}={v}" for k, v in sorted(self.counts.items())) or "nenhum (jogo em menu/pausa?)"
        prefixo = "TOTAL FINAL" if final else f"Últimos {interval:.0f}s"
        log.info("%s: %d pacotes | %s", prefixo, sum(self.counts.values()), detalhes)
        if not final:
            self.counts.clear()
