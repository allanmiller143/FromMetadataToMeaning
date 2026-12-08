"""Utilidades compartilhadas do Step 3. Não modifica a interpretação dos metadados."""
import ast
import hashlib
import json
import os
import re
import sys
import time
from pathlib import Path
from typing import Any, Dict, List

from dotenv import dotenv_values

if __package__:
    from .config.settings import (
        ROOT_DIR, PROMPT_PATH, SYSTEM_PROMPT, RUNS, CLASSIFICATION_MAX_TOKENS,
    )
else:
    from config.settings import (
        ROOT_DIR, PROMPT_PATH, SYSTEM_PROMPT, RUNS, CLASSIFICATION_MAX_TOKENS,
    )

PROMPT_TEMPLATE = PROMPT_PATH.read_text(encoding="utf-8")


def resolve_data_dir():
    dataset = (
        os.getenv("ESQUEMAPA_DATASET")
        or dotenv_values(ROOT_DIR / ".env").get("ESQUEMAPA_DATASET")
    )
    if not dataset:
        raise ValueError("Nenhuma base selecionada. Utilize o Streamlit ou configure ESQUEMAPA_DATASET.")
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]*", dataset):
        raise ValueError("Nome de dataset inválido.")
    return ROOT_DIR / "data" / dataset


def build_prompt(table_summary, model_name, with_meta=False):
    # Preserva inclusive as diferenças de espaços e linhas do ZIP original.
    # DeepSeek tinha a regra de idioma apenas no caminho normal.
    criteria_gap = "    \n" if (model_name == "MISTRAL" or
                                      (model_name == "OPENAI" and not with_meta)) else ""
    language_rule = (
        "    10. As respostas devem ser em português, mesmo que os metadados estejam em outra linguagem.\n"
        if model_name == "DEEPSEEK" and not with_meta else "\n"
    )
    metadata_gap = "\n" if model_name == "MISTRAL" else ""
    return (PROMPT_TEMPLATE
            .replace("{criteria_gap}", criteria_gap)
            .replace("{language_rule}", language_rule)
            .replace("{metadata_gap}", metadata_gap)
            .replace("{table_summary}", table_summary))



class TopicFormatError(ValueError):
    """Resposta estruturada que não pode ser interpretada com segurança."""


class OversizedPromptError(RuntimeError):
    """429 com indícios fortes de uma requisição individual grande demais."""


class RateLimitExceeded(RuntimeError):
    """Limite de requisições persistente do provedor."""

    def __init__(self, message, *, retry_after=0.0, pause_provider=False):
        super().__init__(message)
        self.retry_after = retry_after
        self.pause_provider = pause_provider


def is_rate_limit_error(exc):
    return (isinstance(exc, RateLimitExceeded)
            or getattr(exc, "status_code", None) == 429
            or getattr(getattr(exc, "response", None), "status_code", None) == 429)


def _unfence(value):
    candidate = value.strip()
    fenced = re.fullmatch(r"```(?:json|python)?[ \t]*\n?(.*?)\n?```",
                          candidate, re.S | re.I)
    candidate = fenced.group(1).strip() if fenced else candidate
    # O próprio prompt original contém o exemplo "Temas: [...]".
    labelled = re.fullmatch(r"Temas:\s*(\[.*)", candidate, re.S | re.I)
    return labelled.group(1) if labelled else candidate


def _looks_structured(value):
    if not isinstance(value, str):
        return False
    candidate = _unfence(value)
    return candidate.startswith(("[", "{", "```")) or bool(
        re.match(r"\(\s*['\"\[]", candidate)
    )


def _literal_list(value):
    """Aceita listas de strings e um invólucro redundante de colchetes."""
    if not isinstance(value, str):
        return None
    candidate = _unfence(value)
    if not candidate.startswith(("[", "(")):
        return None

    def decode(text):
        try:
            decoded = json.loads(text)
        except (ValueError, RecursionError):
            try:
                decoded = ast.literal_eval(text)
            except (ValueError, SyntaxError, TypeError, RecursionError, MemoryError):
                return None
        # Aceita listas/tuplas de strings e invólucros unitários redundantes.
        for _ in range(4):
            if (isinstance(decoded, (list, tuple)) and len(decoded) == 1
                    and isinstance(decoded[0], (list, tuple))):
                decoded = decoded[0]
            else:
                break
        if isinstance(decoded, (list, tuple)) and all(isinstance(x, str) for x in decoded):
            return list(decoded)
        return None

    result = decode(candidate)
    if result is not None:
        return result

    # Caso observado: [["tema 1", "tema 2", "tema 3"]
    # Remove APENAS um colchete externo redundante; não extrai palavras
    # de respostas truncadas, nem tenta completar aspas ou conteúdo.
    if candidate.startswith("[[") and candidate.endswith("]"):
        return decode(candidate[1:])
    return None


