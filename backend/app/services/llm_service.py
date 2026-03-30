"""
LLM Service — Claude summary generation via Anthropic SDK.

Claude (claude-sonnet-4-6) was chosen because:
  - It is the model powering this development environment, so integration is natural.
  - The claude-sonnet-4-6 tier offers a strong quality/latency balance for summarisation.
  - The Anthropic SDK is synchronous by default, which is correct here since the call
    happens inside a FastAPI BackgroundTask (threadpool), not in the async event loop.

If ANTHROPIC_API_KEY is not set, the service returns a placeholder rather than
crashing, so the transcription flow still completes with status=completed.
"""

import logging

import anthropic

from ..config import settings

logger = logging.getLogger(__name__)

_SUMMARY_PROMPT = """\
Você receberá a transcrição de um áudio. Gere um resumo conciso e estruturado \
destacando os pontos principais.

Transcrição:
{text}

Responda no mesmo idioma da transcrição, seguindo exatamente esta estrutura:

**Tema Principal**
(Uma frase descrevendo o assunto central)

**Pontos-Chave**
- (bullet 1)
- (bullet 2)
- ...

**Conclusões / Próximos Passos**
(Se mencionados no áudio; caso contrário, escreva "Não identificados")

Seja objetivo e direto. Não adicione informações que não estejam na transcrição.\
"""


def generate_summary(transcription_text: str) -> str:
    """
    Generate a structured summary of the transcription using Claude.

    Returns the summary string, or a human-readable placeholder when the
    API key is absent or the transcript is too short to summarise.
    """
    if not settings.ANTHROPIC_API_KEY:
        logger.warning("ANTHROPIC_API_KEY not configured — skipping summary")
        return "Resumo não disponível (ANTHROPIC_API_KEY não configurada)."

    text = transcription_text.strip() if transcription_text else ""
    if len(text) < 30:
        logger.info("Transcript too short for summary (%d chars)", len(text))
        return "Transcrição muito curta para gerar um resumo."

    client = anthropic.Anthropic(api_key=settings.ANTHROPIC_API_KEY)

    logger.info("Requesting summary from Claude (transcript length=%d chars)", len(text))

    message = client.messages.create(
        model="claude-sonnet-4-6",
        max_tokens=1024,
        messages=[
            {
                "role": "user",
                "content": _SUMMARY_PROMPT.format(text=text),
            }
        ],
    )

    summary = message.content[0].text
    logger.info("Summary generated (%d chars)", len(summary))
    return summary
