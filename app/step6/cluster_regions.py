"""Step 6 opcional: regiões sobre uma grade SOM já treinada."""
import sys
import os
import json
import tempfile
from collections import defaultdict
from pathlib import Path

import numpy as np

ROOT_DIR = Path(__file__).resolve().parents[2]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from app.step5.som_storage import (resolve_dataset, load_trained_state, file_digest,
                                   save_json, save_npz, atomic_write)
from app.step5.map import build_interactive_map_v3
from app.step6.regioes import auto_watershed_regions, describe_regions, plot_regions, export_regions_csv
from app.step6.regioes_hier import auto_hier_regions, compare_regions, plot_comparison
from app.step6.regioes_nomes import name_regions_combined, write_region_report, plot_regions_named


class FrozenSOM:
    """Interface de leitura para o mapa: usa os BMUs efetivamente salvos."""
    def __init__(self, weights, embeddings, winners):
        self.weights = weights
        self.lookup = {}
        for e, w in zip(embeddings, winners):
            key = np.ascontiguousarray(e).tobytes()
            coord = tuple(map(int, w))
            if key in self.lookup and self.lookup[key] != coord:
                raise ValueError("Vetores idênticos com BMUs diferentes.")
            self.lookup[key] = coord

    def get_weights(self):
        return self.weights

    def winner(self, embedding):
        return self.lookup[np.ascontiguousarray(embedding).tobytes()]


def export_regions(meta, arrays, metadata_dict, OUTPUT_DIR, source_hash, k_min=8, k_max=50):
    weights = arrays["weights"]
    embeddings = arrays["embeddings"]
    umatrix = arrays["umatrix"]
    winners = [tuple(map(int, w)) for w in arrays["winners"]]
    themes = meta["themes"]
    occurrences = meta["occurrences"]
    tables_by_theme = {t: set(v) for t, v in meta["tables_by_theme"].items()}
    macrothemes = meta["macrothemes"]
    qe_by_theme = meta["qe_by_theme"]
    clusters = defaultdict(list)
    for theme, neuron in zip(themes, winners):
        clusters[neuron].append(theme)
    if not 2 <= k_min <= k_max or k_min > weights.shape[0] * weights.shape[1]:
        raise ValueError("Faixa K incompatível com a grade. Ajuste a configuração do Step 6.")
    k_max = min(k_max, weights.shape[0] * weights.shape[1])
    # REGIÕES: watershed x clustering hierárquico
    labels_ws, k_ws = auto_watershed_regions(umatrix, embeddings, winners, k_min=k_min, k_max=k_max)
    labels_h, k_h = auto_hier_regions(weights, embeddings, winners, k_min=k_min, k_max=k_max)

    compare_regions(labels_ws, labels_h, embeddings, winners, names=("watershed", "hierarquico"))
    plot_comparison(labels_ws, labels_h, OUTPUT_DIR / "comparacao_regioes.png", ("Watershed", "Hierárquico"))

    # nomes (palavras-chave) e relatório das regiões do hierárquico
    names = name_regions_combined(labels_h, weights, themes, winners, macrothemes)
    write_region_report(labels_h, names, themes, winners, occurrences, macrothemes, qe_by_theme,
                        OUTPUT_DIR / "regioes_hier_relatorio.md",
                        OUTPUT_DIR / "regioes_hier_resumo.csv")
    plot_regions_named(labels_h, names, OUTPUT_DIR / "regioes_hier_nomes.png")

    for nome, lab in (("ws", labels_ws), ("hier", labels_h)):
        print(f"\n##### Regiões: {nome} #####")
        describe_regions(lab, clusters)
        plot_regions(lab, umatrix, OUTPUT_DIR / f"regioes_{nome}.png")
        export_regions_csv(
            lab, themes, winners, occurrences, macrothemes, qe_by_theme,
            OUTPUT_DIR / f"regioes_temas_{nome}.csv", tables_by_theme
        )


    save_npz(OUTPUT_DIR / "region_labels.npz", watershed=labels_ws, hierarchical=labels_h)
    build_interactive_map_v3(
        FrozenSOM(weights, embeddings, winners), themes, embeddings, macrothemes,
        occurrences, tables_by_theme, OUTPUT_DIR / "mapa_interativo_regioes.html",
        umatrix, metadata_dict=metadata_dict,
        regions={"labels": labels_h, "names": names, "title": "Regiões (hierárquico)"}
    )
    save_json(OUTPUT_DIR / "regions_manifest.json", {
        "som_state_sha256": source_hash, "dataset": meta["dataset"],
        "params": meta["params"], "run": meta["run"], "models": meta["models"],
        "k_min": k_min, "k_max": k_max, "k_watershed": int(k_ws), "k_hierarchical": int(k_h)
    })


def main():
    config = json.loads(os.getenv("ESQUEMAPA_REGIONS_CONFIG", "{}"))
    k_min = int(config.get("k_min", 8))
    k_max = int(config.get("k_max", 50))
    data_dir = resolve_dataset()
    som_dir = data_dir / "step5_output"
    source_path = som_dir / "som_state.npz"
    source_hash = file_digest(source_path)
    meta, arrays = load_trained_state(som_dir)
    if meta["dataset"] != data_dir.name:
        raise ValueError("O SOM salvo pertence a outro dataset.")
    metadata_path = data_dir / "step2_output" / "metadata.json"
    if file_digest(metadata_path) != meta["metadata_sha256"]:
        raise ValueError("Os metadados mudaram desde o treinamento. Treine novamente antes do Step 6.")
    # Mantém o mesmo formato de metadata_dict empregado no SOM original.
    with metadata_path.open(encoding="utf-8") as f:
        raw = json.load(f)
    metadata_dict = ({item.get("table_name", item.get("name", "unknown")): item for item in raw}
                     if isinstance(raw, list) else raw)
    final_dir = data_dir / "step6_output"
    final_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".regions_stage_", dir=final_dir) as stage:
        output_dir = Path(stage)
        export_regions(meta, arrays, metadata_dict, output_dir, source_hash, k_min, k_max)
        if file_digest(source_path) != source_hash or file_digest(metadata_path) != meta["metadata_sha256"]:
            raise ValueError("O SOM ou os metadados mudaram durante o agrupamento.")
        for path in sorted(output_dir.iterdir(), key=lambda p: p.name == "regions_manifest.json"):
            if path.is_file():
                atomic_write(final_dir / path.name, lambda f, p=path: f.write(p.read_bytes()))
    print("Regiões concluídas. O SOM original não foi alterado.", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
