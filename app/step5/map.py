from collections import defaultdict, Counter
import json

from matplotlib import cm
try:
    from matplotlib import colormaps
except ImportError:
    colormaps = None
import numpy as np


# Paletas das regiões (tons do Tailwind: 300 = claro, 400 = médio, 500 = forte).
_TW = {
    "sky": ("#7dd3fc", "#38bdf8", "#0ea5e9"), "orange": ("#fdba74", "#fb923c", "#f97316"),
    "emerald": ("#6ee7b7", "#34d399", "#10b981"), "violet": ("#c4b5fd", "#a78bfa", "#8b5cf6"),
    "rose": ("#fda4af", "#fb7185", "#f43f5e"), "amber": ("#fcd34d", "#fbbf24", "#f59e0b"),
    "indigo": ("#a5b4fc", "#818cf8", "#6366f1"), "lime": ("#bef264", "#a3e635", "#84cc16"),
    "fuchsia": ("#f0abfc", "#e879f9", "#d946ef"), "teal": ("#5eead4", "#2dd4bf", "#14b8a6"),
    "red": ("#fca5a5", "#f87171", "#ef4444"), "blue": ("#93c5fd", "#60a5fa", "#3b82f6"),
    "pink": ("#f9a8d4", "#f472b6", "#ec4899"), "cyan": ("#67e8f9", "#22d3ee", "#06b6d4"),
    "purple": ("#d8b4fe", "#c084fc", "#a855f7"), "green": ("#86efac", "#4ade80", "#22c55e"),
}
_TW_ORDER = ["sky", "orange", "emerald", "violet", "rose", "amber", "indigo", "lime",
             "fuchsia", "teal", "red", "blue", "pink", "cyan", "purple", "green"]
_PALETTES = {                      # ordem de uso dos tons: (médio, forte, claro) etc.
    "vivo":   (1, 2, 0),
    "pastel": (0, 1, 2),
    "forte":  (2, 1, 0),
}


