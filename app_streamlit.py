import sys
import time
import queue
import subprocess
from pathlib import Path
from threading import Thread
from collections import deque
import pandas as pd
import streamlit as st
from dotenv import load_dotenv
import os
import re

# =========================================================
# CONFIG
# =========================================================
st.set_page_config(page_title="EsqueMapa", layout="wide")


ROOT_DIR = Path(__file__).resolve().parent
APP_DIR = ROOT_DIR / "app"


load_dotenv(ROOT_DIR / ".env")

from app.step3.config.settings import MODEL_CONFIGS
from app.ui_helpers import PipelineProgress, page_table, show_log



# =========================================================
# SAFE UI HELPERS
# =========================================================
def safe_ui_call(func, *args, **kwargs):
    try:
        func(*args, **kwargs)
        return True
    except Exception:
        return False


def enqueue_output(stream, out_queue):
    try:
        for line in iter(stream.readline, ""):
            out_queue.put(line)
    except Exception:
        pass
    finally:
        try:
            stream.close()
        except Exception:
            pass


# =========================================================
# SUBPROCESS RUNNER
# =========================================================
def run_script(
    script_path,
    args=None,
    live_output=True,
    progress_bar=None,
    status_container=None,
    extra_env=None,
    log_sink=None,
):
    """Uma área de status por execução; detalhes limitados e recolhidos."""
    if not Path(script_path).is_file():
        st.error(f"Script não encontrado: {script_path}")
        return False

    cmd = [sys.executable or "python", "-u", str(script_path)]
    if args:
        cmd.extend(str(a) for a in args)

    script_env = os.environ.copy()
    script_env.update(st.session_state.get("api_credentials", {}))
    if extra_env:
        script_env.update(extra_env)
    script_env["ESQUEMAPA_DATASET"] = selected_dataset
    script_env["PYTHONIOENCODING"] = "utf-8"
    script_env["PYTHONUNBUFFERED"] = "1"
    script_env["PYTHONPATH"] = os.pathsep.join(
        p for p in [str(ROOT_DIR), script_env.get("PYTHONPATH")] if p
    )
    secrets = sorted({
        v for k, v in script_env.items()
        if v and (k.endswith("_API_KEY") or k in ("PG_PASS", "MYSQL_PASS"))
    }, key=len, reverse=True)

    def redact(line):
        for secret in secrets:
            line = line.replace(secret, "***")
        return line

    slot = status_container if status_container is not None else st.empty()
    with slot.container():
        phase_slot = st.empty()
        count_slot = st.empty()
        bar_slot = st.empty()
        detail_slot = st.empty()
        timer_slot = st.empty()
    bar = progress_bar
    progress = PipelineProgress(Path(script_path).name)
    stdout_tail = deque(maxlen=200)
    stderr_tail = deque(maxlen=100)
    stdout_queue = queue.Queue()
    stderr_queue = queue.Queue()
    last_flush = 0.0
    process = None
    return_code = None
    rendered = None

    def consume():
        for q, tail, is_stdout in (
            (stdout_queue, stdout_tail, True),
            (stderr_queue, stderr_tail, False),
        ):
            for _ in range(500):
                try:
                    line = q.get_nowait()
                except queue.Empty:
                    break
                line = redact(line).strip()
                if not line:
                    continue
                if is_stdout:
                    progress.feed(line)
                if not line.startswith(("PROGRESS_TOTAL:", "PROGRESS_CURRENT:")):
                    tail.append(line[:4000])

    def refresh(final=False):
        nonlocal bar, rendered
        phase, count, detail, fraction, elapsed = progress.snapshot()
        if final:
            if progress.deadline is not None:
                detail = progress.wait_label
            phase = ("Execução concluída" if return_code == 0 else
                     f"Execução não concluída (código {return_code})" if return_code is not None else
                     "Falha na execução")
            if return_code == 0 and progress.failed:
                phase = "Execução encerrada com ocorrências"
            if return_code != 0:
                detail = (detail + " · " if detail else "") + "Consulte os detalhes da execução."
            elif not progress.failed:
                detail = ""
        state = (phase, count, detail, fraction, elapsed)
        if state == rendered:
            return
        previous = rendered or (None,)*5
        if phase != previous[0]:
            phase_slot.markdown("**" + phase + "**")
        if count != previous[1]:
            if count:
                count_slot.text(count)
            else:
                count_slot.empty()
        if fraction != previous[3]:
            if fraction is not None:
                if bar is None:
                    bar = bar_slot.progress(fraction)
                else:
                    bar.progress(fraction)
            elif bar is not None:
                bar.empty()
                bar = None
        if detail != previous[2]:
            if detail and live_output:
                detail_slot.text(detail)
            else:
                detail_slot.empty()
        if elapsed != previous[4]:
            timer_slot.caption("Tempo decorrido: " + elapsed)
        rendered = state

    refresh()
    try:
        process = subprocess.Popen(
            cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            stdin=subprocess.DEVNULL, text=True, encoding="utf-8",
            errors="replace", cwd=str(ROOT_DIR), bufsize=1, env=script_env,
        )
        threads = [
            Thread(target=enqueue_output, args=(process.stdout, stdout_queue), daemon=True),
            Thread(target=enqueue_output, args=(process.stderr, stderr_queue), daemon=True),
        ]
        for thread in threads:
            thread.start()
        while process.poll() is None:
            consume()
            now = time.monotonic()
            if now - last_flush >= 0.25:
                refresh()
                last_flush = now
            time.sleep(0.05)
        for thread in threads:
            thread.join(timeout=2)
        while not stdout_queue.empty() or not stderr_queue.empty():
            consume()
        return_code = process.wait()
        refresh(final=True)
    except Exception as exc:
        stderr_tail.append(redact(str(exc))[:4000])
        refresh(final=True)
    finally:
        if process is not None and process.poll() is None:
            try:
                process.terminate()
                process.wait(timeout=3)
            except subprocess.TimeoutExpired:
                process.kill()
            except OSError:
                pass

    log = "\n".join(stdout_tail)
    if stderr_tail:
        log += "\n\n--- stderr ---\n" + "\n".join(stderr_tail)
    if log_sink is not None:
        log_sink.update({"log": log, "return_code": return_code})
    elif log:
        with st.expander("Detalhes da execução", expanded=False):
            show_log(log, key=f"log_{selected_dataset}_{Path(script_path).stem}")
    return return_code == 0


