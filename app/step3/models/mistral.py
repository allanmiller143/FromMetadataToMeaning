import os
import json
import time
import math
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Dict, Any, List
from dotenv import load_dotenv
import requests
import sys


if __package__ and "." in __package__:
    from ..config.settings import (
        MODEL_CONFIGS, DEFAULT_TEMPERATURE, CLASSIFICATION_MAX_TOKENS, DEFAULT_API_MAX_TOKENS, MISTRAL_SLEEP_BETWEEN_CALLS, MISTRAL_MAX_RETRIES,
        MISTRAL_RATE_LIMIT_COOLDOWN, MISTRAL_MAX_CONSECUTIVE_RATE_LIMITS,
        MISTRAL_OVERSIZED_CHARS_PER_TOKEN, MISTRAL_MAX_FULL_PROMPT_CHARS,
    )
    from ..llm_common import (
        ROOT_DIR, resolve_data_dir, build_prompt, SYSTEM_PROMPT,
        summarize_table, summarize_table_compact, truncate_value,
        run_classification, parse_topics, RateLimitExceeded, OversizedPromptError,
    )
else:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from config.settings import (
        MODEL_CONFIGS, DEFAULT_TEMPERATURE, CLASSIFICATION_MAX_TOKENS, DEFAULT_API_MAX_TOKENS, MISTRAL_SLEEP_BETWEEN_CALLS, MISTRAL_MAX_RETRIES,
        MISTRAL_RATE_LIMIT_COOLDOWN, MISTRAL_MAX_CONSECUTIVE_RATE_LIMITS,
        MISTRAL_OVERSIZED_CHARS_PER_TOKEN, MISTRAL_MAX_FULL_PROMPT_CHARS,
    )
    from llm_common import (
        ROOT_DIR, resolve_data_dir, build_prompt, SYSTEM_PROMPT,
        summarize_table, summarize_table_compact, truncate_value,
        run_classification, parse_topics, RateLimitExceeded, OversizedPromptError,
    )

DATA_DIR = resolve_data_dir()
METADATA_PATH = DATA_DIR / "step2_output" / "metadata.json"
OUTPUT_DIR = DATA_DIR / "step3_output"
TEMPERATURE = os.getenv("TEMPERATURE", DEFAULT_TEMPERATURE)
MODEL_NAME = "MISTRAL"
API_MODEL = MODEL_CONFIGS[MODEL_NAME]["api_model"]
SLEEP_BETWEEN_CALLS = float(os.getenv("SLEEP_BETWEEN_CALLS", MISTRAL_SLEEP_BETWEEN_CALLS))
MAX_RETRIES = int(os.getenv("MAX_RETRIES", MISTRAL_MAX_RETRIES))


def load_env():
    load_dotenv(ROOT_DIR / ".env")
    api_key = os.getenv(MODEL_CONFIGS[MODEL_NAME]["api_key_env"])
    if not api_key:
        raise ValueError("MISTRAL_API_KEY não encontrado no .env")
    return api_key


def load_metadata() -> List[Dict[str, Any]]:
    with METADATA_PATH.open("r", encoding="utf-8") as f:
        return json.load(f)


def is_token_limit_error(e: Exception) -> bool:
    error_msg = str(e).lower()

    token_error_terms = [
        "token",
        "tokens",
        "context",
        "maximum context length",
        "context length",
        "too many tokens",
        "too large",
        "prompt is too long",
        "input is too long",
        "context_length_exceeded",
        "bad request",
        "400 client error",
        "400",
        "request body too large",
        "payload too large",
        "max_tokens must be at least 1"
    ]

    return any(term in error_msg for term in token_error_terms)


def _retry_after_seconds(value, fallback):
    if value is None:
        return float(fallback)
    try:
        wait = float(value)
    except (ValueError, TypeError):
        try:
            wait = parsedate_to_datetime(value).timestamp() - time.time()
        except (ValueError, TypeError, OverflowError):
            return float(fallback)
    return max(0.0, wait) if math.isfinite(wait) else float(fallback)


def _rate_limit_details(response):
    # Não imprime o prompt, os metadados nem os headers de autenticação.
    headers = {
        str(k).lower(): str(v) for k, v in response.headers.items()
        if str(k).lower() == "retry-after"
        or str(k).lower().startswith(("x-ratelimit-limit-", "x-ratelimit-remaining-",
                                      "x-ratelimit-reset-", "ratelimit-"))
    }
    code = None
    try:
        body = response.json()
        if isinstance(body, dict):
            code = body.get("code")
            if code is None and isinstance(body.get("error"), dict):
                code = body["error"].get("code")
    except ValueError:
        pass
    if not isinstance(code, (int, str)) or not str(code).isdigit():
        code = "não informado"
    # Limite zero ou cota mensal esgotada não se resolve trocando de tabela.
    exhausted_long_quota = any(
        value.strip() == "0" and (
            key.startswith("x-ratelimit-limit-")
            or (key.startswith("x-ratelimit-remaining-") and "month" in key)
        )
        for key, value in headers.items()
    )
    return code, headers, exhausted_long_quota


def call_mistral(api_key: str, prompt: str, system_prompt: str, temperature: float = TEMPERATURE, max_tokens: int = DEFAULT_API_MAX_TOKENS) -> str:
    """
    Chama a API do Mistral com retry e backoff exponencial para erros 429
    (rate limit). Outros erros HTTP (4xx/5xx) são propagados normalmente.
    """
    text, _, _ = call_mistral_with_meta(api_key, prompt, system_prompt, temperature, max_tokens)
    return text


