"""Parsers dos pacotes do F1 25 (formato 2025).

Fonte: docs/f1_25_structures.txt ("F1 25 Telemetry Output Structures.txt", EA).
Little-endian e sem padding. Cada struct tem o tamanho conferido com a spec
no import (assert), para pegar qualquer erro de layout cedo.

Ordem dos arrays de roda (spec, FAQ): 0 = RL, 1 = RR, 2 = FL, 3 = FR.
"""
import struct
from types import SimpleNamespace

from packets import HEADER_SIZE

NUM_CARS = 22


class Rec:
    """Struct C descrito como lista de (nome, formato). Formato com contagem
    (ex.: '4f') vira tupla; '32s' vira bytes."""

    def __init__(self, fields: list[tuple[str, str]]):
        self.fields = fields
        self.st = struct.Struct("<" + "".join(f for _, f in fields))
        self.size = self.st.size
        self._layout = []
        for name, fmt in fields:
            n = int(fmt[:-1]) if len(fmt) > 1 and fmt[-1] != "s" else 1
            self._layout.append((name, n))

    def unpack(self, data: bytes, offset: int) -> SimpleNamespace:
        vals = self.st.unpack_from(data, offset)
        out, i = {}, 0
        for name, n in self._layout:
            out[name] = vals[i] if n == 1 else tuple(vals[i:i + n])
            i += n
        return SimpleNamespace(**out)


def _check(name: str, total: int, expected: int) -> None:
    assert total == expected, f"{name}: {total} bytes, spec diz {expected}"


# ---------------------------------------------------------------- Session (1)
_SESSION_A = Rec([
    ("weather", "B"), ("trackTemperature", "b"), ("airTemperature", "b"), ("totalLaps", "B"),
    ("trackLength", "H"), ("sessionType", "B"), ("trackId", "b"), ("formula", "B"),
    ("sessionTimeLeft", "H"), ("sessionDuration", "H"), ("pitSpeedLimit", "B"), ("gamePaused", "B"),
    ("isSpectating", "B"), ("spectatorCarIndex", "B"), ("sliProNativeSupport", "B"),
    ("numMarshalZones", "B"),
])
_MARSHAL = Rec([("zoneStart", "f"), ("zoneFlag", "b")])
_SESSION_B = Rec([("safetyCarStatus", "B"), ("networkGame", "B"), ("numWeatherForecastSamples", "B")])
_FORECAST = Rec([
    ("sessionType", "B"), ("timeOffset", "B"), ("weather", "B"), ("trackTemperature", "b"),
    ("trackTemperatureChange", "b"), ("airTemperature", "b"), ("airTemperatureChange", "b"),
    ("rainPercentage", "B"),
])
_SESSION_C = Rec([
    ("forecastAccuracy", "B"), ("aiDifficulty", "B"), ("seasonLinkIdentifier", "I"),
    ("weekendLinkIdentifier", "I"), ("sessionLinkIdentifier", "I"), ("pitStopWindowIdealLap", "B"),
    ("pitStopWindowLatestLap", "B"), ("pitStopRejoinPosition", "B"), ("steeringAssist", "B"),
    ("brakingAssist", "B"), ("gearboxAssist", "B"), ("pitAssist", "B"), ("pitReleaseAssist", "B"),
    ("ERSAssist", "B"), ("DRSAssist", "B"), ("dynamicRacingLine", "B"), ("dynamicRacingLineType", "B"),
    ("gameMode", "B"), ("ruleSet", "B"), ("timeOfDay", "I"), ("sessionLength", "B"),
    ("speedUnitsLeadPlayer", "B"), ("temperatureUnitsLeadPlayer", "B"),
    ("speedUnitsSecondaryPlayer", "B"), ("temperatureUnitsSecondaryPlayer", "B"),
    ("numSafetyCarPeriods", "B"), ("numVirtualSafetyCarPeriods", "B"), ("numRedFlagPeriods", "B"),
    ("equalCarPerformance", "B"), ("recoveryMode", "B"), ("flashbackLimit", "B"), ("surfaceType", "B"),
    ("lowFuelMode", "B"), ("raceStarts", "B"), ("tyreTemperature", "B"), ("pitLaneTyreSim", "B"),
    ("carDamage", "B"), ("carDamageRate", "B"), ("collisions", "B"), ("collisionsOffForFirstLapOnly", "B"),
    ("mpUnsafePitRelease", "B"), ("mpOffForGriefing", "B"), ("cornerCuttingStringency", "B"),
    ("parcFermeRules", "B"), ("pitStopExperience", "B"), ("safetyCar", "B"), ("safetyCarExperience", "B"),
    ("formationLap", "B"), ("formationLapExperience", "B"), ("redFlags", "B"),
    ("affectsLicenceLevelSolo", "B"), ("affectsLicenceLevelMP", "B"), ("numSessionsInWeekend", "B"),
    ("weekendStructure", "12B"), ("sector2LapDistanceStart", "f"), ("sector3LapDistanceStart", "f"),
])
_check("Session", HEADER_SIZE + _SESSION_A.size + 21 * _MARSHAL.size + _SESSION_B.size
       + 64 * _FORECAST.size + _SESSION_C.size, 753)


