"""Controles do Step 5 e Step 6, sem modificar o runner principal."""
import json
import math

import pandas as pd
import streamlit as st

from .som_storage import (
    MODELS, DEFAULT_GRID, DEFAULT_PARAMS, PARAM_KEYS,
    read_json, validate_grid, validate_params, validate_selection, file_digest, parse_grid_values,
)

LABELS = {"OPENAI": "GPT", "DEEPSEEK": "DeepSeek", "MISTRAL": "Mistral"}
PARAM_LABELS = {"x": "Dimensão X", "y": "Dimensão Y", "sigma": "Sigma",
                "learning_rate": "Learning rate", "iterations": "Iterações"}


def _image(path):
    if path.is_file():
        st.image(str(path), width=650)
    else:
        st.caption("Figura ainda não disponível.")


def _map(path):
    if path.is_file():
        st.components.v1.html(path.read_text(encoding="utf-8"), height=720, scrolling=True)
    else:
        st.caption("Mapa ainda não disponível.")


def _csv(path, height=300):
    if path.is_file():
        st.dataframe(pd.read_csv(path), hide_index=True, use_container_width=True, height=height)
        st.download_button("Baixar CSV", path.read_bytes(), path.name, "text/csv", key=f"download_{path}")
    else:
        st.caption("Resultados ainda não disponíveis.")


