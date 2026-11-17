"""Engenheiro de corrida: chama o Claude em streaming e devolve a resposta frase a frase.

O modelo pode marcar o composto recomendado com [[COMPOSTO:medio]]; a marca é
removida do texto falado e guardada para a checagem depois do pit.
"""
import logging
import re
import time
from pathlib import Path
from typing import Iterator

import anthropic

log = logging.getLogger("llm")

_TAG = re.compile(r"\[\[COMPOSTO:([^\]]+)\]\]", re.IGNORECASE)
_FIM_FRASE = re.compile(r"[.!?…](\s|$)")
_PAUSA = re.compile(r"[,;:]\s")
COMPOSTOS = {"macio": "macio", "medio": "médio", "médio": "médio", "duro": "duro",
             "intermediario": "intermediário", "intermediário": "intermediário", "chuva": "chuva"}


class Engineer:
    def __init__(self, model: str, system_prompt_file: Path, thinking: str, effort: str, history_turns: int = 4):
        self.client = anthropic.Anthropic()  # lê ANTHROPIC_API_KEY do ambiente (.env)
        self.model = model
        self.system = system_prompt_file.read_text(encoding="utf-8")
        self.thinking = thinking
        self.effort = effort
        self.history_turns = history_turns
        self.history: list[dict] = []
        self.last_recommended: str | None = None

    def _request_kwargs(self, user_content: str) -> dict:
        kw = dict(model=self.model, max_tokens=160, system=self.system,  # rádio: respostas curtas
                  messages=self.history + [{"role": "user", "content": user_content}],
                  output_config={"effort": self.effort})
        if self.thinking == "disabled":
            kw["thinking"] = {"type": "disabled"}
        return kw

    def ask(self, question: str, state_summary: str, timings: dict) -> Iterator[str]:
        """Gera frases prontas para falar. Preenche timings (ms) e self.last_recommended."""
        self.last_recommended = None
        user = f"DADOS DA TELEMETRIA AGORA:\n{state_summary}\n\nPERGUNTA DO PILOTO: {question}"
        t0 = time.perf_counter()
        buf, completo, enviou_algo = "", "", False
        with self.client.messages.stream(**self._request_kwargs(user)) as stream:
            for delta in stream.text_stream:
                if "llm_primeiro_token_ms" not in timings:
                    timings["llm_primeiro_token_ms"] = (time.perf_counter() - t0) * 1000
                buf += delta
                completo += delta
                buf = self._extract_tags(buf)
                # Segura o texto a partir de um "[[" ainda não fechado.
                corte = buf.find("[[")
                falavel = buf if corte < 0 else buf[:corte]
                m = None
                for m in _FIM_FRASE.finditer(falavel):
                    pass
                # O primeiro trecho pode sair já na primeira vírgula: a voz começa antes.
                if m is None and not enviou_algo:
                    m = _PAUSA.search(falavel, 25)
                if m and m.end() >= 12:
                    frase, buf = falavel[:m.end()].strip(), buf[m.end():]
                    if frase:
                        enviou_algo = True
                        yield frase
            final = stream.get_final_message()
        timings["llm_total_ms"] = (time.perf_counter() - t0) * 1000
        resto = _TAG.sub("", buf).replace("[[", "").strip()
        if resto:
            yield resto

        if final.stop_reason == "refusal":
            log.warning("Modelo recusou responder: %s", final.stop_details)
        u = final.usage
        log.info("LLM: %s | entrada %d tokens, saída %d tokens | stop=%s",
                 self.model, u.input_tokens, u.output_tokens, final.stop_reason)
        resposta = _TAG.sub("", completo).strip()
        log.info("Resposta: %s%s", resposta,
                 f"  [composto recomendado: {self.last_recommended}]" if self.last_recommended else "")
        # Histórico curto, só pergunta/resposta (sem os dados, para não crescer).
        self.history += [{"role": "user", "content": f"PERGUNTA DO PILOTO: {question}"},
                         {"role": "assistant", "content": resposta or "(sem resposta)"}]
        self.history = self.history[-2 * self.history_turns:]

    def _extract_tags(self, buf: str) -> str:
        for m in _TAG.finditer(buf):
            nome = m.group(1).strip().lower()
            self.last_recommended = COMPOSTOS.get(nome, nome)
        return _TAG.sub("", buf)