def parse_session(data: bytes) -> SimpleNamespace:
    off = HEADER_SIZE
    s = _SESSION_A.unpack(data, off)
    off += _SESSION_A.size
    zonas = [_MARSHAL.unpack(data, off + i * _MARSHAL.size) for i in range(21)]
    s.marshalZones = zonas[:s.numMarshalZones]
    off += 21 * _MARSHAL.size
    b = _SESSION_B.unpack(data, off)
    off += _SESSION_B.size
    s.__dict__.update(vars(b))
    prev = [_FORECAST.unpack(data, off + i * _FORECAST.size) for i in range(64)]
    s.weatherForecastSamples = prev[:b.numWeatherForecastSamples]
    off += 64 * _FORECAST.size
    s.__dict__.update(vars(_SESSION_C.unpack(data, off)))
    return s


# ---------------------------------------------------------------- Lap Data (2)
_LAP = Rec([
    ("lastLapTimeInMS", "I"), ("currentLapTimeInMS", "I"),
    ("sector1TimeMSPart", "H"), ("sector1TimeMinutesPart", "B"),
    ("sector2TimeMSPart", "H"), ("sector2TimeMinutesPart", "B"),
    ("deltaToCarInFrontMSPart", "H"), ("deltaToCarInFrontMinutesPart", "B"),
    ("deltaToRaceLeaderMSPart", "H"), ("deltaToRaceLeaderMinutesPart", "B"),
    ("lapDistance", "f"), ("totalDistance", "f"), ("safetyCarDelta", "f"),
    ("carPosition", "B"), ("currentLapNum", "B"), ("pitStatus", "B"), ("numPitStops", "B"),
    ("sector", "B"), ("currentLapInvalid", "B"), ("penalties", "B"), ("totalWarnings", "B"),
    ("cornerCuttingWarnings", "B"), ("numUnservedDriveThroughPens", "B"),
    ("numUnservedStopGoPens", "B"), ("gridPosition", "B"), ("driverStatus", "B"),
    ("resultStatus", "B"), ("pitLaneTimerActive", "B"), ("pitLaneTimeInLaneInMS", "H"),
    ("pitStopTimerInMS", "H"), ("pitStopShouldServePen", "B"),
    ("speedTrapFastestSpeed", "f"), ("speedTrapFastestLap", "B"),
])
_check("Lap", HEADER_SIZE + NUM_CARS * _LAP.size + 2, 1285)


def parse_lap_data(data: bytes) -> list[SimpleNamespace]:
    return [_LAP.unpack(data, HEADER_SIZE + i * _LAP.size) for i in range(NUM_CARS)]


# ---------------------------------------------------------------- Participants (4)
_PARTICIPANT = Rec([
    ("aiControlled", "B"), ("driverId", "B"), ("networkId", "B"), ("teamId", "B"), ("myTeam", "B"),
    ("raceNumber", "B"), ("nationality", "B"), ("name", "32s"), ("yourTelemetry", "B"),
    ("showOnlineNames", "B"), ("techLevel", "H"), ("platform", "B"), ("numColours", "B"),
    ("liveryColours", "12B"),
])
_check("Participants", HEADER_SIZE + 1 + NUM_CARS * _PARTICIPANT.size, 1284)


def parse_participants(data: bytes) -> tuple[int, list[SimpleNamespace]]:
    num = data[HEADER_SIZE]
    carros = []
    for i in range(NUM_CARS):
        p = _PARTICIPANT.unpack(data, HEADER_SIZE + 1 + i * _PARTICIPANT.size)
        p.name = p.name.split(b"\0", 1)[0].decode("utf-8", errors="replace")
        carros.append(p)
    return num, carros


# ---------------------------------------------------------------- Car Telemetry (6)
_TELEMETRY = Rec([
    ("speed", "H"), ("throttle", "f"), ("steer", "f"), ("brake", "f"), ("clutch", "B"), ("gear", "b"),
    ("engineRPM", "H"), ("drs", "B"), ("revLightsPercent", "B"), ("revLightsBitValue", "H"),
    ("brakesTemperature", "4H"), ("tyresSurfaceTemperature", "4B"), ("tyresInnerTemperature", "4B"),
    ("engineTemperature", "H"), ("tyresPressure", "4f"), ("surfaceType", "4B"),
])
_check("CarTelemetry", HEADER_SIZE + NUM_CARS * _TELEMETRY.size + 3, 1352)


def parse_car_telemetry(data: bytes) -> list[SimpleNamespace]:
    return [_TELEMETRY.unpack(data, HEADER_SIZE + i * _TELEMETRY.size) for i in range(NUM_CARS)]