def render_som(data_dir, app_dir, run_script):
    st.header("Step 5: Organização temática")
    out = data_dir / "step5_output"
    key = f"som_{data_dir.name}"
    saved = None
    if (out / "som_training.json").exists():
        try:
            saved = read_json(out / "som_training.json")
            st.caption(f"Grade salva: {saved['params']['x']} × {saved['params']['y']} · Run {saved['run']} · "
                       + ", ".join(LABELS.get(m, m) for m in saved["models"]))
        except (ValueError, OSError, KeyError, TypeError):
            st.caption("Não foi possível ler os parâmetros do treinamento anterior.")
            saved = None
    with st.expander("Configuração do treinamento", expanded=not (out / "mapa_interativo_refinado.html").exists()):
        left, right = st.columns([3, 1])
        with left:
            models = st.multiselect("Modelos", list(MODELS), default=list(MODELS),
                                    format_func=lambda m: LABELS[m], key=key+"_models")
        with right:
            run = st.selectbox("Run", [1, 2, 3], key=key+"_run")
        options = {"manual": "Parâmetros manuais", "search": "Busca exaustiva (grade de valores)",
                   "best": "Melhores parâmetros da busca salva"}
        mode = st.radio("Modo", list(options), format_func=options.get, horizontal=True, key=key+"_mode")
        search = None
        if (out / "som_grid_search.json").is_file():
            try:
                search = read_json(out / "som_grid_search.json")
            except (OSError, ValueError):
                pass
        cfg = {"models": models, "run": run, "mode": mode}
        errors = []
        try:
            if mode == "search":
                st.caption("Informe vários valores por campo, separados por vírgula, espaço ou quebra de linha. Use ponto para decimais (ex.: 0.1, 0.25).")
                grid = {}
                previous = search["grid"] if search else DEFAULT_GRID
                examples = {"x": "10, 12, 14", "y": "10, 12", "sigma": "1.0, 2.0, 2.5",
                            "learning_rate": "0.1, 0.25", "iterations": "2000, 5000, 10000"}
                for group in (PARAM_KEYS[:3], PARAM_KEYS[3:]):
                    for col, param in zip(st.columns(len(group)), group):
                        with col:
                            val = st.text_area(
                                PARAM_LABELS[param] + " — candidatos",
                                value=", ".join(map(str, previous[param])),
                                height=80, help="Exemplo: " + examples[param],
                                key=key+"_grid_"+param)
                            grid[param] = val
                cfg["grid"] = validate_grid({k: parse_grid_values(v) for k, v in grid.items()})
                count = math.prod(len(v) for v in cfg["grid"].values())
                st.caption(f"{count:,} combinações · critério original: QE + TE.")
            elif mode == "manual":
                cols = st.columns(5)
                defaults = saved["params"] if saved else DEFAULT_PARAMS
                # Permite transcrever parâmetros antigos, mas não os apresenta como validados.
                if not saved and (out / "som_best_params.json").is_file():
                    try:
                        defaults = validate_params(read_json(out / "som_best_params.json"))
                    except (OSError, ValueError, KeyError, TypeError):
                        defaults = DEFAULT_PARAMS
                params = {}
                for col, param in zip(cols, PARAM_KEYS):
                    with col:
                        integer = param in ("x", "y", "iterations")
                        params[param] = st.number_input(PARAM_LABELS[param],
                            min_value=1 if integer else 0.000001,
                            value=int(defaults[param]) if integer else float(defaults[param]),
                            step=1 if integer else 0.01, key=key+"_manual_"+param,
                            **({} if integer else {"format": "%.6f"}))
                cfg["params"] = validate_params(params)
            else:
                if not search:
                    errors.append("Nenhuma busca com manifesto disponível. Execute a busca ou use parâmetros manuais.")
                else:
                    st.dataframe([search["best"]], hide_index=True, use_container_width=True)
                    st.caption("A correspondência dos embeddings será verificada antes do treinamento.")
        except (ValueError, KeyError, TypeError) as e:
            errors.append(str(e))
        try:
            sources = validate_selection(data_dir, models, run)
            partial = [
                f"{LABELS.get(src['model'], src['model'])}: "
                f"{src['tables_with_topics']}/{src['expected_tables']}"
                for src in sources
                if src["tables_with_topics"] < src["expected_tables"]
            ]
            if partial:
                st.caption("Runs parciais (permitidas): " + " · ".join(partial)
                           + ". Serão usados os temas disponíveis.")
        except (OSError, ValueError, TypeError, KeyError, AttributeError) as e:
            errors.append(str(e))
        if models != list(MODELS) or run != 1:
            st.caption("Configuração alternativa à metodologia principal (três modelos, Run 1).")
        replace = True
        if (out / "mapa_interativo_refinado.html").exists() or (out / "som_state.npz").exists():
            replace = st.checkbox("Substituir os resultados atuais deste dataset", key=key+"_replace")
        if errors:
            st.caption(" · ".join(errors))
        cache_exists = (out / "theme_embeddings.npy").is_file()
        st.caption("Embeddings: " + ("cache existente (será reutilizado)." if cache_exists
                                    else "serão gerados na primeira execução."))
        a, b, _ = st.columns([2, 3, 2])
        disabled = bool(errors) or not replace
        train_clicked = a.button("Buscar e treinar" if mode == "search" else "Treinar SOM",
                                 type="primary", disabled=disabled, key=key+"_start")
        regenerate_clicked = False
        if cache_exists and mode != "best":
            regenerate_clicked = b.button("Regenerar embeddings e treinar",
                disabled=disabled, key=key+"_regenerate",
                help="Substitui o cache existente após gerar todos os embeddings; consome API.")
        if train_clicked or regenerate_clicked:
            cfg["regenerate_embeddings"] = regenerate_clicked
            with st.spinner("Executando SOM..."):
                ok = run_script(app_dir / "step5" / "SOM.py", live_output=True,
                                extra_env={"ESQUEMAPA_SOM_CONFIG": json.dumps(cfg), "PYTHONIOENCODING": "utf-8"})
            if ok and (out / "som_state.npz").is_file():
                st.success("SOM treinado e grade salva.")
            else:
                st.error("O treinamento não foi concluído. Consulte os logs.")
    if (out / "som_training.json").exists():
        try:
            record = read_json(out / "som_training.json")
            metrics = record["metrics"]
            a, b, c, d = st.columns(4)
            a.metric("Grade", f"{record['params']['x']} × {record['params']['y']}")
            b.metric("Temas distintos", record["distinct_themes"])
            c.metric("QE", f"{metrics['qe']:.4f}")
            d.metric("TE", f"{metrics['te']:.4f}")
        except (OSError, ValueError, KeyError, TypeError):
            pass
    if not (out / "som_state.npz").is_file() and (out / "mapa_interativo_refinado.html").is_file():
        st.caption("Mapa legado disponível. Para executar o Step 6, é necessário gerar uma grade persistida.")
    # Mantém as visualizações originais do Streamlit.
    tab1, tab2, tab3 = st.tabs(
        ["Mapa Interativo", "Macrotemas", "U-Matrix"]
    )

    with tab1:
        html_file = out / "mapa_interativo_refinado.html"
        if html_file.exists():
            try:
                with html_file.open("r", encoding="utf-8") as f:
                    st.components.v1.html(
                        f.read(), height=800, scrolling=True
                    )
            except Exception as e:
                st.warning(f"Falha ao abrir HTML do mapa: {e}")
        else:
            st.info("Mapa interativo ainda não disponível.")

    with tab2:
        img2 = out / "fig_top_macrothemes.png"
        if img2.exists():
            st.image(str(img2))
        else:
            st.info("Macrotemas ainda não gerados.")

    with tab3:
        img1 = out / "fig_umatrix_hex_colmeia.png"
        if img1.exists():
            st.image(str(img1))
        else:
            st.info("U-Matrix ainda não gerada.")

    # Configuração e rastreabilidade continuam acessíveis sem nova aba.
    if (out / "som_training.json").is_file() or (out / "som_grid_search.csv").is_file():
        with st.expander("Detalhes do treinamento", expanded=False):
            if (out / "som_training.json").is_file():
                st.json(read_json(out / "som_training.json"))
                st.download_button("Baixar configuração treinada", (out / "som_training.json").read_bytes(),
                                   "som_training.json", "application/json", key=key+"_dl_config")
            if (out / "som_grid_search.csv").is_file():
                _csv(out / "som_grid_search.csv")
            if (out / "som_grid_search.json").is_file():
                st.download_button("Baixar grade de busca", (out / "som_grid_search.json").read_bytes(),
                                   "som_grid_search.json", "application/json", key=key+"_dl_grid")


