"""Estado da corrida em memória, atualizado a cada pacote, e resumo em texto para o LLM.

Tabelas de nomes tiradas dos apêndices da spec oficial (docs/f1_25_spec_v3.txt).
"""
import logging
import struct
import threading
import time
from types import SimpleNamespace
from typing import Callable

import parsers
from events import parse_event
from packets import PacketHeader

log = logging.getLogger("estado")

WEATHER = {0: "céu limpo", 1: "poucas nuvens", 2: "nublado", 3: "chuva leve", 4: "chuva forte", 5: "tempestade"}
VISUAL_COMPOUND = {16: "macio", 17: "médio", 18: "duro", 7: "intermediário", 8: "chuva",
                   # F1 Classic / F2 (spec)
                   9: "seco", 10: "chuva", 15: "chuva", 19: "supermacio", 20: "macio", 21: "médio", 22: "duro"}
ACTUAL_COMPOUND = {16: "C5", 17: "C4", 18: "C3", 19: "C2", 20: "C1", 21: "C0", 22: "C6", 7: "inter", 8: "chuva"}
SAFETY_CAR = {0: "nenhum", 1: "safety car", 2: "virtual safety car", 3: "volta de formação"}
FIA_FLAG = {-1: "desconhecida", 0: "nenhuma", 1: "verde", 2: "azul", 3: "amarela"}
ERS_MODE = {0: "nenhum", 1: "médio", 2: "hotlap", 3: "ultrapassagem"}
FUEL_MIX = {0: "pobre", 1: "padrão", 2: "rica", 3: "máxima"}
SESSION_TYPE = {0: "desconhecida", 1: "Treino 1", 2: "Treino 2", 3: "Treino 3", 4: "Treino curto",
                5: "Q1", 6: "Q2", 7: "Q3", 8: "Classificação curta", 9: "Classificação de volta única",
                10: "Sprint Shootout 1", 11: "Sprint Shootout 2", 12: "Sprint Shootout 3",
                13: "Sprint Shootout curto", 14: "Sprint Shootout de volta única",
                15: "Corrida", 16: "Corrida 2", 17: "Corrida 3", 18: "Time Trial"}
TRACK = {0: "Melbourne", 2: "Xangai", 3: "Bahrein", 4: "Barcelona", 5: "Mônaco", 6: "Montreal",
         7: "Silverstone", 9: "Hungaroring", 10: "Spa", 11: "Monza", 12: "Singapura", 13: "Suzuka",
         14: "Abu Dhabi", 15: "Austin", 16: "Interlagos", 17: "Áustria", 19: "México", 20: "Baku",
         26: "Zandvoort", 27: "Ímola", 29: "Jeddah", 30: "Miami", 31: "Las Vegas", 32: "Catar",
         39: "Silverstone (invertida)", 40: "Áustria (invertida)", 41: "Zandvoort (invertida)"}
PIT_STATUS = {0: "na pista", 1: "entrando nos boxes", 2: "na área dos boxes"}
WHEELS = ("TE", "TD", "DE", "DD")  # ordem da spec: RL, RR, FL, FR

ERS_MAX_J = 4_000_000.0  # bateria de 4 MJ (valor do jogo; a spec não informa o máximo)
RACE_SESSIONS = {15, 16, 17}


def fmt_lap(ms: int | None) -> str:
    if not ms:
        return "-"
    s = ms / 1000
    return f"{int(s // 60)}:{s % 60:06.3f}"


def fmt_gap(ms: int) -> str:
    return f"{ms / 1000:.3f}s"


def compound_name(visual: int, actual: int | None = None) -> str:
    nome = VISUAL_COMPOUND.get(visual, f"composto {visual}")
    if actual in ACTUAL_COMPOUND and ACTUAL_COMPOUND[actual] not in ("inter", "chuva"):
        nome += f" ({ACTUAL_COMPOUND[actual]})"
    return nome