def normalize_serialized_topics(topics, depth=0):
    """Desempacota listas serializadas sem alterar o texto dos temas."""
    if depth >= 5:
        raise TopicFormatError("Excesso de listas serializadas.")
    result = []
    for topic in topics:
        if not isinstance(topic, str):
            raise TopicFormatError("Tema não textual.")
        decoded = _literal_list(topic)
        if decoded is not None:
            result.extend(normalize_serialized_topics(decoded, depth + 1))
        elif _looks_structured(topic):
            raise TopicFormatError("Lista de temas malformada ou ambígua.")
        else:
            result.append(topic)
    return result


def parse_topics(content):
    """Preserva o fallback textual; não salva listas malformadas como temas."""
    candidate = _unfence(content)
    topics = _literal_list(candidate)
    if topics is None:
        if _looks_structured(candidate):
            raise TopicFormatError("Resposta estruturada malformada ou ambígua.")
        topics = [line.strip("- ").strip() for line in content.splitlines() if line.strip()]
    result = [t.strip() for t in normalize_serialized_topics(topics)]
    if any(not t for t in result):
        raise TopicFormatError("Tema vazio dentro da lista.")
    return result[:3]


def preview_format_repairs(data):
    """Corrige somente casos inequívocos, sem truncar nem modificar temas antigos."""
    corrected = {}
    changed = []
    ambiguous = []
    for name, topics in data.items():
        try:
            if not isinstance(topics, list):
                raise TopicFormatError("Lista esperada.")
            fixed = normalize_serialized_topics(topics)
            if len(fixed) > 3 or any(not t.strip() for t in fixed) or (topics and not fixed):
                raise TopicFormatError("Revisão manual necessária.")
        except TopicFormatError:
            corrected[name] = topics
            ambiguous.append(name)
            continue
        corrected[name] = fixed
        if fixed != topics:
            changed.append(name)
    return corrected, changed, ambiguous


def completed_topic_list(topics):
    if not isinstance(topics, list) or not topics or len(topics) > 3:
        return False
    return all(isinstance(t, str) and t.strip() and not _looks_structured(t)
               for t in topics)


def summarize_table(table_meta: Dict[str, Any]) -> str:
    schema = table_meta.get("schema")
    table_name = table_meta.get("table_name")
    row_count = table_meta.get("row_count")


    cols = table_meta.get("columns", [])
    col_samples = []
    for c in cols:
        col_samples.append({
            "name": c.get("name"),
            "type": c.get("type"),
            "nullable": c.get("nullable"),
            "stats": c.get("stats", {})
        })


    fk_info = []
    for fk in table_meta.get("foreign_keys", []):
        fk_info.append({
            "constrained_columns": fk.get("constrained_columns"),
            "referred_table": f"{fk.get('referred_schema')}.{fk.get('referred_table')}",
            "referred_columns": fk.get("referred_columns")
        })


    summary = {
        "schema": schema,
        "table_name": table_name,
        "row_count": row_count,
        "primary_key": table_meta.get("primary_key"),
        "foreign_keys": fk_info,
        "columns": col_samples,
        "sample_rows": table_meta.get("sample_rows", [])[:3]
    }


    return json.dumps(summary, ensure_ascii=False)


def truncate_value(value, max_len=120):
    if value is None:
        return None
    value_str = str(value)
    if len(value_str) > max_len:
        return value_str[:max_len] + "..."
    return value_str