# =========================================================
# SIDEBAR
# =========================================================
st.sidebar.title("EsqueMapa")

# =========================================================
# DATASETS
# =========================================================
DATA_ROOT = ROOT_DIR / "data"
DATA_ROOT.mkdir(parents=True, exist_ok=True)

# Detecta automaticamente as bases existentes
datasets = sorted([
    folder.name
    for folder in DATA_ROOT.iterdir()
    if folder.is_dir()
    and not folder.name.startswith(".")
])

# Cadastro de nova base
with st.sidebar.expander("Adicionar nova base"):
    new_dataset = st.text_input(
        "Nome da base",
        placeholder="ex: adventureworks"
    )

    if st.button("Criar base"):

        name = new_dataset.strip()

        if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]*", name):
            st.error(
                "Utilize apenas letras, números, "
                "hífens e underscores."
            )

        elif (DATA_ROOT / name).exists():
            st.warning("Essa base já existe.")

        else:
            (DATA_ROOT / name).mkdir()

            st.session_state["new_dataset_selection"] = name
            st.rerun()

# Verifica se existem bases
if not datasets:
    st.info("Crie uma base de dados para começar.")
    st.stop()

# Seleciona automaticamente uma base recém-criada
if "new_dataset_selection" in st.session_state:
    st.session_state["dataset_selector"] = (
        st.session_state.pop("new_dataset_selection")
    )

selected_dataset = st.sidebar.selectbox(
    "Selecione o Dataset:",
    datasets,
    key="dataset_selector"
)

DATA_DIR = DATA_ROOT / selected_dataset

# =========================================================
# CONFIGURAÇÕES POR DATASET
# =========================================================
if "dataset_connections" not in st.session_state:
    st.session_state["dataset_connections"] = {}

dataset_connections = st.session_state["dataset_connections"]

# Credenciais globais da sessão; seleção de modelos por dataset.
if "api_credentials" not in st.session_state:
    st.session_state["api_credentials"] = {
        cfg["api_key_env"]: os.getenv(cfg["api_key_env"], "")
        for cfg in MODEL_CONFIGS.values()
    }
if "dataset_models" not in st.session_state:
    st.session_state["dataset_models"] = {}

