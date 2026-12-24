from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, ClassVar

import httpx

from app.config import Settings
from app.textutil import article_number, fold, mentioned_articles, split_sentences, tokens
from app.types import Hit

SYSTEM_PROMPT = """Você responde perguntas sobre normas brasileiras usando somente o contexto.
Cite as fontes entre colchetes, como [1], conforme a numeração do contexto.
Se o contexto não trouxer a resposta, diga que o corpus não traz essa informação.
Não invente número de artigo, prazo ou percentual.
Escreva em português do Brasil, em frases curtas.
O corpus pode ser uma publicação original, diferente do texto consolidado vigente. Não atualize a regra com conhecimento externo."""


class LLMError(RuntimeError):
    """Falha ao chamar o provedor. A mensagem nunca leva URL, cabeçalho ou chave."""


@dataclass
class LLMResult:
    text: str
    provider: str
    prompt_chars: int
    completion_chars: int
    prompt_tokens: int | None = None
    completion_tokens: int | None = None


class LanguageModel:
    provider = "base"

    def generate(self, question: str, contexts: Sequence[Hit]) -> LLMResult:
        raise NotImplementedError


class MockLLM(LanguageModel):
    """Resposta extrativa. Copia frases do contexto para os testes rodarem sem chave."""

    provider = "mock"

    def generate(self, question: str, contexts: Sequence[Hit]) -> LLMResult:
        prompt = build_user_prompt(question, contexts)
        answer = extractive_answer(question, contexts)
        return LLMResult(
            text=answer,
            provider=self.provider,
            prompt_chars=len(SYSTEM_PROMPT) + len(prompt),
            completion_chars=len(answer),
        )


class _HTTPModel(LanguageModel):
    # Dica acrescentada à mensagem de erro por status HTTP. Nunca leva o corpo da resposta.
    http_error_hints: ClassVar[Mapping[int, str]] = {}

    def __init__(self, settings: Settings, client: httpx.Client | None = None):
        self.settings = settings
        # O transporte repete a conexão que falha antes de enviar. Erro HTTP do provedor não é repetido.
        self.client = client or httpx.Client(
            timeout=settings.request_timeout_seconds,
            transport=httpx.HTTPTransport(retries=2),
        )

    def _post(self, url: str, headers: dict[str, str], body: dict[str, Any]) -> dict[str, Any]:
        try:
            response = self.client.post(url, headers=headers, json=body)
        except httpx.HTTPError as exc:
            raise LLMError(f"{self.provider}: falha de rede ({type(exc).__name__})") from None
        if response.status_code >= 400:
            message = f"{self.provider}: o provedor respondeu HTTP {response.status_code}"
            hint = self.http_error_hints.get(response.status_code)
            raise LLMError(f"{message} ({hint})" if hint else message)
        try:
            payload = response.json()
        except ValueError:
            raise LLMError(f"{self.provider}: resposta que não é JSON") from None
        if not isinstance(payload, dict):
            raise LLMError(f"{self.provider}: resposta em formato inesperado")
        return payload

    def _result(self, prompt: str, text: str, prompt_tokens: int | None, completion_tokens: int | None) -> LLMResult:
        return LLMResult(
            text=text,
            provider=self.provider,
            prompt_chars=len(SYSTEM_PROMPT) + len(prompt),
            completion_chars=len(text),
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
        )


class OpenAILLM(_HTTPModel):
    """API de chat no formato da OpenAI. `OPENAI_BASE_URL` aceita qualquer servidor compatível."""

    provider = "openai"

    def generate(self, question: str, contexts: Sequence[Hit]) -> LLMResult:
        prompt = build_user_prompt(question, contexts)
        payload = self._post(
            f"{self.settings.openai_base_url.rstrip('/')}/chat/completions",
            {"Authorization": f"Bearer {self.settings.openai_api_key}"},
            {
                "model": self.settings.openai_model,
                "temperature": 0,
                "messages": [
                    {"role": "system", "content": SYSTEM_PROMPT},
                    {"role": "user", "content": prompt},
                ],
            },
        )
        try:
            text = (payload["choices"][0]["message"]["content"] or "").strip()
        except (KeyError, IndexError, TypeError):
            raise LLMError("openai: resposta sem choices[0].message.content") from None
        usage = payload.get("usage") or {}
        return self._result(prompt, text, usage.get("prompt_tokens"), usage.get("completion_tokens"))