def summarize_table_compact(table_meta: Dict[str, Any]) -> str:
    """Resumo compacto legado, mantido para experimentos anteriores; não usado no fallback principal."""
    schema = table_meta.get("schema")
    table_name = table_meta.get("table_name")
    row_count = table_meta.get("row_count")


    cols = table_meta.get("columns", [])
    col_samples = []
    for c in cols[:15]:
        stats = c.get("stats", {})
        compact_stats = {}

        if isinstance(stats, dict):
            for key in ["null_count", "distinct_count", "null_percentage", "min", "max", "mean", "avg"]:
                if key in stats:
                    compact_stats[key] = stats[key]

            sample_values = stats.get("sample_values", [])
            if isinstance(sample_values, list):
                compact_stats["sample_values"] = [
                    truncate_value(v, 60) for v in sample_values[:3]
                ]

            frequent_values = stats.get("frequent_values", [])
            if isinstance(frequent_values, list):
                compact_stats["frequent_values"] = frequent_values[:3]

        col_samples.append({
            "name": c.get("name"),
            "type": c.get("type"),
            "nullable": c.get("nullable"),
            "stats": compact_stats
        })


    fk_info = []
    for fk in table_meta.get("foreign_keys", [])[:10]:
        fk_info.append({
            "constrained_columns": fk.get("constrained_columns"),
            "referred_table": f"{fk.get('referred_schema')}.{fk.get('referred_table')}",
            "referred_columns": fk.get("referred_columns")
        })


    compact_sample_rows = []
    for row in table_meta.get("sample_rows", [])[:1]:
        if isinstance(row, dict):
            compact_row = {}
            for k, v in row.items():
                compact_row[k] = truncate_value(v, 80)
            compact_sample_rows.append(compact_row)
        else:
            compact_sample_rows.append(truncate_value(row, 80))


    summary = {
        "schema": schema,
        "table_name": table_name,
        "row_count": row_count,
        "primary_key": table_meta.get("primary_key"),
        "foreign_keys": fk_info,
        "columns": col_samples,
        "sample_rows": compact_sample_rows
    }


    return json.dumps(summary, ensure_ascii=False)

def summarize_table_structural(table_meta: Dict[str, Any]) -> str:
    """Fallback do pipeline: estrutura completa, sem valores ou estatísticas de colunas."""
    summary = {
        "schema": table_meta.get("schema"),
        "table_name": table_meta.get("table_name"),
        "row_count": table_meta.get("row_count"),
        "primary_key": table_meta.get("primary_key"),
        "foreign_keys": [
            {
                "constrained_columns": fk.get("constrained_columns"),
                "referred_table": f"{fk.get('referred_schema')}.{fk.get('referred_table')}",
                "referred_columns": fk.get("referred_columns"),
            }
            for fk in table_meta.get("foreign_keys", [])
        ],
        "columns": [
            {
                "name": col.get("name"),
                "type": col.get("type"),
                "nullable": col.get("nullable"),
            }
            for col in table_meta.get("columns", [])
        ],
    }
    return json.dumps(summary, ensure_ascii=False)


def table_names(metadata):
    if not isinstance(metadata, list) or not metadata:
        raise ValueError("metadata.json deve conter uma lista não vazia.")
    names = [f"{m.get('schema')}.{m.get('table_name')}" for m in metadata]
    if len(set(names)) != len(names):
        raise ValueError("Nomes de tabelas duplicados nos metadados.")
    return set(names)


def read_topics(path, expected):
    if not path.exists():
        return {}
    with path.open("r", encoding="utf-8") as f:
        data = json.load(f)
    if not isinstance(data, dict) or any(
        not isinstance(v, list) for v in data.values()
    ):
        raise ValueError(f"JSON de temas inválido: {path.name}")
    if set(data) - expected:
        raise ValueError(f"{path.name} contém tabelas ausentes dos metadados atuais.")
    return data


def topics_path(output_dir, model, run):
    return output_dir / f"table_topics_{model}_{run}.json"


def state_path(path):
    return path.parent / ".run_state" / path.name