steps = [
    "0. Configurações",
    "1. Extração",
    "2. Filtragem",
    "3. LLMs",
    "4. Consistência",
    "5. SOM",
    "6. Regiões (opcional)",
    "Informações Gerais",
]

# Define a página inicial somente na primeira visita/troca de dataset.
# As interações na página não sobrescrevem a navegação manual.
if st.session_state.get("navigation_dataset") != selected_dataset:
    st.session_state["navigation_dataset"] = selected_dataset
    has_map = (DATA_DIR / "step5_output" / "mapa_interativo_refinado.html").is_file()
    st.session_state["pipeline_step"] = "5. SOM" if has_map else "0. Configurações"

step = st.sidebar.radio("Selecione o Step:", steps, key="pipeline_step")

# =========================================================
# Informações Gerais
# =========================================================
if step == "Informações Gerais":
    st.title("EsqueMapa")

    st.markdown(
"""
Esta aplicação demonstra um pipeline para **mostrar o que existe em um banco de dados**
com apoio de **Modelos de Linguagem de Grande Escala (LLMs)** e **Mapas Auto-Organizáveis (SOM)**.

A ideia do fluxo é analisar os **metadados das tabelas**, identificar **sobre o que cada tabela trata**
e, depois, agrupar esses temas em uma visão mais ampla da base, facilitando a exploração do conteúdo do banco.
"""
    )

    st.info(
        "A demo foi pensada para funcionar como um pipeline geral. "
        "A lógica pode ser aplicada a diferentes bases de dados, desde que haja acesso aos metadados necessários."
    )

    st.divider()

    st.subheader("O que o pipeline faz")
    st.markdown(
        """
Em vez de depender de documentação manual ou conhecimento prévio do domínio, o pipeline utiliza
**schema**, **estatísticas descritivas**, **características das colunas** e **amostras de dados**
para inferir sobre o conteúdo de cada tabela.

Depois disso, ele compara múltiplas execuções de LLMs para medir consistência e usa **SOM**
para agrupar os temas encontrados em uma estrutura visual e explorável.
"""
    )

    st.divider()

    st.subheader("Etapas")
    st.markdown(
        """
### 1. Extração
Coleta os metadados das tabelas diretamente do banco de dados.
Dependendo da configuração, essa etapa inclui nome do schema, nome da tabela, número de linhas,
chaves, tipos de colunas, nulabilidade, estatísticas descritivas e pequenas amostras de registros.

### 2. Filtragem
Remove tabelas que não agregam valor para a análise, como tabelas vazias ou artefatos que inviabilizam
a interpretação semântica posterior.

### 3. Classificação com LLMs
Envia os metadados de cada tabela para um ou mais modelos de linguagem,
pedindo que eles gerem temas curtos e interpretáveis que representem o conteúdo da tabela.

Essa etapa pode ser executada múltiplas vezes por modelo, o que permite observar
se as respostas permanecem estáveis ou variam entre execuções.

### 4. Consistência
Compara as classificações geradas pelas LLMs usando duas perspectivas:
**lexical**, baseada em palavras exatas, e **semântica**, baseada em embeddings e similaridade conceitual.

Aqui o objetivo é verificar tanto a estabilidade de um mesmo modelo em execuções repetidas
quanto a convergência entre modelos diferentes.

### 5. SOM
Agrupa os temas identificados em uma estrutura topológica bidimensional usando
**Self-Organizing Maps**, facilitando a visualização de macrotemas, regiões densas e relações de proximidade entre conceitos.

### 6. Regiões (opcional)
Agrupa os neurônios de uma grade já treinada, sem refazer o SOM.
"""
    )

    st.divider()

    st.subheader("O que você encontra em cada step")
    st.markdown(
        """
- **Step 1 — Extração:** geração dos arquivos de metadados que representam cada tabela.
- **Step 2 — Filtragem:** limpeza do conjunto de entrada para evitar ruído desnecessário.
- **Step 3 — LLMs:** produção dos temas por tabela para cada modelo e execução.
- **Step 4 — Consistência:** cálculo das métricas de estabilidade e concordância.
- **Step 5 — SOM:** agrupamento temático e visualização da macroestrutura semântica da base.
- **Step 6 — Regiões (opcional):** agrupamento de neurônios do SOM já treinado.
"""
    )

    st.divider()

    st.subheader("Como usar a demo")
    st.markdown(
        """
Use o menu lateral para navegar entre as etapas do pipeline.
A ideia é acompanhar o fluxo desde a **extração dos metadados** até a **organização temática final**.

Cada etapa produz artefatos intermediários que alimentam a próxima, permitindo observar
não apenas o resultado final, mas também como a informação é transformada ao longo do processo.
"""
    )


