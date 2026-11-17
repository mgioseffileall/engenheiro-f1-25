"""Decodificação dos pacotes UDP do F1 25.

Fonte: especificação oficial EA "F1 25 Telemetry Output Structures.txt" e
"2026 Season Pack Telemetry Output Structures.txt" (EA Forums, versão 11.0).
Todos os structs são little-endian e empacotados (sem padding).
"""
import struct
from dataclasses import dataclass

# struct PacketHeader (29 bytes)
#   uint16 m_packetFormat            // 2025 (F1 25) ou 2026 (2026 Season Pack)
#   uint8  m_gameYear
#   uint8  m_gameMajorVersion
#   uint8  m_gameMinorVersion
#   uint8  m_packetVersion
#   uint8  m_packetId
#   uint64 m_sessionUID
#   float  m_sessionTime
#   uint32 m_frameIdentifier
#   uint32 m_overallFrameIdentifier
#   uint8  m_playerCarIndex
#   uint8  m_secondaryPlayerCarIndex  // 255 se não houver
HEADER_STRUCT = struct.Struct("<HBBBBBQfIIBB")
HEADER_SIZE = 29
assert HEADER_STRUCT.size == HEADER_SIZE

PACKET_NAMES = {
    0: "Motion",
    1: "Session",
    2: "LapData",
    3: "Event",
    4: "Participants",
    5: "CarSetups",
    6: "CarTelemetry",
    7: "CarStatus",
    8: "FinalClassification",
    9: "LobbyInfo",
    10: "CarDamage",
    11: "SessionHistory",
    12: "TyreSets",
    13: "MotionEx",
    14: "TimeTrial",
    15: "LapPositions",
    16: "CarTelemetry2",  # só no formato 2026
}

# Tamanho total (com cabeçalho) de cada pacote, por m_packetFormat.
PACKET_SIZES = {
    2025: {0: 1349, 1: 753, 2: 1285, 3: 45, 4: 1284, 5: 1133, 6: 1352, 7: 1239,
           8: 1042, 9: 954, 10: 1041, 11: 1460, 12: 231, 13: 273, 14: 101, 15: 1131},
    2026: {0: 1325, 1: 926, 2: 1399, 3: 45, 4: 1470, 5: 1233, 6: 1448, 7: 1445,
           8: 1134, 9: 1062, 10: 1133, 11: 1460, 12: 231, 13: 273, 14: 104, 15: 1231,
           16: 269},
}


@dataclass(frozen=True)
class PacketHeader:
    packet_format: int
    game_year: int
    game_major_version: int
    game_minor_version: int
    packet_version: int
    packet_id: int
    session_uid: int
    session_time: float
    frame_identifier: int
    overall_frame_identifier: int
    player_car_index: int
    secondary_player_car_index: int

    @property
    def name(self) -> str:
        return PACKET_NAMES.get(self.packet_id, f"Desconhecido({self.packet_id})")


def parse_header(data: bytes) -> PacketHeader | None:
    if len(data) < HEADER_SIZE:
        return None
    return PacketHeader(*HEADER_STRUCT.unpack_from(data, 0))


def expected_size(packet_format: int, packet_id: int) -> int | None:
    return PACKET_SIZES.get(packet_format, {}).get(packet_id)
