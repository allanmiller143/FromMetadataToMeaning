"""Configurações do Step 3. Valores preservados da implementação anterior."""
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[3]
PROMPT_PATH = Path(__file__).with_name("prompt.txt")
SYSTEM_PROMPT = "Você rotula tabelas de dados com temas de pesquisa."

RUNS = (1, 2, 3)
DEFAULT_TEMPERATURE = "0.0"
CLASSIFICATION_MAX_TOKENS = 120
DEFAULT_API_MAX_TOKENS = 180

# IDs internos preservam os nomes dos JSONs de saída.
MODEL_CONFIGS = {
    "OPENAI": {
        "label": "OpenAI (GPT)",
        "script": "gpt.py",
        "api_model": "gpt-4o-mini",
        "api_key_env": "OPENAI_API_KEY",
    },
    "DEEPSEEK": {
        "label": "DeepSeek",
        "script": "deepseek.py",
        "api_model": "deepseek-chat",
        "api_key_env": "DEEPSEEK_API_KEY",
    },
    "MISTRAL": {
        "label": "Mistral",
        "script": "mistral.py",
        "api_model": "mistral-small-latest",
        "api_key_env": "MISTRAL_API_KEY",
    },
}

MISTRAL_SLEEP_BETWEEN_CALLS = "1.5"
MISTRAL_MAX_RETRIES = "6"

# Política de execução: não altera o conteúdo enviado ao modelo.
MISTRAL_RATE_LIMIT_COOLDOWN = 60.0
MISTRAL_MAX_CONSECUTIVE_RATE_LIMITS = 2

# Heurística conservadora: caracteres não equivalem a tokens.
MISTRAL_OVERSIZED_CHARS_PER_TOKEN = 4

# Limite local de segurança do pipeline (caracteres, não tokens).
# Não depende do saldo momentâneo do provedor.
MISTRAL_MAX_FULL_PROMPT_CHARS = 400_000