# =========================================================
# STEP 0
# =========================================================
elif step == "0. Configurações":
    st.header("Step 0: Configurações")

    st.write(f"Dataset selecionado: **{selected_dataset}**")

    st.divider()

    # =====================================================
    # CONEXÃO COM O BANCO
    # =====================================================
    st.subheader("Conexão com o banco de dados")

    saved = dataset_connections.get(selected_dataset, {})

    dbms = st.radio(
        "Sistema gerenciador",
        ["PostgreSQL", "MySQL"],
        index=1 if saved.get("dbms") == "MySQL" else 0,
        horizontal=True,
        key=f"config_dbms_{selected_dataset}"
    )

    prefix = "PG" if dbms == "PostgreSQL" else "MYSQL"

    default_port = 5433 if dbms == "PostgreSQL" else 3306
    default_user = "postgres" if dbms == "PostgreSQL" else "root"

    # Utiliza configurações salvas apenas para o SGBD correspondente
    current = saved if saved.get("dbms") == dbms else {}

    key_prefix = f"config_{selected_dataset}_{prefix}"

    env_port = os.getenv(f"{prefix}_PORT") or str(default_port)

    try:
        initial_port = int(current.get("port", env_port))

        if not 1 <= initial_port <= 65535:
            initial_port = default_port

    except (ValueError, TypeError):
        initial_port = default_port

    with st.form(key=f"{key_prefix}_form"):

        col1, col2 = st.columns([3, 1])

        with col1:
            db_host = st.text_input(
                "Host",
                value=current.get(
                    "host",
                    os.getenv(f"{prefix}_HOST") or "localhost"
                )
            )

        with col2:
            db_port = st.number_input(
                "Porta",
                min_value=1,
                max_value=65535,
                value=initial_port,
                step=1
            )

        db_name = st.text_input(
            "Nome do banco de dados",
            value=current.get("database", selected_dataset),
            help="Nome real do banco existente no servidor."
        )

        col1, col2 = st.columns(2)

        with col1:
            db_user = st.text_input(
                "Usuário",
                value=current.get(
                    "user",
                    os.getenv(f"{prefix}_USER") or default_user
                )
            )

        with col2:
            db_password = st.text_input(
                "Senha",
                type="password",
                value=current.get(
                    "password",
                    os.getenv(f"{prefix}_PASS") or ""
                )
            )

        save_clicked = st.form_submit_button(
            "Testar e salvar conexão",
            type="primary"
        )

    # =====================================================
    # TESTE E ARMAZENAMENTO DA CONEXÃO
    # =====================================================
    if save_clicked:

        if not all([
            db_host.strip(),
            db_name.strip(),
            db_user.strip()
        ]):
            st.error("Preencha o host, o banco e o usuário.")

        else:
            engine = None

            with st.spinner("Testando conexão..."):

                try:
                    from sqlalchemy import create_engine, text
                    from sqlalchemy.engine import URL

                    driver = (
                        "postgresql"
                        if dbms == "PostgreSQL"
                        else "mysql+pymysql"
                    )

                    connection_url = URL.create(
                        drivername=driver,
                        username=db_user.strip(),
                        password=db_password,
                        host=db_host.strip(),
                        port=int(db_port),
                        database=db_name.strip()
                    )

                    engine = create_engine(
                        connection_url,
                        pool_pre_ping=True,
                        connect_args={"connect_timeout": 10}
                    )

                    with engine.connect() as conn:
                        conn.execute(text("SELECT 1"))

                    dataset_connections[selected_dataset] = {
                        "dbms": dbms,
                        "host": db_host.strip(),
                        "port": int(db_port),
                        "database": db_name.strip(),
                        "user": db_user.strip(),
                        "password": db_password
                    }

                    st.success(
                        "Conexão estabelecida e configurações salvas!"
                    )

                except Exception as e:
                    message = str(e)

                    if db_password:
                        message = message.replace(
                            db_password,
                            "***"
                        )

                    st.error("Não foi possível conectar ao banco.")
                    st.code(message, language="text")

                finally:
                    if engine is not None:
                        engine.dispose()

    # =====================================================
    # STATUS DA CONFIGURAÇÃO
    # =====================================================
    saved = dataset_connections.get(selected_dataset)

    if saved:
        st.success("Este dataset possui uma conexão configurada.")

        st.caption(
            f"{saved['dbms']} | "
            f"{saved['host']}:{saved['port']} | "
            f"{saved['database']}"
        )

    else:
        st.warning("Nenhuma conexão configurada para este dataset.")

    # =====================================================
    # MODELOS E CHAVES DE API
    # =====================================================
    st.divider()
    st.subheader("Modelos e APIs")
    credentials = st.session_state["api_credentials"]
    selected_models = st.session_state["dataset_models"].get(
        selected_dataset, list(MODEL_CONFIGS)
    )
    with st.form(key=f"api_config_{selected_dataset}"):
        enabled = st.multiselect(
            "Modelos para classificação (Step 3)",
            list(MODEL_CONFIGS),
            default=selected_models,
            format_func=lambda m: MODEL_CONFIGS[m]["label"],
        )
        new_credentials = {}
        for model_id, model in MODEL_CONFIGS.items():
            env_name = model["api_key_env"]
            label = model["label"] + " — chave de API"
            if model_id == "OPENAI":
                label = "OpenAI — chave de API (LLM e embeddings)"
            new_credentials[env_name] = st.text_input(
                label, type="password", value=credentials.get(env_name, ""),
                key=f"api_form_{selected_dataset}_{model_id}",
            ).strip()
        st.caption("A chave OpenAI também é usada nos embeddings dos Steps 4 e 5, "
                   "mesmo se GPT estiver desmarcado. Os modelos e parâmetros científicos permanecem os mesmos.")
        save_api = st.form_submit_button("Salvar configurações", type="primary")
    if save_api:
        st.session_state["api_credentials"] = new_credentials
        st.session_state["dataset_models"][selected_dataset] = enabled
        st.success("Configurações salvas nesta sessão.")
    st.caption("Chaves compartilhadas entre datasets durante a sessão; "
               "seleção de modelos por dataset. Nenhuma chave é gravada no disco. "
               "O .env continua opcional como configuração inicial.")


