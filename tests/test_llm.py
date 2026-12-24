import json

import httpx
import pytest

from app.citations import cited_indices, drop_invalid_markers, strip_markers
from app.llm import AnthropicLLM, GeminiLLM, LLMError, MockLLM, OpenAILLM, build_user_prompt, get_llm
from tests.conftest import make_settings

CONTEXTS = [
    {
        "law": "LGPD",
        "article": "Art. 5º",
        "title": "LGPD",
        "content": "LGPD. Art. 5º.\nDado pessoal: informação relacionada a pessoa natural identificada ou identificável.",
    },
    {
        "law": "CDC",
        "article": "Art. 2º",
        "title": "CDC",
        "content": "CDC. Art. 2º.\nConsumidor é toda pessoa física ou jurídica que adquire produto como destinatário final.",
    },
]


def client_with(handler) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(handler))


def test_mock_answer_copies_the_best_sentence_and_cites_it():
    result = MockLLM().generate("O que a LGPD considera dado pessoal?", CONTEXTS)
    assert result.text.startswith("Dado pessoal: informação relacionada a pessoa natural")
    assert "[1]" in result.text
    assert result.provider == "mock"
    assert result.prompt_chars > len(result.text)
    assert result.prompt_tokens is None


def test_mock_answer_leaves_out_sentences_much_weaker_than_the_best():
    contexts = [
        CONTEXTS[1],
        {
            **CONTEXTS[0],
            "content": "CLT. Art. 71.\nO limite mínimo de uma hora para repouso do consumidor poderá ser reduzido.",
        },
    ]
    result = MockLLM().generate("Quem é consumidor, pessoa física ou jurídica, destinatário final?", contexts)
    assert "destinatário final" in result.text
    assert "repouso" not in result.text


def test_mock_answer_without_context_and_without_overlap():
    assert "não traz" in MockLLM().generate("Qualquer pergunta", []).text
    fallback = MockLLM().generate("xyzzy", CONTEXTS)
    assert fallback.text.endswith("[1]")


def test_prompt_numbers_the_contexts():
    prompt = build_user_prompt("Pergunta?", CONTEXTS)
    assert "[1] LGPD, Art. 5º" in prompt
    assert "[2] CDC, Art. 2º" in prompt
    assert "(nenhum trecho recuperado)" in build_user_prompt("Pergunta?", [])


def test_provider_without_key_falls_back_to_mock():
    for provider in ("openai", "gemini", "anthropic"):
        model, fallback = get_llm(make_settings(llm_provider=provider))
        assert model.provider == "mock"
        assert fallback is True
    assert get_llm(make_settings())[1] is False


def test_provider_with_key_requires_an_explicit_model():
    with pytest.raises(ValueError, match="GEMINI_MODEL"):
        get_llm(make_settings(llm_provider="gemini", gemini_api_key="chave"))
    with pytest.raises(ValueError, match="OPENAI_MODEL"):
        get_llm(make_settings(llm_provider="openai", openai_api_key="chave"))
    with pytest.raises(ValueError, match="ANTHROPIC_MODEL"):
        get_llm(make_settings(llm_provider="anthropic", anthropic_api_key="chave"))


def test_provider_name_is_normalized_and_validated():
    assert make_settings(llm_provider=" Gemini ").llm_provider == "gemini"
    with pytest.raises(ValueError, match="llm_provider"):
        make_settings(llm_provider="claude-do-vizinho")
    with pytest.raises(ValueError, match="retrieval_mode"):
        make_settings(retrieval_mode="bm42")


def test_openai_request_and_response():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["auth"] = request.headers["authorization"]
        seen["body"] = json.loads(request.content)
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": " Resposta [1]. "}}],
                "usage": {"prompt_tokens": 120, "completion_tokens": 8},
            },
        )

    settings = make_settings(
        llm_provider="openai",
        openai_api_key="sk-teste",
        openai_model="modelo-x",
        openai_base_url="https://llm.test/v1/",
    )
    model, fallback = get_llm(settings, client_with(handler))
    result = model.generate("Pergunta?", CONTEXTS)
    assert fallback is False
    assert seen["url"] == "https://llm.test/v1/chat/completions"
    assert seen["auth"] == "Bearer sk-teste"
    assert seen["body"]["model"] == "modelo-x"
    assert seen["body"]["temperature"] == 0
    assert seen["body"]["messages"][0]["role"] == "system"
    assert "[2] CDC" in seen["body"]["messages"][1]["content"]
    assert (result.text, result.provider, result.prompt_tokens, result.completion_tokens) == (
        "Resposta [1].",
        "openai",
        120,
        8,
    )


