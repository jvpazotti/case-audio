# Sistema de Transcrição de Áudio

Protótipo end-to-end que recebe arquivos de áudio, transcreve o conteúdo com **faster-whisper** (Whisper local) e gera um resumo automático com **Claude** (Anthropic).

---

## Índice

1. [Arquitetura](#arquitetura)
2. [Requisitos](#requisitos)
3. [Rodando localmente](#rodando-localmente)
4. [Rodando com Docker](#rodando-com-docker)
5. [Formatos de áudio aceitos](#formatos-de-áudio-aceitos)
6. [API — Endpoints e exemplos](#api--endpoints-e-exemplos)
7. [Testes](#testes)
8. [Decisões Técnicas](#decisões-técnicas)
9. [Funcionalidades bônus implementadas](#funcionalidades-bônus-implementadas)
10. [Trade-offs e próximos passos](#trade-offs-e-próximos-passos)

---

## Arquitetura

```
┌──────────────────┐        HTTP         ┌────────────────────────────┐
│  Streamlit       │ ────────────────▶  │  FastAPI (Python 3.11)     │
│  (porta 8501)    │                    │  (porta 8000)              │
└──────────────────┘                    │                            │
                                        │  POST /transcriptions      │
                                        │  GET  /transcriptions/{id} │
                                        │  GET  /transcriptions      │
                                        └──────────┬─────────────────┘
                                                   │ BackgroundTask
                                     ┌─────────────▼──────────────┐
                                     │  faster-whisper (local)    │
                                     │  → transcrição + timestamps│
                                     │  → detecção de idioma      │
                                     │  → confiança por segmento  │
                                     └─────────────┬──────────────┘
                                                   │
                                     ┌─────────────▼──────────────┐
                                     │  Claude (Anthropic SDK)    │
                                     │  → resumo estruturado      │
                                     └─────────────┬──────────────┘
                                                   │
                                     ┌─────────────▼──────────────┐
                                     │  SQLite (SQLAlchemy)        │
                                     │  ./data/transcriptions.db  │
                                     └────────────────────────────┘
```

**Fluxo de uma transcrição:**
1. `POST /transcriptions` recebe o arquivo, persiste com `status=pending`, dispara background task e retorna `202` com o `id`.
2. Background task: `pending → processing → completed` (ou `failed`).
3. Cliente faz polling em `GET /transcriptions/{id}` até status final.

**Estrutura do projeto:**
```
.
├── backend/
│   ├── app/
│   │   ├── main.py              # App FastAPI, lifespan, CORS
│   │   ├── config.py            # Settings (pydantic-settings + .env)
│   │   ├── database.py          # Engine SQLAlchemy + get_db()
│   │   ├── models.py            # ORM model: Transcription
│   │   ├── schemas.py           # Pydantic schemas de request/response
│   │   ├── routers/
│   │   │   └── transcriptions.py  # Endpoints + background task
│   │   └── services/
│   │       ├── asr_service.py   # faster-whisper wrapper
│   │       └── llm_service.py   # Claude summary via Anthropic SDK
│   ├── tests/
│   │   ├── conftest.py
│   │   └── test_transcriptions.py
│   ├── requirements.txt
│   └── requirements-dev.txt
├── frontend/
│   ├── app.py                   # Streamlit UI
│   └── requirements.txt
├── docker-compose.yml
├── .env.example
└── README.md
```

---

## Requisitos

- Python 3.10+
- [ffmpeg](https://ffmpeg.org/download.html) instalado no PATH (necessário para faster-whisper decodificar áudio)
- Chave de API da Anthropic (para geração de resumos)

Verificar ffmpeg:
```bash
ffmpeg -version
```

Instalar no macOS: `brew install ffmpeg`
Instalar no Ubuntu/Debian: `sudo apt install ffmpeg`

---

## Rodando localmente

### 1. Clone o repositório

```bash
git clone <url-do-repo>
cd <repo>
```

### 2. Configure as variáveis de ambiente

```bash
cp .env.example .env
# Edite .env e preencha ANTHROPIC_API_KEY
```

### 3. Backend

```bash
cd backend
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt

# Na primeira execução, o modelo Whisper (~150 MB para "base") é baixado automaticamente.
uvicorn app.main:app --reload --port 8000
```

API disponível em: http://localhost:8000
Documentação interativa: http://localhost:8000/docs

### 4. Frontend (em outro terminal)

```bash
cd frontend
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

streamlit run app.py
```

Frontend disponível em: http://localhost:8501

---

## Rodando com Docker

```bash
# Configure a API key
cp .env.example .env
# Edite .env com ANTHROPIC_API_KEY

# Sobe backend + frontend com um comando
docker compose up --build
```

- Frontend: http://localhost:8501
- API: http://localhost:8000
- Docs: http://localhost:8000/docs

> O modelo Whisper é baixado e embutido na imagem Docker durante o build (`docker compose up --build` pode demorar alguns minutos na primeira vez).

Para usar um modelo maior:
```bash
WHISPER_MODEL=small docker compose up --build
```

---

## Formatos de áudio aceitos

| Formato | Extensão | MIME Type |
|---------|----------|-----------|
| WAV     | `.wav`   | `audio/wav` |
| MP3     | `.mp3`   | `audio/mpeg` |
| M4A     | `.m4a`   | `audio/m4a` |
| OGG     | `.ogg`   | `audio/ogg` |
| FLAC    | `.flac`  | `audio/flac` |
| WebM    | `.webm`  | `audio/webm` |
| MP4     | `.mp4`   | `audio/mp4` |

Tamanho máximo: **100 MB** (configurável via `MAX_FILE_SIZE_MB`).

---

## API — Endpoints e exemplos

### `POST /transcriptions`

Inicia uma transcrição. Retorna `202 Accepted` imediatamente.

**Request:**
```bash
curl -X POST http://localhost:8000/transcriptions \
  -F "file=@audio.mp3"
```

**Response `202`:**
```json
{
  "id": "3fa85f64-5717-4562-b3fc-2c963f66afa6",
  "filename": "audio.mp3",
  "status": "pending",
  "transcription_text": null,
  "summary": null,
  "language": null,
  "language_probability": null,
  "duration": null,
  "segments": null,
  "error_message": null,
  "created_at": "2025-01-15T10:30:00",
  "updated_at": "2025-01-15T10:30:00"
}
```

**Erros:**
- `400` — formato de arquivo não suportado
- `413` — arquivo maior que o limite configurado
- `422` — nenhum arquivo enviado

---

### `GET /transcriptions/{id}`

Retorna o status e resultado de uma transcrição.

**Request:**
```bash
curl http://localhost:8000/transcriptions/3fa85f64-5717-4562-b3fc-2c963f66afa6
```

**Response `200` (completed):**
```json
{
  "id": "3fa85f64-5717-4562-b3fc-2c963f66afa6",
  "filename": "audio.mp3",
  "status": "completed",
  "transcription_text": "Bom dia a todos. Hoje vamos discutir os resultados do trimestre...",
  "summary": "**Tema Principal**\nReunião de resultados trimestrais.\n\n**Pontos-Chave**\n- Crescimento de 15% nas vendas\n- Expansão para novas regiões prevista\n\n**Conclusões**\nMeta de 20% para o próximo trimestre.",
  "language": "pt",
  "language_probability": 0.9872,
  "duration": 125.4,
  "segments": [
    {
      "id": 0,
      "start": 0.0,
      "end": 4.2,
      "text": "Bom dia a todos.",
      "avg_logprob": -0.12,
      "no_speech_prob": 0.008
    },
    {
      "id": 1,
      "start": 4.2,
      "end": 9.8,
      "text": "Hoje vamos discutir os resultados do trimestre.",
      "avg_logprob": -0.18,
      "no_speech_prob": 0.011
    }
  ],
  "error_message": null,
  "created_at": "2025-01-15T10:30:00",
  "updated_at": "2025-01-15T10:32:05"
}
```

**Status possíveis:**

| Status | Descrição |
|--------|-----------|
| `pending` | Na fila, aguardando processamento |
| `processing` | ASR ou geração de resumo em andamento |
| `completed` | Transcrição e resumo disponíveis |
| `failed` | Erro durante o processamento (ver `error_message`) |

**Erros:**
- `404` — ID não encontrado

---

### `GET /transcriptions`

Lista todas as transcrições com paginação (ordem: mais recente primeiro).

**Request:**
```bash
curl "http://localhost:8000/transcriptions?page=1&page_size=10"
```

**Parâmetros:**

| Parâmetro | Tipo | Padrão | Descrição |
|-----------|------|--------|-----------|
| `page` | int | 1 | Número da página (≥ 1) |
| `page_size` | int | 10 | Itens por página (1–100) |

**Response `200`:**
```json
{
  "items": [...],
  "total": 47,
  "page": 1,
  "page_size": 10,
  "total_pages": 5
}
```

---

### `GET /health`

```bash
curl http://localhost:8000/health
# {"status": "ok", "version": "1.0.0"}
```

---

## Testes

```bash
cd backend
pip install -r requirements-dev.txt
pytest tests/ -v
```

Os testes usam um banco SQLite em memória e mockam ASR e LLM — rodam offline em segundos.

Cobertura dos testes:
- Health check
- `GET /transcriptions` (lista vazia, paginação, ordenação)
- `POST /transcriptions` (WAV, MP3, M4A, formato inválido, sem arquivo)
- `GET /transcriptions/{id}` (pending, completed, failed, not found)
- Paginação com 25 registros (total, páginas, última página parcial, página além do limite)

---

## Decisões Técnicas

### Transcrição (ASR): faster-whisper

**Escolha:** [faster-whisper](https://github.com/SYSTRAN/faster-whisper)

**Por quê:**
- **Local e gratuito** — sem custo por hora de áudio, sem limite de uso, sem dependência de API externa.
- **Rápido** — usa CTranslate2, que é 2-4x mais rápido que o Whisper original da OpenAI e usa menos memória.
- **Funcionalidades nativas** — retorna timestamps por segmento, detecção de idioma com probabilidade e score de confiança (`avg_logprob`) sem configuração extra.
- **Flexível** — modelo configurável (`tiny` a `large-v3`); o modelo `base` (~150 MB) é o padrão por ser um bom equilíbrio entre velocidade e qualidade.

**Alternativas consideradas:**
- **Whisper original (openai-whisper)** — funciona, mas é significativamente mais lento e usa mais memória que o faster-whisper.

---

### LLM para resumo: Claude (Anthropic)

**Escolha:** `claude-sonnet-4-6` via SDK oficial da Anthropic

**Por quê:**
- **Qualidade de sumarização** — Claude tem excelente desempenho em tarefas de compreensão e síntese de texto em português. E eu ja tenho familiaridade de uso da API Key.
- **Prompt estruturado** — o modelo segue consistentemente o formato de saída (Tema / Pontos-chave / Conclusões) sem precisar de few-shot examples.

**Alternativas consideradas:**
- **Modelo local (Ollama/LLaMA)** — eliminaria a necessidade de API key, mas a qualidade de sumarização em português é inferior e o setup é mais complexo.

**Graceful degradation:** Se `ANTHROPIC_API_KEY` não estiver configurada, o sistema completa a transcrição com `status=completed` e `summary` indica que a API key está ausente — sem travar o fluxo.

---

### Banco de dados: SQLite com SQLAlchemy

**Escolha:** SQLite (arquivo local) + SQLAlchemy ORM

**Por quê:**
- **Zero configuração** — funciona imediatamente sem instalar servidor de banco de dados.
- **Suficiente para o protótipo** — SQLite suporta concurrent reads e serializa writes; para um sistema com uma instância de backend e volume baixo de uploads, é ideal.
- **Portabilidade** — o banco é um único arquivo (`data/transcriptions.db`), fácil de inspecionar, fazer backup e mover.
- **SQLAlchemy** — abstrai o banco, então migrar para PostgreSQL no futuro exige apenas mudar a `DATABASE_URL`.

**Alternativas consideradas:**
- **PostgreSQL** — necessário para produção com múltiplas instâncias, mas adiciona complexidade de setup desnecessária para um protótipo local.
- **MongoDB** — flexível para schemas dinâmicos, mas o schema aqui é fixo e relacional; SQLite é mais simples.

---

### Ferramentas de IA usadas no desenvolvimento

- **Claude (Anthropic)** — ajudou no planejamento da arquitetura, geração de código, revisão de edge cases e redação desta documentação.

---

## Funcionalidades bônus implementadas

| Bônus | Status | Detalhe |
|-------|--------|---------|
| Detecção de idioma | ✅ | faster-whisper detecta automaticamente; retornado em `language` + `language_probability` |
| Timestamps por trecho | ✅ | Campo `segments` com `start`, `end` e texto de cada segmento |
| Confiança da transcrição | ✅ | `avg_logprob` por segmento; frontend exibe 🟢🟡🔴 por faixa de confiança |
| docker-compose | ✅ | `docker compose up --build` sobe tudo |
| Testes automatizados | ✅ | pytest com mocks para ASR/LLM, cobrindo todos os endpoints |
| Logs estruturados | ✅ | Logging com timestamp, nível e módulo em todos os serviços |

---

## Diarização de Falantes (Speaker Diarization)

Diarização é o processo de responder à pergunta **"quem falou quando?"** — ou seja, detectar automaticamente onde cada pessoa começa e para de falar, e associar cada trecho a um falante distinto (Falante 1, Falante 2, etc.).

### Como funciona a detecção de início e fim de fala

O ponto de partida é a **detecção de atividade de voz** (VAD — *Voice Activity Detection*). O áudio bruto é dividido em janelas de tempo curtas (tipicamente 10–30ms) e cada janela recebe um score de probabilidade de conter fala. Janelas contíguas com score acima de um limiar formam um segmento de fala; pausas longas o suficiente entre segmentos indicam que o falante parou. O faster-whisper já aplica VAD internamente (via `silero-vad`) para filtrar silêncio — é por isso que o campo `no_speech_prob` existe em cada segmento da resposta da API.

### Como identificar quem é cada falante

Depois de saber *onde* há fala, o desafio é saber *de quem* é cada trecho. A abordagem padrão usa **embeddings de voz**: cada segmento de áudio é convertido em um vetor numérico que representa as características acústicas da voz daquele falante (timbre, frequência fundamental, padrões espectrais). Vetores de um mesmo falante ficam próximos no espaço; vetores de falantes diferentes ficam distantes. Um algoritmo de clustering (geralmente agrupamento espectral ou agrupamento aglomerativo) então agrupa os segmentos por similaridade e rotula cada grupo como "Falante 1", "Falante 2", etc.

```
Áudio bruto
    │
    ▼
VAD (silero-vad / webrtcvad)
    │  detecta inícios e fins de fala
    ▼
Extração de embeddings de voz (ex: ECAPA-TDNN, wespeaker)
    │  vetor de ~192 dimensões por segmento
    ▼
Clustering (agrupamento espectral)
    │  agrupa segmentos do mesmo falante
    ▼
Resultado: [00:00–00:04] Falante 1: "Bom dia a todos."
           [00:04–00:09] Falante 2: "Obrigado, podemos começar?"
```

### O que eu implementaria

A biblioteca **pyannote-audio** é a referência open-source para diarização. Ela combina VAD, extração de embeddings e clustering em um pipeline único, e se integra bem com faster-whisper: primeiro o pyannote segmenta e rotula os falantes no áudio, depois o Whisper transcreve cada segmento já sabendo a qual falante pertence. O resultado seria uma transcrição no formato:

```
[00:00 → 00:04] Falante 1: Bom dia a todos.
[00:04 → 00:09] Falante 2: Obrigado, podemos começar?
[00:09 → 00:18] Falante 1: Claro. O tema de hoje é os resultados do trimestre.
```

O principal trade-off é que pyannote exige uma chave de acesso do HuggingFace Hub (os modelos são gratuitos mas com licença de uso) e aumenta o tempo de processamento, pois roda um modelo adicional antes do Whisper. Para um protótipo local isso é aceitável; para produção, serviços como **Deepgram** ou **AssemblyAI** oferecem diarização via API com latência menor.


## Trade-offs e próximos passos

### Trade-offs feitos

**FastAPI BackgroundTasks vs. Celery/RQ**
BackgroundTasks rodam no mesmo processo que a API. Isso é simples, sem dependências extras, mas significa que uma reinicialização do servidor interrompe transcrições em andamento. A startup hook que marca `processing → failed` mitiga isso. Para produção, Celery + Redis seria mais robusto.

**SQLite vs. PostgreSQL**
SQLite serializa writes — não é ideal para alta concorrência. Para um protótipo rodando localmente com baixo volume é perfeito; a troca para PostgreSQL é trivial com SQLAlchemy.

**Modelo Whisper `base` como padrão**
Balanceia velocidade e qualidade. Para áudios em português com sotaque regional, `small` ou `medium` dariam resultados melhores. O usuário pode configurar via `WHISPER_MODEL`.

### O que faria diferente com mais tempo

1. **Diarização (speaker diarization)** — identificar múltiplos falantes com `pyannote-audio` ou WhisperX.
2. **Fila assíncrona** — Celery + Redis para processamento distribuído e retry automático em falhas.
3. **Testes de integração** — testes end-to-end com um arquivo `.wav` real e o modelo Whisper carregado, em vez de apenas mocks.
4. **Rate limiting** — proteger os endpoints de upload contra abuso.