# =========================================================
# STEP 1
# =========================================================
elif step == "1. Extração":
    st.header("Step 1: Extração de Metadados")

    st.write(f"Dataset selecionado: **{selected_dataset}**")

    output_dir = DATA_DIR / "step1_output"
    output_file = output_dir / "tables_summary_advanced.csv"

    config = dataset_connections.get(selected_dataset)

    # =====================================================
    # VERIFICAÇÃO DA CONFIGURAÇÃO
    # =====================================================
    extracted = output_file.is_file() or (output_dir / "metadata.json").is_file()
    if config:
        st.caption(f"{config['dbms']} · {config['database']} · {config['host']}:{config['port']}")
    elif not extracted:
        st.caption("Configure a conexão no Step 0 para iniciar a extração.")

    if config and st.button("Executar extração", type="primary"):

        if config["dbms"] == "PostgreSQL":

            prefix = "PG"
            script = APP_DIR / "step1" / "extract_metadata.py"

        else:

            prefix = "MYSQL"
            script = APP_DIR / "step1" / "extract_metadata_mysql.py"

        connection_env = {
            f"{prefix}_HOST": config["host"],
            f"{prefix}_PORT": str(config["port"]),
            f"{prefix}_DB": config["database"],
            f"{prefix}_USER": config["user"],
            f"{prefix}_PASS": config["password"]
        }

        with st.spinner("Executando extração..."):

            ok = run_script(
                script,
                live_output=True,
                extra_env=connection_env
            )

        if ok and not output_file.exists():

            st.error(
                "O script terminou, mas o arquivo "
                "de saída não foi encontrado."
            )


    # =====================================================
    # RESULTADOS
    # =====================================================
    st.divider()

    if output_file.exists():

        st.subheader("Resumo das Tabelas Extraídas")

        try:

            df = pd.read_csv(output_file)

            st.metric("Total de tabelas", len(df))

            page_table(df, key=f"extract_{selected_dataset}")

        except Exception as e:

            st.warning(f"Falha ao abrir o CSV de saída: {e}")

    elif extracted:
        st.caption("Metadados extraídos disponíveis; CSV de resumo não encontrado.")
    else:
        st.caption("Nenhuma extração disponível para este dataset.")