def atomic_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")

    with tmp.open("w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
        f.flush()
        os.fsync(f.fileno())

    for attempt in range(20):
        try:
            os.replace(tmp, path)
            return
        except PermissionError as exc:
            if attempt == 19:
                raise PermissionError(
                    f"Não foi possível atualizar {path.name}. "
                    f"O arquivo temporário foi preservado em {tmp}."
                ) from exc
            time.sleep(min(0.25 * (attempt + 1), 1.0))


def read_run_state(path):
    manifest = state_path(path)
    if not manifest.exists():
        return {}
    with manifest.open("r", encoding="utf-8") as f:
        return json.load(f)


def next_run_order(output_dir, model, expected):
    # Novas runs antes das parciais: uma tabela pendente não bloqueia as demais.
    states = {n: run_status(output_dir, model, n, expected)[0] for n in RUNS}
    return [n for n in RUNS if states[n] == "Não iniciada"] + [
        n for n in RUNS if states[n] not in ("Não iniciada", "Concluída", "Inválida")
    ]


def run_status(output_dir, model, run, expected):
    path = topics_path(output_dir, model, run)
    try:
        data = read_topics(path, expected)
    except (ValueError, OSError) as exc:
        return "Inválida", 0, str(exc)
    done = sum(completed_topic_list(data.get(name)) for name in expected)
    if done == len(expected):
        return "Concluída", done, ""
    if path.exists() and not state_path(path).exists():
        return "Parcial (legado)", done, ""
    if path.exists() or state_path(path).exists():
        try:
            state = read_run_state(path)
        except (ValueError, OSError) as exc:
            return "Inválida", done, str(exc)
        if state.get("status") == "rate_limited":
            return "Pausada (429)", done, ""
        return "Parcial", done, ""
    return "Não iniciada", done, ""


def run_classification(*, metadata_path, output_dir, model_name, api_model,
                       temperature, load_client, suggest_topics,
                       is_token_limit_error, sleep_between_calls=0,
                       rate_limit_cooldown=0.0, max_consecutive_rate_limits=1,
                       full_prompt_char_limit=None):
    raw = metadata_path.read_bytes()
    metadata = json.loads(raw)
    expected = table_names(metadata)
    # CLI opcional, mantida para o Streamlit e para execução manual.
    requested = sys.argv[1] if len(sys.argv) > 1 else "next"
    if len(sys.argv) > 2 or requested not in ("next", *map(str, RUNS)):
        raise ValueError("Run inválida: utilize uma das runs configuradas ou next.")
    if requested == "next":
        candidates = next_run_order(output_dir, model_name, expected)
        if not candidates:
            print("Nenhuma run executável pendente. Verifique se há arquivos inválidos.")
            return 0
        run = candidates[0]
    else:
        run = int(requested)

    path = topics_path(output_dir, model_name, run)
    data = read_topics(path, expected)
    # Uma run completa nunca é sobrescrita ou reaproveitada para outra run.
    if all(completed_topic_list(data.get(name)) for name in expected):
        print(f"{model_name} | Run {run} já concluída. Nenhuma alteração.")
        return 0

    # Impede misturar prompts/metadados diferentes em novos checkpoints.
    signature = {
        "dataset": metadata_path.parent.parent.name,
        "model": model_name,
        "api_model": api_model,
        "run": run,
        "temperature": temperature,
        "max_tokens": CLASSIFICATION_MAX_TOKENS,
        "metadata_sha256": hashlib.sha256(raw).hexdigest(),
        "prompt_sha256": hashlib.sha256(
            (SYSTEM_PROMPT + "\0" + build_prompt("{table_summary}", model_name)).encode("utf-8")
        ).hexdigest(),
    }
    manifest = state_path(path)
    legacy = False
    if manifest.exists():
        with manifest.open("r", encoding="utf-8") as f:
            previous = json.load(f)
        if previous.get("signature") != signature:
            raise ValueError(
                "Metadados ou configuração mudaram desde o início desta run. "
                "Não é seguro continuar no mesmo arquivo."
            )
        legacy = bool(previous.get("legacy_unverified"))
    elif path.exists():
        if os.getenv("ESQUEMAPA_RESUME_LEGACY") != "1":
            raise ValueError(
                "Run parcial anterior à refatoração. Confirme a retomada "
                "de resultados legados no Streamlit antes de prosseguir."
            )
        legacy = True
        print("AVISO: a configuração dos resultados legados não pode ser verificada.")

    # Corrige somente a run solicitada, após verificar sua assinatura.
    # Mantém uma cópia original fora dos arquivos lidos pelos Steps 4/5.
    corrected, changed, ambiguous = preview_format_repairs(data)
    if changed or ambiguous:
        backup = manifest.parent / "backups" / f"{path.stem}.{time.time_ns()}.json"
        atomic_json(backup, data)
        for name in ambiguous:
            # Não inventa temas: mantém a tabela pendente para nova classificação.
            corrected[name] = []
        data = corrected
        atomic_json(path, data)
        print(f"Formato corrigido: {len(changed)}; revisão/reclassificação: {len(ambiguous)}. Backup: {backup}", flush=True)

    state = {"signature": signature, "legacy_unverified": legacy, "status": "running"}
    state["oversized_compact_tables"] = previous.get("oversized_compact_tables", []) if manifest.exists() else []
    state["structural_fallback_tables"] = previous.get("structural_fallback_tables", []) if manifest.exists() else []
    state["fallback_policy"] = "structural_v1"
    state["preflight_structural_tables"] = previous.get("preflight_structural_tables", []) if manifest.exists() else []
    if full_prompt_char_limit is not None:
        state["fallback_policy"] = "structural_v2_preflight"
        state["full_prompt_char_limit"] = full_prompt_char_limit
    atomic_json(manifest, state)
    client = None
    print(f"{model_name} | Run {run} | {path}", flush=True)
    print(f"Progresso anterior: {sum(completed_topic_list(data.get(n)) for n in expected)}/{len(metadata)}", flush=True)
    print(f"PROGRESS_TOTAL:{len(metadata)}", flush=True)
    started = time.perf_counter()
    consecutive_rate_limits = 0
    deferred_rate_limits = []

    for idx, table_meta in enumerate(metadata, 1):
        name = f"{table_meta.get('schema')}.{table_meta.get('table_name')}"
        if completed_topic_list(data.get(name)):
            print(f"[{idx}/{len(metadata)}] {name} já processado, pulando...", flush=True)
        else:
            print(f"[{idx}/{len(metadata)}] Processando {name}...", flush=True)
            if client is None:
                client = load_client()
            try:
                try:
                    full_summary = summarize_table(table_meta)
                    if full_prompt_char_limit is not None:
                        full_chars = len(SYSTEM_PROMPT) + len(build_prompt(full_summary, model_name))
                        if full_chars >= full_prompt_char_limit:
                            print(f"  Prompt completo: {full_chars:,} caracteres; "
                                  f"limite local: {full_prompt_char_limit:,}. "
                                  "Usando estrutura diretamente, sem enviar o prompt completo.", flush=True)
                            if name not in state["preflight_structural_tables"]:
                                state["preflight_structural_tables"].append(name)
                            raise OversizedPromptError("Limite local de caracteres atingido.")
                    topics = suggest_topics(client, full_summary)
                except Exception as e:
                    if not isinstance(e, OversizedPromptError):
                        if is_rate_limit_error(e) or isinstance(e, TopicFormatError) or not is_token_limit_error(e):
                            raise

                    structural = summarize_table_structural(table_meta)
                    print(f"  Limite de tamanho/contexto em {name}. "
                          f"Tentando resumo estrutural, sem estatísticas ou amostras "
                          f"({len(structural):,} caracteres de metadados).", flush=True)
                    if name not in state["structural_fallback_tables"]:
                        state["structural_fallback_tables"].append(name)
                    atomic_json(manifest, state)
                    topics = suggest_topics(client, structural)
                data[name] = topics
                consecutive_rate_limits = 0
                print(f"  OK Temas: {topics}", flush=True)
            except Exception as e:
                if is_rate_limit_error(e):
                    # Não salva falha de API como tema nem perde o checkpoint anterior.
                    consecutive_rate_limits += 1
                    deferred_rate_limits.append(name)
                    wait = max(rate_limit_cooldown, getattr(e, "retry_after", 0.0))
                    if (getattr(e, "pause_provider", False)
                            or consecutive_rate_limits >= max_consecutive_rate_limits
                            or wait > 60.0):
                        state.update(status="rate_limited", pending_table=name,
                                     deferred_rate_limits=deferred_rate_limits)
                        atomic_json(manifest, state)
                        print(f"  PAUSADA (429) em {name}: {e}", flush=True)
                        return 2

                    state.update(status="running", deferred_rate_limits=deferred_rate_limits)
                    atomic_json(manifest, state)
                    print(f"  ADIADA (429) {name}: {e}", flush=True)
                    print(f"  Intervalo de segurança: {wait:.1f}s. "
                          "A tabela será retomada em outra execução. "
                          "O progresso ficará parado durante esse intervalo.", flush=True)
                    if wait:
                        time.sleep(wait)
                    print(f"PROGRESS_CURRENT:{idx}", flush=True)
                    continue
                print(f"  ERRO ao processar {name}: {e}", flush=True)
                data[name] = []
            # Mesmo formato do Mistral original; gravação atômica.
            atomic_json(path, data)
            if sleep_between_calls:
                time.sleep(sleep_between_calls)
        print(f"PROGRESS_CURRENT:{idx}", flush=True)

    pending = sum(not completed_topic_list(data.get(n)) for n in expected)
    state["status"] = "partial" if pending else "complete"
    state["deferred_rate_limits"] = deferred_rate_limits
    atomic_json(manifest, state)
    print(f"Temas salvos em {path}", flush=True)
    print(f"Duração: {time.perf_counter() - started:.2f}s", flush=True)
    if pending:
        print(f"Run parcial: {pending} tabela(s) sem temas. Podem ser retomadas.", flush=True)
        return 1
    print("Run concluída.", flush=True)
    return 0
