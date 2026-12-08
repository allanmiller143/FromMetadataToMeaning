import os
import json
from pathlib import Path
from typing import Dict, Any, List
from dotenv import load_dotenv
from openai import OpenAI
import sys


if __package__ and "." in __package__:
    from ..config.settings import (
        MODEL_CONFIGS, DEFAULT_TEMPERATURE, CLASSIFICATION_MAX_TOKENS, DEFAULT_API_MAX_TOKENS,
    )
    from ..llm_common import (
        ROOT_DIR, resolve_data_dir, build_prompt, SYSTEM_PROMPT,
        summarize_table, summarize_table_compact, truncate_value,
        run_classification, parse_topics,
    )
else:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from config.settings import (
        MODEL_CONFIGS, DEFAULT_TEMPERATURE, CLASSIFICATION_MAX_TOKENS, DEFAULT_API_MAX_TOKENS,
    )
    from llm_common import (
        ROOT_DIR, resolve_data_dir, build_prompt, SYSTEM_PROMPT,
        summarize_table, summarize_table_compact, truncate_value,
        run_classification, parse_topics,
    )

DATA_DIR = resolve_data_dir()
METADATA_PATH = DATA_DIR / "step2_output" / "metadata.json"
OUTPUT_DIR = DATA_DIR / "step3_output"
TEMPERATURE = float(os.getenv("TEMPERATURE", DEFAULT_TEMPERATURE))
MODEL_NAME = "OPENAI"
API_MODEL = MODEL_CONFIGS[MODEL_NAME]["api_model"]


def load_env():
    load_dotenv(ROOT_DIR / ".env")
    api_key = os.getenv(MODEL_CONFIGS[MODEL_NAME]["api_key_env"])
    if not api_key:
        raise ValueError("OPENAI_API_KEY não encontrado no .env")
    return OpenAI(api_key=api_key)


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


def call_openai(client: OpenAI, prompt: str, system_prompt: str, temperature: float = TEMPERATURE, max_tokens: int = DEFAULT_API_MAX_TOKENS) -> str:
    text, _, _ = call_openai_with_meta(client, prompt, system_prompt, temperature, max_tokens)
    return text


def call_openai_with_meta(client: OpenAI, prompt: str, system_prompt: str, temperature: float = TEMPERATURE, max_tokens: int = DEFAULT_API_MAX_TOKENS) -> tuple:
    """Igual a call_openai, mas retorna (texto, tokens_entrada, tokens_saida)."""
    response = client.chat.completions.create(
        model=API_MODEL,
        messages=[
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": prompt}
        ],
        temperature=temperature,
        max_tokens=max_tokens
    )
    text = response.choices[0].message.content.strip()
    usage = response.usage
    tokens_in  = getattr(usage, "prompt_tokens",     0) or 0
    tokens_out = getattr(usage, "completion_tokens", 0) or 0
    return text, tokens_in, tokens_out


def llm_suggest_topics(client: OpenAI, table_summary: str) -> List[str]:
    system_prompt = SYSTEM_PROMPT
    prompt = build_prompt(table_summary, MODEL_NAME, with_meta=False)


    content = call_openai(client, prompt, system_prompt, temperature=TEMPERATURE, max_tokens=CLASSIFICATION_MAX_TOKENS)


    return parse_topics(content)


def llm_suggest_topics_with_meta(client: OpenAI, table_summary: str) -> tuple:
    """Igual a llm_suggest_topics, mas retorna (topics, tokens_entrada, tokens_saida)."""
    system_prompt = SYSTEM_PROMPT
    prompt = build_prompt(table_summary, MODEL_NAME, with_meta=True)

    content, tokens_in, tokens_out = call_openai_with_meta(
        client, prompt, system_prompt, temperature=TEMPERATURE, max_tokens=CLASSIFICATION_MAX_TOKENS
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
        sleep_between_calls=0,
    )


if __name__ == "__main__":
    raise SystemExit(main())
