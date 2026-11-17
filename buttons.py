"""Botões do volante via evento BUTN: modo diagnóstico e push-to-talk."""
import logging
import time
from typing import Callable

from events import button_status, parse_event
from packets import PacketHeader

log = logging.getLogger("botoes")

EVENT_PACKET_ID = 3


# Tabela "Button flags" do PDF oficial "Data Output from F1 25 v3" (apêndice).
BUTTON_NAMES = {
    0x00000001: "A", 0x00000002: "Y", 0x00000004: "B", 0x00000008: "X",
    0x00000010: "D-pad Esq", 0x00000020: "D-pad Dir", 0x00000040: "D-pad Cima", 0x00000080: "D-pad Baixo",
    0x00000100: "Menu", 0x00000200: "LB", 0x00000400: "RB", 0x00000800: "LT", 0x00001000: "RT",
    0x00002000: "Clique analógico esq (LSB)", 0x00004000: "Clique analógico dir (RSB)",
    0x00008000: "Analógico dir Esq", 0x00010000: "Analógico dir Dir",
    0x00020000: "Analógico dir Cima", 0x00040000: "Analógico dir Baixo", 0x00080000: "Special",
    **{1 << (20 + i): f"UDP Action {i + 1}" for i in range(12)},
}


def bits_ativos(valor: int) -> list[str]:
    return [f"0x{1 << b:08X} {BUTTON_NAMES.get(1 << b, '?')}" for b in range(32) if valor & (1 << b)]


class ButtonMonitor:
    """Recebe pacotes, acompanha o buttonStatus e avisa mudanças.

    diagnostic=True: cada mudança vai para o log (valor bruto, bits apertados
    e soltos) e toca um bipe (agudo ao apertar, grave ao soltar).
    ptt_mask != 0: chama on_ptt_down/on_ptt_up quando esse bit muda.
    """

    def __init__(self, audio, diagnostic: bool, ptt_mask: int,
                 on_ptt_down: Callable[[], None] | None = None,
                 on_ptt_up: Callable[[], None] | None = None,
                 ignore_mask: int = 0,
                 ptt_allowed: Callable[[], bool] | None = None):
        self.audio = audio
        # Se retornar False, o aperto do PTT é ignorado (ex.: Y = limitador no pit lane).
        self.ptt_allowed = ptt_allowed
        self.diagnostic = diagnostic
        self.ignore_mask = ignore_mask  # bits que o diagnóstico ignora (ex.: pedais = LT/RT)
        self.ptt_mask = ptt_mask
        self.on_ptt_down = on_ptt_down
        self.on_ptt_up = on_ptt_up
        self.status = 0
        self.ptt_down = False
        self._butn_desde_mudanca = 0
        self._t_mudanca = time.monotonic()

    def handle(self, hdr: PacketHeader, data: bytes) -> None:
        if hdr.packet_id != EVENT_PACKET_ID:
            return
        ev = parse_event(data)
        if ev.code != "BUTN":
            if self.diagnostic and ev.code not in ("OVTK", "SPTP"):  # esses dois são muito frequentes
                log.info("Evento %s", ev.code)
            return
        self._butn_desde_mudanca += 1
        novo = button_status(ev)
        if novo == self.status:
            return

        apertados = novo & ~self.status
        soltos = self.status & ~novo
        agora = time.monotonic()
        if self.diagnostic and (apertados | soltos) & ~self.ignore_mask:
            log.info("BUTN 0x%08X (bin %s) | apertou: %s | soltou: %s | %d BUTN em %.2fs desde a última mudança",
                     novo, f"{novo:032b}", bits_ativos(apertados) or "-", bits_ativos(soltos) or "-",
                     self._butn_desde_mudanca, agora - self._t_mudanca)
            if apertados & ~self.ignore_mask:
                self.audio.beep(1200, 0.08)
            if soltos & ~self.ignore_mask:
                self.audio.beep(600, 0.08)
        self.status = novo
        self._butn_desde_mudanca = 0
        self._t_mudanca = agora

        if self.ptt_mask:
            pressionado = bool(novo & self.ptt_mask)
            if pressionado and not self.ptt_down:
                if self.ptt_allowed and not self.ptt_allowed():
                    log.info("PTT ignorado (bloqueado agora, ex.: no pit lane)")
                    return
                self.ptt_down = True
                log.info("PTT apertado")
                if self.on_ptt_down:
                    self.on_ptt_down()
            elif not pressionado and self.ptt_down:
                self.ptt_down = False
                log.info("PTT solto")
                if self.on_ptt_up:
                    self.on_ptt_up()
