"""Entrada, persistência e configuração do SOM. Sem treinamento."""
import hashlib
import json
import os
import re
import tempfile
import time
from pathlib import Path

import numpy as np
from dotenv import dotenv_values

ROOT_DIR = Path(__file__).resolve().parents[2]
MODELS = ("OPENAI", "DEEPSEEK", "MISTRAL")
RUNS = (1, 2, 3)
SEED = 42
EMBEDDING_MODEL = "text-embedding-3-large"
PARAM_KEYS = ("x", "y", "sigma", "learning_rate", "iterations")
# Grade efetivamente ativa no SOM.py original; editável no Streamlit.
DEFAULT_GRID = {"x": [10], "y": [10], "sigma": [2.0],
                "learning_rate": [0.25], "iterations": [10000]}
DEFAULT_PARAMS = {k: v[0] for k, v in DEFAULT_GRID.items()}


def resolve_dataset():
    dataset = os.getenv("ESQUEMAPA_DATASET") or dotenv_values(ROOT_DIR / ".env").get("ESQUEMAPA_DATASET")
    if not dataset or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]*", dataset):
        raise ValueError("Selecione um dataset válido no Streamlit.")
    return ROOT_DIR / "data" / dataset


def read_json(path):
    with Path(path).open(encoding="utf-8") as f:
        return json.load(f)


def canonical_bytes(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")


def digest(value):
    return hashlib.sha256(canonical_bytes(value)).hexdigest()


def file_digest(path):
    h = hashlib.sha256()
    with Path(path).open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def array_digest(array):
    a = np.ascontiguousarray(array)
    h = hashlib.sha256(canonical_bytes([list(a.shape), str(a.dtype)]))
    h.update(memoryview(a).cast("B"))
    return h.hexdigest()


def atomic_write(path, writer):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix="." + path.name + ".", suffix=".tmp", dir=path.parent)
    with os.fdopen(fd, "wb") as f:
        writer(f)
        f.flush()
        os.fsync(f.fileno())
    for attempt in range(20):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            if attempt == 19:
                raise PermissionError(f"Não foi possível substituir {path}; temporário preservado: {tmp}")
            time.sleep(min(0.25 * (attempt + 1), 1.0))


def save_json(path, value):
    atomic_write(path, lambda f: f.write(json.dumps(value, ensure_ascii=False, indent=2).encode("utf-8")))


def save_npy(path, value):
    atomic_write(path, lambda f: np.save(f, value, allow_pickle=False))


def save_npz(path, **arrays):
    atomic_write(path, lambda f: np.savez_compressed(f, **arrays))


def validate_selection(data_dir, models, run):
    from app.step3.llm_common import table_names
    if not models or len(set(models)) != len(models) or any(m not in MODELS for m in models):
        raise ValueError("Selecione pelo menos um dos três modelos principais, sem duplicatas.")
    if run not in RUNS:
        raise ValueError("Run inválida.")
    metadata_path = data_dir / "step2_output" / "metadata.json"
    expected = table_names(read_json(metadata_path))
    sources = []
    for model in models:
        path = data_dir / "step3_output" / f"table_topics_{model}_{run}.json"
        if not path.is_file():
            raise ValueError(f"{model} · Run {run}: arquivo de temas não encontrado.")
        data = read_json(path)
        if not isinstance(data, dict):
            raise ValueError(f"{path.name}: esperado um objeto JSON com tabelas e temas.")
        # Apenas diagnóstico de cobertura: não remove nem altera temas.
        covered = sum(
            isinstance(data.get(name), list)
            and any(isinstance(t, str) and t.strip() for t in data[name])
            for name in expected
        )
        sources.append({"model": model, "run": run, "file": path.name,
                        "sha256": file_digest(path),
                        "tables_with_topics": covered,
                        "expected_tables": len(expected)})
    # O próprio SOM mantém a verificação de pelo menos dois temas distintos.
    return sources


def parse_grid_values(text):
    """Aceita listas separadas por vírgula, ponto e vírgula ou espaço/linha."""
    tokens = re.split(r"[,;\s]+", text.strip())
    if not tokens or not tokens[0]:
        raise ValueError("Informe pelo menos um valor para cada hiperparâmetro.")
    return [float(token) for token in tokens]


def validate_params(params):
    out = {}
    for key in PARAM_KEYS:
        v = params[key]
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not np.isfinite(v) or v <= 0:
            raise ValueError(f"Valor inválido para {key}: {v!r}")
        if key in ("x", "y", "iterations"):
            if int(v) != v:
                raise ValueError(f"{key} precisa ser inteiro.")
            v = int(v)
        else:
            v = float(v)
        out[key] = v
    if out["x"] * out["y"] < 2:
        raise ValueError("O erro topográfico exige pelo menos dois neurônios.")
    return out


def validate_grid(grid):
    out = {}
    for key in PARAM_KEYS:
        values = grid[key]
        if not isinstance(values, list) or not values:
            raise ValueError(f"Grade vazia para {key}.")
        vals = []
        for v in values:
            p = dict(DEFAULT_PARAMS)
            p[key] = v
            # x=1 ou y=1 é válido isoladamente.
            vals.append(validate_params(p)[key])
        if len(set(vals)) != len(vals):
            raise ValueError(f"Valores repetidos em {key}.")
        out[key] = vals
    if min(out["x"]) * min(out["y"]) < 2:
        raise ValueError("A grade inclui um mapa de apenas um neurônio.")
    return out


def embedding_identity(themes):
    return {"model": EMBEDDING_MODEL, "themes": list(themes)}


def load_embedding_cache(path, identity):
    meta_path = path.with_suffix(".meta.json")
    try:
        meta = read_json(meta_path)
        if meta.get("identity") != identity:
            return None
        a = np.load(path, allow_pickle=False)
        if a.ndim != 2 or a.shape[0] != len(identity["themes"]) or a.shape[1] == 0:
            return None
        if not np.isfinite(a).all() or meta.get("array_sha256") != array_digest(a):
            return None
        return a
    except (OSError, ValueError, TypeError, AttributeError):
        return None


def save_embedding_cache(path, identity, array):
    save_npy(path, array)
    save_json(path.with_suffix(".meta.json"), {"identity": identity, "array_sha256": array_digest(array)})


def load_trained_state(output_dir):
    path = output_dir / "som_state.npz"
    with np.load(path, allow_pickle=False) as f:
        meta = json.loads(str(f["manifest"].item()))
        arrays = {key: f[key] for key in ("weights", "embeddings", "winners", "umatrix")}
    if meta.get("version") != 1:
        raise ValueError("Versão desconhecida do estado do SOM.")
    for key, a in arrays.items():
        if array_digest(a) != meta["array_hashes"][key]:
            raise ValueError(f"Estado corrompido: {key}.")
    w, e, win, u = (arrays[k] for k in ("weights", "embeddings", "winners", "umatrix"))
    if w.ndim != 3 or e.ndim != 2 or w.shape[2] != e.shape[1] or u.shape != w.shape[:2]:
        raise ValueError("Dimensões incompatíveis no estado do SOM.")
    if win.shape != (len(meta["themes"]), 2) or len(e) != len(win):
        raise ValueError("Temas e BMUs incompatíveis.")
    if np.any(win < 0) or np.any(win[:, 0] >= w.shape[0]) or np.any(win[:, 1] >= w.shape[1]):
        raise ValueError("BMU fora da grade.")
    return meta, arrays