class GeminiLLM(_HTTPModel):
    provider = "gemini"

    def generate(self, question: str, contexts: Sequence[Hit]) -> LLMResult:
        prompt = build_user_prompt(question, contexts)
        # A chave vai no cabeçalho, não na query string: URL aparece em log e em mensagem de erro.
        payload = self._post(
            f"https://generativelanguage.googleapis.com/v1beta/models/{self.settings.gemini_model}:generateContent",
            {"x-goog-api-key": self.settings.gemini_api_key},
            {
                "systemInstruction": {"parts": [{"text": SYSTEM_PROMPT}]},
                "contents": [{"role": "user", "parts": [{"text": prompt}]}],
                "generationConfig": {"temperature": 0},
            },
        )
        try:
            parts = payload["candidates"][0]["content"]["parts"]
            text = "\n".join(part.get("text", "") for part in parts).strip()
        except (KeyError, IndexError, TypeError, AttributeError):
            # Acontece, por exemplo, quando o filtro de segurança bloqueia a resposta.
            raise LLMError("gemini: resposta sem candidates[0].content.parts") from None
        usage = payload.get("usageMetadata") or {}
        return self._result(prompt, text, usage.get("promptTokenCount"), usage.get("candidatesTokenCount"))


class AnthropicLLM(_HTTPModel):
    """Messages API da Anthropic, pensada para os modelos Claude 5.6.

    Nesses modelos o thinking adaptativo fica sempre ligado. `disabled`, `between_tools`
    e `budget_tokens` devolvem 400, e temperature/top_p/top_k também podem devolver,
    por isso nenhum deles é enviado. O effort `low` basta para uma resposta curta e citada.
    """

    provider = "anthropic"
    url = "https://api.anthropic.com/v1/messages"
    api_version = "2023-06-01"
    # Modelo anterior ao 5.6 pode recusar `thinking: adaptive` ou `output_config` com 400.
    # Não há nova tentativa sem esses campos: ela mudaria o comportamento em silêncio.
    http_error_hints: ClassVar[Mapping[int, str]] = {
        400: "confira se ANTHROPIC_MODEL aceita thinking adaptativo e output_config.effort; recomendado: claude-sonnet-5-6"
    }

    def generate(self, question: str, contexts: Sequence[Hit]) -> LLMResult:
        prompt = build_user_prompt(question, contexts)
        payload = self._post(
            self.url,
            {"x-api-key": self.settings.anthropic_api_key, "anthropic-version": self.api_version},
            {
                "model": self.settings.anthropic_model,
                "max_tokens": self.settings.anthropic_max_tokens,
                "thinking": {"type": "adaptive"},
                "output_config": {"effort": "low"},
                "system": SYSTEM_PROMPT,
                "messages": [{"role": "user", "content": prompt}],
            },
        )
        content = payload.get("content")
        # A resposta pode começar com blocos de thinking: o texto é lido pelo tipo do bloco.
        texts = (
            [
                block["text"]
                for block in content
                if isinstance(block, dict) and block.get("type") == "text" and isinstance(block.get("text"), str)
            ]
            if isinstance(content, list)
            else []
        )
        text = "\n".join(texts).strip()
        if not text:
            # Sem texto quando o thinking esgota max_tokens, quando o modelo recusa etc.
            stop_reason = payload.get("stop_reason")
            reason = stop_reason if isinstance(stop_reason, str) else "desconhecido"
            raise LLMError(f"anthropic: resposta sem bloco de texto (stop_reason: {reason})")
        stop_reason = payload.get("stop_reason")
        if stop_reason in ("max_tokens", "refusal"):
            # Texto cortado pelo limite de saída ou interrompido por recusa não é resposta válida.
            raise LLMError(f"anthropic: resposta incompleta (stop_reason: {stop_reason})")
        usage = payload.get("usage") or {}
        return self._result(prompt, text, usage.get("input_tokens"), usage.get("output_tokens"))