def call_mistral_with_meta(api_key: str, prompt: str, system_prompt: str, temperature: float = TEMPERATURE, max_tokens: int = DEFAULT_API_MAX_TOKENS) -> tuple:
    """Igual a call_mistral, mas retorna (texto, tokens_entrada, tokens_saida)."""
    url = "https://api.mistral.ai/v1/chat/completions"
    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {api_key}"
    }
    payload = {
        "model": API_MODEL,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": prompt}
        ],
        "temperature": temperature,
        "max_tokens": max_tokens
    }

    last_exception = None

    for attempt in range(MAX_RETRIES):
        try:
            response = requests.post(url, headers=headers, json=payload, timeout=60)

            if response.status_code == 429:
                wait = _retry_after_seconds(
                    response.headers.get("Retry-After"), 2 ** attempt
                )
                code, limits, exhausted_long_quota = _rate_limit_details(response)
                if attempt == 0 or attempt == MAX_RETRIES - 1 or wait > 60 or exhausted_long_quota:
                    print(f"    [429] Código API: {code}; "
                          f"prompt: {len(prompt):,} caracteres (não tokens); "
                          f"limites: {json.dumps(limits, ensure_ascii=False)}", flush=True)

                # Se o orçamento do minuto está intacto e a requisição é enorme,
                # não repete seis vezes o mesmo conteúdo. O teste é heurístico.
                try:
                    limit = int(limits.get("x-ratelimit-limit-tokens-minute", "0"))
                    remaining = int(limits.get("x-ratelimit-remaining-tokens-minute", "-1"))
                except (TypeError, ValueError):
                    limit, remaining = 0, -1
                if (str(code) == "1300" and not exhausted_long_quota
                        and limit > 0 and remaining >= limit
                        and len(prompt) >= limit * MISTRAL_OVERSIZED_CHARS_PER_TOKEN):
                    raise OversizedPromptError(
                        f"HTTP 429 (1300) com orçamento intacto e "
                        f"prompt de {len(prompt):,} caracteres."
                    )

                if attempt == MAX_RETRIES - 1 or wait > 60 or exhausted_long_quota:
                    raise RateLimitExceeded(
                        f"Mistral retornou HTTP 429 (código {code}). "
                        f"Retry-After/backoff: {wait:.1f}s.",
                        retry_after=wait,
                        pause_provider=exhausted_long_quota or wait > 60,
                    )
                print(f"    [429] Rate limit. Aguardando {wait:.1f}s (tentativa {attempt + 1}/{MAX_RETRIES})...", flush=True)
                time.sleep(wait)
                continue

            response.raise_for_status()
            data = response.json()
            text = data["choices"][0]["message"]["content"].strip()
            usage = data.get("usage", {})
            tokens_in  = usage.get("prompt_tokens",     0) or 0
            tokens_out = usage.get("completion_tokens", 0) or 0
            return text, tokens_in, tokens_out

        except requests.exceptions.RequestException as e:
            last_exception = e
            # erros de rede/timeout também levam a um pequeno retry
            wait = 2 ** attempt
            print(f"    [ERRO REDE] {e}. Aguardando {wait:.1f}s (tentativa {attempt + 1}/{MAX_RETRIES})...")
            time.sleep(wait)

    raise Exception(f"Falha após {MAX_RETRIES} tentativas (rate limit/erro persistente). Último erro: {last_exception}")


def llm_suggest_topics(api_key: str, table_summary: str) -> List[str]:
    system_prompt = SYSTEM_PROMPT
    prompt = build_prompt(table_summary, MODEL_NAME, with_meta=False)

    content = call_mistral(api_key, prompt, system_prompt, temperature=TEMPERATURE, max_tokens=CLASSIFICATION_MAX_TOKENS)

    return parse_topics(content)


def llm_suggest_topics_with_meta(api_key: str, table_summary: str) -> tuple:
    """Igual a llm_suggest_topics, mas retorna (topics, tokens_entrada, tokens_saida)."""
    system_prompt = SYSTEM_PROMPT
    prompt = build_prompt(table_summary, MODEL_NAME, with_meta=True)

    content, tokens_in, tokens_out = call_mistral_with_meta(
        api_key, prompt, system_prompt, temperature=TEMPERATURE, max_tokens=CLASSIFICATION_MAX_TOKENS
    )

    return parse_topics(content), tokens_in, tokens_out


def main():
    return run_classification(
        metadata_path=METADATA_PATH,
        output_dir=OUTPUT_DIR,
        model_name=MODEL_NAME,
        api_model=API_MODEL,
        temperature=TEMPERATURE,
        load_client=load_env,
        suggest_topics=llm_suggest_topics,
        is_token_limit_error=is_token_limit_error,
        sleep_between_calls=SLEEP_BETWEEN_CALLS,
        rate_limit_cooldown=MISTRAL_RATE_LIMIT_COOLDOWN,
        max_consecutive_rate_limits=MISTRAL_MAX_CONSECUTIVE_RATE_LIMITS,
        full_prompt_char_limit=MISTRAL_MAX_FULL_PROMPT_CHARS,
    )


if __name__ == "__main__":
    raise SystemExit(main())
