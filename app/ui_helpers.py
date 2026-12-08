"""Apresentação do progresso e tabelas, sem alterações nas etapas científicas."""
import re
import time
import ast
import pandas as pd
import streamlit as st


class PipelineProgress:
    """Mantém os contadores independentemente dos prints de detalhes."""
    def __init__(self, script_name):
        self.kind = {
            "extract_metadata.py": "extract",
            "extract_metadata_mysql.py": "extract",
            "filter_metadata.py": "filter",
            "anonymize_metadata.py": "filter",
            "gpt.py": "llm",
            "deepseek.py": "llm",
            "mistral.py": "llm",
            "step4.py": "consistency",
            "SOM.py": "som",
            "cluster_regions.py": "regions",
        }.get(script_name, "other")
        self.phase = {
            "extract": "Conectando e identificando tabelas",
            "filter": "Filtrando e pseudonimizando metadados",
            "llm": "Preparando classificação temática",
            "consistency": "Carregando classificações",
            "som": "Preparando temas e embeddings",
            "regions": "Preparando grade e agrupamento de regiões",
            "other": "Preparando execução",
        }[self.kind]
        self.unit = "tabelas" if self.kind in ("extract", "llm") else ""
        self.current = 0
        self.total = 0
        self.saved = None
        self.failed = 0
        self.table = ""
        self.column = ""
        self.detail = ""
        self.pending_ok = False
        self.saved_positions = set()
        self.deadline = None
        self.wait_label = ""
        self.started = time.monotonic()

    def _phase(self, title, unit="", total=0, current=0):
        self.phase, self.unit = title, unit
        self.total, self.current = total, current
        self.table = self.column = self.detail = ""
        self.deadline = None

    def feed(self, line):
        """Interpreta somente números que o subprocesso realmente informa."""
        line = line.strip()
        if not line:
            return
        m = re.fullmatch(r"PROGRESS_TOTAL:\s*(\d+)", line)
        if m:
            self.total = int(m[1])
            if self.kind in ("extract", "llm"):
                self.phase = "Extraindo metadados" if self.kind == "extract" else "Classificando tabelas"
                if self.saved is None:
                    self.saved = 0
            return
        m = re.fullmatch(r"PROGRESS_CURRENT:\s*(\d+)", line)
        if m:
            self.current = int(m[1])
            # No Step 3 o OK é emitido antes da gravação atômica.
            # Só contabiliza a classificação após o marcador posterior à gravação.
            if self.kind == "llm" and self.pending_ok:
                if self.current not in self.saved_positions:
                    self.saved = (self.saved or 0) + 1
                    self.saved_positions.add(self.current)
                self.pending_ok = False
                self.detail = "Classificação salva."
                self.deadline = None
            return
        m = re.match(r"^Progresso anterior:\s*(\d+)\s*/\s*(\d+)", line)
        if m and self.kind == "llm":
            self.saved, self.total = int(m[1]), int(m[2])
            self.phase = "Classificando tabelas"
            return
        m = re.match(r"^Tabelas já concluídas:\s*(\d+)", line)
        if m and self.kind == "extract":
            self.saved = int(m[1])
            return
        m = re.match(r"^\[(\d+)\s*/\s*(\d+)\]\s*(.*)", line)
        if m and self.kind in ("extract", "llm"):
            self.current, self.total = int(m[1]), int(m[2])
            self.phase = "Extraindo metadados" if self.kind == "extract" else "Classificando tabelas"
            rest = m[3]
            self.table = rest.removeprefix("Processando ").removesuffix("...").split(" já processado", 1)[0]
            self.column = ""
            self.detail = "Já processada; reutilizando resultado." if "já processado" in rest else "Processando tabela."
            self.pending_ok = False
            self.deadline = None
            return
        if self.kind == "extract":
            m = re.search(r"Processando coluna\s+(\d+)/(\d+):\s*(.*)", line)
            if m:
                self.column = f"Coluna {m[1]} de {m[2]} · {m[3]}"
                self.detail = ""
                return
            if "salvo com sucesso" in line and self.current not in self.saved_positions:
                self.saved_positions.add(self.current)
                self.saved = (self.saved or 0) + 1
                self.column = ""
                self.detail = "Metadados salvos."
                return
            if "-> ERRO em" in line:
                self.failed += 1
                self.column = ""
                self.detail = "Falha nesta tabela; consulte os detalhes."
                return
            if "Pulando" in line:
                m = re.search(r"Pulando\s+(.+?):", line)
                if m:
                    self.table = m[1]
                self.column = ""
                self.detail = "Reutilizando resultado ou ignorando falha anterior."
                return
        if self.kind == "llm":
            if line.startswith("OK Temas:"):
                try:
                    topics = ast.literal_eval(line.partition(":")[2].strip())
                    self.pending_ok = isinstance(topics, list) and bool(topics)
                except (ValueError, SyntaxError):
                    self.pending_ok = False
                self.detail = "Temas recebidos; salvando resultado." if self.pending_ok else "Resposta sem temas."
                self.deadline = None
                return
            if line.startswith(("ADIADA (429)", "PAUSADA (429)", "ERRO ao processar")):
                self.failed += 1
                self.pending_ok = False
                self.detail = line
                self.deadline = None
                return
            if "resumo estrutural" in line or "Usando estrutura diretamente" in line:
                self.detail = "Utilizando metadados estruturais."
                return
            if line.startswith("Run parcial:"):
                self.detail = line
                return
        m = re.search(r"Aguardando\s+([\d.]+)s.*tentativa\s+(\d+/\d+)", line)
        if m:
            self.deadline = time.monotonic() + float(m[1])
            self.wait_label = f"Limite da API · tentativa {m[2]}"
            self.detail = ""
            return
        m = re.search(r"Intervalo de segurança:\s*([\d.]+)s", line)
        if m:
            self.deadline = time.monotonic() + float(m[1])
            self.wait_label = "Intervalo de segurança da API"
            self.detail = ""
            return
        if self.kind in ("som", "consistency"):
            m = re.match(r"Gerando embeddings para\s+(\d+)", line)
            if m:
                self._phase("Gerando embeddings", "temas", int(m[1]))
                return
            m = re.match(r"^(?:Embeddings:|Processados:)\s*(\d+)\s*/\s*(\d+)", line)
            if m:
                current, total = int(m[1]), int(m[2])
                self._phase("Embeddings concluídos; preparando próxima etapa" if current >= total else "Gerando embeddings",
                            "temas", total, current)
                if current >= total and self.kind == "consistency":
                    self.phase = "Calculando consistência"
                    self.detail = f"Embeddings: {current}/{total} concluídos. Comparando as runs."
                return
        if self.kind == "som":
            if "Reutilizando embeddings existentes" in line:
                self._phase("Embeddings existentes reutilizados")
                return
            if "Iniciando Grid Search" in line:
                self._phase("Buscando hiperparâmetros")
                return
            m = re.match(r"Progresso:\s*(\d+)\s*/\s*(\d+)\s+combinações", line)
            if m:
                self._phase("Buscando hiperparâmetros", "combinações", int(m[2]), int(m[1]))
                return
            if line.startswith("Treinando modelo final"):
                self._phase("Treinando SOM final")
                self.detail = line
                return
            if line.startswith(("Gerando visualização", "Gerando tabelas", "Carregando metadata")):
                self._phase("Gerando mapa e resultados")
                self.detail = line
                return
        if self.kind == "regions":
            if line.startswith("Watershed inicial"):
                self._phase("Avaliando regiões Watershed")
                self.detail = line
                return
            if line.startswith("Hierárquico (Ward"):
                self._phase("Avaliando agrupamento hierárquico")
                return
            if line.startswith("=== COMPARAÇÃO ==="):
                self._phase("Comparando agrupamentos")
                return
            if line.startswith("##### Regiões:"):
                self._phase("Exportando regiões")
                self.detail = line.strip("# ")
                return
            if re.match(r"^K=\s*\d+", line):
                self.detail = line
                return
        # Não deixa caminhos de saída, listas de temas ou prints longos
        # apagarem a tabela, o contador ou a fase atual.
        if self.kind not in ("extract", "llm") and not self.detail:
            self.detail = line[:180]

    def snapshot(self):
        elapsed = int(time.monotonic() - self.started)
        parts = []
        if self.total:
            if self.kind in ("extract", "llm"):
                if self.current:
                    parts.append(f"Tabela {self.current} de {self.total}")
                if self.saved is not None:
                    parts.append(f"{self.saved} de {self.total} salvas")
                if self.failed:
                    parts.append(f"{self.failed} falha(s)/adiamento(s) nesta execução")
            else:
                parts.append(f"{self.current} de {self.total} {self.unit}")
        if self.table:
            parts.append(self.table)
        if self.column:
            parts.append(self.column)
        detail = self.detail
        if self.deadline is not None:
            remaining = max(0, int(self.deadline - time.monotonic() + .999))
            detail = f"{self.wait_label} · {remaining}s restantes" if remaining else f"{self.wait_label} · retomando"
        # A barra representa gravações confirmadas nas etapas por tabela.
        # Nunca confunde a posição do laço com resultados salvos.
        done = self.saved if self.kind in ("extract", "llm") else self.current
        fraction = min(1., max(0., done / self.total)) if self.total and done is not None else None
        # Embeddings concluídos não são a conclusão da consistência.
        if self.kind == "consistency" and self.phase == "Calculando consistência":
            fraction = None
        return self.phase, " · ".join(parts), detail[:240], fraction, f"{elapsed//60:02d}:{elapsed%60:02d}"


