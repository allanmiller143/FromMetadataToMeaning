"""Interface compacta do Step 3, sem alterar os arquivos de resultado."""
import json

import pandas as pd
import streamlit as st

from .llm_common import RUNS, run_status, table_names, topics_path, preview_format_repairs, next_run_order

from .config.settings import MODEL_CONFIGS

MODELS = {
    config["label"]: (model_id, config["script"])
    for model_id, config in MODEL_CONFIGS.items()
}


def render_run_controls(data_dir, app_dir, run_script):
    st.header("Step 3: Classificação temática")

    metadata_path = data_dir / "step2_output" / "metadata.json"
    output_dir = data_dir / "step3_output"
    if not metadata_path.exists():
        st.caption("Metadados do Step 2 ainda não disponíveis.")
        return
    try:
        with metadata_path.open("r", encoding="utf-8") as f:
            expected = table_names(json.load(f))
    except (ValueError, OSError, AttributeError) as exc:
        st.error(f"Metadados inválidos: {exc}")
        return

    def current_status():
        return {
            (name, run): run_status(output_dir, model_id, run, expected)
            for name, (model_id, _) in MODELS.items()
            for run in RUNS
        }

    def show_status(container):
        states = current_status()
        rows = []
        for name in MODELS:
            row = {"Modelo": name}
            for run in RUNS:
                state, done, detail = states[name, run]
                row[f"Run {run}"] = f"{done}/{len(expected)} · {state}"
            rows.append(row)
        container.dataframe(rows, use_container_width=True, hide_index=True, height=144)

    status_container = st.empty()
    show_status(status_container)
    status = current_status()
    legacy_allowed = False
    if any(v[0] == "Parcial (legado)" for v in status.values()):
        with st.expander("Retomada de runs antigas"):
            st.caption("Não é possível verificar o prompt e os metadados usados nessas runs.")
            legacy_allowed = st.checkbox(
                "Confirmo que a configuração atual é a mesma.",
                key=f"legacy_resume_{data_dir.name}",
            )

    col1, col2 = st.columns(2)
    with col1:
        selected_model = st.selectbox(
            "Modelo", list(MODELS), key=f"llm_model_{data_dir.name}"
        )
    with col2:
        selected_run = st.selectbox(
            "Execução", ["Próxima pendente", *RUNS],
            format_func=lambda v: v if isinstance(v, str) else f"Run {v}",
            key=f"llm_run_{data_dir.name}_{selected_model}",
        )
    # Uma passagem por run. Prioriza novas runs; não fica tentando a mesma
    # tabela repetidamente. Runs inválidas/legadas sem confirmação são puladas.
    pending = [
        (name, run)
        for name, (model_id, _) in MODELS.items()
        for run in next_run_order(output_dir, model_id, expected)
        if status[name, run][0] != "Parcial (legado)" or legacy_allowed
    ]
    if selected_run == "Próxima pendente":
        selected_jobs = [(name, run) for name, run in pending if name == selected_model][:1]
    else:
        selected_jobs = (
            [(selected_model, selected_run)]
            if status[selected_model, selected_run][0] != "Concluída" else []
        )

    # Botões com largura natural, sem ocupar toda a tela.
    action1, action2, _ = st.columns([1, 1, 2])
    with action1:
        run_one = st.button("Executar run", type="primary", disabled=not selected_jobs)
    with action2:
        run_all = st.button("Executar pendentes", disabled=not pending)

    jobs = selected_jobs if run_one else pending if run_all else []
    if not jobs:
        return
    overall = st.progress(0.0)
    batch_status = st.empty()
    active_slot = st.empty()
    results = []
    paused_models = set()
    for index, (name, run) in enumerate(jobs, 1):
        state, _, detail = current_status()[name, run]
        if state == "Inválida" or (state == "Parcial (legado)" and not legacy_allowed):
            results.append({"Modelo": name, "Run": run, "Resultado": "Não executada: " + state})
        elif name in paused_models:
            results.append({"Modelo": name, "Run": run, "Resultado": "Adiada: limite 429 do provedor"})
        else:
            _, script_name = MODELS[name]
            batch_status.caption(f"{name} · Run {run} · {index}/{len(jobs)}")
            active_slot.empty()
            with active_slot.container():
                run_progress = st.progress(0.0)
                run_status_text = st.empty()
                ok = run_script(
                    app_dir / "step3" / "models" / script_name,
                    args=[str(run)],
                    live_output=True,
                    progress_bar=run_progress,
                    status_container=run_status_text,
                    extra_env={
                        "ESQUEMAPA_RESUME_LEGACY": "1" if legacy_allowed else "0",
                        "PYTHONIOENCODING": "utf-8",
                    },
                )
            final_state, done, _ = current_status()[name, run]
            if final_state == "Pausada (429)":
                paused_models.add(name)
            result = f"{done}/{len(expected)} · {final_state}"
            if not ok and final_state != "Pausada (429)":
                result += " · execução incompleta"
            results.append({"Modelo": name, "Run": run, "Resultado": result})
        show_status(status_container)
        overall.progress(index / len(jobs))

    if len(jobs) > 1 and all("Concluída" in row["Resultado"] and
                            "incompleta" not in row["Resultado"] for row in results):
        active_slot.empty()
    with st.expander("Resumo do lote", expanded=True):
        st.dataframe(results, hide_index=True, use_container_width=True,
                     height=min(300, 38 * (len(results) + 1)))
    if all("Concluída" in row["Resultado"] and
           "incompleta" not in row["Resultado"] for row in results):
        batch_status.success("Execuções concluídas.")
    else:
        batch_status.caption("Lote finalizado. As runs parciais podem ser retomadas; nenhuma classificação válida foi descartada.")


