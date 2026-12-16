[engenheiro-f1-25_README.md](https://github.com/user-attachments/files/36418975/engenheiro-f1-25_README.md)
<div align="center">

![Engenheiro de Corrida com IA](docs/banner.png)

**Um rádio de equipe de verdade para o F1 25: você aperta um botão no volante, pergunta por voz e o engenheiro responde com base na telemetria da sua corrida.**

![Python](https://img.shields.io/badge/Python-3776AB?logo=python&logoColor=white)
![Claude](https://img.shields.io/badge/Claude-D97757?logo=anthropic&logoColor=white)
![Whisper](https://img.shields.io/badge/faster--whisper-412991)
![Xbox](https://img.shields.io/badge/F1_25-Xbox-107C10?logo=xbox&logoColor=white)

</div>

## Como funciona

```mermaid
flowchart LR
    A[🎮 F1 25 no Xbox] -- telemetria UDP --> B[💻 PC com Python]
    C[🕹️ Botão Y no G920] -- push-to-talk --> B
    D[🎧 Microfone] -- sua pergunta --> E[faster-whisper]
    E -- texto --> B
    B -- estado da corrida + pergunta --> F[🤖 Claude]
    F -- resposta --> G[edge-tts]
    G -- voz em português --> H[🎧 Headset]
```

1. O Xbox envia a telemetria da corrida (pneus, pit, posições e mais) para o PC via UDP.
2. O programa mantém o **estado da corrida em memória** e monta um resumo em texto.
3. Você segura o **Y** no volante e faz a pergunta no headset.
4. O **faster-whisper** transcreve a voz, o **Claude** responde como um engenheiro de corrida e o **edge-tts** fala a resposta, frase a frase, para reduzir a espera.

> Exemplos de pergunta: *"Como estão os pneus?"*, *"Quanto falta pro carro da frente?"*, *"Quando eu paro?"*

## Fases

| Fase | O que faz | Status |
|---|---|---|
| 1 | Recebe a telemetria UDP e avisa "telemetria conectada" | testada no jogo |
| 2 | Lê os botões (evento BUTN); push-to-talk no **Y** (`0x00000002`) | testada no jogo |
| 3 | Estado da corrida em memória + resumo em texto para o LLM | testada no jogo |
| 4 | Rádio por voz: microfone → faster-whisper → Claude → edge-tts | em ajuste (latência e transcrição) |
| 5 | Avisos proativos (safety car, chuva, pneu, pit, rivais) | a fazer |

## Instalação

```bash
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
copy .env.example .env
```

Preencha o `.env` (IP/porta, dispositivos de áudio, `ANTHROPIC_API_KEY`). O `.env` não vai para o Git.

Liberar a porta no firewall (PowerShell como administrador):

```bash
netsh advfirewall firewall add rule name="F1 25 Telemetria UDP 20777" dir=in action=allow protocol=UDP localport=20777 remoteip=localsubnet profile=private,public
```

## Uso

```bash
.\.venv\Scripts\python.exe main.py                      # corrida: rádio completo
.\.venv\Scripts\python.exe main.py --record             # idem, gravando os pacotes em logs/
.\.venv\Scripts\python.exe main.py --test-radio --replay logs\captura_X.bin   # rádio sem o jogo (Enter)
.\.venv\Scripts\python.exe main.py --test-mic           # testa todos os microfones
.\.venv\Scripts\python.exe main.py --list-devices       # lista saídas e microfones
.\.venv\Scripts\python.exe tools\record_phrases.py      # grava frases para comparar modelos de transcrição
.\.venv\Scripts\python.exe tools\replay.py logs\captura_X.bin   # reproduz uma captura e mostra o resumo
```

## Módulos

| Arquivo | Responsabilidade |
|---|---|
| `config.py` | Lê o `.env` |
| `packets.py`, `parsers.py`, `events.py` | Structs da spec oficial (tamanhos conferidos no import) |
| `udp_listener.py` | Socket UDP, contagem de pacotes, gravação |
| `race_state.py` | Estado da corrida, detecção de pit, resumo para o LLM |
| `buttons.py` | Evento BUTN, diagnóstico de bits, push-to-talk |
| `mic.py` | Microfone sempre aberto (tenta WASAPI/MME/DirectSound/WDM-KS) |
| `asr.py` | faster-whisper em português |
| `llm.py` | Claude em streaming, frase a frase, marca `[[COMPOSTO:x]]` |
| `audio_out.py` | edge-tts em streaming + bipes, com interrupção |
| `radio.py` | Fluxo do rádio, latência por etapa, checagem do pneu após o pit |
| `prompt_sistema.txt` | Prompt do engenheiro |
| `docs/` | Texto da especificação UDP oficial do F1 25 (EA) |

## Achados práticos

- **G920 no Xbox:** LSB/RSB não chegam ao F1 25 (limitação conhecida). View = `0x00080000` (é o DRS).
  Pedais chegam como LT/RT (`0x1800`), borboletas como LB/RB. O BUTN é enviado a cada mudança.
- **Microfone:** o Python da Microsoft Store não abre microfone por MME/DirectSound/WASAPI neste PC;
  só WDM-KS funciona. `mic.py` tenta em ordem.
- **Transcrição com o microfone Bluetooth (modo chamada):** erro de palavras tiny 64%, base 41%,
  small 22% (~3 s). Um microfone com fio deve permitir voltar ao `base` (~1 s).
- **edge-tts:** ~0,8 s até o primeiro pedaço de áudio; a voz toca enquanto chega.