def test_gemini_sends_the_key_in_a_header_not_in_the_url():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["key"] = request.headers["x-goog-api-key"]
        return httpx.Response(
            200,
            json={
                "candidates": [{"content": {"parts": [{"text": "Parte um."}, {"text": "Parte dois. [2]"}]}}],
                "usageMetadata": {"promptTokenCount": 90, "candidatesTokenCount": 7},
            },
        )

    settings = make_settings(llm_provider="gemini", gemini_api_key="chave-secreta", gemini_model="modelo-g")
    result = GeminiLLM(settings, client_with(handler)).generate("Pergunta?", CONTEXTS)
    assert seen["key"] == "chave-secreta"
    assert "chave-secreta" not in seen["url"]
    assert seen["url"].endswith("/models/modelo-g:generateContent")
    assert result.text == "Parte um.\nParte dois. [2]"
    assert (result.prompt_tokens, result.completion_tokens) == (90, 7)


@pytest.mark.parametrize(
    ("response", "expected"),
    [
        (httpx.Response(429, json={"error": {"message": "quota da chave chave-secreta"}}), "HTTP 429"),
        (httpx.Response(200, text="<html>"), "não é JSON"),
        (httpx.Response(200, json={"candidates": []}), "candidates"),
        (httpx.Response(200, json=[1, 2]), "formato inesperado"),
    ],
)
def test_provider_errors_never_carry_the_key(response, expected):
    settings = make_settings(llm_provider="gemini", gemini_api_key="chave-secreta", gemini_model="modelo-g")
    model = GeminiLLM(settings, client_with(lambda _request: response))
    with pytest.raises(LLMError) as raised:
        model.generate("Pergunta?", CONTEXTS)
    assert expected in str(raised.value)
    assert "chave-secreta" not in str(raised.value)
    assert raised.value.__cause__ is None


def test_network_failure_becomes_llm_error():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("sem rota para https://llm.test/?key=chave-secreta", request=request)

    settings = make_settings(llm_provider="openai", openai_api_key="chave-secreta", openai_model="m")
    with pytest.raises(LLMError) as raised:
        OpenAILLM(settings, client_with(handler)).generate("Pergunta?", CONTEXTS)
    assert "ConnectError" in str(raised.value)
    assert "chave-secreta" not in str(raised.value)


def test_openai_response_without_choices_is_an_error():
    settings = make_settings(llm_provider="openai", openai_api_key="k", openai_model="m")
    model = OpenAILLM(settings, client_with(lambda _request: httpx.Response(200, json={"choices": []})))
    with pytest.raises(LLMError, match="choices"):
        model.generate("Pergunta?", CONTEXTS)


def anthropic_settings(**overrides):
    base = {"llm_provider": "anthropic", "anthropic_api_key": "chave-secreta", "anthropic_model": "claude-sonnet-5-6"}
    base.update(overrides)
    return make_settings(**base)


def test_anthropic_request_uses_adaptive_thinking_and_low_effort():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["headers"] = request.headers
        seen["body"] = json.loads(request.content)
        return httpx.Response(
            200,
            json={
                "content": [{"type": "text", "text": "Resposta [1]."}],
                "stop_reason": "end_turn",
                "usage": {"input_tokens": 150, "output_tokens": 40},
            },
        )

    model, fallback = get_llm(anthropic_settings(), client_with(handler))
    result = model.generate("Pergunta?", CONTEXTS)
    body = seen["body"]
    assert fallback is False
    assert seen["url"] == "https://api.anthropic.com/v1/messages"
    assert seen["headers"]["x-api-key"] == "chave-secreta"
    assert seen["headers"]["anthropic-version"] == "2023-06-01"
    assert "chave-secreta" not in seen["url"]
    assert body["model"] == "claude-sonnet-5-6"
    assert body["thinking"] == {"type": "adaptive"}
    assert body["output_config"] == {"effort": "low"}
    assert body["max_tokens"] >= 2048
    assert body["system"].startswith("Você responde perguntas sobre normas brasileiras")
    assert body["messages"] == [{"role": "user", "content": build_user_prompt("Pergunta?", CONTEXTS)}]
    for forbidden in ("temperature", "top_p", "top_k", "budget_tokens", "tool_choice"):
        assert forbidden not in body
    assert "disabled" not in json.dumps(body)
    assert "between_tools" not in json.dumps(body)
    assert (result.text, result.provider, result.prompt_tokens, result.completion_tokens) == (
        "Resposta [1].",
        "anthropic",
        150,
        40,
    )