def render_topics(data_dir):
    """Exibe somente uma run de cada vez; não grava nos JSONs existentes."""
    output_dir = data_dir / "step3_output"
    available = [
        (label, run, topics_path(output_dir, model_id, run))
        for label, (model_id, _) in MODELS.items()
        for run in RUNS
        if topics_path(output_dir, model_id, run).is_file()
    ]
    st.subheader("Temas gerados")
    if not available:
        st.caption("Nenhuma run disponível.")
        return

    key = f"topics_{data_dir.name}"
    col1, col2 = st.columns([1, 2])
    with col1:
        selection = st.selectbox(
            "Run", range(len(available)),
            format_func=lambda i: f"{available[i][0]} · Run {available[i][1]}",
            key=f"{key}_run",
        )
    with col2:
        search = st.text_input(
            "Buscar", placeholder="Nome da tabela ou tema",
            key=f"{key}_search",
        ).strip().casefold()
    label, run, path = available[selection]
    try:
        raw = path.read_bytes()
        data = json.loads(raw)
        if not isinstance(data, dict):
            raise ValueError("O arquivo deve conter um objeto JSON.")
    except (ValueError, OSError) as exc:
        st.error(f"Não foi possível ler {path.name}: {exc}")
        return

    rows = []
    for name, topics in data.items():
        if not isinstance(topics, list):
            topics = [str(topics)]
        strings = [str(t) for t in topics]
        if search and search not in name.casefold() and not any(search in t.casefold() for t in strings):
            continue
        row = {"Tabela": name}
        for i in range(3):
            row[f"Tema {i+1}"] = strings[i] if i < len(strings) else ""
        if len(strings) > 3:
            row["Tema 3"] = " | ".join(strings[2:])
        rows.append(row)

    st.caption(f"{len(rows)} de {len(data)} tabelas · {path.name}")
    st.dataframe(
        pd.DataFrame(rows, columns=["Tabela", "Tema 1", "Tema 2", "Tema 3"]),
        hide_index=True, use_container_width=True, height=360,
    )

    corrected, changed, ambiguous = preview_format_repairs(data)
    if changed or ambiguous:
        with st.expander(f"Revisão de formato · {len(changed)} correções detectadas"):
            st.caption("Somente listas serializadas inequívocas. Os arquivos originais não são alterados.")
            if ambiguous:
                st.warning(f"{len(ambiguous)} tabela(s) exigem revisão manual.")
            if changed:
                preview = [
                    {"Tabela": name, "Antes": json.dumps(data[name], ensure_ascii=False),
                     "Depois": json.dumps(corrected[name], ensure_ascii=False)}
                    for name in changed
                ]
                st.dataframe(preview, hide_index=True, use_container_width=True, height=200)
                st.download_button(
                    "Baixar cópia corrigida",
                    data=json.dumps(corrected, ensure_ascii=False, indent=2).encode("utf-8"),
                    file_name=path.stem + "_corrigido.json", mime="application/json",
                    key=f"{key}_{path.stem}_repair",
                )
    st.download_button("Baixar JSON original", data=raw, file_name=path.name,
                       mime="application/json", key=f"{key}_{path.stem}_original")