def _region_palette(labels, palette="vivo"):
    """Cores das regiões no mapa: paleta curada (Tailwind) e regiões vizinhas sempre bem diferentes.
    palette: "vivo" (padrão), "pastel" ou "forte". Devolve uma lista de '#rrggbb', uma por região."""
    from app.step6.regioes import hex_neighbors
    labels = np.asarray(labels)
    x_dim, y_dim = labels.shape
    k = int(labels.max()) + 1

    hexes = [_TW[name][tone] for tone in _PALETTES.get(palette, _PALETTES["vivo"]) for name in _TW_ORDER]
    rgb = [tuple(int(h[i:i + 2], 16) / 255 for i in (1, 3, 5)) for h in hexes]

    def dist(a, b):                # "redmean": distância de cor mais próxima da percepção
        rm = (a[0] + b[0]) / 2
        return ((2 + rm) * (a[0] - b[0]) ** 2 + 4 * (a[1] - b[1]) ** 2 + (3 - rm) * (a[2] - b[2]) ** 2) ** 0.5

    neighbors = {r: set() for r in range(k)}
    for x in range(x_dim):
        for y in range(y_dim):
            for n in hex_neighbors(x, y, x_dim, y_dim):
                a, b = int(labels[x, y]), int(labels[n])
                if a != b:
                    neighbors[a].add(b)

    sizes = {r: int((labels == r).sum()) for r in range(k)}
    assigned, used = {}, set()
    for r in sorted(range(k), key=lambda r: (-sizes[r], r)):
        near = [rgb[assigned[n]] for n in neighbors[r] if n in assigned]
        limit = min(len(rgb), -(-k // len(_TW_ORDER)) * len(_TW_ORDER))   # só os tons necessários: visual coerente
        pool = [i for i in range(limit) if i not in used] or list(range(len(rgb)))
        best, best_score = pool[0], -1.0
        for i in pool:
            score = min((dist(rgb[i], c) for c in near), default=9.0)
            if score > best_score + 1e-9:
                best, best_score = i, score
        assigned[r] = best
        used.add(best)
    return [hexes[assigned[r]] for r in range(k)]


def build_interactive_map_v3(som, themes, embeddings, macrothemes, occurrences, tables_by_theme, out_path, umatrix, metadata_dict=None, regions=None):
    """
    Gera um HTML interativo com D3.js para explorar o SOM.
    Inclui U-Matrix, Macrotemas, Temas e Tabelas de Origem.

    regions (opcional): visualização de agrupamentos (regiões do clustering hierárquico):
        {"labels": labels_h, "names": names, "title": "Regiões (hierárquico)", "palette": "vivo"}
    `labels` é a matriz (x_dim, y_dim) de auto_hier_regions e `names` o dict {região: nome}
    de name_regions_combined. `palette` é opcional: "vivo" (padrão), "pastel" ou "forte".
    Sem `regions`, o mapa fica como antes.
    """
    weights = som.get_weights()
    x_dim, y_dim = weights.shape[0], weights.shape[1]
    
    neuron_data = defaultdict(list)
    theme_to_macro = {}
    for m in macrothemes:
        for t in m["subtemas"]:
            theme_to_macro[t] = m

    for i, t in enumerate(themes):
        w = som.winner(embeddings[i])
        neuron_data[w].append({
            "theme": t,
            "freq": int(occurrences[t]),
            "tables": sorted(list(tables_by_theme.get(t, [])))
        })

    # Preparar dados para o D3
    grid_data = []
    colors = ["#01696f","#EF553B","#AB63FA","#FFA15A","#19D3F3","#FF6692","#B6E880","#FF97FF","#FECB52","#636EFA","#7FDBFF","#2ECC40","#FFDC00","#FF851B","#85144b","#3D9970","#a29bfe","#fd79a8","#00b894","#e17055"]
    macro_to_color = {m["macrotema"]: colors[i % len(colors)] for i, m in enumerate(macrothemes)}
    # Associação direta tabela -> tema. O tema é a classificação específica da
    # tabela; o macrotema agregado do neurônio não deve ser usado neste detalhe.
    table_to_theme = {}
    table_to_themes = {}
    for m in macrothemes:
        macro_name = m.get("macrotema")
        for theme_name in (m.get("subtemas") or []):
            for table_name in (tables_by_theme.get(theme_name, []) or []):
                clean_table = table_name.split(".")[-1] if isinstance(table_name, str) else table_name
                # Mantém o mapa original para não alterar comportamentos existentes.
                table_to_theme.setdefault(clean_table, theme_name)
                # Novo mapa: todas as classificações semânticas da tabela.
                table_to_themes.setdefault(clean_table, [])
                entry = {"theme": theme_name, "macro": macro_name}
                if entry not in table_to_themes[clean_table]:
                    table_to_themes[clean_table].append(entry)

    # Agrupamentos: rótulo, nome e cor de cada região
    region_labels = None
    regions_payload = None
    if regions is not None:
        region_labels = np.asarray(regions["labels"])
        region_names = regions.get("names") or {}
        k_regions = int(region_labels.max()) + 1
        region_cols = _region_palette(region_labels, regions.get("palette", "vivo"))
        themes_per_region = Counter()
        for (nx_, ny_), lst in neuron_data.items():
            themes_per_region[int(region_labels[nx_, ny_])] += len(lst)
        regions_payload = {
            "title": f"{regions.get('title', 'Regiões')} · K={k_regions}",
            "items": [
                {"id": r, "name": region_names.get(r, f"Região {r}"), "color": region_cols[r],
                 "cells": int((region_labels == r).sum()), "themes": int(themes_per_region[r])}
                for r in range(k_regions)
            ],
        }

    for x in range(x_dim):
        for y in range(y_dim):
            themes_in_neuron = neuron_data.get((x, y), [])
            themes_in_neuron.sort(key=lambda x: x["freq"], reverse=True)
            
            macro = None
            if themes_in_neuron:
                rep_theme = themes_in_neuron[0]["theme"]
                macro = theme_to_macro.get(rep_theme)
            
            color = macro_to_color.get(macro["macrotema"], "#333") if macro else "#1a1a1a"
            
            grid_data.append({
                "id": f"{x}_{y}",
                "x": x,
                "y": y,
                "u_val": float(umatrix[x, y]),
                "color": color,
                "count": len(themes_in_neuron),
                "themes": themes_in_neuron,
                "macro": macro['macrotema'] if macro else None,
                "region": int(region_labels[x, y]) if region_labels is not None else None
            })

    data_json = json.dumps(grid_data, ensure_ascii=False)
    macros_ordered = sorted(macrothemes, key=lambda x: x["frequencia_total"], reverse=True)
    macros_json = json.dumps([m['macrotema'] for m in macros_ordered[:20]], ensure_ascii=False)
    macros_info_json = json.dumps(
        [{"name": m["macrotema"], "neuron": m.get("neuron"),
          "freq": m.get("frequencia_total"), "n": m.get("num_subtemas")}
         for m in macros_ordered[:20]], ensure_ascii=False)
    metadata_json = json.dumps(metadata_dict or {}, ensure_ascii=False, default=str)
    table_theme_json = json.dumps(table_to_theme, ensure_ascii=False)
    table_themes_json = json.dumps(table_to_themes, ensure_ascii=False)
    regions_json = json.dumps(regions_payload, ensure_ascii=False)

    # Preparar dados de U-Matrix normalizada para colormap inferno
    umatrix_min = float(np.min(umatrix))
    umatrix_max = float(np.max(umatrix))
    umatrix_range = umatrix_max - umatrix_min if umatrix_max > umatrix_min else 1.0
    
    # Criar mapa de cores inferno normalizado
    cmap_inferno = colormaps.get_cmap('inferno') if colormaps is not None else cm.get_cmap('inferno')
    umatrix_colors = {}
    for x in range(x_dim):
        for y in range(y_dim):
            normalized_val = (float(umatrix[x, y]) - umatrix_min) / umatrix_range
            rgba = cmap_inferno(normalized_val)
            hex_color = '#{:02x}{:02x}{:02x}'.format(int(rgba[0]*255), int(rgba[1]*255), int(rgba[2]*255))
            umatrix_colors[f"{x}_{y}"] = hex_color
    
    umatrix_colors_json = json.dumps(umatrix_colors, ensure_ascii=False)

    html = f"""<!DOCTYPE html>
<html lang="pt-BR" data-theme="dark">
<head>
    <meta charset="UTF-8">
    <title>Mapa Hexbin — Temas do SOM</title>
    <script src="https://cdn.jsdelivr.net/npm/d3@7"></script>
    <style>
        :root {{
            --bg: #121212; --surface: #1e1e1e; --text: #e0e0e0; --text-muted: #a0a0a0;
            --primary: #ff9f43; --border: #333; --sidebar-bg: #181818;
            --accent: #ff9f43;
        }}
        [data-theme="light"] {{
            --bg: #f5f5f5; --surface: #ffffff; --text: #222222; --text-muted: #666666;
            --primary: #e67e22; --border: #ddd; --sidebar-bg: #fdfdfd;
            --accent: #ff9f43;
        }}
        body {{ margin: 0; font-family: 'Inter', sans-serif; background: var(--bg); color: var(--text); overflow-x: hidden; overflow-y: auto; }}
        #app {{ width: 100%; height: 100vh; display: flex; flex-direction: column; }}
        
        header {{ display: flex; justify-content: space-between; align-items: flex-start; padding: 30px 20px; background: var(--surface); border-bottom: 1px solid var(--border); flex-shrink: 0; }}
        .title-area h1 {{ margin: 0; font-size: 1.3rem; font-weight: 700; }}
        .title-area p {{ margin: 3px 0 0; color: var(--text-muted); font-size: 0.85rem; }}
        
        .controls-top {{ display: flex; align-items: center; gap: 20px; padding: 12px 20px; background: var(--surface); border-bottom: 1px solid var(--border); flex-shrink: 0; }}
        .control-group {{ display: flex; align-items: center; gap: 10px; font-size: 0.8rem; }}
        input[type="text"] {{ background: var(--bg); border: 1px solid var(--border); color: var(--text); padding: 5px 12px; border-radius: 20px; outline: none; width: 180px; font-size: 0.8rem; }}
        
        .main-content {{ display: flex; flex: 1; overflow: hidden; position: relative; }}
        
        #viz-container {{ flex: 1; background: var(--bg); position: relative; overflow: hidden; }}
        svg {{ width: 100%; height: 100%; cursor: default; }}
        
        #sidebar {{
            width: 320px; background: var(--sidebar-bg); border-left: 1px solid var(--border);
            display: flex; flex-direction: column; transition: transform 0.3s ease;
            position: relative; z-index: 100; flex-shrink: 0;
        }}
        .sidebar-header {{ padding: 20px; border-bottom: 1px solid var(--border); }}
        .sidebar-header h2 {{ margin: 0; font-size: 1.1rem; color: var(--primary); }}
        .sidebar-empty {{ display: flex; align-items: center; justify-content: center; height: 100%; color: var(--text-muted); text-align: center; padding: 20px; font-style: italic; }}
        .theme-list-item {{ margin-bottom: 8px; padding-bottom: 8px; border-bottom: 1px solid var(--border); }}
        .macro-item {{ display: flex; align-items: center; gap: 10px; padding: 8px 10px; border-radius: 6px; cursor: pointer; font-size: 0.85rem; }}
        .macro-rank {{ width: 18px; text-align: right; font-size: 0.75rem; color: var(--text-muted); flex-shrink: 0; }}
        .macro-rank.top {{ color: var(--primary); font-weight: bold; }}
        .macro-main {{ flex: 1; min-width: 0; }}
        .macro-bar {{ height: 3px; margin-top: 4px; border-radius: 2px; background: rgba(128,128,128,0.25); }}
        .macro-bar div {{ height: 100%; border-radius: 2px; background: var(--primary); }}
        .macro-item:hover {{ background: var(--border); }}
        .macro-item .macro-count {{ color: var(--text-muted); font-size: 0.75rem; white-space: nowrap; }}
        /* abas Macrotemas | Grupos (lateral e legenda de baixo) */
        .sb-tabs {{ display: flex; gap: 4px; padding: 12px 12px 0; }}
        .sb-tab {{ flex: 1; text-align: center; padding: 6px 8px; font-size: 0.78rem; font-weight: 600; color: var(--text-muted); background: transparent; border: 1px solid var(--border); border-radius: 6px; cursor: pointer; font-family: inherit; }}
        .sb-tab:hover {{ border-color: var(--primary); color: var(--text); }}
        .sb-tab.active {{ background: var(--primary); color: #000; border-color: var(--primary); }}
        .sb-hint {{ padding: 8px 20px 0; font-size: 0.72rem; color: var(--text-muted); }}
        .grp-item {{ display: flex; align-items: center; gap: 10px; padding: 7px 10px; border-radius: 6px; cursor: pointer; font-size: 0.85rem; border: 1px solid transparent; }}
        .grp-item:hover {{ background: var(--border); }}
        .grp-item.active {{ border-color: var(--primary); }}
        .grp-swatch {{ width: 26px; height: 26px; border-radius: 7px; flex-shrink: 0; display: flex; align-items: center; justify-content: center; font-size: 0.74rem; font-weight: 700; color: #fff; text-shadow: 0 1px 2px rgba(0,0,0,0.65); }}
        .sb-section {{ font-weight: bold; margin: 14px 0 8px; border-bottom: 1px solid var(--border); padding-bottom: 5px; font-size: 0.85rem; }}
        .rd-title {{ display: flex; align-items: center; gap: 10px; margin-top: 2px; }}
        .rd-title h2 {{ flex: 1; font-size: 1rem; line-height: 1.3; word-break: break-word; }}
        .rd-tables {{ display: flex; flex-wrap: wrap; gap: 4px; }}
        .grp-name {{ flex: 1; min-width: 0; line-height: 1.3; word-break: break-word; }}
        .grp-item .macro-count {{ color: var(--text-muted); font-size: 0.72rem; white-space: nowrap; }}
        .sidebar-back {{ font-size: 0.75rem; color: var(--primary); cursor: pointer; margin-bottom: 6px; }}
        .sidebar-back:hover {{ text-decoration: underline; }}
        .theme-list-item:last-child {{ border-bottom: none; }}
        .theme-freq {{ color: var(--primary); font-weight: bold; font-size: 0.75rem; }}

        .hexagon {{ stroke: var(--bg); stroke-width: 0.5px; transition: filter 0.2s; cursor: pointer; pointer-events: all; }}
        .hexagon:hover {{ filter: brightness(5); }}
        .hexagon.highlight {{ filter: brightness(5); }}
        .hexagon.dimmed {{ opacity: 0.1; }}
        .groups-on .hexagon.highlight {{ filter: none; }}
        .groups-on .hexagon:hover {{ filter: brightness(1.4); }}
        .hexagon.empty {{ stroke: var(--border); stroke-dasharray: 2,2; pointer-events: none; }}
        .hexagon.selected {{ filter: brightness(50) !important; stroke: var(--primary) !important; stroke-width: 2px !important; }}

        .axis-label {{ font-size: 10px; fill: var(--text-muted); pointer-events: none; }}
        .grid-line {{ stroke: var(--border); stroke-dasharray: 2,2; stroke-width: 0.5; pointer-events: none; }}
        
        #tooltip {{
            position: fixed; pointer-events: none; background: rgba(0,0,0,0.95);
            border: 1px solid #555; padding: 12px; border-radius: 8px; font-size: 0.8rem;
            display: none; box-shadow: 0 8px 20px rgba(0,0,0,0.7); z-index: 2000; color: #fff;
            max-height: 400px; overflow-y: auto; max-width: 300px;
        }}
        
        .t-macro {{ color: var(--primary); font-weight: bold; display: block; margin-bottom: 5px; border-bottom: 1px solid #444; padding-bottom: 4px; }}
        
        #legend {{ display: flex; flex-wrap: wrap; gap: 8px; padding: 12px 20px; background: var(--surface); border-top: 1px solid var(--border); justify-content: flex-start; overflow: visible; flex-shrink: 0; }}
        .legend-item {{ display: flex; align-items: center; gap: 6px; font-size: 0.7rem; color: var(--text-muted); background: var(--bg); padding: 5px 10px; border-radius: 20px; border: 1px solid var(--border); cursor: pointer; transition: all 0.2s; white-space: nowrap; }}
        .legend-item:hover {{ border-color: var(--primary); color: var(--text); }}
        .legend-item.active {{ background: var(--primary); color: #000; border-color: var(--primary); }}
        .legend-dot {{ width: 7px; height: 7px; border-radius: 50%; flex-shrink: 0; }}
        .legend-section-title {{ width: 100%; font-size: 0.7rem; font-weight: 600; color: var(--text-muted); padding: 5px 0; text-transform: uppercase; letter-spacing: 0.5px; }}
        
        .stats-panel {{ position: static; background: var(--surface); border: 1px solid var(--border); padding: 10px; border-radius: 8px; font-size: 0.75rem; z-index: 10; pointer-events: none; }}
        .stat-item {{ margin-bottom: 4px; }}
        .stat-value {{ font-weight: bold; color: var(--primary); }}
        .export-btn {{ background: var(--primary); color: #000; border: none; padding: 6px 12px; border-radius: 4px; cursor: pointer; font-weight: bold; font-size: 0.75rem; margin-left: auto; }}
        .export-btn:hover {{ opacity: 0.9; }}
        .sidebar-search {{ padding: 10px 20px; border-bottom: 1px solid var(--border); }}
        .sidebar-search input {{ width: 100%; box-sizing: border-box; }}
        
        /* RESTAURAÇÃO DAS TAGS DE TABELA ORIGINAIS COM ESTADO SALVO */
        .table-tag {{ 
            display: inline-block; background: var(--border); color: var(--text-muted); 
            font-size: 0.65rem; padding: 2px 6px; border-radius: 4px; margin: 2px; 
            cursor: pointer; transition: all 0.2s; 
        }}
        .table-tag:hover {{ background: var(--primary); color: #000; }}
        .table-tag.saved {{ background: rgba(46, 204, 113, 0.2); color: #2ecc71; border: 1px solid #2ecc71; }}
        .table-tag.saved:hover {{ background: #2ecc71; color: #000; }}
        
        /* ===== BUSCA POR TABELA ===== */
        .table-search-group {{ position: relative; }}
        #search-table {{ width: 230px; }}
        .clear-table-btn {{ background: none; border: none; color: var(--text-muted); font-size: 1.2rem; cursor: pointer; padding: 0 4px; line-height: 1; }}
        .clear-table-btn:hover {{ color: var(--primary); }}
        .table-status {{ color: var(--text-muted); font-size: 0.72rem; white-space: nowrap; }}
        #table-results {{
            display: none; position: absolute; top: calc(100% + 8px); left: 0; width: 420px;
            max-height: 340px; overflow-y: auto; background: var(--surface);
            border: 1px solid var(--border); border-radius: 8px; z-index: 1500;
            box-shadow: 0 10px 30px rgba(0,0,0,0.6);
        }}
        .table-result {{ display: flex; justify-content: space-between; gap: 12px; padding: 7px 12px; cursor: pointer; font-size: 0.78rem; border-bottom: 1px solid var(--border); }}
        .table-result:last-child {{ border-bottom: none; }}
        .table-result.active, .table-result:hover {{ background: rgba(255,159,67,0.15); }}
        .table-result .tr-name {{ word-break: break-all; }}
        .table-result .tr-count {{ color: var(--text-muted); font-size: 0.68rem; white-space: nowrap; }}
        .table-result-empty, .table-result-more {{ padding: 8px 12px; font-size: 0.72rem; color: var(--text-muted); font-style: italic; }}
        /* tag da tabela + botão "olho" (mostra onde a tabela aparece no mapa) */
        .table-chip {{ display: inline-flex; align-items: stretch; margin: 2px; }}
        .table-chip .table-tag {{ margin: 0; border-top-right-radius: 0; border-bottom-right-radius: 0; }}
        .table-eye {{
            display: inline-flex; align-items: center; justify-content: center;
            background: var(--border); color: var(--text-muted); border: none;
            border-left: 1px solid var(--bg); border-radius: 0 4px 4px 0;
            padding: 0 5px; cursor: pointer; transition: all 0.2s;
        }}
        .table-eye svg {{ width: 12px; height: 12px; }}
        .table-eye:hover, .table-eye.active {{ background: #19d3f3; color: #000; }}
        /* camada de bolinhas: onde a tabela buscada/selecionada aparece (independente dos filtros) */
        .table-dots {{ pointer-events: none; }}
        .table-dot-halo {{ fill: #19d3f3; opacity: 0.4; transform-box: fill-box; transform-origin: center; animation: tableDotPulse 1.8s ease-in-out infinite; }}
        .table-dot-core {{ fill: #eafdff; stroke: #19d3f3; stroke-width: 1.5px; filter: drop-shadow(0 0 4px #19d3f3); }}
        @keyframes tableDotPulse {{ 0%, 100% {{ transform: scale(0.8); opacity: 0.55; }} 50% {{ transform: scale(1.6); opacity: 0.08; }} }}
        @media (prefers-reduced-motion: reduce) {{ .table-dot-halo {{ animation: none; }} }}

        /* ===== AGRUPAMENTOS: switch no canto do mapa + legenda embaixo ===== */
        .float-stack {{ position: absolute; top: 10px; right: 10px; z-index: 10; display: flex; flex-direction: column; align-items: flex-end; gap: 8px; pointer-events: none; }}
        .view-panel {{ pointer-events: auto; min-width: 190px; background: var(--surface); border: 1px solid var(--border); border-radius: 10px; padding: 10px 14px; box-shadow: 0 6px 20px rgba(0,0,0,0.35); }}
        .vp-row {{ display: flex; align-items: center; justify-content: space-between; gap: 16px; font-size: 0.78rem; padding: 3px 0; }}
        .vp-main {{ font-weight: 700; font-size: 0.82rem; }}
        #group-options {{ margin-top: 6px; padding-top: 6px; border-top: 1px solid var(--border); }}
        #group-options.hidden {{ display: none; }}
        .vp-note {{ margin-top: 6px; font-size: 0.66rem; color: var(--text-muted); }}
        .switch {{ position: relative; display: inline-block; width: 34px; height: 19px; flex-shrink: 0; }}
        .switch input {{ opacity: 0; width: 0; height: 0; position: absolute; }}
        .switch .slider {{ position: absolute; top: 0; left: 0; right: 0; bottom: 0; background: var(--border); border-radius: 19px; cursor: pointer; transition: background 0.2s; }}
        .switch .slider::before {{ content: ''; position: absolute; width: 15px; height: 15px; left: 2px; top: 2px; background: #fff; border-radius: 50%; transition: transform 0.2s; }}
        .switch input:checked + .slider {{ background: var(--primary); }}
        .switch input:checked + .slider::before {{ transform: translateX(15px); }}
        .switch input:focus-visible + .slider {{ outline: 2px solid var(--primary); outline-offset: 2px; }}

        .region-border-halo, .region-border {{ fill: none; pointer-events: none; stroke-linecap: round; stroke-linejoin: round; }}
        .region-border-halo {{ stroke: rgba(0,0,0,0.5); stroke-width: 4.4px; }}
        .region-border {{ stroke: #fff; stroke-opacity: 0.92; stroke-width: 1.8px; }}
        .region-label {{ pointer-events: none; fill: #fff; stroke: rgba(0,0,0,0.85); stroke-width: 3px; paint-order: stroke; font-weight: 700; text-anchor: middle; dominant-baseline: central; }}


        /* ===== MODAL OVERLAY ===== */
        #modal-overlay {{
            display: none; position: fixed; top: 0; left: 0; width: 100%; height: 100%;
            background: rgba(0,0,0,0.72); z-index: 3000;
            align-items: center; justify-content: center; padding: 20px;
        }}
        #modal-overlay.active {{ display: flex; }}
        .modal-content {{
            background: var(--surface); border: 1px solid var(--border); border-radius: 12px;
            max-width: 1100px; width: 95%; max-height: 88vh; overflow: hidden;
            padding: 0; box-shadow: 0 20px 60px rgba(0,0,0,0.9);
            display: flex; flex-direction: column;
            transition: transform 0.25s, filter 0.25s;
            position: relative;
        }}

        /* Breadcrumb navbar */
        .modal-breadcrumb {{
            display: flex; align-items: center; gap: 0; padding: 7px 18px;
            background: rgba(0,0,0,0.3); border-bottom: 1px solid var(--border);
            font-size: 0.72rem; overflow-x: auto; flex-shrink: 0; flex-wrap: nowrap;
            scrollbar-width: none;
        }}
        .modal-breadcrumb::-webkit-scrollbar {{ display: none; }}
        .bc-item {{
            display: flex; align-items: center; gap: 4px; white-space: nowrap;
        }}
        .bc-name {{
            color: var(--text-muted); cursor: pointer; padding: 2px 5px; border-radius: 3px;
            transition: color 0.15s, background 0.15s;
        }}
        .bc-name:hover {{ color: var(--primary); background: rgba(255,159,67,0.1); }}
        .bc-name.current {{ color: var(--primary); font-weight: 700; cursor: default; }}
        .bc-name.current:hover {{ background: none; }}
        .bc-sep {{ color: var(--border); margin: 0 1px; }}

        .modal-header {{
            display: flex; justify-content: space-between; align-items: center;
            margin-bottom: 0; border-bottom: 1px solid var(--border); padding: 14px 22px;
            flex-shrink: 0; background: var(--surface);
        }}
        .modal-header h2 {{
            margin: 0; font-size: 1.2rem; color: var(--text); word-break: break-word;
            padding-right: 10px;
        }}
        .modal-close {{
            background: none; border: none; color: var(--text); font-size: 1.5rem;
            cursor: pointer; padding: 0; width: 30px; height: 30px; display: flex;
            align-items: center; justify-content: center; transition: color 0.2s;
            flex-shrink: 0;
        }}
        .modal-close:hover {{ color: var(--primary); }}
        .modal-body {{
            padding: 22px; overflow-y: auto; flex: 1;
        }}
        .modal-section {{ margin-bottom: 25px; }}
        .modal-section h3 {{ margin: 0 0 12px; font-size: 0.95rem; color: var(--text); }}
        .info-grid {{ display: grid; grid-template-columns: repeat(auto-fill, minmax(200px, 1fr)); gap: 15px; }}
        .info-item {{ background: var(--bg); padding: 12px; border-radius: 8px; border: 1px solid var(--border); }}
        .info-label {{ font-size: 0.7rem; color: var(--text-muted); margin-bottom: 4px; }}
        .info-value {{ font-size: 0.9rem; font-weight: 600; }}
        .table-wrapper {{ overflow-x: auto; background: var(--bg); border-radius: 8px; border: 1px solid var(--border); }}
        .columns-table {{ width: 100%; border-collapse: collapse; font-size: 0.85rem; }}
        .columns-table th {{ text-align: left; padding: 12px; background: rgba(255,255,255,0.03); border-bottom: 1px solid var(--border); color: var(--text-muted); font-weight: 600; }}
        .columns-table td {{ padding: 10px 12px; border-bottom: 1px solid var(--border); }}
        .columns-table tr:last-child td {{ border-bottom: none; }}
        .add-finding-btn {{
            background: var(--primary); color: #000; border: none; padding: 0 16px;
            border-radius: 6px; cursor: pointer; font-weight: 700; font-size: 0.82rem;
            transition: all 0.2s; display: inline-flex; align-items: center; gap: 8px;
            height: 34px;
        }}
        .add-finding-btn:hover {{ opacity: 0.9; }}
        .add-finding-btn:disabled {{ background: #2ecc71; color: #fff; cursor: default; opacity: 1; }}

        /* FINDINGS PANEL */
        #findings-panel {{
            width: 390px; background: var(--sidebar-bg); border-left: 1px solid var(--border);
            display: flex; flex-direction: column; transition: transform 0.3s ease;
            position: relative; z-index: 100; flex-shrink: 0;
        }}
        .findings-header {{ padding: 10px 20px; border-bottom: 1px solid var(--border); display: flex; justify-content: space-between; align-items: center; flex-direction: column; gap:5px; }}
        .findings-header h2 {{ margin: 0; font-size: 1.1rem; color: var(--primary); }}
        .findings-list {{ flex: 1; overflow-y: auto; padding: 15px; }}
        .finding-item {{
            background: var(--bg); border: 1px solid var(--border); border-radius: 8px;
            padding: 12px; margin-bottom: 12px; position: relative;
            transition: border-color 0.2s;
            cursor: pointer;
        }}
        .finding-item:hover {{ border-color: var(--primary); }}
        .finding-type {{ font-size: 0.6rem; text-transform: uppercase; color: var(--primary); font-weight: bold; display: block; margin-bottom: 4px; }}
        .finding-title {{ font-size: 0.85rem; font-weight: 600; display: block; margin-bottom: 6px; word-break: break-all; }}
        .remove-btn {{
            position: absolute; top: 8px; right: 8px; background: none; border: none;
            color: var(--text-muted); cursor: pointer; font-size: 1.1rem; padding: 0;
            line-height: 1;
        }}
        .remove-btn:hover {{ color: #ff4757; }}
        .findings-footer {{ padding: 8px 10px; border-top: 1px solid var(--border); display: flex; flex-direction: column; gap: 10px; }}
        .export-findings-btn {{
            background: var(--bg); color: var(--text); border: 1px solid var(--border);
            padding: 8px; border-radius: 4px; cursor: pointer; font-size: 0.75rem;
            transition: all 0.2s; font-weight: 600;
        }}
        .export-findings-btn:hover {{ border-color: var(--primary); color: var(--primary); }}
        .export-findings-btn.primary {{ background: var(--primary); color: #000; border: none; }}
        .export-findings-btn.primary:hover {{ opacity: 0.9; color: #000; }}
        .finding-status {{ font-size: 0.65rem; color: #2ecc71; font-weight: bold; margin-top: 5px; display: block; }}
        #findings-toolbar {{ padding: 8px 15px; border-bottom: 1px solid var(--border); }}
        #findings-toolbar input {{ width: 100%; box-sizing: border-box; background: var(--bg); border: 1px solid var(--border); color: var(--text); padding: 7px 10px; border-radius: 6px; font-size: 0.78rem; outline: none; }}
        .fi-empty {{ text-align: center; color: var(--text-muted); padding: 40px 10px; font-style: italic; font-size: 0.8rem; }}
        .fi-head {{ cursor: pointer; padding-right: 18px; }}
        .finding-item.open {{ cursor: default; }}
        .fi-status-dot {{ display: inline-block; font-size: 0.6rem; font-weight: 700; text-transform: uppercase; padding: 1px 7px; border-radius: 9px; color: #111; margin-bottom: 5px; }}
        .fi-warn-badge {{ display: inline-block; font-size: 0.65rem; font-weight: 700; margin-left: 6px; color: #feca57; }}
        .fi-meta {{ font-size: 0.72rem; color: var(--text-muted); }}
        .fi-note-preview {{ font-size: 0.78rem; margin-top: 6px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }}
        .fi-muted {{ color: var(--text-muted); font-size: 0.7rem; }}
        .fi-body {{ margin-top: 8px; border-top: 1px solid var(--border); padding-top: 4px; cursor: default; }}
        .fi-label {{ display: block; font-size: 0.64rem; font-weight: 700; text-transform: uppercase; letter-spacing: 0.04em; color: var(--text-muted); margin: 12px 0 4px; }}
        .fi-select, .fi-textarea, .fi-col-note {{ width: 100%; box-sizing: border-box; background: var(--sidebar-bg); border: 1px solid var(--border); color: var(--text); border-radius: 6px; font-family: inherit; font-size: 0.78rem; padding: 6px 8px; outline: none; }}
        .fi-textarea {{ resize: vertical; min-height: 70px; line-height: 1.4; }}
        .fi-select:focus, .fi-textarea:focus, .fi-col-note:focus, #findings-toolbar input:focus {{ border-color: var(--primary); }}
        .fi-kv {{ font-size: 0.76rem; margin-bottom: 3px; word-break: break-word; }}
        .fi-rel {{ font-size: 0.74rem; margin-bottom: 6px; }}
        .fi-warn-list {{ margin: 0; padding-left: 16px; font-size: 0.74rem; color: #feca57; }}
        .fi-cols {{ margin-top: 12px; }}
        .fi-cols summary {{ cursor: pointer; font-size: 0.74rem; font-weight: 600; color: var(--primary); }}
        .fi-col {{ padding: 7px 0; border-bottom: 1px solid var(--border); }}
        .fi-col:last-child {{ border-bottom: none; }}
        .fi-col-name {{ font-size: 0.78rem; font-weight: 600; word-break: break-all; }}
        .fi-col-samples {{ overflow: hidden; text-overflow: ellipsis; white-space: nowrap; margin: 1px 0 4px; }}
        .fi-actions {{ display: flex; flex-wrap: wrap; gap: 6px; margin-top: 14px; }}
        .fi-btn {{ background: var(--sidebar-bg); color: var(--text); border: 1px solid var(--border); border-radius: 5px; padding: 5px 9px; font-size: 0.7rem; font-weight: 600; cursor: pointer; font-family: inherit; }}
        .fi-btn:hover {{ border-color: var(--primary); color: var(--primary); }}
        .fi-date {{ font-size: 0.6rem; color: var(--text-muted); text-align: right; margin-top: 8px; }}
        .findings-footer .ff-row {{ display: flex; align-items: center; gap: 8px; }}
        .findings-footer .ff-row .export-findings-btn {{ flex: 1; }}
        .ff-label {{ font-size: 0.7rem; color: var(--text-muted); font-weight: 600; text-transform: uppercase; letter-spacing: 0.04em; }}

        #findings-trigger {{
            position: fixed; bottom: 20px; right: 340px; z-index: 500;
            background: var(--primary); color: #000; width: 50px; height: 50px;
            border-radius: 50%; display: flex; align-items: center; justify-content: center;
            cursor: pointer; box-shadow: 0 4px 15px rgba(0,0,0,0.4);
            transition: transform 0.2s;
        }}
        #findings-trigger:hover {{ transform: scale(1.1); }}

        /* ===== RELATIONSHIP GRAPH MODAL ===== */
        #graph-modal-overlay {{
            display: none; position: fixed; top: 0; left: 0; width: 100%; height: 100%;
            background: rgba(0,0,0,0.85); z-index: 4000; align-items: center; justify-content: center;
        }}
        #graph-modal-overlay.active {{ display: flex; }}
        #graph-modal {{
            background: var(--surface); border: 1px solid var(--border); border-radius: 14px;
            width: 98vw; max-width: 1700px; height: 95vh; display: flex; flex-direction: column;
            box-shadow: 0 30px 80px rgba(0,0,0,0.95); overflow: hidden;
        }}
        #graph-modal-header {{
            display: flex; align-items: center; justify-content: space-between;
            padding: 12px 16px 10px 22px; border-bottom: 1px solid var(--border); flex-shrink: 0;
        }}
        #graph-modal-header h2 {{ margin: 0; font-size: 1.05rem; color: var(--primary); }}
        #graph-modal-header .subtitle {{ font-size: 0.75rem; color: var(--text-muted); margin-top: 3px; }}
        .graph-title-block {{ min-width: 0; }}
        .graph-header-actions {{ display: flex; align-items: center; flex-shrink: 0; }}
        /* Controle flutuante de profundidade: ferramenta visual do grafo */
        #graph-depth-float {{
            position: absolute; top: 16px; left: 16px; z-index: 30;
            display: flex; flex-direction: column; align-items: stretch;
            width: 45px; overflow: hidden; border: 1px solid rgba(255,255,255,0.16);
            border-radius: 12px; background: rgba(18,18,18,0.88);
            box-shadow: 0 7px 20px rgba(0,0,0,0.32), 0 0 12px rgba(255,159,67,0.06);
            backdrop-filter: blur(8px); -webkit-backdrop-filter: blur(8px);
        }}
        #graph-depth-float .depth-tool-icon {{
            height: 40px; display: flex; align-items: center; justify-content: center;
            color: var(--primary); font-size: 1.05rem; border-bottom: 1px solid rgba(255,255,255,0.12);
            cursor: default;
        }}
        #graph-depth-float .depth-btn {{
            width: 100%; height: 145px; padding: 10px; border: none; border-radius: 0;
            background: transparent; color: #929292; font-size: 1rem; font-weight: 700;
            cursor: pointer; transition: background .18s, color .18s;
        }}
        #graph-depth-float .depth-btn:hover {{ background: rgba(255,159,67,0.12); color: #f0f0f0; }}
        #graph-depth-float .depth-btn.active {{
            background: var(--primary); color: #000; box-shadow: 0 0 10px rgba(255,159,67,0.2);
        }}
        #graph-modal-close {{
            background: none; border: none; color: var(--text); font-size: 1.5rem;
            cursor: pointer; padding: 0; width: 30px; height: 30px;
            display: flex; align-items: center; justify-content: center;
        }}
        #graph-modal-close:hover {{ color: var(--primary); }}
        #graph-modal-body {{
            display: flex; flex: 1; overflow: hidden;
        }}
        #graph-svg-container {{
            flex: 1; position: relative; background: var(--bg);
        }}
        #graph-svg {{ width: 100%; height: 100%; }}
        #graph-info-panel {{
            width: 340px; border-left: 1px solid var(--border); padding: 18px;
            overflow-y: auto; flex-shrink: 0; font-size: 0.8rem;
        }}
        #graph-info-panel h3 {{ margin: 0 0 12px; font-size: 0.85rem; color: var(--primary); }}
        .graph-info-placeholder {{ color: var(--text-muted); font-style: italic; font-size: 0.8rem; margin-top: 20px; text-align: center; }}
        .graph-legend-item {{ display: flex; align-items: center; gap: 8px; margin-bottom: 8px; font-size: 0.75rem; color: var(--text-muted); }}
        .graph-legend-dot {{ width: 12px; height: 12px; border-radius: 50%; flex-shrink: 0; }}
        .graph-node-detail {{ background: var(--bg); border: 1px solid var(--border); border-radius: 8px; padding: 12px; margin-bottom: 10px; }}
        .graph-node-detail .detail-label {{ font-size: 0.65rem; color: var(--text-muted); text-transform: uppercase; margin-bottom: 3px; }}
        .graph-node-detail .detail-value {{ font-size: 0.82rem; font-weight: 600; word-break: break-all; }}
        .graph-fk-list {{ margin-top: 10px; }}
        .graph-fk-item {{ background: var(--bg); border: 1px solid var(--border); border-radius: 6px; padding: 8px 10px; margin-bottom: 6px; font-size: 0.72rem; cursor: pointer; transition: border-color 0.2s; }}
        .graph-fk-item:hover {{ border-color: var(--primary); }}
        .graph-fk-item .fk-table {{ font-weight: 700; color: var(--text); margin-bottom: 3px; }}
        .graph-fk-item .fk-cols {{ color: var(--text-muted); font-size: 0.68rem; }}
        .fk-direction {{ font-size: 0.6rem; text-transform: uppercase; font-weight: bold; padding: 1px 5px; border-radius: 3px; display: inline-block; margin-bottom: 4px; }}
        .fk-out {{ background: rgba(255,159,67,0.2); color: var(--primary); }}
        .fk-in  {{ background: rgba(100,200,100,0.2); color: #2ecc71; }}
        #graph-depth-toggle {{ display: flex; gap: 6px; margin-bottom: 14px; }}
        .graph-depth-card {{
            background: var(--bg); border: 1px solid var(--border); border-radius: 10px;
            padding: 12px; margin-bottom: 18px;
        }}
        .graph-depth-title {{
            color: var(--text); font-size: 0.78rem; font-weight: 700;
            text-transform: uppercase; letter-spacing: 0.5px; margin-bottom: 6px;
        }}
        .graph-depth-help {{ color: var(--text-muted); font-size: 0.7rem; line-height: 1.55; margin-bottom: 10px; }}
        .depth-btn {{
            flex: 1; padding: 5px; border: 1px solid var(--border); border-radius: 4px;
            background: var(--bg); color: var(--text-muted); font-size: 0.72rem; cursor: pointer;
        }}
        .depth-btn.active {{ background: var(--primary); color: #000; border-color: var(--primary); font-weight: bold; }}
        #open-graph-btn {{
            background: var(--bg); color: var(--primary); border: 1px solid var(--primary);
            padding: 0 16px; border-radius: 6px; cursor: pointer; font-size: 0.8rem;
            font-weight: 600; transition: all 0.2s; display: inline-flex; align-items: center; gap: 6px;
            height: 34px; margin-top: 0;
        }}
        #open-graph-btn:hover {{ background: var(--primary); color: #000; }}

        .graph-theme-chip {{
            display: inline-block; margin: 2px 4px 2px 0; padding: 3px 6px;
            border-radius: 4px; background: rgba(255,159,67,0.12); color: var(--primary);
            border: 1px solid rgba(255,159,67,0.35); font-size: 0.68rem; line-height: 1.35;
        }}
        .graph-themes-wrap {{ display: flex; flex-wrap: wrap; gap: 3px; }}
        #graph-legend-overlay {{
            position: absolute; left: 16px; bottom: 16px; z-index: 20;
            display: flex; align-items: center; gap: 13px; flex-wrap: wrap;
            background: rgba(18,18,18,0.92); border: 1px solid var(--border);
            border-radius: 8px; padding: 8px 11px; max-width: calc(100% - 32px);
            box-shadow: 0 8px 24px rgba(0,0,0,0.45); pointer-events: none;
        }}
        #graph-legend-overlay h3 {{ margin: 0; font-size: 0.75rem; color: var(--primary); white-space: nowrap; }}
        #graph-legend-overlay .graph-legend-item {{ display: flex; align-items: center; gap: 6px; margin: 0; font-size: 0.66rem; white-space: nowrap; }}
    </style>
</head>
<body>
    <div id="app">        
        <div class="controls-top">
            <div class="control-group">
                <label>Macrotema:</label>
                <input type="text" id="search-macro" placeholder="Filtrar macrotema...">
            </div>
            <div class="control-group">
                <label>Tema:</label>
                <input type="text" id="search-theme" placeholder="Buscar tema...">
            </div>
            <div class="control-group table-search-group">
                <label>Tabela:</label>
                <input type="text" id="search-table" placeholder="Buscar tabela..." autocomplete="off" spellcheck="false">
                <button id="clear-table" class="clear-table-btn" title="Limpar tabela" style="display:none;" onclick="clearTableSelection()">&times;</button>
                <span id="table-status" class="table-status"></span>
                <div id="table-results"></div>
            </div>
            <div style="margin-left: auto; display: flex; gap: 10px;">
                <button class="export-btn" onclick="toggleFindings()">Meus Achados (<span id="findings-count">0</span>)</button>
            </div>
        </div>

        <div class="main-content">
            <div id="viz-container">
                <svg id="viz"></svg>
                <div class="float-stack">
                    <div class="view-panel region-only" id="view-panel">
                        <div class="vp-row vp-main"><span>Agrupamentos</span><label class="switch"><input type="checkbox" id="layer-groups"><span class="slider"></span></label></div>
                        <div id="group-options" class="hidden">
                            <div class="vp-row"><span>Contornos</span><label class="switch"><input type="checkbox" id="layer-borders" checked><span class="slider"></span></label></div>
                            <div class="vp-row"><span>Números</span><label class="switch"><input type="checkbox" id="layer-labels" checked><span class="slider"></span></label></div>
                            <div class="vp-note">Legenda dos grupos na lateral &#8594;</div>
                        </div>
                    </div>
                </div>
            </div>
            
            <div id="sidebar">
                <div class="sidebar-empty">Clique em um hexágono para ver os temas</div>
            </div>
            
            <div id="tooltip"></div>
            
            <!-- PAINEL DE ACHADOS -->
            <div id="findings-panel" style="display: none;">
                <div class="findings-header">
                    <div style="display: flex; align-items: center; justify-content: space-between; width: 100%;">
                        <h2>Meus Achados</h2>
                        <button class="modal-close" onclick="toggleFindings()">&times;</button>
                    </div>
                    <input type="text" id="download-filename" placeholder="Título do relatório / nome do arquivo" style="width: 100%; box-sizing: border-box; padding: 8px; border-radius: 4px; background: var(--bg); border: 1px solid var(--border); color: var(--text); font-size: 0.8rem;">
                </div>
                <div id="findings-toolbar"></div>
                <div id="findings-list" class="findings-list"></div>
                <div class="findings-footer">
                    <div class="ff-row">
                        <span class="ff-label">Exportar</span>
                        <button class="export-findings-btn primary" onclick="exportFindings('md')" title="Relatório estruturado: bom para estudar ou subir em uma LLM">MD</button>
                        <button class="export-findings-btn" onclick="exportFindings('csv')" title="Uma linha por coluna, abre no Excel">CSV</button>
                        <button class="export-findings-btn" onclick="exportFindings('json')" title="Dados completos">JSON</button>
                    </div>
                </div>
            </div>
        </div>

        <div id="legend"></div>
    </div>

    <!-- MODAL DE TABELA -->
    <div id="modal-overlay" onclick="if(event.target===this) closeTableModal()">
        <div class="modal-content" id="modal-content-inner">
            <div class="modal-breadcrumb" id="modal-breadcrumb"></div>
            <div class="modal-header">
                <h2 id="modal-table-name">—</h2>
                <div style="display:flex;align-items:center;gap:10px;">
                    <button id="modal-graph-btn" style="background:var(--bg);color:var(--primary);border:1px solid var(--primary);padding:0 16px;border-radius:6px;cursor:pointer;font-size:0.8rem;font-weight:600;height:34px;display:inline-flex;align-items:center;gap:6px;">&#9901; Ver Relacionamentos</button>
                    <button id="modal-save-btn" class="add-finding-btn">Salvar Tabela</button>
                    <button class="modal-close" onclick="closeTableModal()">&times;</button>
                </div>
            </div>
            <div class="modal-body" id="modal-body"></div>
        </div>
    </div>

    <!-- MODAL DE GRAFO DE RELACIONAMENTOS -->
    <div id="graph-modal-overlay" onclick="if(event.target===this) closeGraphModal()">
        <div id="graph-modal">
            <div id="graph-modal-header">
                <div class="graph-title-block">
                    <h2 id="graph-modal-title">Relacionamentos</h2>
                    <div class="subtitle" id="graph-modal-subtitle"></div>
                </div>
                <div class="graph-header-actions">
                    <button id="graph-modal-close" onclick="closeGraphModal()">&times;</button>
                </div>
            </div>
            <div id="graph-modal-body">
                <div id="graph-svg-container">
                    <div id="graph-depth-float" title="Profundidade do grafo" aria-label="Profundidade do grafo">
                        <div class="depth-tool-icon" aria-hidden="true">◈</div>
                        <button class="depth-btn active" title="Nível 1 · relações diretas" aria-label="Nível 1 · relações diretas" onclick="setGraphDepth(1, this)">1</button>
                        <button class="depth-btn" title="Nível 2 · inclui vizinhos dos vizinhos" aria-label="Nível 2 · inclui vizinhos dos vizinhos" onclick="setGraphDepth(2, this)">2</button>
                    </div>
                    <svg id="graph-svg"></svg>
                    <div id="graph-legend-overlay">
                        <h3>Legenda</h3>
                        <div class="graph-legend-item"><div class="graph-legend-dot" style="background:#ff9f43; border: 2px solid #fff;"></div><span>Tabela principal</span></div>
                        <div class="graph-legend-item"><div class="graph-legend-dot" style="background:#636EFA;"></div><span>Referencia outra (FK saindo)</span></div>
                        <div class="graph-legend-item"><div class="graph-legend-dot" style="background:#2ecc71;"></div><span>Referenciada por outra (FK entrando)</span></div>
                        <div class="graph-legend-item"><div class="graph-legend-dot" style="background:#AB63FA;"></div><span>Nível 2 (vizinhos de vizinhos)</span></div>
                    </div>
                </div>
                <div id="graph-info-panel">
                    <div style="margin: 14px 0 6px; font-size: 0.7rem; color: var(--text-muted); font-weight: 600; text-transform: uppercase;">Nó selecionado</div>
                    <div id="graph-node-info"><div class="graph-info-placeholder">Clique em um nó para ver detalhes</div></div>
                </div>
            </div>
        </div>
    </div>

    <script>
        const data = {data_json};
        const macros = {macros_json};
        const macrosInfo = {macros_info_json};
        const metadataDict = {metadata_json};
        const tableThemeMap = {table_theme_json};
        const tableThemesMap = {table_themes_json};
        const umatrixColors = {umatrix_colors_json};
        const svg = d3.select("#viz");
        const g = svg.append("g");
        const tooltip = d3.select("#tooltip");
        const sidebar = d3.select("#sidebar");
        const regionsData = {regions_json};
        const regionById = new Map((regionsData ? regionsData.items : []).map(it => [it.id, it]));
        let activeRegion = null;

        // ===== AGRUPAMENTOS: visualização normal (U-Matrix) x visualização por grupos =====
        const layerState = {{ groups: false, borders: true, labels: true }};
        function groupsVisible() {{ return !!regionsData && layerState.groups; }}

        // No modo grupos cada hexágono recebe a cor da região, escurecida conforme a U-Matrix
        // (fronteiras entre grupos ficam naturalmente mais escuras).
        const uVals = data.map(d => d.u_val);
        const uMin = d3.min(uVals), uMax = d3.max(uVals);
        function groupColor(d) {{
            const u = uMax > uMin ? (d.u_val - uMin) / (uMax - uMin) : 0;
            return d3.color(regionById.get(d.region).color).darker(u * 1.1).formatHex();
        }}
        function hexFill(d) {{
            if (groupsVisible() && d.region !== null && d.region !== undefined) return groupColor(d);
            return d.count > 0 ? (umatrixColors[d.id] || d.color) : "none";
        }}
        function applyHexFill() {{
            g.selectAll(".hexagon")
                .attr("fill", hexFill)
                .style("fill-opacity", d => (groupsVisible() && d.count === 0) ? 0.22 : null);
        }}

        function applyLayers() {{
            const on = groupsVisible();
            applyHexFill();
            g.selectAll(".layer-borders").style("display", on && layerState.borders ? null : "none");
            g.selectAll(".layer-labels").style("display", on && layerState.labels ? null : "none");
            const vc = document.getElementById("viz-container");
            if (vc) vc.classList.toggle("groups-on", on);
            const opts = document.getElementById("group-options");
            if (opts) opts.classList.toggle("hidden", !on);
        }}

        // Contornos (arestas entre grupos + borda externa da grade) e números dos grupos
        function drawRegionLayers() {{
            if (!regionsData) return;
            const r = currentHexRadius;
            const hexW = Math.sqrt(3) * r;

            const key = (px, py) => Math.round(px / (r * 0.1)) + "," + Math.round(py / (r * 0.1));
            const byPos = new Map(data.map((d, i) => {{ const c = hexCenters.get(d.id); return [key(c[0], c[1]), i]; }}));
            let edges = "";
            data.forEach((d, i) => {{
                const c = hexCenters.get(d.id);
                for (let k = 0; k < 6; k++) {{
                    const th = k * Math.PI / 3;
                    const j = byPos.get(key(c[0] + hexW * Math.cos(th), c[1] + hexW * Math.sin(th)));
                    // com vizinho: a aresta é desenhada uma vez e só se o grupo mudar; sem vizinho = borda externa
                    if (j !== undefined && (j <= i || data[j].region === d.region)) continue;
                    const a1 = th - Math.PI / 6, a2 = th + Math.PI / 6;
                    edges += "M" + (c[0] + r * Math.cos(a1)).toFixed(2) + "," + (c[1] + r * Math.sin(a1)).toFixed(2)
                          + "L" + (c[0] + r * Math.cos(a2)).toFixed(2) + "," + (c[1] + r * Math.sin(a2)).toFixed(2);
                }}
            }});
            const borderLayer = g.append("g").attr("class", "layer-borders");
            borderLayer.append("path").attr("class", "region-border-halo").attr("d", edges);
            borderLayer.append("path").attr("class", "region-border").attr("d", edges);

            // número no hexágono mais próximo do centro do grupo (funciona em grupos curvos)
            const labelLayer = g.append("g").attr("class", "layer-labels");
            regionsData.items.forEach(it => {{
                const cells = data.filter(d => d.region === it.id);
                if (!cells.length) return;
                const cx = d3.mean(cells, d => hexCenters.get(d.id)[0]);
                const cy = d3.mean(cells, d => hexCenters.get(d.id)[1]);
                let best = null, bestDist = Infinity;
                cells.forEach(d => {{
                    const c = hexCenters.get(d.id);
                    const dd = (c[0] - cx) * (c[0] - cx) + (c[1] - cy) * (c[1] - cy);
                    if (dd < bestDist) {{ bestDist = dd; best = c; }}
                }});
                labelLayer.append("text").attr("class", "region-label")
                    .attr("x", best[0]).attr("y", best[1]).attr("font-size", r * 1.1).text(it.id);
            }});
        }}

        // ===== ABAS Macrotemas | Grupos (só na lateral) =====
        let legendTab = "macros";   // ao ligar o switch Agrupamentos, abre direto em Grupos
        let sbListScroll = 0;
        let groupQuery = "";
        function groupRowsHtml() {{
            const q = normalizeText(groupQuery);
            const rows = regionsData.items.map((it, i) => ({{ it: it, i: i }}))
                .filter(r => q === "" || normalizeText(r.it.name).includes(q) || String(r.it.id) === q);
            if (!rows.length) return `<div style="padding:20px;text-align:center;color:var(--text-muted);font-style:italic;font-size:0.8rem;">Nenhum grupo encontrado</div>`;
            return rows.map(r => `
                <div class="grp-item${{activeRegion === r.it.id ? ' active' : ''}}" onclick="toggleRegionIdx(${{r.i}})">
                    <span class="grp-swatch" style="background:${{r.it.color}}">${{r.it.id}}</span>
                    <span class="grp-name">${{escapeHtml(r.it.name)}}</span>
                    <span class="macro-count">${{r.it.themes}} temas</span>
                </div>`).join("");
        }}
        function onGroupSearch(v) {{
            groupQuery = v;
            sbListScroll = 0;
            const list = document.getElementById("sb-list");
            if (list) {{ list.innerHTML = groupRowsHtml(); list.scrollTop = 0; }}
        }}
        function currentTab() {{ return (legendTab === "groups" && groupsVisible()) ? "groups" : "macros"; }}
        function refreshLegends() {{
            if (selectedNeuronId === null) updateSidebar(null);
        }}
        function setLegendTab(t) {{
            legendTab = t;
            sbListScroll = 0;
            refreshLegends();
        }}
        // Clicar num grupo isola no mapa; clicar de novo desfaz
        function toggleRegionIdx(i) {{
            activeRegion = regionsData.items[i].id;
            sbDetailScroll = 0;
            regionTablesAll = false;
            applyFilters();
            refreshLegends();
        }}
        function closeRegionDetail() {{
            activeRegion = null;
            applyFilters();
            refreshLegends();
        }}
        function toggleRegionTables() {{
            regionTablesAll = !regionTablesAll;
            renderSidebarStart();
        }}
        function backLabel() {{
            return (groupsVisible() && activeRegion !== null) ? "Grupo " + activeRegion : "Macrotemas";
        }}

        // ===== DETALHE DO GRUPO: macrotemas que o compõem + tabelas mais frequentes =====
        const REGION_TABLES_TOP = 20;
        let sbDetailScroll = 0;
        let regionTablesAll = false;
        const regionDetailCache = new Map();
        function regionDetail(id) {{
            if (regionDetailCache.has(id)) return regionDetailCache.get(id);
            const cells = data.filter(d => d.region === id && d.count > 0);
            const macroMap = new Map();
            const tabMap = new Map();
            cells.forEach(d => {{
                const k = d.macro || "Sem Macrotema";
                let e = macroMap.get(k);
                if (!e) {{ e = {{ name: k, total: 0, cells: 0, bestId: d.id, bestCount: 0 }}; macroMap.set(k, e); }}
                e.total += d.count; e.cells++;
                if (d.count > e.bestCount) {{ e.bestCount = d.count; e.bestId = d.id; }}
                (d.themes || []).forEach(t => (t.tables || []).forEach(tab => {{
                    const tk = cleanTableName(tab);
                    let te = tabMap.get(tk);
                    if (!te) {{ te = {{ key: tk, label: tab, theme: t.theme, n: 0, themes: new Set() }}; tabMap.set(tk, te); }}
                    if (!te.themes.has(t.theme)) {{ te.themes.add(t.theme); te.n++; }}
                    if (tab.includes(".") && !te.label.includes(".")) te.label = tab;
                }}));
            }});
            const det = {{
                macros: Array.from(macroMap.values()).sort((a, b) => b.total - a.total || a.name.localeCompare(b.name)),
                tables: Array.from(tabMap.values()).sort((a, b) => b.n - a.n || a.key.localeCompare(b.key))
            }};
            regionDetailCache.set(id, det);
            return det;
        }}
        function renderRegionDetail() {{
            const it = regionById.get(activeRegion);
            const det = regionDetail(it.id);
            const maxM = det.macros.length ? det.macros[0].total : 1;
            const shown = regionTablesAll ? det.tables : det.tables.slice(0, REGION_TABLES_TOP);
            const eyeSvg = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M1 12s4-8 11-8 11 8 11 8-4 8-11 8-11-8-11-8z"/><circle cx="12" cy="12" r="3"/></svg>';
            const macrosHtml = det.macros.map(m => `
                <div class="macro-item" title="Abrir o neurônio com mais temas deste macrotema" onclick="selectNeuronFromList('${{m.bestId}}')">
                    <div class="macro-main">
                        <span>${{escapeHtml(m.name)}}</span>
                        <div class="macro-bar"><div style="width: ${{(m.total / maxM * 100).toFixed(0)}}%"></div></div>
                    </div>
                    <span class="macro-count">${{m.total}} temas</span>
                </div>`).join("");
            const tablesHtml = shown.map(te => {{
                const saved = savedTableNames.has(te.label);
                const enc = encodeURIComponent(te.label);
                const active = selectedTable !== null && selectedTable === te.key ? "active" : "";
                return `<span class="table-chip"><span class="table-tag ${{saved ? 'saved' : ''}}" onclick="openTableModal(decodeURIComponent('${{enc}}'), decodeURIComponent('${{encodeURIComponent(te.theme)}}'))">${{saved ? '✓ ' : ''}}${{escapeHtml(te.label)}} <span class="theme-freq">(${{te.n}})</span></span><button class="table-eye ${{active}}" data-table="${{encodeURIComponent(te.key)}}" title="Mostrar no mapa onde esta tabela aparece" onmouseenter="previewTable(decodeURIComponent('${{enc}}'))" onmouseleave="previewTable(null)" onclick="event.stopPropagation(); toggleTableFocus(decodeURIComponent('${{enc}}'))">${{eyeSvg}}</button></span>`;
            }}).join("");
            const moreBtn = det.tables.length > REGION_TABLES_TOP
                ? `<div class="sidebar-back" style="margin-top:10px;" onclick="toggleRegionTables()">${{regionTablesAll ? 'Mostrar menos' : 'Mostrar todas (' + det.tables.length + ')'}}</div>` : "";
            sidebar.html(`
                <div class="sidebar-header">
                    <div class="sidebar-back" onclick="closeRegionDetail()">‹ Grupos</div>
                    <div class="rd-title">
                        <span class="grp-swatch" style="background:${{it.color}}">${{it.id}}</span>
                        <h2>${{escapeHtml(it.name)}}</h2>
                    </div>
                    <div class="neuron-info">${{it.themes}} temas · ${{it.cells}} neurônios</div>
                </div>
                <div id="sb-detail" style="flex: 1; overflow-y: auto; padding: 0 20px 20px;">
                    <div class="sb-section">Macrotemas do grupo (${{det.macros.length}})</div>
                    ${{macrosHtml || '<div class="sb-hint" style="padding:0">Sem temas neste grupo.</div>'}}
                    <div class="sb-section">Tabelas mais frequentes (${{shown.length}} de ${{det.tables.length}})</div>
                    <div class="rd-tables">${{tablesHtml || '<span class="sb-hint" style="padding:0">Sem tabelas associadas.</span>'}}</div>
                    ${{moreBtn}}
                </div>
            `);
            const box = document.getElementById("sb-detail");
            if (box) {{
                box.scrollTop = sbDetailScroll;
                box.addEventListener("scroll", () => {{ sbDetailScroll = box.scrollTop; }});
            }}
        }}
        function tabsHtml() {{
            if (!groupsVisible()) return "";
            const t = currentTab();
            return `<div class="sb-tabs">
                <button class="sb-tab${{t === 'macros' ? ' active' : ''}}" onclick="setLegendTab('macros')">Macrotemas</button>
                <button class="sb-tab${{t === 'groups' ? ' active' : ''}}" onclick="setLegendTab('groups')">Grupos</button>
            </div>`;
        }}

        function regionLine(d) {{
            if (!groupsVisible() || d.region === null || d.region === undefined) return "";
            const it = regionById.get(d.region);
            if (!it) return "";
            return `<div style="font-size:0.7rem;margin-top:5px;display:flex;align-items:center;gap:6px;"><span class="legend-dot" style="background:${{it.color}}"></span><span style="color:var(--text-muted)">Grupo ${{it.id}}: ${{escapeHtml(it.name)}}</span></div>`;
        }}

        (function initLayers() {{
            if (!regionsData) {{
                document.querySelectorAll(".region-only").forEach(el => el.style.display = "none");
                return;
            }}
            const bind = (id, k) => document.getElementById(id).addEventListener("change", e => {{ layerState[k] = e.target.checked; applyLayers(); }});
            bind("layer-borders", "borders"); bind("layer-labels", "labels");
            document.getElementById("layer-groups").addEventListener("change", e => {{
                layerState.groups = e.target.checked;
                legendTab = layerState.groups ? "groups" : "macros";
                sbListScroll = 0;
                if (!layerState.groups && activeRegion !== null) {{   // sem grupos, o isolamento por grupo não faz sentido
                    activeRegion = null;
                    applyFilters();
                }}
                applyLayers();
                refreshLegends();
                if (selectedNeuronId) {{ const dd = data.find(n => n.id === selectedNeuronId); if (dd) updateSidebar(dd); }}
            }});
        }})();

        // ===== NORMALIZAÇÃO DE TEXTO PARA BUSCA (remove acentos, trata hífen/underline/espaço) =====
        function normalizeText(str) {{
            return (str || "")
                .toString()
                .normalize("NFD")
                .replace(/[\\u0300-\\u036f]/g, "")
                .toLowerCase()
                .replace(/[-_\\s]+/g, " ")
                .trim();
        }}

        let macroQuery = "";
        let themeQuery = "";
        let sidebarFilter = "";
        let activeMacro = null;
        let selectedNeuronId = null;
        let findings = (function() {{
            try {{ return JSON.parse(localStorage.getItem('som_findings') || '[]'); }} catch (e) {{ return []; }}
        }})();
        let savedTableNames = new Set(findings.map(f => f.title));

        // ===== BUSCA POR TABELA / ÍNDICE TABELA -> HEXÁGONOS =====
        // O SOM agrupa TEMAS, e cada tema já guarda as tabelas que o originaram (t.tables).
        // Invertendo essa relação sabemos em quais hexágonos cada tabela aparece:
        // uma tabela pode estar em vários (um por tema em que foi classificada).
        // O destaque da tabela é uma camada própria (bolinha brilhante no centro do hexágono),
        // independente dos filtros de macrotema/tema, que continuam com dim/highlight.
        const TABLE_RESULTS_MAX = 12;

        function cleanTableName(name) {{
            return (name || "").includes('.') ? name.split('.').pop() : (name || "");
        }}

        function escapeHtml(s) {{
            return String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
        }}

        // nome limpo -> {{ key, label, norm, keyNorm, hexes: Map(idHex -> nº de temas da tabela nesse hexágono) }}
        const tableIndex = new Map();
        data.forEach(d => {{
            (d.themes || []).forEach(t => {{
                (t.tables || []).forEach(tab => {{
                    const key = cleanTableName(tab);
                    let entry = tableIndex.get(key);
                    if (!entry) {{
                        entry = {{ key: key, label: tab, hexes: new Map() }};
                        tableIndex.set(key, entry);
                    }} else if (tab.includes('.') && !entry.label.includes('.')) {{
                        entry.label = tab;   // prefere o nome com schema para exibir
                    }}
                    entry.hexes.set(d.id, (entry.hexes.get(d.id) || 0) + 1);
                }});
            }});
        }});
        tableIndex.forEach(e => {{ e.norm = normalizeText(e.label); e.keyNorm = normalizeText(e.key); }});
        const allTableEntries = Array.from(tableIndex.values()).sort((a, b) => a.key.localeCompare(b.key));

        let tableQuery = "";
        let selectedTable = null;   // chave (nome limpo) da tabela selecionada
        let hoverTable = null;      // espiada ao passar o mouse no olho da lateral
        let tableResults = [];
        let tableResultIdx = -1;

        // preenchidos pelo render(): centro de cada hexágono e raio atual
        const hexCenters = new Map();
        let currentHexRadius = 0;

        // Todas as palavras digitadas precisam aparecer no nome (ignora acento, _ - e espaço)
        function searchTables(query) {{
            const tokens = normalizeText(query).split(" ").filter(Boolean);
            if (tokens.length === 0) return [];
            const found = [];
            allTableEntries.forEach(e => {{
                if (!tokens.every(tk => e.norm.includes(tk))) return;
                found.push({{ e: e, rank: e.keyNorm.startsWith(tokens[0]) ? 0 : 1 }});
            }});
            found.sort((a, b) => a.rank - b.rank || a.e.key.length - b.e.key.length || a.e.key.localeCompare(b.e.key));
            return found.map(f => f.e);
        }}

        function activeTableEntry() {{
            const key = hoverTable || selectedTable;
            return key ? (tableIndex.get(key) || null) : null;
        }}

        // Map(idHex -> nº de temas) dos hexágonos que recebem bolinha; null = nada a mostrar.
        function tableHexCounts() {{
            const entry = activeTableEntry();
            if (entry) return new Map(entry.hexes);
            if (tableQuery.trim() !== "") {{   // digitando: soma das tabelas que casam
                const acc = new Map();
                searchTables(tableQuery).forEach(e => e.hexes.forEach((n, id) => acc.set(id, (acc.get(id) || 0) + n)));
                return acc;
            }}
            return null;
        }}

        // Camada de bolinhas por cima dos hexágonos (o tamanho cresce com o nº de temas da tabela ali)
        function drawTableDots() {{
            g.select(".table-dots").remove();
            const counts = tableHexCounts();
            if (counts === null || counts.size === 0 || !currentHexRadius) return;
            const layer = g.append("g").attr("class", "table-dots").style("pointer-events", "none");
            counts.forEach((n, id) => {{
                const c = hexCenters.get(id);
                if (!c) return;
                const r = currentHexRadius * 0.26 * (0.85 + 0.15 * Math.min(n, 4));
                const dot = layer.append("g").attr("transform", "translate(" + c[0] + "," + c[1] + ")");
                dot.append("circle").attr("class", "table-dot-halo").attr("r", r * 1.9);
                dot.append("circle").attr("class", "table-dot-core").attr("r", r);
            }});
        }}

        function updateTableStatus() {{
            const status = document.getElementById("table-status");
            const clearBtn = document.getElementById("clear-table");
            const entry = selectedTable ? tableIndex.get(selectedTable) : null;
            if (entry) {{
                const n = entry.hexes.size;
                status.textContent = "em " + n + (n === 1 ? " hexágono" : " hexágonos");
            }} else if (tableQuery.trim() !== "") {{
                const nt = searchTables(tableQuery).length;
                const counts = tableHexCounts();
                status.textContent = nt + (nt === 1 ? " tabela" : " tabelas") + " · " + (counts ? counts.size : 0) + " hex.";
            }} else {{
                status.textContent = "";
            }}
            clearBtn.style.display = (selectedTable || tableQuery.trim() !== "") ? "" : "none";
        }}

        // Mantém o estado "ativo" dos olhos já desenhados na lateral (sem recriar o painel)
        function syncEyeButtons() {{
            document.querySelectorAll('.table-eye').forEach(el => {{
                const on = selectedTable !== null && decodeURIComponent(el.dataset.table) === selectedTable;
                el.classList.toggle('active', on);
            }});
        }}

        function refreshTable() {{
            drawTableDots();
            updateTableStatus();
            syncEyeButtons();
        }}

        function selectTable(key) {{
            const entry = tableIndex.get(key);
            if (!entry) return;
            selectedTable = key;
            hoverTable = null;
            tableQuery = entry.label;
            document.getElementById("search-table").value = entry.label;
            hideTableResults();
            refreshTable();
        }}

        function clearTableSelection() {{
            selectedTable = null;
            hoverTable = null;
            tableQuery = "";
            document.getElementById("search-table").value = "";
            hideTableResults();
            refreshTable();
        }}

        // Botão "olho" ao lado de cada tabela na lateral: liga/desliga as bolinhas dela no mapa
        function toggleTableFocus(name) {{
            const key = cleanTableName(name);
            if (selectedTable === key) clearTableSelection();
            else selectTable(key);
        }}

        // Passar o mouse no olho de uma tabela (lateral) espia onde ela aparece, sem fixar
        function previewTable(name) {{
            hoverTable = name ? cleanTableName(name) : null;
            drawTableDots();
        }}

        function hideTableResults() {{
            document.getElementById("table-results").style.display = "none";
        }}

        function renderTableResults() {{
            if (selectedTable || tableQuery.trim() === "") {{ hideTableResults(); return; }}
            tableResults = searchTables(tableQuery);
            tableResultIdx = tableResults.length > 0 ? 0 : -1;
            paintTableResults();
        }}

        function paintTableResults() {{
            const box = document.getElementById("table-results");
            box.innerHTML = "";
            if (tableResults.length === 0) {{
                const empty = document.createElement("div");
                empty.className = "table-result-empty";
                empty.textContent = "Nenhuma tabela encontrada no mapa";
                box.appendChild(empty);
            }} else {{
                tableResults.slice(0, TABLE_RESULTS_MAX).forEach((e, i) => {{
                    const item = document.createElement("div");
                    item.className = "table-result" + (i === tableResultIdx ? " active" : "");
                    const name = document.createElement("span");
                    name.className = "tr-name";
                    name.textContent = e.label;
                    const cnt = document.createElement("span");
                    cnt.className = "tr-count";
                    cnt.textContent = e.hexes.size + (e.hexes.size === 1 ? " hexágono" : " hexágonos");
                    item.appendChild(name);
                    item.appendChild(cnt);
                    // mousedown (e não click) para o input não perder o foco antes da seleção
                    item.addEventListener("mousedown", ev => {{ ev.preventDefault(); selectTable(e.key); }});
                    box.appendChild(item);
                }});
                if (tableResults.length > TABLE_RESULTS_MAX) {{
                    const more = document.createElement("div");
                    more.className = "table-result-more";
                    more.textContent = "+ " + (tableResults.length - TABLE_RESULTS_MAX) + " outras — refine a busca (todas estão marcadas no mapa)";
                    box.appendChild(more);
                }}
            }}
            box.style.display = "block";
            const act = box.querySelector(".table-result.active");
            if (act) act.scrollIntoView({{ block: "nearest" }});
        }}

        function moveTableResult(step) {{
            const n = Math.min(tableResults.length, TABLE_RESULTS_MAX);
            if (n === 0) return;
            tableResultIdx = (tableResultIdx + step + n) % n;
            paintTableResults();
        }}

        (function initTableSearch() {{
            const input = document.getElementById("search-table");
            input.addEventListener("input", (e) => {{
                selectedTable = null;
                hoverTable = null;
                tableQuery = e.target.value;
                renderTableResults();
                refreshTable();
            }});
            input.addEventListener("keydown", (ev) => {{
                if (ev.key === "ArrowDown") {{ ev.preventDefault(); moveTableResult(1); }}
                else if (ev.key === "ArrowUp") {{ ev.preventDefault(); moveTableResult(-1); }}
                else if (ev.key === "Enter") {{
                    const pick = tableResults[tableResultIdx];
                    if (pick && !selectedTable) {{ ev.preventDefault(); selectTable(pick.key); }}
                }}
                else if (ev.key === "Escape") {{ hideTableResults(); }}
            }});
            input.addEventListener("focus", () => {{ if (!selectedTable && tableQuery.trim() !== "") renderTableResults(); }});
            input.addEventListener("blur", hideTableResults);
        }})();

        const xExtent = d3.extent(data, d => d.x);
        const yExtent = d3.extent(data, d => d.y);
        const xRange = xExtent[1] - xExtent[0];
        const maxY = yExtent[1];
        const yRange = maxY - yExtent[0];

        const zoom = d3.zoom()
            .scaleExtent([0.1, 10])
            .on("zoom", (event) => {{
                g.attr("transform", event.transform);
            }});

        svg.call(zoom);

        function getHexPath(radius) {{
            const points = [];
            for (let i = 0; i < 6; i++) {{
                const angle = (Math.PI / 3) * i - (Math.PI / 6);
                points.push([radius * Math.cos(angle), radius * Math.sin(angle)]);
            }}
            return "M" + points.join("L") + "Z";
        }}

        function selectNeuronFromList(id) {{
            const d = data.find(n => n.id === id);
            if (!d || d.count === 0) return;
            selectedNeuronId = d.id;
            sidebarFilter = "";
            updateSidebar(d);
            g.selectAll(".hexagon").classed("selected", h => h.id === selectedNeuronId);
        }}

        function backToSidebarList() {{
            selectedNeuronId = null;
            sidebarFilter = "";
            updateSidebar(null);
            g.selectAll(".hexagon").classed("selected", false);
        }}

        function renderSidebarStart() {{
            if (groupsVisible() && activeRegion !== null && regionById.has(activeRegion)) {{ renderRegionDetail(); return; }}
            const tab = currentTab();
            let hint, body, search = "";
            if (tab === "groups") {{
                hint = "Clique em um grupo para ver o que há nele (e isolá-lo no mapa)";
                search = `<div class="sidebar-search"><input type="text" id="group-search" placeholder="Buscar grupo..." autocomplete="off" value="${{escapeHtml(groupQuery)}}" oninput="onGroupSearch(this.value)"></div>`;
                body = groupRowsHtml();
            }} else {{
                hint = "Ordenados por frequência total";
                const items = macrosInfo.map(mi => {{
                    const nd = (mi.neuron && data.find(d => d.id === mi.neuron)) || data.find(d => d.macro === mi.name);
                    return {{ name: mi.name, id: nd ? nd.id : null, freq: mi.freq || 0, n: mi.n != null ? mi.n : (nd ? nd.count : 0) }};
                }});
                const maxTotal = items.length && items[0].freq ? items[0].freq : 1;
                body = items.map((it, i) => `
                    <div class="macro-item" onclick="selectNeuronFromList('${{it.id}}')">
                        <span class="macro-rank${{i < 3 ? ' top' : ''}}">${{i + 1}}</span>
                        <div class="macro-main">
                            <span>${{escapeHtml(it.name)}}</span>
                            <div class="macro-bar"><div style="width: ${{(it.freq / maxTotal * 100).toFixed(0)}}%"></div></div>
                        </div>
                        <span class="macro-count" style="text-align:right;" title="Frequência total · nº de temas">${{it.freq}}<br><span style="font-size:0.65rem;">${{it.n}} temas</span></span>
                    </div>`).join("");
            }}
            const tabs = tabsHtml();
            const searchHadFocus = document.activeElement && document.activeElement.id === "group-search";
            sidebar.html(`
                ${{tabs ? tabs + `<div class="sb-hint">${{hint}}</div>` + search : `
                <div class="sidebar-header">
                    <h2>Macrotemas</h2>
                    <div class="neuron-info">${{hint}}</div>
                </div>`}}
                <div id="sb-list" style="flex: 1; overflow-y: auto; padding: 10px 12px 20px;">${{body}}</div>
            `);
            if (searchHadFocus) {{
                const gi = document.getElementById("group-search");
                if (gi) {{ gi.focus(); gi.setSelectionRange(gi.value.length, gi.value.length); }}
            }}
            const list = document.getElementById("sb-list");
            if (list) {{
                list.scrollTop = sbListScroll;
                list.addEventListener("scroll", () => {{ sbListScroll = list.scrollTop; }});
            }}
        }}

        function updateSidebar(d) {{
            if (!d || d.count === 0) {{
                renderSidebarStart();
                return;
            }}
            
            const tQ = normalizeText(themeQuery);
            const sF = normalizeText(sidebarFilter);
            
            const filteredThemes = d.themes.filter(t => 
                (sF === "" || normalizeText(t.theme).includes(sF))
            );

            let html = `
                <div class="sidebar-header">
                    ${{selectedNeuronId === d.id ? '<div class="sidebar-back" onclick="backToSidebarList()">‹ ' + backLabel() + '</div>' : ''}}
                    <div>
                        <h2 style="flex: 1;">${{d.macro || "Sem Macrotema"}}</h2>
                    </div>
                    <div class="neuron-info">Neurônio (${{d.x}}, ${{d.y}}) — ${{d.count}} temas</div>
                    ${{regionLine(d)}}
                    <div style="font-size: 0.7rem; color: var(--text-muted); margin-top: 5px;">Distância U-Matrix: ${{d.u_val.toFixed(4)}}</div>
                </div>
                <div class="sidebar-search">
                    <input type="text" id="sidebar-filter-input" placeholder="Filtrar nesta lista..." value="${{sidebarFilter}}" 
                        oninput="sidebarFilter = this.value; updateSidebar(data.find(n => n.id === '${{d.id}}'))">
                </div>
                <div class="sidebar-content" style="flex: 1; overflow-y: auto; padding: 0 20px 20px;">
                    <div style="font-weight: bold; margin: 15px 0 10px; border-bottom: 1px solid var(--border); padding-bottom: 5px; font-size: 0.9rem; position: sticky; top: 0; background: var(--sidebar-bg); z-index: 1;">
                        Temas e Tabelas (${{filteredThemes.length}}):
                    </div>
            `;
            
            html += filteredThemes.map(t => {{
                const match = tQ !== "" && normalizeText(t.theme).includes(tQ);
                const highlightStyle = match ? 'style="background: rgba(255, 159, 67, 0.15); border-left: 3px solid var(--primary); padding-left: 8px;"' : 'style="padding-left: 8px;"';
                
                const tablesHtml = t.tables && t.tables.length > 0 
                    ? `<div style="margin-top: 6px; display: flex; flex-wrap: wrap; gap: 4px;">
                         ${{t.tables.map(tab => {{
                             const isSaved = savedTableNames.has(tab);
                             const savedClass = isSaved ? 'saved' : '';
                             const savedIcon = isSaved ? '✓ ' : '';
                             return `<span class="table-chip"><span class="table-tag ${{savedClass}}" onclick="openTableModal(decodeURIComponent('${{encodeURIComponent(tab)}}'), decodeURIComponent('${{encodeURIComponent(t.theme)}}'))">${{savedIcon}}${{tab}}</span><button class="table-eye ${{selectedTable !== null && selectedTable === cleanTableName(tab) ? 'active' : ''}}" data-table="${{encodeURIComponent(cleanTableName(tab))}}" title="Mostrar no mapa onde esta tabela aparece" onmouseenter="previewTable(decodeURIComponent('${{encodeURIComponent(tab)}}'))" onmouseleave="previewTable(null)" onclick="event.stopPropagation(); toggleTableFocus(decodeURIComponent('${{encodeURIComponent(tab)}}'))"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M1 12s4-8 11-8 11 8 11 8-4 8-11 8-11-8-11-8z"/><circle cx="12" cy="12" r="3"/></svg></button></span>`;
                         }}).join("")}}
                       </div>`
                    : "";

                return `
                    <div class="theme-list-item" ${{highlightStyle}}>
                        <div>
                            <span style="font-weight: 600; font-size: 0.85rem;">${{t.theme}}</span>
                            <span class="theme-freq" title="Frequência">(${{t.freq}})</span>
                        </div>
                        ${{tablesHtml}}
                    </div>
                `;
            }}).join("");
            
            if (filteredThemes.length === 0) {{
                html += `<div style="text-align: center; color: var(--text-muted); padding: 20px; font-style: italic;">Nenhum tema corresponde ao filtro.</div>`;
            }}

            html += `</div>`;
            const sidebarInputHadFocus = document.activeElement && document.activeElement.id === 'sidebar-filter-input';
            sidebar.html(html);
            
            const input = document.getElementById('sidebar-filter-input');
            if (input && sidebarInputHadFocus) {{
                input.focus();
                input.setSelectionRange(input.value.length, input.value.length);
            }}
        }}

        function handleHexClick(event, d) {{
            if (event.button !== 0) return;
            if (d.count === 0) return;
            
            if (selectedNeuronId === d.id) {{
                selectedNeuronId = null;
                sidebarFilter = "";
                updateSidebar(null);
            }} else {{
                selectedNeuronId = d.id;
                sidebarFilter = "";
                updateSidebar(d);
            }}
            
            g.selectAll(".hexagon").classed("selected", d_hex => d_hex.id === selectedNeuronId);
            event.stopPropagation();
        }}

        function render() {{
            const currentTransform = d3.zoomTransform(svg.node());
            g.selectAll("*").remove();
            
            const containerWidth = document.getElementById("viz-container").clientWidth;
            const containerHeight = document.getElementById("viz-container").clientHeight;
            
            const hexW_target = (containerWidth * 0.85) / (xRange + 1);
            const hexH_target = (containerHeight * 0.85) / (yRange + 1);
            
            const radius = Math.min(hexW_target / Math.sqrt(3), hexH_target / 1.5);
            currentHexRadius = radius;
            const hexW = Math.sqrt(3) * radius;
            const hexH = 2 * radius;
            const vertDist = (3/4) * hexH;
            const totalHeight = (yRange) * vertDist + hexH;
            
            const marginLeft = 60; 
            const marginTop = 70;
            
            const initialScale = 0.8;
            const transform = d3.zoomIdentity
                .translate(marginLeft, marginTop)
                .scale(initialScale);
            svg.call(zoom.transform, transform);

            for (let i = xExtent[0]; i <= xExtent[1]; i++) {{
                const px = (i - xExtent[0]) * hexW;
                g.append("line").attr("class", "grid-line").attr("x1", px).attr("y1", -20).attr("x2", px).attr("y2", totalHeight);
                g.append("text").attr("class", "axis-label").attr("x", px).attr("y", totalHeight + 20).attr("text-anchor", "middle").text(i);
            }}
            
            for (let i = yExtent[0]; i <= maxY; i++) {{
                const invertedY = maxY - i;
                const py = (invertedY - yExtent[0]) * vertDist;
                g.append("text").attr("class", "axis-label").attr("x", -30).attr("y", py + 4).attr("text-anchor", "end").text(i);
            }}

            const hexes = g.selectAll(".hexagon")
                .data(data)
                .enter()
                .append("path")
                .attr("class", d => {{
                    let classes = d.count > 0 ? "hexagon" : "hexagon empty";
                    if (selectedNeuronId === d.id) classes += " selected";
                    return classes;
                }})
                .attr("d", getHexPath(radius))
                .attr("transform", d => {{
                    const invertedY = maxY - d.y;
                    const px = (d.x - xExtent[0]) * hexW + (invertedY % 2 === 1 ? hexW / 2 : 0);
                    const py = (invertedY - yExtent[0]) * vertDist;
                    hexCenters.set(d.id, [px, py]);
                    return `translate(${{px}}, ${{py}})`;
                }})
                .attr("fill", d => d.count > 0 ? (umatrixColors[d.id] || d.color) : "none")
                .on("mouseover", function(event, d) {{
                    if(d.count === 0) return;
                    d3.select(this).classed("highlight", true);
                    tooltip.style("display", "block");
                    updateTooltip(event, d);
                    if (selectedNeuronId === null) updateSidebar(d);
                }})
                .on("mousemove", (event) => {{
                    let x = event.clientX + 20;
                    let y = event.clientY + 20;
                    const tooltipWidth = 300;
                    const tooltipHeight = tooltip.node().offsetHeight || 200;
                    if (x + tooltipWidth > window.innerWidth) x = event.clientX - tooltipWidth - 20;
                    if (y + tooltipHeight > window.innerHeight) y = event.clientY - tooltipHeight - 20;
                    tooltip.style("left", x + "px").style("top", y + "px");
                }})
                .on("mouseout", function(event, d) {{
                    const st = hexFilterState(d);
                    d3.select(this).classed("highlight", st.isSearching && st.isVisible);
                    tooltip.style("display", "none");
                    if (selectedNeuronId === null) updateSidebar(null);
                }})
                .on("click", handleHexClick);

            drawRegionLayers();
            applyLayers();
            applyFilters();
            drawTableDots();
        }}

        function updateTooltip(event, d) {{
            let content = `<span class="t-macro">${{d.macro || "Sem Macrotema"}}</span>`;
            if (groupsVisible() && d.region !== null && d.region !== undefined) {{
                const ri = regionById.get(d.region);
                if (ri) content += `<div style="margin-bottom:6px; font-size:0.72rem; color:${{ri.color}};">■ Grupo ${{ri.id}}: ${{escapeHtml(ri.name)}}</div>`;
            }}
            const activeT = activeTableEntry();
            if (activeT && activeT.hexes.has(d.id)) {{
                content += `<div style="margin-bottom:6px; font-size:0.72rem; color:#19d3f3;">● ${{escapeHtml(activeT.key)}}: ${{activeT.hexes.get(d.id)}} tema(s) neste hexágono</div>`;
            }}
            content += `<div style="margin-bottom:8px; font-size:0.7rem; color:#aaa;">Neurônio: (${{d.x}}, ${{d.y}}) | Temas: ${{d.count}}</div>`;
            const tQ = normalizeText(themeQuery);
            const visibleThemes = d.themes.slice(0, 10);
            content += visibleThemes.map(t => {{
                const match = tQ !== "" && normalizeText(t.theme).includes(tQ);
                const style = match ? 'style="color:var(--primary); font-weight:bold;"' : '';
                return `<div ${{style}}>• ${{t.theme}} (${{t.freq}})</div>`;
            }}).join("");
            if(d.themes.length > 10) content += `<div style="color:var(--primary); margin-top:4px;">+ ${{d.themes.length - 10}} outros (veja na lateral)</div>`;
            tooltip.html(content);
        }}

        function hexFilterState(d) {{
            const mQ = normalizeText(macroQuery);
            const tQ = normalizeText(themeQuery);
            const isSearching = mQ !== "" || tQ !== "" || activeMacro !== null || activeRegion !== null;
            const macroName = normalizeText(d.macro || "");
            const hasMacroMatch = mQ === "" || macroName.includes(mQ);
            const isMacroActive = !activeMacro || d.macro === activeMacro;
            const isRegionActive = activeRegion === null || d.region === activeRegion;
            const hasThemeMatch = tQ === "" || d.themes.some(t => normalizeText(t.theme).includes(tQ));
            return {{ isSearching: isSearching, isVisible: hasMacroMatch && isMacroActive && isRegionActive && hasThemeMatch }};
        }}

        function applyFilters() {{
            g.selectAll(".hexagon:not(.empty)").each(function(d) {{
                const st = hexFilterState(d);
                d3.select(this).classed("dimmed", st.isSearching && !st.isVisible).classed("highlight", st.isSearching && st.isVisible);
            }});
        }}

        function updateStats() {{
            const activeNeurons = data.filter(d => d.count > 0);
            const totalThemes = d3.sum(activeNeurons, d => d.count);
            const avgDensity = totalThemes / activeNeurons.length || 0;
            
            document.getElementById("stat-total-themes").innerText = totalThemes;
            document.getElementById("stat-active-neurons").innerText = activeNeurons.length;
            document.getElementById("stat-avg-density").innerText = avgDensity.toFixed(1);
        }}

        function buildLegend() {{
            const leg = d3.select("#legend");
            leg.selectAll("*").remove();
            leg.append("div").attr("class", "legend-section-title").text("Macrotemas (ordenados por frequência)");
            const colors = ["#01696f","#EF553B","#AB63FA","#FFA15A","#19D3F3","#FF6692","#B6E880","#FF97FF","#FECB52","#636EFA","#7FDBFF","#2ECC40","#FFDC00","#FF851B","#85144b","#3D9970","#a29bfe","#fd79a8","#00b894","#e17055"];
            macros.forEach((m, i) => {{
                const item = leg.append("div").attr("class", "legend-item")
                    .on("click", function() {{
                        const isActive = d3.select(this).classed("active");
                        leg.selectAll(".legend-item").classed("active", false);
                        if(!isActive) {{ d3.select(this).classed("active", true); activeMacro = m; }} else {{ activeMacro = null; }}
                        applyFilters();
                    }});
                item.append("div").attr("class", "legend-dot").style("background", colors[i % colors.length]);
                item.append("span").text(m);
            }});
        }}

        function toggleFindings() {{
            const panel = document.getElementById("findings-panel");
            const isVisible = panel.style.display !== "none";
            panel.style.display = isVisible ? "none" : "flex";
            if (!isVisible) updateFindingsList();
        }}

        // ===== MODAL DE TABELA COM HISTÓRICO (BREADCRUMB) =====
        let modalStack = [];   // [{{tableName}}]

        function renderBreadcrumb() {{
            const bc = document.getElementById('modal-breadcrumb');
            if (!bc) return;
            bc.innerHTML = modalStack.map((item, i) => {{
                const isLast = i === modalStack.length - 1;
                const name = item.tableName.includes('.') ? item.tableName.split('.')[1] : item.tableName;
                const sep = i > 0 ? '<span class="bc-sep">›</span>' : '';
                if (isLast) return sep + `<span class="bc-item"><span class="bc-name current">${{name}}</span></span>`;
                return sep + `<span class="bc-item"><span class="bc-name" onclick="popModalStackTo(${{i}})">${{name}}</span></span>`;
            }}).join('');
        }}

        function popModalStackTo(idx) {{
            modalStack = modalStack.slice(0, idx + 1);
            const top = modalStack[modalStack.length - 1];
            _renderTableModal(top.tableName, false);
        }}

        function closeTableModal() {{
            if (modalStack.length > 1) {{
                modalStack.pop();
                const top = modalStack[modalStack.length - 1];
                _renderTableModal(top.tableName, false);
            }} else {{
                modalStack = [];
                document.getElementById('modal-overlay').classList.remove('active');
                document.getElementById('modal-overlay').style.zIndex = '';
            }}
        }}

        function closeAllTableModals() {{
            modalStack = [];
            document.getElementById('modal-overlay').classList.remove('active');
            document.getElementById('modal-overlay').style.zIndex = '';
        }}

        function openTableModal(tableName, sourceTheme = null) {{
            const cleanTableName = tableName.includes('.') ? tableName.split('.')[1] : tableName;
            const tableData = metadataDict[cleanTableName];
            if (!tableData) {{ alert(`Tabela "${{tableName}}" não encontrada.`); return; }}
            modalStack.push({{ tableName, sourceTheme }});
            // Se grafo está aberto, ficar acima dele
            const graphIsOpen = document.getElementById('graph-modal-overlay').classList.contains('active');
            document.getElementById('modal-overlay').style.zIndex = graphIsOpen ? '5000' : '3000';
            _renderTableModal(tableName, true);
        }}

        function _renderTableModal(tableName, open, sourceTheme = null) {{
            const cleanTableName = tableName.includes('.') ? tableName.split('.')[1] : tableName;
            const tableData = metadataDict[cleanTableName];
            const stackIdx = modalStack.length - 1;

            document.getElementById('modal-table-name').textContent = tableName;

            // Botão de grafo
            const graphBtn = document.getElementById('modal-graph-btn');
            graphBtn.onclick = () => openRelationshipGraph(cleanTableName);

            // Botão de salvar
            const saveBtn = document.getElementById('modal-save-btn');
            const isSaved = savedTableNames.has(tableName);
            saveBtn.innerText = isSaved ? '✓ Salvo' : 'Salvar Tabela';
            saveBtn.style.background = isSaved ? '#2ecc71' : '';
            saveBtn.style.color = isSaved ? '#fff' : '';
            saveBtn.disabled = isSaved;
            saveBtn.onclick = () => {{
                addFinding('Tabela', tableName, `Linhas: ${{tableData?.row_count || "N/A"}}`, tableName, null);
                saveBtn.innerText = '✓ Salvo';
                saveBtn.style.background = '#2ecc71';
                saveBtn.style.color = '#fff';
                saveBtn.disabled = true;
            }};

            const selectedTheme = sourceTheme || modalStack[stackIdx]?.sourceTheme || null;
            document.getElementById('modal-body').innerHTML = buildTableModalBody(tableName, tableData, stackIdx, selectedTheme);
            renderBreadcrumb();

            if (open) document.getElementById('modal-overlay').classList.add('active');
        }}

        function saveTableFromStack(stackIdx, tableName) {{}}  // compatibilidade
        function updateSaveBtnState(stackIdx, tableName) {{}}  // compatibilidade
        function updateAllBreadcrumbs() {{ renderBreadcrumb(); }}

        function buildTableModalBody(tableName, tableData, stackIdx, selectedTheme = null) {{
            // Quando o clique veio do sidebar, usar o tema daquela linha exatamente.
            const cleanTableName = tableName.includes('.') ? tableName.split('.').pop() : tableName;
            const tableModalTheme = selectedTheme || tableThemeMap[cleanTableName] || "—";

            let modalBody = `
                <div class="modal-section">
                    <h3>Informações da Tabela</h3>
                    <div class="info-grid">
                        <div class="info-item">
                            <div class="info-label">Nome</div>
                            <div class="info-value">${{tableName}}</div>
                        </div>
                        <div class="info-item" style="border-color: var(--primary); background: rgba(255,159,67,0.07);">
                            <div class="info-label">Tema</div>
                            <div class="info-value" style="color: var(--primary); font-size: 0.82rem;">${{tableModalTheme}}</div>
                        </div>
                        <div class="info-item">
                            <div class="info-label">Linhas</div>
                            <div class="info-value">${{(tableData.row_count || 0).toLocaleString() || "N/A"}}</div>
                        </div>
                        <div class="info-item">
                            <div class="info-label">Colunas</div>
                            <div class="info-value">${{tableData.columns ? tableData.columns.length : "N/A"}}</div>
                        </div>
                    </div>
                </div>
            `;

            // Seção de Chaves Estrangeiras
            const fks = tableData.foreign_keys || [];
            if (fks.length > 0) {{
                modalBody += `
                    <div class="modal-section">
                        <h3>Chaves Estrangeiras (${{fks.length}})</h3>
                        <div class="table-wrapper">
                            <table class="columns-table">
                                <thead>
                                    <tr>
                                        <th>Nome</th>
                                        <th>Coluna(s) local</th>
                                        <th>Tabela referenciada</th>
                                        <th>Coluna(s) referenciada</th>
                                    </tr>
                                </thead>
                                <tbody>
                `;
                fks.forEach(fk => {{
                    modalBody += `
                        <tr>
                            <td style="color:var(--text-muted);font-size:0.75rem;">${{fk.name || "—"}}</td>
                            <td><strong>${{(fk.constrained_columns || []).join(", ")}}</strong></td>
                            <td>
                                <span class="table-tag" style="cursor:pointer;" onclick="openTableModal('${{fk.referred_table}}')">
                                    ${{fk.referred_table}}
                                </span>
                            </td>
                            <td style="color:var(--text-muted);">${{(fk.referred_columns || []).join(", ")}}</td>
                        </tr>
                    `;
                }});
                modalBody += `</tbody></table></div></div>`;
            }}

            // Seção de Colunas
            if (tableData.columns && tableData.columns.length > 0) {{
                modalBody += `
                    <div class="modal-section">
                        <h3>Colunas (${{tableData.columns.length}})</h3>
                        <div class="table-wrapper">
                            <table class="columns-table">
                                <thead>
                                    <tr><th>Nome</th><th>Tipo</th><th>Nullable</th><th>Exemplos</th></tr>
                                </thead>
                                <tbody>
                `;
                tableData.columns.forEach(col => {{
                    const nullable = col.nullable ? "Sim" : "Não";
                    let examples = "";
                    if (col.stats && col.stats.sample_values && col.stats.sample_values.length > 0) {{
                        examples = col.stats.sample_values.slice(0, 3)
                            .map(v => v !== null && v !== undefined ? String(v) : "NULL").join(", ");
                        if (col.stats.sample_values.length > 3) examples += "...";
                    }}
                    modalBody += `
                        <tr>
                            <td><strong>${{col.name}}</strong></td>
                            <td>${{col.type || "—"}}</td>
                            <td>${{nullable}}</td>
                            <td title="${{examples || "—"}}"><span class="sample-values">${{examples || "—"}}</span></td>
                        </tr>`;
                }});
                modalBody += `</tbody></table></div></div>`;
            }}

            // Seção de Estatísticas
            if (tableData.columns && tableData.columns.some(c => c.stats)) {{
                const statsColumns = tableData.columns.filter(c => c.stats && (
                    c.stats.null_count !== undefined || c.stats.unique_count !== undefined ||
                    c.stats.min_value !== undefined || c.stats.max_value !== undefined));
                if (statsColumns.length > 0) {{
                    modalBody += `
                        <div class="modal-section">
                            <h3>Estatísticas das Colunas</h3>
                            <div class="table-wrapper">
                                <table class="columns-table">
                                    <thead>
                                        <tr><th>Coluna</th><th>Valores Nulos</th><th>% Nulos</th><th>Valores Únicos</th><th>Mínimo</th><th>Máximo</th></tr>
                                    </thead>
                                    <tbody>`;
                    statsColumns.forEach(col => {{
                        const nullCount = col.stats.null_count !== undefined ? col.stats.null_count : "-";
                        const nullPct = (col.stats.null_count !== undefined && tableData.row_count)
                            ? ((col.stats.null_count / tableData.row_count) * 100).toFixed(2) + "%" : "-";
                        const uniqueCount = col.stats.distinct_count !== undefined ? col.stats.distinct_count : "-";
                        const min = col?.stats?.numeric_stats?.min;
                        const max = col?.stats?.numeric_stats?.max;
                        const minVal = min != null ? String(min).substring(0, 50) : "-";
                        const maxVal = max != null ? String(max).substring(0, 50) : "-";
                        modalBody += `
                            <tr>
                                <td><strong>${{col.name}}</strong></td>
                                <td>${{nullCount}}</td><td>${{nullPct}}</td>
                                <td>${{uniqueCount}}</td>
                                <td title="${{minVal}}">${{minVal}}</td>
                                <td title="${{maxVal}}">${{maxVal}}</td>
                            </tr>`;
                    }});
                    modalBody += `</tbody></table></div></div>`;
                }}
            }}
            return modalBody;
        }}

        // ===== ACHADOS: notas editáveis, contexto guardado ao salvar e exportação (MD, CSV, JSON) =====
        const FINDING_STATUS = {{
            investigar: {{ label: "Investigar", color: "#feca57" }},
            relevante:  {{ label: "Relevante",  color: "#2ecc71" }},
            contexto:   {{ label: "Só contexto", color: "#54a0ff" }},
            descartada: {{ label: "Descartada", color: "#8395a7" }}
        }};
        const FINDING_STATUS_ORDER = ["relevante", "investigar", "contexto", "descartada"];
        let findingsFilter = {{ q: "" }};
        const expandedFindings = new Set();
        const expandedColumns = new Set();
        let findingsSaveTimer = null;
        let _findingIdSeq = Date.now();

        function newFindingId() {{ return ++_findingIdSeq; }}

        function persistFindings() {{
            try {{ localStorage.setItem('som_findings', JSON.stringify(findings)); }}
            catch (e) {{ console.warn("Não foi possível salvar os achados no navegador:", e); }}
        }}
        function persistFindingsSoon() {{
            clearTimeout(findingsSaveTimer);
            findingsSaveTimer = setTimeout(() => {{ findingsSaveTimer = null; persistFindings(); }}, 300);
        }}
        // não perde a última digitação se a página for fechada/recarregada
        window.addEventListener("beforeunload", () => {{
            if (findingsSaveTimer) {{ clearTimeout(findingsSaveTimer); findingsSaveTimer = null; persistFindings(); }}
        }});

        function normalizeFinding(f) {{
            f = f || {{}};
            if (!f.id) f.id = newFindingId();
            if (!FINDING_STATUS[f.status]) f.status = "investigar";
            if (typeof f.note !== "string") f.note = "";
            if (!Array.isArray(f.temas)) f.temas = [];
            if (!Array.isArray(f.columnDetails)) f.columnDetails = [];
            // versões antigas guardavam o tema principal em "macrotema"
            if (!f.temaPrincipal && f.macrotema && f.macrotema !== "N/A") f.temaPrincipal = f.macrotema;
            return f;
        }}

        function tableMeta(name) {{
            const clean = cleanTableName(name);
            if (metadataDict[clean]) return metadataDict[clean];
            const k = Object.keys(metadataDict).find(key => cleanTableName(key) === clean);
            return k ? metadataDict[k] : null;
        }}

        function fmtNum(n) {{ return (n === null || n === undefined || n === "") ? "—" : Number(n).toLocaleString("pt-BR"); }}

        // Tudo o que o app já sabe sobre a tabela no momento em que ela é salva.
        function buildFindingSnapshot(title) {{
            const key = cleanTableName(title);
            const meta = tableMeta(title) || {{}};
            const rowCount = (meta.row_count !== undefined && meta.row_count !== null) ? meta.row_count : null;

            const columnDetails = (meta.columns || []).map(c => {{
                const s = c.stats || {{}};
                const ns = s.numeric_stats || {{}};
                const nulls = (s.null_count !== undefined && s.null_count !== null) ? s.null_count : null;
                return {{
                    name: c.name,
                    type: c.type || "",
                    nullable: !!c.nullable,
                    nullPct: (nulls !== null && rowCount) ? Math.round(nulls / rowCount * 10000) / 100 : null,
                    distinct: (s.distinct_count !== undefined && s.distinct_count !== null) ? s.distinct_count : null,
                    min: (ns.min !== undefined && ns.min !== null) ? String(ns.min).substring(0, 40) : null,
                    max: (ns.max !== undefined && ns.max !== null) ? String(ns.max).substring(0, 40) : null,
                    sample_values: (s.sample_values || []).slice(0, 5).map(v => (v === null || v === undefined) ? "NULL" : String(v).substring(0, 60)),
                    note: ""
                }};
            }});

            // Onde a tabela aparece no mapa + temas
            const entry = tableIndex.get(key);
            const hexes = [];
            const themeSet = new Set();
            if (entry) {{
                entry.hexes.forEach((n, id) => {{
                    const d = data.find(x => x.id === id);
                    if (!d) return;
                    const ths = d.themes.filter(t => (t.tables || []).some(tb => cleanTableName(tb) === key));
                    ths.forEach(t => themeSet.add(t.theme));
                    const ri = (d.region !== null && d.region !== undefined) ? regionById.get(d.region) : null;
                    hexes.push({{ x: d.x, y: d.y, macro: d.macro || null, themes: ths.map(t => t.theme),
                                 region: ri ? ri.id : null, regionName: ri ? ri.name : null }});
                }});
            }}
            const themesInfo = tableThemesMap[key] || [];
            const macrotemas = [];
            themesInfo.forEach(it => {{ if (it.macro && !macrotemas.includes(it.macro)) macrotemas.push(it.macro); }});
            hexes.forEach(h => {{ if (h.macro && !macrotemas.includes(h.macro)) macrotemas.push(h.macro); }});
            themesInfo.forEach(it => themeSet.add(it.theme));

            const fksOut = (meta.foreign_keys || []).map(fk => ({{
                table: fk.referred_table, cols: fk.constrained_columns || [], refCols: fk.referred_columns || []
            }}));
            const fksIn = [];
            Object.entries(metadataDict).forEach(([otherName, otherData]) => {{
                (otherData.foreign_keys || []).forEach(fk => {{
                    if (cleanTableName(fk.referred_table) === key) {{
                        fksIn.push({{ table: (tableIndex.get(cleanTableName(otherName)) || {{}}).label || otherName, cols: fk.constrained_columns || [], refCols: fk.referred_columns || [] }});
                    }}
                }});
            }});

            const warnings = [];
            columnDetails.forEach(c => {{
                if (c.nullPct !== null && c.nullPct >= 90) warnings.push("A coluna " + c.name + " está " + c.nullPct + "% nula.");
                if (c.distinct === 1 && rowCount > 1) warnings.push("A coluna " + c.name + " tem um único valor em todas as linhas.");
            }});
            if (rowCount === 0) warnings.push("Tabela vazia (0 linhas).");
            if (rowCount !== null && rowCount >= 10000000) warnings.push("Tabela grande (" + fmtNum(rowCount) + " linhas): use filtros ao consultar.");
            if (!fksOut.length && !fksIn.length) warnings.push("Sem chaves estrangeiras registradas: as ligações com outras tabelas precisam ser deduzidas pelos nomes das colunas.");

            return {{
                temaPrincipal: tableThemeMap[key] || (themeSet.size ? Array.from(themeSet)[0] : ""),
                temas: Array.from(themeSet),
                macrotemas: macrotemas,
                hexes: hexes,
                rowCount: rowCount,
                columnCount: columnDetails.length,
                columnDetails: columnDetails,
                fksOut: fksOut,
                fksIn: fksIn,
                warnings: warnings
            }};
        }}

        // Aplica o snapshot preservando o que o pesquisador escreveu (notas das colunas)
        function applySnapshot(f) {{
            const snap = buildFindingSnapshot(f.title);
            const oldNotes = new Map((f.columnDetails || []).map(c => [c.name, c.note || ""]));
            snap.columnDetails.forEach(c => {{ if (oldNotes.get(c.name)) c.note = oldNotes.get(c.name); }});
            Object.assign(f, snap);
            f.v2 = true;
            return f;
        }}

        function ensureEnriched(f) {{
            if (f.v2) return f;
            if (!tableMeta(f.title)) {{ f.v2 = true; return f; }}   // sem metadados: mantém o que já havia
            return applySnapshot(f);
        }}

        function addFinding(type, title, details, origin, event) {{
            if (type !== "Tabela" || savedTableNames.has(title)) return;
            const f = normalizeFinding({{
                id: newFindingId(), type: "Tabela", title: title, origin: origin || title,
                date: new Date().toLocaleString()
            }});
            applySnapshot(f);
            findings.push(f);
            savedTableNames.add(title);
            persistFindings();
            updateFindingsCount();

            if (event && event.target) {{
                const btn = event.target;
                btn.innerText = "✓ Salvo";
                btn.style.background = "#2ecc71";
                btn.disabled = true;
            }}
            if (selectedNeuronId) {{
                const d = data.find(x => x.id === selectedNeuronId);
                updateSidebar(d);
            }}
            if (document.getElementById("findings-panel").style.display !== "none") updateFindingsList();
        }}

        function removeFinding(id) {{
            const finding = findings.find(f => f.id === id);
            if (!finding) return;
            savedTableNames.delete(finding.title);
            findings = findings.filter(f => f.id !== id);
            expandedFindings.delete(id);
            persistFindings();
            updateFindingsCount();
            updateFindingsList();

            if (selectedNeuronId) {{
                const d = data.find(x => x.id === selectedNeuronId);
                updateSidebar(d);
            }}
            const overlay = document.getElementById("modal-overlay");
            if (overlay.classList.contains("active") && document.getElementById("modal-table-name").textContent === finding.title) {{
                _renderTableModal(finding.title, false);   // reabilita o botão "Salvar Tabela"
            }}
        }}

        function updateFindingsCount() {{
            document.getElementById("findings-count").innerText = findings.length;
        }}

        // ---------- edição ----------
        function getFinding(id) {{ return findings.find(f => f.id === id); }}

        function toggleFindingCard(id) {{
            if (expandedFindings.has(id)) expandedFindings.delete(id); else expandedFindings.add(id);
            renderFindingsList();
        }}
        function setFindingStatus(id, status) {{
            const f = getFinding(id);
            if (!f || !FINDING_STATUS[status]) return;
            f.status = status;
            persistFindings();
            updateFindingsList();
        }}
        function onFindingNote(id, value) {{
            const f = getFinding(id);
            if (!f) return;
            f.note = value;
            persistFindingsSoon();
        }}
        function onColumnNote(id, idx, value) {{
            const f = getFinding(id);
            if (!f || !f.columnDetails[idx]) return;
            f.columnDetails[idx].note = value;
            persistFindingsSoon();
        }}
        function onColumnsToggle(id, isOpen) {{
            if (isOpen) expandedColumns.add(id); else expandedColumns.delete(id);
        }}
        function openFindingTable(id) {{
            const f = getFinding(id);
            if (f) openTableModal(f.title, f.temaPrincipal || null);
        }}
        function onFindingsSearch(v) {{
            findingsFilter.q = v;
            renderFindingsList();
        }}

        // ---------- painel ----------
        function findingMatches(f) {{
            const q = normalizeText(findingsFilter.q);
            if (!q) return true;
            const hay = normalizeText([
                f.title, f.note, f.temaPrincipal, (f.temas || []).join(" "),
                (f.macrotemas || []).join(" "),
                (f.columnDetails || []).map(c => c.name + " " + (c.note || "")).join(" ")
            ].join(" "));
            return q.split(" ").every(tk => hay.includes(tk));
        }}

        function renderFindingsToolbar() {{
            const box = document.getElementById("findings-toolbar");
            if (!box) return;
            box.innerHTML = `<input type="text" id="findings-search" placeholder="Buscar nos achados..." autocomplete="off" value="${{escapeHtml(findingsFilter.q)}}" oninput="onFindingsSearch(this.value)">`;
        }}

        function findingTableChip(name) {{
            const enc = encodeURIComponent(name);
            return `<span class="table-tag" onclick="event.stopPropagation(); openTableModal(decodeURIComponent('${{enc}}'))">${{escapeHtml(name)}}</span>`;
        }}

        function findingCardHtml(f) {{
            const st = FINDING_STATUS[f.status];
            const open = expandedFindings.has(f.id);
            const firstLine = (f.note || "").split("\\n")[0].slice(0, 110);
            const preview = f.note
                ? `<div class="fi-note-preview">${{escapeHtml(firstLine)}}</div>`
                : `<div class="fi-note-preview fi-muted">Sem nota. Clique para adicionar.</div>`;
            const warnBadge = (f.warnings && f.warnings.length)
                ? `<span class="fi-warn-badge" title="${{escapeHtml(f.warnings.join("\\n"))}}">⚠ ${{f.warnings.length}}</span>` : "";

            let html = `
                <div class="finding-item${{open ? ' open' : ''}}" style="border-left: 3px solid ${{st.color}}">
                    <button class="remove-btn" onclick="event.stopPropagation(); removeFinding(${{f.id}})" title="Remover">&times;</button>
                    <div class="fi-head" onclick="toggleFindingCard(${{f.id}})">
                        <span class="fi-status-dot" style="background:${{st.color}}">${{st.label}}</span>${{warnBadge}}
                        <span class="finding-title">${{escapeHtml(f.title)}}</span>
                        <div class="fi-meta">${{f.temaPrincipal ? escapeHtml(f.temaPrincipal) + ' · ' : ''}}${{fmtNum(f.rowCount)}} linhas · ${{f.columnCount !== undefined ? f.columnCount : '—'}} colunas</div>
                        ${{open ? '' : preview}}
                    </div>`;

            if (open) {{
                const statusOptions = FINDING_STATUS_ORDER.map(s =>
                    `<option value="${{s}}"${{f.status === s ? ' selected' : ''}}>${{FINDING_STATUS[s].label}}</option>`).join("");
                const groups = [];
                (f.hexes || []).forEach(h => {{ if (h.region !== null && h.region !== undefined) {{ const label = "Grupo " + h.region + (h.regionName ? ": " + h.regionName : ""); if (!groups.includes(label)) groups.push(label); }} }});
                const coords = (f.hexes || []).map(h => "(" + h.x + ", " + h.y + ")").join(" ");

                html += `<div class="fi-body">
                    <label class="fi-label">Status</label>
                    <select class="fi-select" onchange="setFindingStatus(${{f.id}}, this.value)">${{statusOptions}}</select>

                    <label class="fi-label">Minha nota (por que esta tabela importa, o que descobri)</label>
                    <textarea class="fi-textarea" rows="4" placeholder="Ex.: guarda o cadastro de pacientes; ligar com atendimentos por paciente_id..." oninput="onFindingNote(${{f.id}}, this.value)">${{escapeHtml(f.note || "")}}</textarea>`;

                if (f.warnings && f.warnings.length) {{
                    html += `<label class="fi-label">Alertas</label><ul class="fi-warn-list">${{f.warnings.map(w => `<li>${{escapeHtml(w)}}</li>`).join("")}}</ul>`;
                }}

                html += `<label class="fi-label">Contexto no mapa</label>
                    <div class="fi-kv"><b>Tema:</b> ${{escapeHtml(f.temaPrincipal || "—")}}</div>
                    ${{(f.macrotemas || []).length ? `<div class="fi-kv"><b>Macrotema(s):</b> ${{f.macrotemas.map(escapeHtml).join(", ")}}</div>` : ''}}
                    ${{groups.length ? `<div class="fi-kv"><b>Grupo(s):</b> ${{groups.map(escapeHtml).join("; ")}}</div>` : ''}}
                    ${{coords ? `<div class="fi-kv"><b>Neurônio(s):</b> ${{coords}}</div>` : ''}}`;

                if ((f.fksOut || []).length || (f.fksIn || []).length) {{
                    html += `<label class="fi-label">Relacionamentos (FK)</label>`;
                    (f.fksOut || []).forEach(fk => {{
                        html += `<div class="fi-rel"><span class="fk-direction fk-out">→ referencia</span> ${{findingTableChip(fk.table)}}<div class="fi-muted">${{escapeHtml(fk.cols.join(", "))}} → ${{escapeHtml(fk.refCols.join(", "))}}</div></div>`;
                    }});
                    (f.fksIn || []).forEach(fk => {{
                        html += `<div class="fi-rel"><span class="fk-direction fk-in">← referenciada por</span> ${{findingTableChip(fk.table)}}<div class="fi-muted">${{escapeHtml(fk.cols.join(", "))}} → ${{escapeHtml(fk.refCols.join(", "))}}</div></div>`;
                    }});
                }}

                if ((f.columnDetails || []).length) {{
                    const colsHtml = f.columnDetails.map((c, i) => {{
                        const bits = [];
                        if (c.type) bits.push(escapeHtml(c.type));
                        if (c.nullPct !== null && c.nullPct !== undefined) bits.push(c.nullPct + "% nulos");
                        if (c.distinct !== null && c.distinct !== undefined) bits.push(fmtNum(c.distinct) + " distintos");
                        const samples = (c.sample_values || []).slice(0, 3).join(", ");
                        return `<div class="fi-col">
                            <div class="fi-col-name">${{escapeHtml(c.name)}} <span class="fi-muted">${{bits.join(" · ")}}</span></div>
                            ${{samples ? `<div class="fi-muted fi-col-samples" title="${{escapeHtml(samples)}}">ex.: ${{escapeHtml(samples)}}</div>` : ''}}
                            <input type="text" class="fi-col-note" placeholder="O que significa? (sua descrição)" value="${{escapeHtml(c.note || "")}}" oninput="onColumnNote(${{f.id}}, ${{i}}, this.value)">
                        </div>`;
                    }}).join("");
                    html += `<details class="fi-cols" ${{expandedColumns.has(f.id) ? 'open' : ''}} ontoggle="onColumnsToggle(${{f.id}}, this.open)">
                        <summary>Colunas (${{f.columnDetails.length}}) — descreva as que você decifrou</summary>${{colsHtml}}</details>`;
                }}

                html += `<div class="fi-actions">
                        <button class="fi-btn" onclick="openFindingTable(${{f.id}})">Abrir tabela</button>
                    </div>
                    <div class="fi-date">Salvo em ${{escapeHtml(f.date || "")}}</div>
                </div>`;
            }}
            html += `</div>`;
            return html;
        }}

        function renderFindingsList() {{
            const list = document.getElementById("findings-list");
            if (!list) return;
            const prevScroll = list.scrollTop;
            if (findings.length === 0) {{
                list.innerHTML = `<div class="fi-empty">Nenhum achado salvo ainda.<br>Abra uma tabela e clique em "Salvar Tabela".</div>`;
                return;
            }}
            findings.forEach(ensureEnriched);
            const shown = findings.filter(findingMatches);
            list.innerHTML = shown.length
                ? shown.map(findingCardHtml).join("")
                : `<div class="fi-empty">Nenhum achado corresponde ao filtro.</div>`;
            list.scrollTop = prevScroll;
        }}

        function updateFindingsList() {{
            renderFindingsToolbar();
            renderFindingsList();
        }}

        // ---------- exportações ----------
        function safeFileName(s) {{ return (s || "").replace(/[\\\\/:*?"<>|]+/g, "_").trim() || "meus_achados_som"; }}

        function downloadText(content, filename, mimeType) {{
            const blob = new Blob([content], {{ type: mimeType }});
            const url = URL.createObjectURL(blob);
            const a = document.createElement("a");
            a.href = url;
            a.download = filename;
            document.body.appendChild(a);
            a.click();
            document.body.removeChild(a);
            URL.revokeObjectURL(url);
        }}

        function reportTitle() {{
            const el = document.getElementById("download-filename");
            return (el && el.value.trim()) || "Achados da exploração do banco";
        }}

        // Tabelas na ordem do relatório: por status (relevante primeiro, descartada por último) e nome
        function orderedFindings() {{
            const rank = st => FINDING_STATUS_ORDER.indexOf(st);
            return findings.slice().sort((a, b) => rank(a.status) - rank(b.status) || a.title.localeCompare(b.title));
        }}

        // Relações (FK) que existem entre as próprias tabelas salvas
        function savedRelations() {{
            const byKey = new Map(findings.map(f => [cleanTableName(f.title), f]));
            const rels = [];
            findings.forEach(f => (f.fksOut || []).forEach(fk => {{
                const target = byKey.get(cleanTableName(fk.table));
                if (target) rels.push({{ from: f.title, to: target.title, cols: fk.cols, refCols: fk.refCols }});
            }}));
            return rels;
        }}

        function groupLabels(f) {{
            const out = [];
            (f.hexes || []).forEach(h => {{
                if (h.region !== null && h.region !== undefined) {{
                    const l = "Grupo " + h.region + (h.regionName ? ": " + h.regionName : "");
                    if (!out.includes(l)) out.push(l);
                }}
            }});
            return out;
        }}

        function mdCell(v) {{ return String(v === null || v === undefined ? "" : v).replace(/\\|/g, "\\\\|").replace(/\\n/g, " "); }}

        function buildFindingsMarkdown(title) {{
            const bt = s => "`" + s + "`";
            const L = [];
            const list = orderedFindings();
            const rels = savedRelations();
            const frange = c => (c.min !== null && c.min !== undefined && c.max !== null && c.max !== undefined) ? c.min + " … " + c.max : "";

            L.push("# " + title, "");
            L.push("Gerado em " + new Date().toLocaleString("pt-BR") + " · " + list.length + " tabela(s) selecionada(s)", "");
            L.push("## Como ler este arquivo", "");
            L.push("Este arquivo reúne tabelas que um pesquisador selecionou ao explorar um banco de dados que ele não conhecia. As informações têm origens diferentes e estão separadas:", "");
            L.push("- **Parte 1 — Dados da tabela:** lidos do próprio banco (nome, linhas, colunas, tipos, estatísticas, chaves estrangeiras). Exemplos de valores e estatísticas vêm de amostras e podem não representar a tabela inteira.");
            L.push("- **Parte 2 — Classificação do pipeline:** tema, macrotema e grupo foram atribuídos automaticamente por um método de agrupamento (mapa auto-organizável). **Não foram verificados e podem estar errados.** Trate como hipótese, nunca como fato sobre a tabela.");
            L.push("- **Anotações do pesquisador:** status, notas e descrições de colunas escritos à mão. Aparecem em um bloco próprio dentro de cada tabela, na Parte 1.", "");
            L.push("Para responder perguntas sobre o banco, baseie-se na Parte 1. Use apenas as tabelas, colunas e relacionamentos listados aqui; se algo não aparece, diga que não sabe em vez de supor.", "");

            // ===== PARTE 1 =====
            L.push("# PARTE 1 — Dados da tabela (extraídos do banco)", "");
            L.push("## Visão geral", "");
            L.push("| Tabela | Linhas | Colunas |");
            L.push("|---|---|---|");
            list.forEach(f => L.push("| " + bt(f.title) + " | " + fmtNum(f.rowCount) + " | " + (f.columnCount !== undefined ? f.columnCount : "—") + " |"));
            L.push("");

            if (rels.length) {{
                L.push("## Relações (FK) entre as tabelas selecionadas", "");
                rels.forEach(r => L.push("- " + bt(r.from) + " (" + r.cols.join(", ") + ") → " + bt(r.to) + " (" + r.refCols.join(", ") + ")"));
                L.push("");
            }}

            list.forEach(f => {{
                L.push("## " + bt(f.title), "");
                L.push("- **Linhas:** " + fmtNum(f.rowCount) + " · **Colunas:** " + (f.columnCount !== undefined ? f.columnCount : "—"), "");
                if ((f.warnings || []).length) {{ L.push("**Alertas (calculados a partir dos dados da tabela):**", ""); f.warnings.forEach(w => L.push("- " + w)); L.push(""); }}
                if ((f.columnDetails || []).length) {{
                    L.push("**Colunas:**", "");
                    L.push("| Coluna | Tipo | Nulos | Distintos | Faixa | Exemplos |");
                    L.push("|---|---|---|---|---|---|");
                    f.columnDetails.forEach(c => {{
                        L.push("| " + bt(c.name) + " | " + mdCell(c.type) + " | " + ((c.nullPct !== null && c.nullPct !== undefined) ? c.nullPct + "%" : "") + " | " + ((c.distinct !== null && c.distinct !== undefined) ? fmtNum(c.distinct) : "") + " | " + mdCell(frange(c)) + " | " + mdCell((c.sample_values || []).join(", ")) + " |");
                    }});
                    L.push("");
                }}
                if ((f.fksOut || []).length || (f.fksIn || []).length) {{
                    L.push("**Chaves estrangeiras:**", "");
                    (f.fksOut || []).forEach(fk => L.push("- referencia " + bt(fk.table) + ": " + fk.cols.join(", ") + " → " + fk.refCols.join(", ")));
                    (f.fksIn || []).forEach(fk => L.push("- referenciada por " + bt(fk.table) + ": " + fk.cols.join(", ") + " → " + fk.refCols.join(", ")));
                    L.push("");
                }}
                const colNotes = (f.columnDetails || []).filter(c => c.note);
                L.push("**Anotações do pesquisador** (escritas à mão, não vêm do banco):", "");
                L.push("- Status: " + FINDING_STATUS[f.status].label);
                if (f.note) L.push("- Nota:", "", f.note.split("\\n").map(x => "  > " + x).join("\\n"), "");
                if (colNotes.length) {{ L.push("- Descrições das colunas:"); colNotes.forEach(c => L.push("  - " + bt(c.name) + ": " + c.note.replace(/\\n/g, " "))); }}
                L.push("");
            }});

            // ===== PARTE 2 =====
            L.push("# PARTE 2 — Classificação do pipeline (não verificada)", "");
            L.push("> Tema, macrotema e grupo foram atribuídos automaticamente pelo método de agrupamento e podem conter erros. Use como pista de onde procurar, não como descrição confiável da tabela.", "");
            L.push("| Tabela | Tema principal | Temas | Macrotema(s) | Grupo(s) no mapa | Neurônio(s) (x, y) |");
            L.push("|---|---|---|---|---|---|");
            list.forEach(f => {{
                const coords = (f.hexes || []).map(h => "(" + h.x + ", " + h.y + ")").join(" ");
                L.push("| " + bt(f.title) + " | " + mdCell(f.temaPrincipal || "") + " | " + mdCell((f.temas || []).join("; ")) + " | " + mdCell((f.macrotemas || []).join("; ")) + " | " + mdCell(groupLabels(f).join("; ")) + " | " + mdCell(coords) + " |");
            }});
            L.push("");
            return L.join("\\n");
        }}

        // Uma linha por coluna. Cada bloco de colunas tem origem diferente (veja o prefixo do cabeçalho).
        function buildFindingsCsv() {{
            const headers = ["Banco: tabela", "Banco: linhas da tabela", "Banco: coluna", "Banco: tipo", "Banco: % nulos", "Banco: valores distintos", "Banco: mínimo", "Banco: máximo", "Banco: exemplos",
                             "Pesquisador: status", "Pesquisador: nota da tabela", "Pesquisador: descrição da coluna",
                             "Pipeline: tema principal", "Pipeline: temas", "Pipeline: macrotema(s)", "Pipeline: grupo(s)"];
            const q = v => '"' + String(v === null || v === undefined ? "" : v).replace(/"/g, '""') + '"';
            const rows = [];
            orderedFindings().forEach(f => {{
                const cols = (f.columnDetails || []);
                const tail = [FINDING_STATUS[f.status].label, f.note || ""];
                const pipe = [f.temaPrincipal || "", (f.temas || []).join("; "), (f.macrotemas || []).join("; "), groupLabels(f).join("; ")];
                if (!cols.length) rows.push([f.title, f.rowCount, "", "", "", "", "", "", ""].concat(tail, [""], pipe));
                cols.forEach(c => rows.push([f.title, f.rowCount, c.name, c.type, c.nullPct, c.distinct, c.min, c.max, (c.sample_values || []).join(" | ")].concat(tail, [c.note || ""], pipe)));
            }});
            return "﻿" + headers.map(q).join(",") + "\\n" + rows.map(r => r.map(q).join(",")).join("\\n");
        }}

        function buildFindingsJson(title) {{
            const fk = x => ({{ tabela: x.table, colunas: x.cols, colunas_referenciadas: x.refCols }});
            return {{
                titulo: title,
                exportado_em: new Date().toISOString(),
                aviso: "dados_da_tabela vem do banco. classificacao_pipeline foi atribuida automaticamente por um metodo de agrupamento e nao foi verificada. anotacoes_do_pesquisador foram escritas a mao.",
                tabelas: orderedFindings().map(f => {{
                    const desc = {{}};
                    (f.columnDetails || []).forEach(c => {{ if (c.note) desc[c.name] = c.note; }});
                    return {{
                        nome: f.title,
                        dados_da_tabela: {{
                            linhas: f.rowCount,
                            colunas: (f.columnDetails || []).map(c => ({{
                                nome: c.name, tipo: c.type, aceita_nulo: c.nullable, nulos_pct: c.nullPct,
                                valores_distintos: c.distinct, minimo: c.min, maximo: c.max, exemplos: c.sample_values || []
                            }})),
                            fks_saindo: (f.fksOut || []).map(fk),
                            fks_entrando: (f.fksIn || []).map(fk),
                            alertas: f.warnings || []
                        }},
                        classificacao_pipeline: {{
                            tema_principal: f.temaPrincipal || null,
                            temas: f.temas || [],
                            macrotemas: f.macrotemas || [],
                            grupos: groupLabels(f),
                            neuronios: (f.hexes || []).map(h => [h.x, h.y])
                        }},
                        anotacoes_do_pesquisador: {{ status: f.status, nota: f.note || "", descricoes_das_colunas: desc }}
                    }};
                }})
            }};
        }}

        function exportFindings(format) {{
            if (findings.length === 0) {{
                alert("Adicione alguns achados antes de exportar!");
                return;
            }}
            findings.forEach(ensureEnriched);
            const title = reportTitle();
            const base = safeFileName(document.getElementById("download-filename").value.trim() || "meus_achados_som");
            if (format === "md") {{
                downloadText(buildFindingsMarkdown(title), base + ".md", "text/markdown;charset=utf-8");
            }} else if (format === "csv") {{
                downloadText(buildFindingsCsv(), base + ".csv", "text/csv;charset=utf-8");
            }} else if (format === "json") {{
                downloadText(JSON.stringify(buildFindingsJson(title), null, 2), base + ".json", "application/json");
            }}
        }}

        // ===== GRAFO DE RELACIONAMENTOS =====

        let currentGraphTable = null;
        let currentGraphDepth = 1;
        let graphSimulation = null;

        function buildGraphData(rootTable, depth) {{
            const nodes = new Map();
            const links = [];
            const linkKeys = new Set();

            function cleanName(name) {{
                return (name || "").includes('.') ? name.split('.').pop() : (name || "");
            }}
            function metadataFor(name) {{
                if (metadataDict[name]) return metadataDict[name];
                const clean = cleanName(name);
                const key = Object.keys(metadataDict).find(k => cleanName(k) === clean);
                return key ? metadataDict[key] : null;
            }}
            function canonicalName(name) {{
                const clean = cleanName(name);
                const key = Object.keys(metadataDict).find(k => cleanName(k) === clean);
                return key || name;
            }}
            function macroFor(name) {{
                const clean = cleanName(name);
                return tableThemeMap[clean] || "—";
            }}
            function themesFor(name) {{
                const clean = cleanName(name);
                return tableThemesMap[clean] || [];
            }}
            function addNode(name, role, level) {{
                const id = canonicalName(name);
                const d = metadataFor(id) || {{}};
                const old = nodes.get(id);
                if (!old || level < old.level) {{
                    nodes.set(id, {{
                        id, role: id === rootTable ? "root" : role, level,
                        row_count: d.row_count || 0,
                        col_count: d.columns ? d.columns.length : 0,
                        fk_count: d.foreign_keys ? d.foreign_keys.length : 0,
                        macro: macroFor(id),
                        themes: themesFor(id)
                    }});
                }}
                return id;
            }}
            function addLink(source, target, direction, fk) {{
                const s = canonicalName(source), t = canonicalName(target);
                const key = `${{s}}→${{t}}|${{fk.name || ""}}|${{(fk.constrained_columns || []).join(",")}}`;
                if (linkKeys.has(key)) return;
                linkKeys.add(key);
                links.push({{
                    source: s, target: t, direction,
                    label: (fk.constrained_columns || []).join(", ") + " → " + (fk.referred_columns || []).join(", "),
                    fk_name: fk.name
                }});
            }}

            const root = canonicalName(rootTable);
            addNode(root, "root", 0);
            const queue = [root];
            const distances = new Map([[root, 0]]);
            while (queue.length) {{
                const current = queue.shift();
                const currentLevel = distances.get(current);
                if (currentLevel >= depth) continue;
                const currentData = metadataFor(current) || {{}};

                // Caminho de FK saindo: current referencia target.
                (currentData.foreign_keys || []).forEach(fk => {{
                    const target = canonicalName(fk.referred_table);
                    const next = currentLevel + 1;
                    addNode(target, currentLevel === 0 ? "out" : "secondary", next);
                    addLink(current, target, "out", fk);
                    if (!distances.has(target)) {{ distances.set(target, next); queue.push(target); }}
                }});

                // Caminho de FK entrando: other referencia current.
                Object.entries(metadataDict).forEach(([otherName, otherData]) => {{
                    (otherData.foreign_keys || []).forEach(fk => {{
                        if (canonicalName(fk.referred_table) !== current) return;
                        const other = canonicalName(otherName);
                        const next = currentLevel + 1;
                        addNode(other, currentLevel === 0 ? "in" : "secondary", next);
                        addLink(other, current, "in", fk);
                        if (!distances.has(other)) {{ distances.set(other, next); queue.push(other); }}
                    }});
                }});
            }}
            return {{ nodes: Array.from(nodes.values()), links }};
        }}

        function nodeColor(d) {{
            if (d.role === "root") return "#ff9f43";
            if (d.role === "out") return "#636EFA";
            if (d.role === "in") return "#2ecc71";
            return "#AB63FA";
        }}

        function nodeRadius(d) {{
            if (d.role === "root") return 22;
            const base = 10 + Math.min(d.col_count * 0.5, 10);
            return d.level === 1 ? base + 2 : base - 2;
        }}

        function renderGraph(rootTable, depth) {{
            const container = document.getElementById("graph-svg-container");
            const W = container.clientWidth;
            const H = container.clientHeight;
            const cx = W / 2, cy = H / 2;

            const svgEl = d3.select("#graph-svg");
            svgEl.selectAll("*").remove();

            const {{ nodes, links }} = buildGraphData(rootTable, depth);

            document.getElementById("graph-modal-subtitle").textContent =
                `${{nodes.length}} tabelas · ${{links.length}} relacionamentos`;

            if (nodes.length <= 1) {{
                svgEl.append("text")
                    .attr("x", cx).attr("y", cy)
                    .attr("text-anchor", "middle")
                    .attr("fill", "var(--text-muted)")
                    .attr("font-size", "14px")
                    .text("Esta tabela não possui relacionamentos de FK registrados.");
                return;
            }}

            // ── Zoom / pan ──────────────────────────────────────────────
            const gZoom = svgEl.append("g");
            const zoomBehavior = d3.zoom().scaleExtent([0.15, 5])
                .on("zoom", e => gZoom.attr("transform", e.transform))
                .filter(event => {{
                    // Scroll e arraste continuam disponíveis; clique simples não altera a viewport.
                    if (event.type === 'wheel') return true;
                    if (event.type === 'touchstart') return true;
                    if (event.type === 'dblclick') return false; // desabilita zoom no dblclick
                    return event.type === 'mousedown' && event.button === 0 && !event.ctrlKey;
                }});
            svgEl.call(zoomBehavior);

            // ── Layout radial generalizado para N níveis ─────────────────
            const maxLevel = Math.max(...nodes.map(n => n.level));
            const baseR = Math.min(W, H) * 0.32;
            // Raios crescentes por nível
            const radiiByLevel = Array.from({{length: maxLevel + 1}}, (_, i) =>
                i === 0 ? 0 : baseR * (0.9 + (i - 1) * 0.55)
            );

            function placeArc(arr, rRadius, startAngle, endAngle) {{
                arr.forEach((n, i) => {{
                    const t = arr.length === 1 ? 0.5 : i / (arr.length - 1);
                    const angle = startAngle + t * (endAngle - startAngle);
                    n.px = cx + rRadius * Math.cos(angle);
                    n.py = cy + rRadius * Math.sin(angle);
                }});
            }}

            // Nível 1: out no semicírculo superior, in no inferior
            const level1 = nodes.filter(n => n.level === 1);
            const l1out = level1.filter(n => n.role === "out");
            const l1in  = level1.filter(n => n.role === "in");
            const R1 = radiiByLevel[1];
            if (l1out.length > 0 && l1in.length > 0) {{
                placeArc(l1out, R1, -Math.PI + 0.15, -0.15);
                placeArc(l1in,  R1,  0.15, Math.PI - 0.15);
            }} else {{
                placeArc(level1, R1, -Math.PI + 0.1, Math.PI - 0.1);
            }}

            // Níveis 2+: agrupar por pai e distribuir angularmente próximo ao pai
            for (let lv = 2; lv <= maxLevel; lv++) {{
                const levelNodes = nodes.filter(n => n.level === lv);
                if (levelNodes.length === 0) continue;
                const R = radiiByLevel[lv];

                // Mapear filhos por pai (nível anterior)
                const childrenByParent = {{}};
                links.forEach(l => {{
                    const sid = typeof l.source === "object" ? l.source.id : l.source;
                    const tid = typeof l.target === "object" ? l.target.id : l.target;
                    const sNode = nodes.find(n => n.id === sid);
                    const tNode = nodes.find(n => n.id === tid);
                    // Pai é o nó do nível anterior, filho é do nível atual
                    let parentId = null, childId = null;
                    if (sNode && sNode.level === lv - 1 && tNode && tNode.level === lv) {{
                        parentId = sid; childId = tid;
                    }} else if (tNode && tNode.level === lv - 1 && sNode && sNode.level === lv) {{
                        parentId = tid; childId = sid;
                    }}
                    if (parentId && childId) {{
                        if (!childrenByParent[parentId]) childrenByParent[parentId] = new Set();
                        childrenByParent[parentId].add(childId);
                    }}
                }});

                const parentNodes = nodes.filter(n => n.level === lv - 1 && n.px !== undefined);
                parentNodes.forEach(parent => {{
                    const children = [...(childrenByParent[parent.id] || [])]
                        .map(id => levelNodes.find(n => n.id === id)).filter(Boolean)
                        .filter(n => n.px === undefined); // só posicionar uma vez
                    if (children.length === 0) return;
                    const parentAngle = Math.atan2(parent.py - cy, parent.px - cx);
                    const spread = Math.min(Math.PI * 0.35, 0.18 * children.length);
                    children.forEach((child, i) => {{
                        const t = children.length === 1 ? 0 : (i / (children.length - 1) - 0.5);
                        const angle = parentAngle + t * spread * 2;
                        child.px = cx + R * Math.cos(angle);
                        child.py = cy + R * Math.sin(angle);
                    }});
                }});

                // Nós sem pai identificado: distribuir uniformemente no anel
                const orphans = levelNodes.filter(n => n.px === undefined);
                orphans.forEach((n, i) => {{
                    const angle = (i / Math.max(orphans.length, 1)) * 2 * Math.PI;
                    n.px = cx + R * Math.cos(angle);
                    n.py = cy + R * Math.sin(angle);
                }});
            }}

            nodes.find(n => n.role === "root").px = cx;
            nodes.find(n => n.role === "root").py = cy;

            // ── Marcadores de seta ───────────────────────────────────────
            const defs = svgEl.append("defs");

            // Gradiente suave para os anéis de fundo
            ["ring1","ring2"].forEach((id, i) => {{
                const grad = defs.append("radialGradient").attr("id", id)
                    .attr("cx","50%").attr("cy","50%").attr("r","50%");
                grad.append("stop").attr("offset","0%")
                    .attr("stop-color", i===0 ? "#636EFA" : "#AB63FA").attr("stop-opacity", 0.06);
                grad.append("stop").attr("offset","100%")
                    .attr("stop-color","transparent").attr("stop-opacity", 0);
            }});

            ["out","in","sec"].forEach((dir, i) => {{
                const colors = ["#636EFA","#2ecc71","#AB63FA"];
                defs.append("marker").attr("id",`arr-${{dir}}`)
                    .attr("viewBox","0 -4 8 8").attr("refX", 20).attr("refY", 0)
                    .attr("markerWidth", 5).attr("markerHeight", 5).attr("orient","auto")
                    .append("path").attr("d","M0,-4L8,0L0,4")
                    .attr("fill", colors[i]).attr("opacity", 0.8);
            }});

            // ── Anéis decorativos ────────────────────────────────────────
            if (level1.length > 0)
                gZoom.append("circle").attr("cx",cx).attr("cy",cy).attr("r",R1)
                    .attr("fill","none").attr("stroke","#636EFA").attr("stroke-opacity",0.1)
                    .attr("stroke-dasharray","4,4");
            const level2 = nodes.filter(n => n.level === 2);
            const R2 = radiiByLevel[2];
            if (level2.length > 0)
                gZoom.append("circle").attr("cx",cx).attr("cy",cy).attr("r",R2)
                    .attr("fill","none").attr("stroke","#AB63FA").attr("stroke-opacity",0.1)
                    .attr("stroke-dasharray","4,4");

            // ── Arestas ──────────────────────────────────────────────────
            const linkG = gZoom.append("g");
            let selectedRelationshipKey = null;
            let highlightLocked = false;
            let selectedFocusId = null;
            const linkEls = linkG.selectAll("path").data(links).enter().append("path")
                .attr("data-graph-link", "true")
                .attr("fill","none")
                .attr("stroke", d => d.direction === "out" ? "#636EFA" : d.direction === "in" ? "#2ecc71" : "#AB63FA")
                .attr("stroke-opacity", 0.45)
                .attr("stroke-width", 1.5)
                .style("pointer-events", "stroke")
                .attr("marker-end", d => {{
                    const dir = d.direction === "out" ? "out" : d.direction === "in" ? "in" : "sec";
                    return `url(#arr-${{dir}})`;
                }})
                .attr("d", d => {{
                    const sn = nodes.find(n => n.id === (typeof d.source==="object"?d.source.id:d.source));
                    const tn = nodes.find(n => n.id === (typeof d.target==="object"?d.target.id:d.target));
                    if (!sn || !tn) return "";
                    // Curva quadrática passando pelo centro para nós de mesmo anel
                    const mx = (sn.px + tn.px) / 2 * 0.6 + cx * 0.4;
                    const my = (sn.py + tn.py) / 2 * 0.6 + cy * 0.4;
                    return `M${{sn.px}},${{sn.py}} Q${{mx}},${{my}} ${{tn.px}},${{tn.py}}`;
                }});

            function relationshipKey(d) {{
                const sid = typeof d.source === "object" ? d.source.id : d.source;
                const tid = typeof d.target === "object" ? d.target.id : d.target;
                return `${{sid}}→${{tid}}|${{d.fk_name || ""}}|${{d.label || ""}}`;
            }}

            function applyPathHighlight(pathNodes) {{
                nodeEls.attr("opacity", n => pathNodes.has(n.id) ? 1 : 0.18);
                linkEls.attr("stroke-opacity", l => {{
                    const sid = typeof l.source === "object" ? l.source.id : l.source;
                    const tid = typeof l.target === "object" ? l.target.id : l.target;
                    return pathNodes.has(sid) && pathNodes.has(tid) ? 0.95 : 0.05;
                }}).attr("stroke-width", l => {{
                    const sid = typeof l.source === "object" ? l.source.id : l.source;
                    const tid = typeof l.target === "object" ? l.target.id : l.target;
                    return pathNodes.has(sid) && pathNodes.has(tid) ? 2.5 : 1.5;
                }});
            }}

            function clearPathHighlight() {{
                selectedRelationshipKey = null;
                highlightLocked = false;
                selectedFocusId = null;
                nodeEls.each(function() {{ this._fixed = false; }});
                linkEls.attr("stroke-opacity", 0.45).attr("stroke-width", 1.5);
                nodeEls.attr("opacity", 1);
            }}

            // Rótulo de coluna FK — aparece só no hover via tooltip, não poluindo o grafo
            // (guardamos no dataset do path para uso posterior)
            linkEls.each(function(d) {{ this._fkLabel = d.label; this._fkName = d.fk_name; }});

            // ── Nós ──────────────────────────────────────────────────────
            const nodeG = gZoom.append("g");
            const nodeEls = nodeG.selectAll("g").data(nodes).enter().append("g")
                .attr("data-graph-node", "true")
                .attr("transform", d => `translate(${{d.px}},${{d.py}})`)
                .attr("cursor", d => d.role !== "root" ? "pointer" : "default");

            nodeEls.append("circle")
                .attr("r", d => nodeRadius(d))
                .attr("fill", d => nodeColor(d))
                .attr("fill-opacity", d => d.role === "root" ? 0.96 : 0.8)
                .attr("stroke", d => d.role === "root" ? "#ffe0b2" : "#121212")
                .attr("stroke-width", d => d.role === "root" ? 2 : 1.5);

            // Labels: badge com fundo escuro, sempre legível
            // Calculamos posição radial fora do nó, depois adicionamos rect + text
            function labelPos(d) {{
                if (d.role === "root") return {{ x: 0, y: -(nodeRadius(d) + 12), anchor: "middle" }};
                const angle = Math.atan2(d.py - cy, d.px - cx);
                const r = nodeRadius(d) + 9;
                const dx = Math.cos(angle) * r;
                const dy = Math.sin(angle) * r;
                // Anchor: start se está mais à direita, end se mais à esquerda
                const anchor = Math.cos(angle) > 0.3 ? "start"
                             : Math.cos(angle) < -0.3 ? "end"
                             : "middle";
                return {{ x: dx, y: dy, anchor }};
            }}

            // Grupo de label por nó
            const labelG = nodeEls.append("g").attr("pointer-events","none");

            // Nó raiz: nome fora do círculo, com badge contrastante.
            const rootBadgeG = labelG.filter(d => d.role === "root").append("g")
                .attr("transform", d => {{
                    const p = labelPos(d);
                    return `translate(${{p.x}},${{p.y}})`;
                }});
            const rootBadgeText = rootBadgeG.append("text")
                .attr("text-anchor", "middle")
                .attr("dy", "0.35em")
                .attr("font-size", "11px")
                .attr("font-weight", "700")
                .attr("fill", "#fff")
                .text(d => d.id);
            rootBadgeG.each(function(d) {{
                const textEl = this.querySelector("text");
                if (!textEl) return;
                const bbox = textEl.getBBox();
                const pad = {{ x: 7, y: 4 }};
                const rect = document.createElementNS("http://www.w3.org/2000/svg", "rect");
                rect.setAttribute("x", bbox.x - pad.x);
                rect.setAttribute("y", bbox.y - pad.y);
                rect.setAttribute("width", bbox.width + pad.x * 2);
                rect.setAttribute("height", bbox.height + pad.y * 2);
                rect.setAttribute("rx", "5");
                rect.setAttribute("fill", "rgba(15,15,15,0.92)");
                rect.setAttribute("stroke", "#ffb866");
                rect.setAttribute("stroke-width", "0.75");
                this.insertBefore(rect, textEl);
            }});

            // Nós normais: badge externo
            const badgeG = labelG.filter(d => d.role !== "root").append("g")
                .attr("transform", d => {{
                    const p = labelPos(d);
                    return `translate(${{p.x}},${{p.y}})`;
                }});

            // Fundo do badge (rect calculado depois do text para ter tamanho correto)
            const badgeText = badgeG.append("text")
                .attr("text-anchor", d => labelPos(d).anchor)
                .attr("dy", "0.35em")
                .attr("font-size","9px")
                .attr("font-weight","600")
                .attr("fill","#e8e8e8")
                .text(d => d.id);

            // Inserir rect atrás do text usando .insert antes de cada text
            badgeG.each(function(d) {{
                const textEl = this.querySelector("text");
                if (!textEl) return;
                const bbox = textEl.getBBox();
                const pad = {{ x: 5, y: 3 }};
                const anchor = labelPos(d).anchor;
                let rx = bbox.x - pad.x;
                if (anchor === "start") rx = -pad.x;
                else if (anchor === "end") rx = bbox.x - pad.x;
                else rx = bbox.x - pad.x;
                const rect = document.createElementNS("http://www.w3.org/2000/svg","rect");
                rect.setAttribute("x", rx);
                rect.setAttribute("y", bbox.y - pad.y);
                rect.setAttribute("width",  bbox.width  + pad.x * 2);
                rect.setAttribute("height", bbox.height + pad.y * 2);
                rect.setAttribute("rx", "4");
                rect.setAttribute("fill", "rgba(15,15,15,0.82)");
                rect.setAttribute("stroke", "rgba(255,255,255,0.08)");
                rect.setAttribute("stroke-width", "0.5");
                this.insertBefore(rect, textEl);
            }});

            // ── Tooltip de FK nas arestas ────────────────────────────────
            const fkTooltip = d3.select("body").append("div")
                .attr("id","graph-fk-tooltip")
                .style("position","fixed").style("pointer-events","none")
                .style("background","rgba(0,0,0,0.92)").style("border","1px solid #555")
                .style("padding","8px 12px").style("border-radius","6px")
                .style("font-size","0.75rem").style("color","#fff")
                .style("display","none").style("z-index","9000").style("max-width","260px");

            linkEls
                .on("mouseover", function(event, d) {{
                    fkTooltip.style("display","block")
                        .html(`<strong style="color:#aaa;font-size:0.65rem;">${{d.fk_name || ""}}</strong><br>${{d.label}}`);
                    if (highlightLocked || selectedRelationshipKey) return;
                    const sid = typeof d.source === "object" ? d.source.id : d.source;
                    const tid = typeof d.target === "object" ? d.target.id : d.target;
                    const sNode = nodes.find(n => n.id === sid);
                    const tNode = nodes.find(n => n.id === tid);
                    const focusId = (sNode && tNode && sNode.level > tNode.level) ? sid : tid;
                    const pathNodes = getPathToRoot(focusId);
                    nodeEls.attr("opacity", n => pathNodes.has(n.id) ? 1 : 0.18);
                    linkEls.attr("stroke-opacity", l => {{
                        const ls = typeof l.source === "object" ? l.source.id : l.source;
                        const lt = typeof l.target === "object" ? l.target.id : l.target;
                        return pathNodes.has(ls) && pathNodes.has(lt) ? 0.95 : 0.05;
                    }}).attr("stroke-width", l => {{
                        const ls = typeof l.source === "object" ? l.source.id : l.source;
                        const lt = typeof l.target === "object" ? l.target.id : l.target;
                        return pathNodes.has(ls) && pathNodes.has(lt) ? 2.5 : 1.5;
                    }});
                }})
                .on("mousemove", event => {{
                    fkTooltip.style("left", (event.clientX+14)+"px").style("top",(event.clientY-10)+"px");
                }})
                .on("mouseout", () => {{
                    fkTooltip.style("display","none");
                    if (!highlightLocked && !selectedRelationshipKey && !nodeEls.nodes().some(function() {{ return this._fixed; }})) {{
                        linkEls.attr("stroke-opacity", 0.45).attr("stroke-width", 1.5);
                        nodeEls.attr("opacity", 1);
                    }}
                }})
                .on("click", function(event, d) {{
                    event.stopPropagation();
                    const key = relationshipKey(d);
                    if (selectedRelationshipKey === key) {{
                        clearPathHighlight();
                        document.getElementById("graph-node-info").innerHTML = '<div class="graph-info-placeholder">Clique em um nó para ver detalhes</div>';
                        return;
                    }}
                    selectedRelationshipKey = key;
                    highlightLocked = true;
                    nodeEls.each(function() {{ this._fixed = true; }});
                    const sid = typeof d.source === "object" ? d.source.id : d.source;
                    const tid = typeof d.target === "object" ? d.target.id : d.target;
                    const sNode = nodes.find(n => n.id === sid);
                    const tNode = nodes.find(n => n.id === tid);
                    const focusId = (sNode && tNode && sNode.level > tNode.level) ? sid : tid;
                    selectedFocusId = focusId;
                    applyPathHighlight(getPathToRoot(focusId));
                }});

            function getPathToRoot(nodeId) {{
                const rootId = nodes.find(n => n.role === "root")?.id;
                const path = new Set([nodeId]);
                let current = nodes.find(n => n.id === nodeId);
                const guard = new Set();
                while (current && current.id !== rootId && !guard.has(current.id)) {{
                    guard.add(current.id);
                    const parent = nodes.find(candidate => candidate.level === current.level - 1 && links.some(l => {{
                        const sid = typeof l.source === "object" ? l.source.id : l.source;
                        const tid = typeof l.target === "object" ? l.target.id : l.target;
                        return (sid === candidate.id && tid === current.id) || (tid === candidate.id && sid === current.id);
                    }}));
                    if (!parent) break;
                    path.add(parent.id);
                    current = parent;
                }}
                if (rootId) path.add(rootId);
                return path;
            }}

            // ── Interação nos nós ────────────────────────────────────────
            nodeEls
                .on("mouseover", function(event, d) {{
                    // só aplica hover se não houver nó fixado
                    if (this._fixed || highlightLocked || selectedRelationshipKey) return;
                    const pathNodes = getPathToRoot(d.id);
                    linkEls.attr("stroke-opacity", l => {{
                        const sid = typeof l.source==="object"?l.source.id:l.source;
                        const tid = typeof l.target==="object"?l.target.id:l.target;
                        return pathNodes.has(sid) && pathNodes.has(tid) ? 0.95 : 0.05;
                    }}).attr("stroke-width", l => {{
                        const sid = typeof l.source==="object"?l.source.id:l.source;
                        const tid = typeof l.target==="object"?l.target.id:l.target;
                        return pathNodes.has(sid) && pathNodes.has(tid) ? 2.5 : 1.5;
                    }});
                    nodeEls.attr("opacity", n => pathNodes.has(n.id) ? 1 : 0.18);
                }})
                .on("mouseout", function() {{
                    if (this._fixed || highlightLocked || selectedRelationshipKey) return;
                    linkEls.attr("stroke-opacity", 0.45).attr("stroke-width", 1.5);
                    nodeEls.attr("opacity", 1);
                }})
                .on("click", (event, d) => {{
                    event.stopPropagation();
                    showGraphNodeInfo(d, links);
                    if (highlightLocked && selectedFocusId === d.id) {{
                        clearPathHighlight();
                        return;
                    }}
                    selectedRelationshipKey = null;
                    highlightLocked = true;
                    selectedFocusId = d.id;
                    
                    const pathNodes = getPathToRoot(d.id);

                    // Marcar todos os nós: fixar estado
                    nodeEls.each(function(n) {{ this._fixed = true; }});

                    nodeEls.attr("opacity", n => pathNodes.has(n.id) || n.role==='root' ? 1 : 0.18);
                    linkEls.attr("stroke-opacity", l => {{
                        const sid = typeof l.source==='object'?l.source.id:l.source;
                        const tid = typeof l.target==='object'?l.target.id:l.target;
                        return pathNodes.has(sid) && pathNodes.has(tid) ? 0.95 : 0.05;
                    }});
                    linkEls.attr("stroke-width", l => {{
                        const sid = typeof l.source==='object'?l.source.id:l.source;
                        const tid = typeof l.target==='object'?l.target.id:l.target;
                        return pathNodes.has(sid) && pathNodes.has(tid) ? 2.5 : 1.5;
                    }});
                }})
                .on("dblclick", (event, d) => {{
                    if (d.role !== "root") {{
                        closeGraphModal();
                        setTimeout(() => openRelationshipGraph(d.id), 100);
                    }}
                }});

            svgEl.on("click", () => {{
                document.getElementById("graph-node-info").innerHTML =
                    '<div class="graph-info-placeholder">Clique em um nó para ver detalhes</div>';
                nodeEls.each(function() {{ this._fixed = false; }});
                linkEls.attr("stroke-opacity", 0.45).attr("stroke-width", 1.5);
                nodeEls.attr("opacity", 1);
            }});

            graphSimulation = null; // layout estático, sem simulação
        }}

        function showGraphNodeInfo(d, links) {{
            const outLinks = links.filter(l => (typeof l.source==='object'?l.source.id:l.source) === d.id);
            const inLinks  = links.filter(l => (typeof l.target==='object'?l.target.id:l.target) === d.id);
            const dbData   = metadataDict[d.id] || {{}};

            const normId = d.id.includes('.') ? d.id.split('.').pop() : d.id;
            let macro = tableThemeMap[normId] || d.macro || "—";
            const nodeThemes = d.themes || tableThemesMap[normId] || [];
            const themesHtml = nodeThemes.length
                ? nodeThemes.map(item => `<span class="graph-theme-chip">${{item.theme}}</span>`).join("")
                : '<span style="color:var(--text-muted)">Nenhum tema identificado</span>';
            // t.tables pode ter "schema.tabela" ou só "tabela" — normalizar

            const allFKsOut = (dbData.foreign_keys || []).length;
            let allFKsIn = 0;
            Object.values(metadataDict).forEach(td => {{
                (td.foreign_keys || []).forEach(fk => {{
                    const ref = (fk.referred_table || "").includes('.') ? fk.referred_table.split('.').pop() : fk.referred_table;
                    if (ref === normId) allFKsIn++;
                }});
            }});

            let html = `
                <div class="graph-node-detail">
                    <div class="detail-label">Tabela</div>
                    <div class="detail-value">${{d.id}}</div>
                </div>
                <div class="graph-node-detail">
                    <div class="detail-label">Tema principal</div>
                    <div class="detail-value" style="font-size:0.75rem;font-weight:500;color:var(--primary)">${{macro}}</div>
                    <div class="detail-label" style="margin-top:10px;">Todos os temas</div>
                    <div class="graph-themes-wrap">${{themesHtml}}</div>
                </div>
                <div style="display:grid;grid-template-columns:1fr 1fr;gap:6px;margin-bottom:8px;">
                    <div class="graph-node-detail" style="margin:0">
                        <div class="detail-label">Linhas</div>
                        <div class="detail-value">${{d.row_count.toLocaleString()}}</div>
                    </div>
                    <div class="graph-node-detail" style="margin:0">
                        <div class="detail-label">Colunas</div>
                        <div class="detail-value">${{d.col_count}}</div>
                    </div>
                    <div class="graph-node-detail" style="margin:0">
                        <div class="detail-label">FK saindo</div>
                        <div class="detail-value" style="color:#636EFA">${{allFKsOut}}</div>
                    </div>
                    <div class="graph-node-detail" style="margin:0">
                        <div class="detail-label">FK entrando</div>
                        <div class="detail-value" style="color:#2ecc71">${{allFKsIn}}</div>
                    </div>
                </div>
            `;

            if (outLinks.length > 0) {{
                html += `<div style="font-size:0.7rem;font-weight:600;color:var(--text-muted);text-transform:uppercase;margin:10px 0 5px;">Referencia no grafo (${{outLinks.length}})</div>`;
                html += `<div class="graph-fk-list">` + outLinks.map(l => {{
                    const tid = typeof l.target==='object'?l.target.id:l.target;
                    return `<div class="graph-fk-item" onclick="pushGraphLevel('${{tid}}')">
                        <span class="fk-direction fk-out">→ FK saindo</span>
                        <div class="fk-table">${{tid}}</div>
                        <div class="fk-cols">${{l.label}}</div>
                    </div>`;
                }}).join("") + `</div>`;
            }}

            if (inLinks.length > 0) {{
                html += `<div style="font-size:0.7rem;font-weight:600;color:var(--text-muted);text-transform:uppercase;margin:10px 0 5px;">Referenciada por no grafo (${{inLinks.length}})</div>`;
                html += `<div class="graph-fk-list">` + inLinks.map(l => {{
                    const sid = typeof l.source==='object'?l.source.id:l.source;
                    return `<div class="graph-fk-item" onclick="pushGraphLevel('${{sid}}')">
                        <span class="fk-direction fk-in">← FK entrando</span>
                        <div class="fk-table">${{sid}}</div>
                        <div class="fk-cols">${{l.label}}</div>
                    </div>`;
                }}).join("") + `</div>`;
            }}

            html += `
                <div style="display:flex;gap:6px;margin-top:12px;">
                    <button onclick="openTableModal('${{d.id}}')"
                        style="flex:1;padding:7px;background:var(--bg);color:var(--text);border:1px solid var(--border);border-radius:5px;cursor:pointer;font-size:0.72rem;">
                        Ver Detalhes
                    </button>
                    ${{d.role !== 'root' ? `<button onclick="pushGraphLevel('${{d.id}}')"
                        style="flex:1;padding:7px;background:var(--primary);color:#000;border:none;border-radius:5px;cursor:pointer;font-size:0.72rem;font-weight:700;">
                        Explorar →
                    </button>` : ''}}
                </div>`;

            document.getElementById("graph-node-info").innerHTML = html;
        }}

        let graphStack = [];

        function updateGraphBreadcrumb() {{
            const title = graphStack.map((s, i) => {{
                const cls = i === graphStack.length-1 ? 'style="color:var(--primary);font-weight:700;"' : 'style="color:var(--text-muted);cursor:pointer;" onclick="popGraphTo(' + i + ')"';
                return `<span ${{cls}}>${{s.tableName}}</span>`;
            }}).join(' <span style="color:var(--border)">›</span> ');
            document.getElementById("graph-modal-title").innerHTML = title;
        }}

        function popGraphTo(idx) {{
            graphStack = graphStack.slice(0, idx + 1);
            const top = graphStack[graphStack.length - 1];
            currentGraphTable = top.tableName;
            document.getElementById("graph-node-info").innerHTML = '<div class="graph-info-placeholder">Clique em um nó para ver detalhes</div>';
            updateGraphBreadcrumb();
            renderGraph(top.tableName, currentGraphDepth);
        }}

        function pushGraphLevel(tableName) {{
            const clean = tableName.includes('.') ? tableName.split('.')[1] : tableName;
            graphStack.push({{ tableName: clean }});
            currentGraphTable = clean;
            document.getElementById("graph-node-info").innerHTML = '<div class="graph-info-placeholder">Clique em um nó para ver detalhes</div>';
            updateGraphBreadcrumb();
            renderGraph(clean, currentGraphDepth);
        }}

        function setGraphDepth(depth, btn) {{
            depth = Math.min(2, Math.max(1, depth));
            document.querySelectorAll(".depth-btn").forEach(b => b.classList.remove("active"));
            btn.classList.add("active");
            currentGraphDepth = depth;
            if (currentGraphTable) renderGraph(currentGraphTable, depth);
        }}

        function openRelationshipGraph(tableName) {{
            const cleanName = tableName.includes('.') ? tableName.split('.')[1] : tableName;
            const graphOverlay = document.getElementById("graph-modal-overlay");
            const graphWasOpen = graphOverlay.classList.contains("active");

            // Ao abrir o grafo a partir dos detalhes, os dois overlays não podem
            // ficar empilhados: o grafo assume o foco e os detalhes são fechados.
            closeAllTableModals();

            if (graphWasOpen && graphStack.length > 0) {{
                // Mantém o caminho já percorrido. Se a tabela já estiver no
                // breadcrumb, volta até ela em vez de criar uma entrada duplicada.
                const existingIndex = graphStack.findIndex(s => s.tableName === cleanName);
                graphStack = existingIndex >= 0
                    ? graphStack.slice(0, existingIndex + 1)
                    : [...graphStack, {{ tableName: cleanName }}];
            }} else {{
                currentGraphDepth = 1;
                graphStack = [{{ tableName: cleanName }}];
            }}

            currentGraphTable = cleanName;
            document.querySelectorAll(".depth-btn").forEach((b, i) =>
                b.classList.toggle("active", i === currentGraphDepth - 1)
            );
            updateGraphBreadcrumb();
            document.getElementById("graph-node-info").innerHTML = '<div class="graph-info-placeholder">Clique em um nó para ver detalhes</div>';
            graphOverlay.classList.add("active");
            requestAnimationFrame(() => renderGraph(cleanName, currentGraphDepth));
        }}

        function closeGraphModal() {{
            document.getElementById("graph-modal-overlay").classList.remove("active");
            if (graphSimulation) {{ graphSimulation.stop(); graphSimulation = null; }}
            const tt = document.getElementById("graph-fk-tooltip");
            if (tt) tt.remove();
            graphStack = [];
        }}

        document.addEventListener("keydown", function(e) {{
            if (e.key === "Escape") {{
                if (document.getElementById("graph-modal-overlay").classList.contains("active")) {{
                    if (graphStack.length > 1) {{ graphStack.pop(); popGraphTo(graphStack.length-1); }}
                    else closeGraphModal();
                }} else {{
                    closeTableModal();
                }}
            }}
        }});

        document.getElementById("search-macro").addEventListener("input", (e) => {{ macroQuery = e.target.value; applyFilters(); }});
        document.getElementById("search-theme").addEventListener("input", (e) => {{ themeQuery = e.target.value; applyFilters(); }});
        window.addEventListener("resize", () => {{ render(); }});
        
        // Inicialização
        setTimeout(() => {{ 
            render(); 
            buildLegend(); 
            updateSidebar(null);
            findings.forEach(normalizeFinding);
            updateFindingsCount();
        }}, 100);
    </script>
</body>
</html>
"""
    with open(out_path, "w", encoding="utf-8") as f: f.write(html)