# =========================================================
# STEP 2
# =========================================================
elif step == "2. Filtragem":
    st.header("Step 2: Filtragem de Metadados")
    keep_empty_tables = st.checkbox(
        "Manter tabelas vazias",
        value=True,
        key=f"keep_empty_tables_{selected_dataset}",
        help="Desmarque para remover apenas tabelas com row_count = 0."
    )

    if st.button("Executar Filtragem"):
        script = APP_DIR / "step2" / "filter_metadata.py"

        with st.spinner("Executando filtragem..."):
            ok = run_script(
                script,
                live_output=True,
                extra_env={"ESQUEMAPA_KEEP_EMPTY_TABLES": "1" if keep_empty_tables else "0"}
            )

    # Contagens reais dos arquivos já produzidos; não estima progresso.
    import json
    input_meta = DATA_DIR / "step1_output" / "metadata.json"
    filtered_meta = DATA_DIR / "step2_output" / "metadata.json"
    def metadata_count(path):
        try:
            value = json.loads(path.read_text(encoding="utf-8"))
            return len(value) if isinstance(value, list) else None
        except (OSError, ValueError):
            return None
    before, after = metadata_count(input_meta), metadata_count(filtered_meta)
    if before is not None or after is not None:
        a, b = st.columns(2)
        if before is not None:
            a.metric("Tabelas de entrada", before)
        if after is not None:
            b.metric("Tabelas após filtragem", after)

    report_file = DATA_DIR / "step2_output" / "relatorio_filtragem.md"
    if report_file.exists():
        try:
            with st.expander("Relatório de filtragem"):
                st.markdown(report_file.read_text(encoding="utf-8"))
            st.download_button("Baixar relatório", report_file.read_bytes(),
                               file_name=report_file.name, mime="text/markdown")
        except Exception as e:
            st.warning(f"Falha ao abrir relatório: {e}")
# =========================================================
# STEP 3
# =========================================================
elif step == "3. LLMs":

    from app.step3.step3_controls import (
        render_run_controls,
        render_topics
    )

    render_run_controls(
        data_dir=DATA_DIR,
        app_dir=APP_DIR,
        run_script=run_script,
        enabled_models=st.session_state["dataset_models"].get(selected_dataset, list(MODEL_CONFIGS)),
        api_credentials=st.session_state["api_credentials"],
    )

    st.divider()

    render_topics(DATA_DIR)