def test_anthropic_reads_text_blocks_after_thinking():
    response = httpx.Response(
        200,
        json={
            "content": [
                {"type": "thinking", "thinking": "O trecho 2 define consumidor.", "signature": "sig"},
                {"type": "redacted_thinking", "data": "xyz"},
                {"type": "text", "text": " Consumidor é quem adquire como destinatário final [2]. "},
            ],
            "stop_reason": "end_turn",
            "usage": {"input_tokens": 10, "output_tokens": 30},
        },
    )
    result = AnthropicLLM(anthropic_settings(), client_with(lambda _request: response)).generate("Pergunta?", CONTEXTS)
    assert result.text == "Consumidor é quem adquire como destinatário final [2]."
    assert "trecho 2 define" not in result.text


@pytest.mark.parametrize(
    ("payload", "expected"),
    [
        ({"content": [{"type": "thinking", "thinking": "..."}], "stop_reason": "max_tokens"}, "max_tokens"),
        ({"content": [], "stop_reason": "refusal"}, "refusal"),
        ({"content": [{"type": "text", "text": "   "}], "stop_reason": "end_turn"}, "end_turn"),
        ({"type": "message"}, "desconhecido"),
    ],
)
def test_anthropic_response_without_text_is_an_error(payload, expected):
    model = AnthropicLLM(anthropic_settings(), client_with(lambda _request: httpx.Response(200, json=payload)))
    with pytest.raises(LLMError, match="sem bloco de texto") as raised:
        model.generate("Pergunta?", CONTEXTS)
    assert expected in str(raised.value)


@pytest.mark.parametrize(
    ("stop_reason", "partial"),
    [
        ("max_tokens", "O prazo é de sete dias, conforme o art"),
        ("refusal", "Começo da resposta"),
    ],
)
def test_anthropic_incomplete_response_with_text_is_an_error(stop_reason, partial):
    payload = {
        "content": [
            {"type": "thinking", "thinking": "...", "signature": "sig"},
            {"type": "text", "text": partial},
        ],
        "stop_reason": stop_reason,
        "usage": {"input_tokens": 10, "output_tokens": 30},
    }
    model = AnthropicLLM(anthropic_settings(), client_with(lambda _request: httpx.Response(200, json=payload)))
    with pytest.raises(LLMError, match="resposta incompleta") as raised:
        model.generate("Pergunta?", CONTEXTS)
    assert stop_reason in str(raised.value)
    assert partial not in str(raised.value)


@pytest.mark.parametrize("status", [400, 401, 429, 529])
def test_anthropic_http_error_never_carries_the_key(status):
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(status, json={"type": "error", "error": {"message": "chave chave-secreta inválida"}})

    model = AnthropicLLM(anthropic_settings(), client_with(handler))
    with pytest.raises(LLMError) as raised:
        model.generate("Pergunta?", CONTEXTS)
    assert str(raised.value).startswith(f"anthropic: o provedor respondeu HTTP {status}")
    assert "chave-secreta" not in str(raised.value)
    assert "inválida" not in str(raised.value)
    assert "api.anthropic.com" not in str(raised.value)
    assert raised.value.__cause__ is None


def test_anthropic_400_points_to_the_model_without_retrying():
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(json.loads(request.content))
        return httpx.Response(
            400, json={"type": "error", "error": {"message": "thinking.type: adaptive not supported"}}
        )

    model = AnthropicLLM(anthropic_settings(anthropic_model="claude-modelo-antigo"), client_with(handler))
    with pytest.raises(LLMError, match="ANTHROPIC_MODEL aceita thinking adaptativo") as raised:
        model.generate("Pergunta?", CONTEXTS)
    assert "claude-sonnet-5-6" in str(raised.value)
    assert "not supported" not in str(raised.value)
    # Uma chamada só, e nunca com o thinking desligado.
    assert len(calls) == 1
    assert calls[0]["thinking"] == {"type": "adaptive"}


def test_anthropic_errors_other_than_400_carry_no_hint():
    model = AnthropicLLM(anthropic_settings(), client_with(lambda _request: httpx.Response(401, json={})))
    with pytest.raises(LLMError) as raised:
        model.generate("Pergunta?", CONTEXTS)
    assert str(raised.value) == "anthropic: o provedor respondeu HTTP 401"


@pytest.mark.parametrize("value", [0, -1, 512])
def test_anthropic_max_tokens_needs_room_for_thinking(value):
    with pytest.raises(ValueError, match="anthropic_max_tokens"):
        make_settings(anthropic_max_tokens=value)


def test_citation_markers():
    assert cited_indices("Um [2]. Dois [1, 2] e três [9].", available=5) == [2, 1]
    assert cited_indices("Sem marcador.", available=5) == []
    cleaned, invalid = drop_invalid_markers("Certo [1]. Inventado [7]. Misto [2, 8].", available=5)
    assert cleaned == "Certo [1]. Inventado. Misto [2]."
    assert invalid == [7, 8]
    assert strip_markers("Frase um. [1] Frase dois. [2, 3]") == "Frase um. Frase dois."