class RaceState:
    def __init__(self):
        self.lock = threading.RLock()
        self._reset(None)
        # callbacks: (car_idx, nome, composto_antes, composto_depois)
        self.on_player_pit_exit: list[Callable[[str | None, str | None], None]] = []
        self.on_event: list[Callable[[str], None]] = []
        self.recommended_compound: str | None = None  # preenchido pela IA (Fase 4)

    def _reset(self, session_uid) -> None:
        self.session_uid = session_uid
        self.player = 0
        self.session: SimpleNamespace | None = None
        self.laps: list | None = None
        self.status: list | None = None
        self.damage: list | None = None
        self.telemetry: list | None = None
        self.participants: list | None = None
        self.num_active = 0
        self.history: dict[int, SimpleNamespace] = {}
        self.tyre_sets: SimpleNamespace | None = None
        self.events: list[tuple[float, str]] = []
        self._prev_pit: dict[int, int] = {}
        self._compound_before_pit: dict[int, str] = {}
        self.updated_at = 0.0

    # ------------------------------------------------------------ atualização
    def handle(self, hdr: PacketHeader, data: bytes) -> None:
        if hdr.packet_format != 2025:
            return  # parsers seguem a spec 2025
        with self.lock:
            if hdr.session_uid != self.session_uid:
                if self.session_uid is not None:
                    log.info("Nova sessão detectada; estado zerado.")
                self._reset(hdr.session_uid)
            self.player = hdr.player_car_index
            self.updated_at = time.time()
            pid = hdr.packet_id
            if pid == 1:
                self.session = parsers.parse_session(data)
            elif pid == 2:
                novo = parsers.parse_lap_data(data)
                self._detect_pits(novo)
                self.laps = novo
            elif pid == 3:
                self._handle_event(data)
            elif pid == 4:
                self.num_active, self.participants = parsers.parse_participants(data)
            elif pid == 6:
                self.telemetry = parsers.parse_car_telemetry(data)
            elif pid == 7:
                self.status = parsers.parse_car_status(data)
            elif pid == 10:
                self.damage = parsers.parse_car_damage(data)
            elif pid == 11:
                h = parsers.parse_session_history(data)
                self.history[h.carIdx] = h
            elif pid == 12:
                ts = parsers.parse_tyre_sets(data)
                if ts.carIdx == self.player:
                    self.tyre_sets = ts

    def _add_event(self, texto: str, tipo: str = "") -> None:
        if tipo:  # tipos que só interessam na versão mais recente (ex.: volta mais rápida)
            self.events = [e for e in self.events if e[2] != tipo]
        self.events.append((time.time(), texto, tipo))
        self.events = self.events[-20:]
        log.info("Evento: %s", texto)
        for fn in self.on_event:
            try:
                fn(texto)
            except Exception:
                log.exception("Erro em callback de evento")

    def _handle_event(self, data: bytes) -> None:
        ev = parse_event(data)
        d = ev.details
        if ev.code == "SCAR":
            tipo, acao = d[0], d[1]
            acoes = {0: "acionado", 1: "recolhendo", 2: "recolhido", 3: "corrida retomada"}
            self._add_event(f"{SAFETY_CAR.get(tipo, 'safety car')}: {acoes.get(acao, acao)}")
        elif ev.code == "RDFL":
            self._add_event("bandeira vermelha")
        elif ev.code == "DRSE":
            self._add_event("DRS habilitado pela direção de prova")
        elif ev.code == "DRSD":
            motivos = {0: "pista molhada", 1: "safety car", 2: "bandeira vermelha", 3: "volta mínima não atingida"}
            self._add_event(f"DRS desabilitado ({motivos.get(d[0], d[0])})")
        elif ev.code == "RTMT":
            self._add_event(f"{self._name(d[0])} abandonou")
        elif ev.code == "CHQF":
            self._add_event("bandeira quadriculada")
        elif ev.code == "FTLP":
            t = struct.unpack_from("<f", d, 1)[0]
            self._add_event(f"volta mais rápida da corrida: {self._name(d[0])} {fmt_lap(int(t * 1000))}", "FTLP")
        elif ev.code == "COLL" and self.player in (d[0], d[1]):
            outro = d[1] if d[0] == self.player else d[0]
            self._add_event(f"colisão sua com {self._name(outro)}")

    def _compound(self, idx: int) -> str | None:
        if not self.status:
            return None
        s = self.status[idx]
        return compound_name(s.visualTyreCompound, s.actualTyreCompound)

    def _detect_pits(self, novo: list) -> None:
        """Detecta entrada/saída dos boxes comparando m_pitStatus com o pacote anterior."""
        for i, lap in enumerate(novo):
            if lap.resultStatus < 2:  # carro inativo/inválido
                continue
            antes = self._prev_pit.get(i)
            self._prev_pit[i] = lap.pitStatus
            if antes is None:
                continue
            if antes == 0 and lap.pitStatus != 0:
                self._compound_before_pit[i] = self._compound(i)
                if i != self.player:
                    self._add_event(f"{self._name(i)} (P{lap.carPosition}) entrou nos boxes")
            elif antes != 0 and lap.pitStatus == 0:
                antes_c = self._compound_before_pit.pop(i, None)
                depois_c = self._compound(i)
                if i == self.player:
                    log.info("Jogador saiu dos boxes: %s -> %s", antes_c, depois_c)
                    for fn in self.on_player_pit_exit:
                        try:
                            fn(antes_c, depois_c)
                        except Exception:
                            log.exception("Erro em callback de saída do pit")
                else:
                    self._add_event(f"{self._name(i)} saiu dos boxes com pneu {depois_c or '?'}")

    # ------------------------------------------------------------ consultas
    def _name(self, idx: int) -> str:
        nome = f"carro {idx}"
        if self.participants and idx < len(self.participants) and self.participants[idx].name:
            nome = self.participants[idx].name
            if nome.isupper():  # o jogo manda "LECLERC"; em maiúsculas a voz tenta soletrar
                nome = nome.title()
        return f"você ({nome})" if idx == self.player else nome

    @property
    def player_in_pit_lane(self) -> bool:
        with self.lock:
            return bool(self.laps and self.laps[self.player].pitStatus != 0)

    @property
    def has_data(self) -> bool:
        return self.laps is not None

    def _gap_ahead_ms(self, idx: int) -> int:
        lap = self.laps[idx]
        return lap.deltaToCarInFrontMinutesPart * 60000 + lap.deltaToCarInFrontMSPart

    def _car_at(self, pos: int) -> int | None:
        for i, lap in enumerate(self.laps):
            if lap.carPosition == pos and lap.resultStatus >= 2:
                return i
        return None

    def _best_lap_ms(self, idx: int) -> int | None:
        h = self.history.get(idx)
        if h and 0 < h.bestLapTimeLapNum <= len(h.laps):
            return h.laps[h.bestLapTimeLapNum - 1].lapTimeInMS or None
        return None

    def _rival_line(self, idx: int, rotulo: str, gap_ms: int | None, lado: str) -> str:
        lap = self.laps[idx]
        partes = [f"{rotulo}: P{lap.carPosition} {self._name(idx)}"]
        if gap_ms:  # None/0 = jogo ainda sem o valor (largada, saída do pit)
            partes.append(f"{fmt_gap(gap_ms)} {lado}")
        else:
            partes.append("gap sem dado")
        if self.status:
            s = self.status[idx]
            partes.append(f"pneu {compound_name(s.visualTyreCompound)} {s.tyresAgeLaps} voltas")
        partes.append(f"última {fmt_lap(lap.lastLapTimeInMS)}")
        best = self._best_lap_ms(idx)
        if best:
            partes.append(f"melhor {fmt_lap(best)}")
        partes.append(f"paradas {lap.numPitStops}")
        if lap.pitStatus:
            partes.append(PIT_STATUS[lap.pitStatus])
        if self.damage:
            w = self.damage[idx].tyresWear
            partes.append(f"desgaste médio {sum(w) / 4:.0f}%")
        return " | ".join(partes)

    # ------------------------------------------------------------ resumo
    def summary(self, rivals_each_side: int = 2) -> str:
        with self.lock:
            if not self.has_data:
                return "Sem dados de telemetria da sessão no momento."
            p = self.player
            lap = self.laps[p]
            linhas = []

            s = self.session
            if s:
                cab = [SESSION_TYPE.get(s.sessionType, "sessão"), TRACK.get(s.trackId, f"pista {s.trackId}")]
                if s.sessionType in RACE_SESSIONS and s.totalLaps:
                    cab.append(f"volta {lap.currentLapNum}/{s.totalLaps}")
                else:
                    cab.append(f"volta {lap.currentLapNum}")
                    if s.sessionTimeLeft:  # Time Trial manda 0
                        cab.append(f"tempo restante {s.sessionTimeLeft // 60}:{s.sessionTimeLeft % 60:02d}")
                cab.append(f"posição P{lap.carPosition} de {self.num_active or '?'}")
                linhas.append("Sessão: " + " | ".join(cab))

                flag = FIA_FLAG.get(self.status[p].vehicleFIAFlags, "?") if self.status else "?"
                amarelas = sum(1 for z in s.marshalZones if z.zoneFlag == 3)
                cond = [f"tempo {WEATHER.get(s.weather, s.weather)}",
                        f"pista {s.trackTemperature}°C, ar {s.airTemperature}°C",
                        f"safety car: {SAFETY_CAR.get(s.safetyCarStatus, s.safetyCarStatus)}",
                        f"bandeira do carro: {flag}"]
                if amarelas:
                    cond.append(f"amarela em {amarelas} setor(es) de bandeira")
                linhas.append("Condições: " + " | ".join(cond))

                prev = [f for f in s.weatherForecastSamples if f.sessionType == s.sessionType and f.timeOffset > 0]
                if prev:
                    txt = "; ".join(f"+{f.timeOffset}min {WEATHER.get(f.weather, f.weather)} {f.rainPercentage}% chuva"
                                    for f in prev[:5])
                    prec = "aproximada" if s.forecastAccuracy else "exata"
                    linhas.append(f"Previsão ({prec}): {txt}")

            if self.status:
                st = self.status[p]
                pneu = [f"{compound_name(st.visualTyreCompound, st.actualTyreCompound)}, {st.tyresAgeLaps} voltas de uso"]
                if self.damage:
                    w = self.damage[p].tyresWear
                    pneu.append("desgaste " + " ".join(f"{n} {v:.0f}%" for n, v in zip(WHEELS, w)))
                if self.telemetry:
                    t = self.telemetry[p]
                    pneu.append("temp superfície " + " ".join(f"{n} {v}°" for n, v in zip(WHEELS, t.tyresSurfaceTemperature)))
                    pneu.append("temp interna " + " ".join(f"{n} {v}°" for n, v in zip(WHEELS, t.tyresInnerTemperature)))
                linhas.append("Pneus: " + " | ".join(pneu))

                ers = st.ersStoreEnergy / ERS_MAX_J * 100
                drs = "liberado" if st.drsAllowed else (
                    f"disponível em {st.drsActivationDistance} m" if st.drsActivationDistance else "não liberado")
                if self.telemetry and self.telemetry[p].drs:
                    drs = "aberto"
                linhas.append(f"Carro: combustível (valor do MFD) {st.fuelRemainingLaps:+.1f} voltas, mistura "
                              f"{FUEL_MIX.get(st.fuelMix, st.fuelMix)} | ERS {ers:.0f}% modo {ERS_MODE.get(st.ersDeployMode, '?')}"
                              f" | DRS {drs} | balanço de freio {st.frontBrakeBias}%")

            if self.damage:
                d = self.damage[p]
                itens = {"asa dianteira esq": d.frontLeftWingDamage, "asa dianteira dir": d.frontRightWingDamage,
                         "asa traseira": d.rearWingDamage, "assoalho": d.floorDamage, "difusor": d.diffuserDamage,
                         "sidepod": d.sidepodDamage, "câmbio": d.gearBoxDamage, "motor": d.engineDamage}
                danos = [f"{k} {v}%" for k, v in itens.items() if v > 0]
                if d.drsFault:
                    danos.append("falha no DRS")
                if d.ersFault:
                    danos.append("falha no ERS")
                linhas.append("Danos: " + (", ".join(danos) if danos else "nenhum"))

            tempos = [f"volta atual {fmt_lap(lap.currentLapTimeInMS)}" + (" (inválida)" if lap.currentLapInvalid else ""),
                      f"última {fmt_lap(lap.lastLapTimeInMS)}"]
            best = self._best_lap_ms(p)
            if best:
                tempos.append(f"melhor {fmt_lap(best)}")
            h = self.history.get(p)
            if h:
                completas = [l for l in h.laps if l.lapTimeInMS][-4:]
                if completas:
                    tempos.append("últimas voltas " + ", ".join(fmt_lap(l.lapTimeInMS) for l in completas))
            linhas.append("Tempos: " + " | ".join(tempos))

            onde = "na garagem" if lap.driverStatus == 0 else PIT_STATUS.get(lap.pitStatus, "?")
            pit = [f"paradas feitas {lap.numPitStops}", onde]
            if s and s.pitStopWindowIdealLap:
                pit.append(f"janela ideal volta {s.pitStopWindowIdealLap}, limite volta {s.pitStopWindowLatestLap}")
            if s and s.pitStopRejoinPosition:
                pit.append(f"retorno previsto P{s.pitStopRejoinPosition}")
            if self.recommended_compound:
                pit.append(f"composto que você recomendou: {self.recommended_compound}")
            linhas.append("Pit: " + " | ".join(pit))

            if lap.penalties or lap.totalWarnings or lap.numUnservedDriveThroughPens or lap.numUnservedStopGoPens:
                linhas.append(f"Punições: {lap.penalties}s a cumprir | avisos {lap.totalWarnings} "
                              f"(limites de pista {lap.cornerCuttingWarnings}) | drive-through pendente "
                              f"{lap.numUnservedDriveThroughPens} | stop-go pendente {lap.numUnservedStopGoPens}")

            if self.tyre_sets:
                disp = {}
                for ts in self.tyre_sets.sets:
                    if ts.available and not ts.fitted:
                        nome = VISUAL_COMPOUND.get(ts.visualTyreCompound, str(ts.visualTyreCompound))
                        disp.setdefault(nome, []).append(f"{ts.wear}%")
                if disp:
                    linhas.append("Jogos de pneu disponíveis (desgaste): " +
                                  "; ".join(f"{k} {', '.join(v)}" for k, v in disp.items()))

            # rivais próximos
            # Gap acumulado até você: soma dos "delta para o carro da frente" ao longo da fila.
            pos = lap.carPosition
            if pos == 1:
                linhas.append("À sua frente: ninguém, você lidera")
            acum, valido, de_quem = 0, True, p
            for k in range(1, rivals_each_side + 1):
                i = self._car_at(pos - k)
                if i is None:
                    break
                d = self._gap_ahead_ms(de_quem)
                valido = valido and d > 0
                acum += d
                linhas.append(self._rival_line(i, f"À sua frente ({k}º carro)", acum if valido else None,
                                               "à sua frente"))
                de_quem = i
            acum, valido = 0, True
            for k in range(1, rivals_each_side + 1):
                i = self._car_at(pos + k)
                if i is None:
                    break
                d = self._gap_ahead_ms(i)
                valido = valido and d > 0
                acum += d
                linhas.append(self._rival_line(i, f"Atrás de você ({k}º carro)", acum if valido else None,
                                               "atrás de você"))

            agora = time.time()
            recentes = [t for ts, t, _ in self.events if agora - ts < 180][-5:]
            if recentes:
                linhas.append("Eventos recentes: " + "; ".join(recentes))
            return "\n".join(linhas)