def page_table(data, key, page_size=50):
    """Tabela estática: rolagem da página, não do componente."""
    df = data if isinstance(data, pd.DataFrame) else pd.DataFrame(data)
    n = len(df)
    if not n:
        st.caption("Nenhum registro disponível.")
        if len(df.columns):
            st.table(df)
        return
    if n > page_size:
        sizes = [page_size, page_size * 2, "Todas"]
        a, b = st.columns([1, 1])
        size = a.selectbox("Linhas por página", sizes, key=key+"_size")
        if size != "Todas":
            pages = (n + size - 1) // size
            choices = list(range(1, pages + 1))
            page_key = key+"_page"
            if st.session_state.get(page_key, 1) not in choices:
                st.session_state[page_key] = 1
            page = b.selectbox("Página", choices, key=page_key)
            start = (page - 1) * size
            end = min(start + size, n)
            st.caption(f"Registros {start+1}–{end} de {n}")
            df = df.iloc[start:end]
        else:
            st.caption(f"{n} registros")
    st.table(df)


def show_log(log, key, filename="execucao.txt"):
    """Prévia curta, sem caixa de rolagem; arquivo disponível para download."""
    if not log:
        return
    st.download_button("Baixar log disponível", log.encode("utf-8"),
                       file_name=filename, mime="text/plain", key=key)
    lines = log.splitlines()
    st.caption(f"Últimas {min(12, len(lines))} linhas do log disponível")
    for line in lines[-12:]:
        # Texto simples; evita interpretar Markdown vindo de subprocessos.
        st.text(line[:220] + ("…" if len(line) > 220 else ""))
