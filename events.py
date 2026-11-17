"""Pacote de eventos (packetId 3, 45 bytes).

Fonte: "F1 25 Telemetry Output Structures.txt" (EA, v11.0):
    struct PacketEventData {
        PacketHeader     m_header;                 // 29 bytes
        uint8            m_eventStringCode[4];     // ex.: "BUTN"
        EventDataDetails m_eventDetails;           // union, 12 bytes
    };
    Buttons: uint32 buttonStatus  // bits dos botões pressionados no momento
"""
import struct
from dataclasses import dataclass

from packets import HEADER_SIZE

EVENT_CODE_OFFSET = HEADER_SIZE          # 29
EVENT_DETAILS_OFFSET = HEADER_SIZE + 4   # 33
_U32 = struct.Struct("<I")

EVENT_NAMES = {
    "SSTA": "Sessão iniciada", "SEND": "Sessão encerrada", "FTLP": "Volta mais rápida",
    "RTMT": "Abandono", "DRSE": "DRS liberado", "DRSD": "DRS desativado",
    "TMPT": "Companheiro nos boxes", "CHQF": "Bandeira quadriculada", "RCWN": "Vencedor",
    "PENA": "Punição", "SPTP": "Speed trap", "STLG": "Luzes de largada", "LGOT": "Luzes apagadas",
    "DTSV": "Drive-through cumprido", "SGSV": "Stop-go cumprido", "FLBK": "Flashback",
    "BUTN": "Botões", "RDFL": "Bandeira vermelha", "OVTK": "Ultrapassagem",
    "SCAR": "Safety car", "COLL": "Colisão",
}


@dataclass(frozen=True)
class EventPacket:
    code: str
    details: bytes  # bytes brutos da union, interpretar conforme o código


def parse_event(data: bytes) -> EventPacket:
    code = data[EVENT_CODE_OFFSET:EVENT_CODE_OFFSET + 4].decode("ascii", errors="replace")
    return EventPacket(code, data[EVENT_DETAILS_OFFSET:])


def button_status(ev: EventPacket) -> int:
    """Valor de Buttons.buttonStatus (uint32) de um evento BUTN."""
    return _U32.unpack_from(ev.details, 0)[0]