# =========================================================
# STEP 4
# =========================================================
elif step == "4. Consistência":
    st.header("Step 4: Análise de Consistência")
    st.write("Calcula a similaridade léxica (Hard Dice) e semântica (Soft Dice) entre as execuções.")

    def interpret_dice(value: float) -> str:
        if value >= 0.80:
            return "Muito consistente"
        elif value >= 0.60:
            return "Consistente"
        elif value >= 0.40:
            return "Moderadamente consistente"
        elif value >= 0.20:
            return "Pouco consistente"
        return "Muito pouco consistente"

    def interpret_pair(row) -> str:
        tipo = row["Tipo"]
        alvo = row["Alvo"]
        hard = float(row["HardDice_Lex_mean"])
        soft = float(row["SoftDice_Sem_mean"])
        n = int(row["N_Tabelas"])

        if tipo == "INTRA":
            return (
                f"O modelo {alvo} foi avaliado em {n} tabelas. "
                f"No nível léxico, apresentou Hard Dice médio de {hard:.3f}, "
                f"o que indica {interpret_dice(hard).lower()}. "
                f"No nível semântico, apresentou Soft Dice médio de {soft:.3f}, "
                f"indicando {interpret_dice(soft).lower()}."
            )

        return (
            f"O par {alvo.replace('__VS__', ' vs ')} foi avaliado em {n} tabelas. "
            f"O Hard Dice médio foi {hard:.3f}, sugerindo {interpret_dice(hard).lower()} em termos de palavras exatas. "
            f"O Soft Dice médio foi {soft:.3f}, sugerindo {interpret_dice(soft).lower()} em termos de significado."
        )

    if st.button("Calcular Consistência"):
        script = APP_DIR / "step4" / "step4.py"

        with st.spinner("Calculando consistência..."):
            ok = run_script(script, live_output=True)

    output_dir = DATA_DIR / "step4_output"
    if output_dir.exists():
        cols = st.columns(2)

        with cols[0]:
            intra_img = output_dir / "dice_bar_intra.png"
            if intra_img.exists():
                st.image(str(intra_img), caption="Consistência Intra-Modelo")

        with cols[1]:
            inter_img = output_dir / "dice_bar_inter.png"
            if inter_img.exists():
                st.image(str(inter_img), caption="Consistência Inter-Modelo")


        summary_file = output_dir / "summary_consistency.csv"
        if summary_file.exists():
            st.subheader("Resumo de Consistência")
            try:
                df = pd.read_csv(summary_file)
                page_table(df, key=f"consistency_{selected_dataset}")

                with st.expander("Interpretação dos resultados", expanded=False):
                    intra_df = df[df["Tipo"] == "INTRA"].copy()
                    inter_df = df[df["Tipo"] == "INTER"].copy()

                    st.subheader("Como interpretar")

                    st.markdown(
                        """
- **Hard Dice** mede a consistência **léxica**, isto é, quantos temas aparecem com palavras iguais entre execuções ou entre modelos.
- **Soft Dice** mede a consistência **semântica**, isto é, o quanto os temas permanecem parecidos em significado mesmo quando mudam as palavras .
- Valores próximos de **1.0** indicam alta similaridade; valores próximos de **0.0** indicam baixa similaridade.
        """
                        )

                    guide_df = pd.DataFrame(
                        [
                            ["0.80 – 1.00", "Muito consistente / alta similaridade"],
                            ["0.60 – 0.79", "Consistente / boa similaridade"],
                            ["0.40 – 0.59", "Moderadamente consistente"],
                            ["0.20 – 0.39", "Pouco consistente"],
                            ["0.00 – 0.19", "Muito pouco consistente"],
                        ],
                        columns=["Faixa", "Interpretação"],
                    )
                    st.table(guide_df)

                    st.divider()
                    st.subheader("Leitura dos resultados")

                    intra_df = df[df["Tipo"] == "INTRA"].sort_values("SoftDice_Sem_mean", ascending=False)
                    inter_df = df[df["Tipo"] == "INTER"].sort_values("SoftDice_Sem_mean", ascending=False)

                    if not intra_df.empty:
                        st.markdown("### Intra-modelo")
                        for _, row in intra_df.iterrows():
                            st.markdown(f"- {interpret_pair(row)}")

                    if not inter_df.empty:
                        st.markdown("### Inter-modelos")
                        for _, row in inter_df.iterrows():
                            st.markdown(f"- {interpret_pair(row)}")

                    st.divider()
                    st.subheader("Leitura rápida")

                    if not intra_df.empty:
                        best_semantic_model = intra_df.iloc[0]
                        best_lexical_model = intra_df.sort_values("HardDice_Lex_mean", ascending=False).iloc[0]

                        st.info(
                            f"O modelo mais estável semanticamente foi {best_semantic_model['Alvo']}, "
                            f"com Soft Dice médio de {best_semantic_model['SoftDice_Sem_mean']:.3f}. "
                            f"O mais estável lexicalmente foi {best_lexical_model['Alvo']}, "
                            f"com Hard Dice médio de {best_lexical_model['HardDice_Lex_mean']:.3f}."
                        )

                    if not inter_df.empty:
                        best_inter_pair = inter_df.iloc[0]
                        worst_inter_pair = inter_df.iloc[-1]

                        st.info(
                            f"O par de modelos mais próximo semanticamente foi "
                            f"{best_inter_pair['Alvo'].replace('__VS__', ' vs ')}, "
                            f"com Soft Dice médio de {best_inter_pair['SoftDice_Sem_mean']:.3f}. "
                            f"O par mais distante foi "
                            f"{worst_inter_pair['Alvo'].replace('__VS__', ' vs ')}, "
                            f"com Soft Dice médio de {worst_inter_pair['SoftDice_Sem_mean']:.3f}."
                        )

            except Exception as e:
                st.warning(f"Falha ao abrir summary_consistency.csv: {e}")


# =========================================================
# STEP 5
# =========================================================
elif step in ["SOM", "5. SOM"]:

    from app.step5.som_controls import render_som

    render_som(
        DATA_DIR,
        APP_DIR,
        run_script
    )


# =========================================================
# STEP 6 - OPCIONAL
# =========================================================
elif step == "6. Regiões (opcional)":

    from app.step5.som_controls import render_regions

    render_regions(
        DATA_DIR,
        APP_DIR,
        run_script
    )