# ---------------------------------------------------------------- Car Status (7)
_STATUS = Rec([
    ("tractionControl", "B"), ("antiLockBrakes", "B"), ("fuelMix", "B"), ("frontBrakeBias", "B"),
    ("pitLimiterStatus", "B"), ("fuelInTank", "f"), ("fuelCapacity", "f"), ("fuelRemainingLaps", "f"),
    ("maxRPM", "H"), ("idleRPM", "H"), ("maxGears", "B"), ("drsAllowed", "B"),
    ("drsActivationDistance", "H"), ("actualTyreCompound", "B"), ("visualTyreCompound", "B"),
    ("tyresAgeLaps", "B"), ("vehicleFIAFlags", "b"), ("enginePowerICE", "f"), ("enginePowerMGUK", "f"),
    ("ersStoreEnergy", "f"), ("ersDeployMode", "B"), ("ersHarvestedThisLapMGUK", "f"),
    ("ersHarvestedThisLapMGUH", "f"), ("ersDeployedThisLap", "f"), ("networkPaused", "B"),
])
_check("CarStatus", HEADER_SIZE + NUM_CARS * _STATUS.size, 1239)


def parse_car_status(data: bytes) -> list[SimpleNamespace]:
    return [_STATUS.unpack(data, HEADER_SIZE + i * _STATUS.size) for i in range(NUM_CARS)]


# ---------------------------------------------------------------- Car Damage (10)
_DAMAGE = Rec([
    ("tyresWear", "4f"), ("tyresDamage", "4B"), ("brakesDamage", "4B"), ("tyreBlisters", "4B"),
    ("frontLeftWingDamage", "B"), ("frontRightWingDamage", "B"), ("rearWingDamage", "B"),
    ("floorDamage", "B"), ("diffuserDamage", "B"), ("sidepodDamage", "B"), ("drsFault", "B"),
    ("ersFault", "B"), ("gearBoxDamage", "B"), ("engineDamage", "B"), ("engineMGUHWear", "B"),
    ("engineESWear", "B"), ("engineCEWear", "B"), ("engineICEWear", "B"), ("engineMGUKWear", "B"),
    ("engineTCWear", "B"), ("engineBlown", "B"), ("engineSeized", "B"),
])
_check("CarDamage", HEADER_SIZE + NUM_CARS * _DAMAGE.size, 1041)


def parse_car_damage(data: bytes) -> list[SimpleNamespace]:
    return [_DAMAGE.unpack(data, HEADER_SIZE + i * _DAMAGE.size) for i in range(NUM_CARS)]


# ---------------------------------------------------------------- Session History (11)
_HIST_HEAD = Rec([
    ("carIdx", "B"), ("numLaps", "B"), ("numTyreStints", "B"), ("bestLapTimeLapNum", "B"),
    ("bestSector1LapNum", "B"), ("bestSector2LapNum", "B"), ("bestSector3LapNum", "B"),
])
_LAP_HIST = Rec([
    ("lapTimeInMS", "I"), ("sector1TimeMSPart", "H"), ("sector1TimeMinutesPart", "B"),
    ("sector2TimeMSPart", "H"), ("sector2TimeMinutesPart", "B"), ("sector3TimeMSPart", "H"),
    ("sector3TimeMinutesPart", "B"), ("lapValidBitFlags", "B"),
])
_STINT = Rec([("endLap", "B"), ("tyreActualCompound", "B"), ("tyreVisualCompound", "B")])
_check("SessionHistory", HEADER_SIZE + _HIST_HEAD.size + 100 * _LAP_HIST.size + 8 * _STINT.size, 1460)


def parse_session_history(data: bytes) -> SimpleNamespace:
    h = _HIST_HEAD.unpack(data, HEADER_SIZE)
    off = HEADER_SIZE + _HIST_HEAD.size
    n = min(h.numLaps, 100)
    h.laps = [_LAP_HIST.unpack(data, off + i * _LAP_HIST.size) for i in range(n)]
    off += 100 * _LAP_HIST.size
    h.stints = [_STINT.unpack(data, off + i * _STINT.size) for i in range(min(h.numTyreStints, 8))]
    return h


# ---------------------------------------------------------------- Tyre Sets (12)
_TYRE_SET = Rec([
    ("actualTyreCompound", "B"), ("visualTyreCompound", "B"), ("wear", "B"), ("available", "B"),
    ("recommendedSession", "B"), ("lifeSpan", "B"), ("usableLife", "B"), ("lapDeltaTime", "h"),
    ("fitted", "B"),
])
_check("TyreSets", HEADER_SIZE + 1 + 20 * _TYRE_SET.size + 1, 231)


def parse_tyre_sets(data: bytes) -> SimpleNamespace:
    car = data[HEADER_SIZE]
    sets = [_TYRE_SET.unpack(data, HEADER_SIZE + 1 + i * _TYRE_SET.size) for i in range(20)]
    return SimpleNamespace(carIdx=car, sets=sets, fittedIdx=data[HEADER_SIZE + 1 + 20 * _TYRE_SET.size])