def render_regions(data_dir, app_dir, run_script):
    st.header("Step 6: Regiões temáticas")
    st.caption("Etapa opcional · agrupamento de neurônios de um SOM já treinado.")
    som_path = data_dir / "step5_output" / "som_state.npz"
    out = data_dir / "step6_output"
    key = f"regions_{data_dir.name}"
    if not som_path.is_file():
        st.caption("Treine e salve a grade no Step 5 para utilizar esta etapa.")
        return
    source_hash = file_digest(som_path)
    def matching():
        try:
            return read_json(out / "regions_manifest.json")["som_state_sha256"] == source_hash
        except (OSError, ValueError, KeyError, TypeError):
            return False
    current = matching()
    if not current and (out / "regions_manifest.json").exists():
        st.caption("As regiões existentes pertencem a uma grade anterior. Gere novamente para a grade atual.")
    with st.expander("Configuração das regiões"):
        a, b = st.columns(2)
        k_min = a.number_input("K mínimo", min_value=2, value=8, step=1, key=key+"_kmin")
        k_max = b.number_input("K máximo", min_value=2, value=50, step=1, key=key+"_kmax")
        st.caption("Padrão original: 8–50. Para grades pequenas, ajuste a faixa se necessário.")
    if st.button("Gerar regiões" if not current else "Recalcular regiões",
                 type="primary", key=key+"_run", disabled=k_min > k_max):
        with st.spinner("Agrupando neurônios..."):
            ok = run_script(app_dir / "step6" / "cluster_regions.py", live_output=True,
                            extra_env={"PYTHONIOENCODING": "utf-8", "ESQUEMAPA_REGIONS_CONFIG": json.dumps({"k_min": k_min, "k_max": k_max})})
        if ok and matching():
            st.success("Regiões geradas.")
        else:
            st.error("O agrupamento não foi concluído. Consulte os logs.")
    if not matching():
        return
    record = read_json(out / "regions_manifest.json")
    st.caption(f"Watershed: K={record['k_watershed']} · Hierárquico: K={record['k_hierarchical']}")
    tabs = st.tabs(["Mapa com regiões", "Comparação", "Relatórios"])
    with tabs[0]:
        _map(out / "mapa_interativo_regioes.html")
    with tabs[1]:
        _image(out / "comparacao_regioes.png")
        with st.expander("Regiões nomeadas"):
            _image(out / "regioes_hier_nomes.png")
    with tabs[2]:
        _csv(out / "regioes_hier_resumo.csv")
        with st.expander("Relatório detalhado"):
            report = out / "regioes_hier_relatorio.md"
            if report.is_file():
                with st.container(height=300):
                    st.markdown(report.read_text(encoding="utf-8"))
                st.download_button("Baixar relatório", report.read_bytes(), report.name, "text/markdown")
        with st.expander("Temas por região"):
            method = st.radio("Método", ["hier", "ws"], format_func=lambda m: {"hier": "Hierárquico", "ws": "Watershed"}[m], horizontal=True, key=key+"_method")
            _csv(out / f"regioes_temas_{method}.csv")