def get_llm(settings: Settings, client: httpx.Client | None = None) -> tuple[LanguageModel, bool]:
    """Devolve o modelo e se houve fallback para o mock por falta de chave."""

    if settings.llm_provider == "mock":
        return MockLLM(), False
    providers: dict[str, tuple[str, str, type[_HTTPModel]]] = {
        "openai": (settings.openai_api_key, settings.openai_model, OpenAILLM),
        "gemini": (settings.gemini_api_key, settings.gemini_model, GeminiLLM),
        "anthropic": (settings.anthropic_api_key, settings.anthropic_model, AnthropicLLM),
    }
    key, model, cls = providers[settings.llm_provider]
    if not key:
        return MockLLM(), True
    if not model:
        name = f"{settings.llm_provider.upper()}_MODEL"
        raise ValueError(f"Defina {name}. O projeto não fixa um modelo padrão para o provedor pago.")
    return cls(settings, client), False


def build_user_prompt(question: str, contexts: Sequence[Hit]) -> str:
    if not contexts:
        context = "(nenhum trecho recuperado)"
    else:
        blocks = []
        for index, item in enumerate(contexts, start=1):
            blocks.append(f"[{index}] {item['law']}, {item['article']}, {item['title']}\n{item['content']}")
        context = "\n\n".join(blocks)
    return f"Pergunta:\n{question}\n\nContexto:\n{context}"


def extractive_answer(question: str, contexts: Sequence[Hit]) -> str:
    if not contexts:
        return "O corpus não traz trechos para essa pergunta."
    question_terms = set(tokens(question))
    wanted = set(mentioned_articles(question))
    candidates: list[tuple[int, int, str]] = []
    for index, item in enumerate(contexts, start=1):
        article_bonus = 2 if wanted and article_number(item.get("article", "")) in wanted else 0
        for sentence in split_sentences(item["content"]):
            sentence = sentence.strip()
            if len(sentence) < 40:
                continue
            overlap = len(set(tokens(sentence)) & question_terms)
            bonus = article_bonus + _definition_bonus(question, sentence)
            if overlap == 0 and bonus == 0:
                continue
            candidates.append((overlap + bonus, index, sentence))
    candidates.sort(key=lambda item: item[0], reverse=True)
    chosen: list[tuple[int, str]] = []
    seen: set[str] = set()
    best = candidates[0][0] if candidates else 0
    for score, index, sentence in candidates:
        # Frase com menos da metade da pontuação da melhor só entra por falta de coisa melhor, e polui a resposta.
        if score <= 0 or score < best / 2:
            continue
        key = sentence.lower()
        if key in seen:
            continue
        seen.add(key)
        chosen.append((index, sentence))
        if len(chosen) == 3:
            break
    if not chosen:
        sentence = split_sentences(contexts[0]["content"])[0]
        chosen = [(1, sentence)]
    parts = []
    for index, sentence in chosen:
        text = sentence if sentence.endswith((".", "!", "?", ";")) else f"{sentence}."
        parts.append(f"{text} [{index}]")
    return " ".join(parts)


def _definition_bonus(question: str, sentence: str) -> int:
    question_words = tokens(question)
    sentence_folded = fold(sentence)
    bonus = 0
    grams = list(question_words)
    grams.extend(f"{question_words[index]} {question_words[index + 1]}" for index in range(len(question_words) - 1))
    for gram in grams:
        if (
            f"{gram}:" in sentence_folded
            or f"considera-se {gram}" in sentence_folded
            or sentence_folded.startswith(f"{gram} ")
        ):
            bonus = max(bonus, 4)
    return bonus
