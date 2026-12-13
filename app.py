from __future__ import annotations

import json
import os
from io import BytesIO
import re
import sqlite3
import unicodedata
from datetime import datetime
from pathlib import Path

import pandas as pd
import requests
import streamlit as st
from dotenv import load_dotenv

from src.config import OUTPUT_DIR, list_grupos, load_categorias, load_settings
from src.exporter import dedupe_leads, export_leads
from src.models import SearchConfig

BASE_DIR = Path(__file__).resolve().parent
DB_PATH = BASE_DIR / "data" / "abmsol_crm.sqlite3"
SEED_XLSX = BASE_DIR / "data" / "crm_inicial_abmsol.xlsx"
load_dotenv(BASE_DIR / ".env")

st.set_page_config(page_title="ABMSOL | Inteligência Comercial", page_icon="🎯", layout="wide")


def now_text() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def slug(value: str) -> str:
    value = unicodedata.normalize("NFKD", str(value)).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-zA-Z0-9_-]+", "-", value).strip("-").lower() or "cidade"


def db() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(DB_PATH)
    con.row_factory = sqlite3.Row
    return con


def init_db() -> None:
    with db() as con:
        con.execute("""
        CREATE TABLE IF NOT EXISTS leads (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            empresa TEXT NOT NULL,
            cidade TEXT DEFAULT '',
            segmento TEXT DEFAULT '',
            telefone TEXT DEFAULT '',
            site TEXT DEFAULT '',
            tipo_oportunidade TEXT DEFAULT '',
            perfil_google TEXT DEFAULT '',
            link_site_perfil TEXT DEFAULT '',
            qualidade_site TEXT DEFAULT '',
            aparece_buscas TEXT DEFAULT '',
            aparece_ia TEXT DEFAULT '',
            concorrentes TEXT DEFAULT '',
            pontuacao REAL,
            prioridade TEXT DEFAULT '',
            status TEXT DEFAULT 'Novo',
            proxima_acao TEXT DEFAULT '',
            observacoes TEXT DEFAULT '',
            avaliacao_google REAL,
            numero_avaliacoes INTEGER,
            link_alternativo TEXT DEFAULT '',
            place_id TEXT DEFAULT '',
            origem TEXT DEFAULT '',
            data_coleta TEXT DEFAULT '',
            diagnostico_ia TEXT DEFAULT '',
            score_ia INTEGER,
            justificativa_score TEXT DEFAULT '',
            mensagem_ia TEXT DEFAULT '',
            analisado_em TEXT DEFAULT '',
            criado_em TEXT DEFAULT '',
            atualizado_em TEXT DEFAULT ''
        )
        """)
        con.execute("CREATE INDEX IF NOT EXISTS idx_leads_empresa ON leads(empresa)")
        con.execute("CREATE INDEX IF NOT EXISTS idx_leads_place_id ON leads(place_id)")


def clean(value) -> str:
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return ""
    return str(value).strip()


def find_existing(con, row: dict):
    place_id = clean(row.get("place_id"))
    if place_id:
        found = con.execute("SELECT id FROM leads WHERE place_id=? LIMIT 1", (place_id,)).fetchone()
        if found:
            return found["id"]
    name = clean(row.get("empresa")).casefold()
    phone = re.sub(r"\D", "", clean(row.get("telefone")))
    city = clean(row.get("cidade")).casefold()
    if name:
        found = con.execute(
            "SELECT id FROM leads WHERE lower(empresa)=? AND lower(cidade)=? AND (telefone='' OR ?='' OR replace(replace(replace(telefone,' ',''),'-',''),'(', '') LIKE ?) LIMIT 1",
            (name, city, phone, f"%{phone[-8:]}%" if phone else "%")
        ).fetchone()
        if found:
            return found["id"]
    return None


def upsert_lead(row: dict) -> tuple[int, bool]:
    mapping = {
        "empresa": ["empresa", "nome"],
        "cidade": ["cidade"],
        "segmento": ["segmento", "categoria"],
        "telefone": ["telefone / whatsapp", "telefone", "whatsapp"],
        "site": ["site atual", "website", "site"],
        "tipo_oportunidade": ["tipo de oportunidade"],
        "perfil_google": ["perfil google / maps", "maps_url"],
        "link_site_perfil": ["link do site no perfil?"],
        "qualidade_site": ["qualidade do site (0-5)"],
        "aparece_buscas": ["aparece nas buscas?"],
        "aparece_ia": ["aparece na ia?"],
        "concorrentes": ["concorrentes com site"],
        "pontuacao": ["pontuação", "pontuacao"],
        "prioridade": ["prioridade"],
        "status": ["status do contato", "status"],
        "proxima_acao": ["próxima ação", "proxima ação"],
        "observacoes": ["observações / evidências", "observacoes / evidencias", "observações"],
        "avaliacao_google": ["avaliação google", "avaliacao google", "avaliacao"],
        "numero_avaliacoes": ["nº avaliações", "numero avaliacoes", "total_avaliacoes"],
        "link_alternativo": ["link alternativo"],
        "place_id": ["place id"],
        "origem": ["arquivo(s) de origem", "fonte"],
        "data_coleta": ["data da coleta", "capturado_em"],
    }
    normalized = {str(k).strip().casefold(): v for k, v in row.items()}
    record = {}
    for target, aliases in mapping.items():
        val = ""
        for alias in aliases:
            if alias.casefold() in normalized:
                val = normalized[alias.casefold()]
                break
        record[target] = clean(val)
    for key in ("pontuacao", "avaliacao_google"):
        try:
            record[key] = float(str(record[key]).replace(",", ".")) if record[key] else None
        except ValueError:
            record[key] = None
    try:
        record["numero_avaliacoes"] = int(float(record["numero_avaliacoes"])) if record["numero_avaliacoes"] else None
    except ValueError:
        record["numero_avaliacoes"] = None

    with db() as con:
        existing_id = find_existing(con, record)
        if existing_id:
            # Update factual capture fields only; preserve CRM workflow and prior AI analysis.
            fields = ["telefone", "site", "avaliacao_google", "numero_avaliacoes", "perfil_google",
                      "link_alternativo", "place_id", "origem", "data_coleta"]
            updates = {k: record[k] for k in fields if record.get(k)}
            if updates:
                sql = ", ".join(f"{k}=?" for k in updates)
                con.execute(f"UPDATE leads SET {sql}, atualizado_em=? WHERE id=?",
                            (*updates.values(), now_text(), existing_id))
            return existing_id, False

        record["criado_em"] = now_text()
        record["atualizado_em"] = now_text()
        columns = list(record.keys()) + ["criado_em", "atualizado_em"]
        values = [record[k] for k in record.keys()] + [record["criado_em"], record["atualizado_em"]]
        cur = con.execute(
            f"INSERT INTO leads ({','.join(columns)}) VALUES ({','.join('?' for _ in columns)})",
            values
        )
        return cur.lastrowid, True


def import_seed_once() -> int:
    if not SEED_XLSX.exists():
        return 0
    with db() as con:
        already = con.execute("SELECT COUNT(*) AS n FROM leads").fetchone()["n"]
    if already:
        return 0
    try:
        frame = pd.read_excel(SEED_XLSX, sheet_name="Leads", header=2)
    except Exception:
        return 0
    frame = frame.dropna(how="all")
    count = 0
    for _, row in frame.iterrows():
        record = row.to_dict()
        if clean(record.get("Empresa")):
            _, inserted = upsert_lead(record)
            count += int(inserted)
    return count


def get_leads(search: str = "", city: str = "", segment: str = "", status: str = "") -> pd.DataFrame:
    query = "SELECT * FROM leads WHERE 1=1"
    args = []
    if search:
        query += " AND (empresa LIKE ? OR telefone LIKE ? OR site LIKE ?)"
        args += [f"%{search}%"] * 3
    if city and city != "Todas":
        query += " AND cidade=?"
        args.append(city)
    if segment and segment != "Todos":
        query += " AND segmento=?"
        args.append(segment)
    if status and status != "Todos":
        query += " AND status=?"
        args.append(status)
    query += " ORDER BY COALESCE(score_ia,pontuacao,0) DESC, numero_avaliacoes DESC, empresa"
    with db() as con:
        return pd.read_sql_query(query, con, params=args)


def update_crm(lead_id: int, status: str, next_action: str, notes: str, priority: str) -> None:
    with db() as con:
        con.execute("""UPDATE leads SET status=?, proxima_acao=?, observacoes=?, prioridade=?, atualizado_em=?
                       WHERE id=?""", (status, next_action, notes, priority, now_text(), lead_id))


def gemini_analyze(lead: dict) -> dict:
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    model = os.getenv("GEMINI_MODEL", "gemini-2.5-flash").strip()
    if not api_key:
        raise RuntimeError("Configure GEMINI_API_KEY no arquivo .env antes de solicitar uma análise.")
    prompt = f"""
Você é analista de inteligência comercial da ABMSOL, uma empresa que ajuda PMEs a melhorar sua presença digital.
Analise SOMENTE as evidências fornecidas. Não navegue nem invente fatos. Não conclua que um site é ruim apenas por existir.
Se faltarem dados, declare que precisam ser verificados. Avaliações positivas indicam reputação, não posição no Google.
Retorne JSON válido com as chaves:
diagnostico (até 100 palavras), oportunidade (até 60 palavras), score (inteiro 0 a 100, apenas potencial preliminar),
confianca (baixa/media/alta), dados_faltantes (lista), justificativa_score (até 70 palavras),
mensagem (abordagem curta, consultiva, sem afirmar problemas não comprovados).
Empresa: {lead.get('empresa')}
Cidade: {lead.get('cidade')}
Segmento: {lead.get('segmento')}
Telefone: {lead.get('telefone')}
Site identificado: {lead.get('site') or 'Não identificado na captura'}
Nota Google: {lead.get('avaliacao_google')}
Número de avaliações: {lead.get('numero_avaliacoes')}
Link Google Maps: {lead.get('perfil_google')}
Observações já registradas: {lead.get('observacoes')}
"""
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    response = requests.post(
        url, params={"key": api_key},
        json={"contents": [{"parts": [{"text": prompt}]}],
              "generationConfig": {"temperature": 0.2, "responseMimeType": "application/json"}},
        timeout=60
    )
    if response.status_code != 200:
        try:
            detail = response.json()
            detail_text = detail.get("error", {}).get("message") or json.dumps(detail, ensure_ascii=False)
        except Exception:
            detail_text = response.text
        hints = {
            400: "Verifique o modelo solicitado e os dados enviados.",
            401: "A chave da API pode estar inválida ou ausente.",
            403: "A chave pode não ter permissão para usar a API ou o projeto pode ter restrições.",
            404: "O modelo configurado não foi encontrado. Confira GEMINI_MODEL no .env.",
            429: "Limite de uso ou cota da API atingido. Aguarde ou confira os limites do Google AI Studio.",
            500: "O serviço Gemini apresentou uma falha temporária. Tente novamente mais tarde.",
            503: "O Gemini está temporariamente indisponível. Tente novamente em alguns minutos.",
        }
        hint = hints.get(response.status_code, "Confira a mensagem retornada pela API.")
        raise RuntimeError(f"Erro Gemini HTTP {response.status_code}. {hint}\nDetalhes retornados: {detail_text[:1200]}")
    body = response.json()
    text = body["candidates"][0]["content"]["parts"][0]["text"]
    parsed = json.loads(text)
    score = max(0, min(100, int(parsed.get("score", 0))))
    with db() as con:
        con.execute("""UPDATE leads SET diagnostico_ia=?, score_ia=?, justificativa_score=?,
                       mensagem_ia=?, analisado_em=?, atualizado_em=? WHERE id=?""",
                    (clean(parsed.get("diagnostico")), score, clean(parsed.get("justificativa_score")),
                     clean(parsed.get("mensagem")), now_text(), now_text(), lead["id"]))
    return parsed


init_db()
imported = import_seed_once()

st.title("ABMSOL | Central de Inteligência Comercial")
st.caption("Captura, CRM e análise de oportunidades em um único sistema.")
if imported:
    st.success(f"Importação inicial concluída: {imported} empresas carregadas do CRM consolidado.")

with db() as con:
    total = con.execute("SELECT COUNT(*) n FROM leads").fetchone()["n"]
    analyzed = con.execute("SELECT COUNT(*) n FROM leads WHERE analisado_em<>''").fetchone()["n"]
    active = con.execute("SELECT COUNT(*) n FROM leads WHERE status NOT IN ('Não contatar','Descartado')").fetchone()["n"]
    no_site = con.execute("SELECT COUNT(*) n FROM leads WHERE site=''").fetchone()["n"]

m1, m2, m3, m4 = st.columns(4)
m1.metric("Empresas no CRM", total)
m2.metric("Analisadas pela IA", analyzed)
m3.metric("Em acompanhamento", active)
m4.metric("Sem site identificado", no_site)

tabs = st.tabs(["Visão geral", "CRM", "Captura de leads", "Inteligência Gemini", "Exportar / backup"])

with tabs[0]:
    st.subheader("Prioridades comerciais")
    overview = get_leads()
    if overview.empty:
        st.info("O CRM ainda não tem empresas.")
    else:
        show_cols = ["empresa", "cidade", "segmento", "site", "avaliacao_google", "numero_avaliacoes",
                     "score_ia", "prioridade", "status"]
        st.dataframe(overview[show_cols].head(30), use_container_width=True, hide_index=True)
        st.caption("A pontuação da IA é preliminar e não representa posição no Google nem garantia de conversão.")

with tabs[1]:
    st.subheader("Cadastro e acompanhamento")
    with db() as con:
        cities = [r["cidade"] for r in con.execute("SELECT DISTINCT cidade FROM leads WHERE cidade<>'' ORDER BY cidade")]
        segments = [r["segmento"] for r in con.execute("SELECT DISTINCT segmento FROM leads WHERE segmento<>'' ORDER BY segmento")]
    f1, f2, f3 = st.columns(3)
    search = f1.text_input("Buscar empresa, telefone ou site")
    city_filter = f2.selectbox("Cidade", ["Todas"] + cities)
    segment_filter = f3.selectbox("Segmento", ["Todos"] + segments)
    status_filter = st.selectbox("Status comercial", ["Todos", "Novo", "Pesquisar", "Qualificado", "Contato iniciado",
                                                      "Aguardando resposta", "Reunião", "Proposta", "Cliente",
                                                      "Não contatar", "Descartado"])
    leads_df = get_leads(search, city_filter, segment_filter, status_filter)
    st.caption(f"{len(leads_df)} empresas encontradas")
    if not leads_df.empty:
        display_cols = ["id", "empresa", "cidade", "segmento", "telefone", "site", "avaliacao_google",
                        "numero_avaliacoes", "score_ia", "prioridade", "status", "proxima_acao"]
        st.dataframe(leads_df[display_cols], use_container_width=True, hide_index=True)
        options = {f'{r["id"]} — {r["empresa"]} ({r["cidade"]})': int(r["id"])
                   for _, r in leads_df.iterrows()}
        selected_label = st.selectbox("Abrir cadastro para atualizar", list(options))
        selected_id = options[selected_label]
        selected = leads_df[leads_df["id"] == selected_id].iloc[0]
        with st.form("edit_lead_form"):
            c1, c2 = st.columns(2)
            new_status = c1.selectbox("Status", ["Novo", "Pesquisar", "Qualificado", "Contato iniciado",
                                                  "Aguardando resposta", "Reunião", "Proposta", "Cliente",
                                                  "Não contatar", "Descartado"],
                                      index=(["Novo", "Pesquisar", "Qualificado", "Contato iniciado",
                                              "Aguardando resposta", "Reunião", "Proposta", "Cliente",
                                              "Não contatar", "Descartado"].index(selected["status"])
                                             if selected["status"] in ["Novo", "Pesquisar", "Qualificado",
                                                "Contato iniciado", "Aguardando resposta", "Reunião", "Proposta",
                                                "Cliente", "Não contatar", "Descartado"] else 0))
            new_priority = c2.selectbox("Prioridade", ["", "Muito alta", "Alta", "Média", "Baixa"])
            new_action = st.text_input("Próxima ação", value=clean(selected["proxima_acao"]))
            new_notes = st.text_area("Observações e histórico", value=clean(selected["observacoes"]))
            if st.form_submit_button("Salvar alterações", type="primary"):
                update_crm(selected_id, new_status, new_action, new_notes, new_priority)
                st.success("Cadastro atualizado.")
                st.rerun()
        if clean(selected["diagnostico_ia"]):
            st.markdown("**Último diagnóstico Gemini**")
            st.write(selected["diagnostico_ia"])
            st.write("Mensagem sugerida:", selected["mensagem_ia"])

with tabs[2]:
    st.subheader("Capturar novas empresas")
    settings = load_settings()
    with st.form("capture_form"):
        c1, c2 = st.columns(2)
        city = c1.text_input("Cidade / região", value=settings.default_city)
        groups = list_grupos()
        default_group = groups.index("padrao") if "padrao" in groups else 0
        group = c2.selectbox("Grupo de segmentos", groups, index=default_group)
        categories = load_categorias(group)
        chosen = st.multiselect("Segmentos", categories, default=categories[:min(6, len(categories))])
        extras = st.text_area("Outros segmentos (um por linha)")
        limit = st.number_input("Limite por segmento", min_value=1, max_value=100, value=30, step=5)
        method = st.radio("Fonte", ["Google Maps (navegador)", "Google Places API"])
        delay = st.slider("Pausa entre consultas (segundos)", 0.8, 5.0, 1.5, 0.1)
        run_capture = st.form_submit_button("Iniciar captura e salvar no CRM", type="primary")
    if run_capture:
        categories = list(dict.fromkeys(chosen + [x.strip() for x in extras.splitlines() if x.strip()]))
        if not city.strip() or not categories:
            st.error("Informe a cidade e pelo menos um segmento.")
        else:
            config = SearchConfig(cidade=city.strip(), pais=settings.default_country, categorias=categories,
                                  apenas_sem_site=False, max_por_categoria=int(limit),
                                  modo="api" if method == "Google Places API" else "scraper",
                                  headless=True, delay_segundos=float(delay))
            with st.status("Capturando e gravando no CRM...", expanded=True) as status:
                try:
                    if config.modo == "api":
                        from src.places_api import PlacesApiClient
                        collected = PlacesApiClient(settings.google_places_api_key).collect(config)
                    else:
                        from src.maps_scraper import MapsScraper
                        with MapsScraper(headless=True) as scraper:
                            collected = scraper.collect(config)
                    unique = dedupe_leads(collected)
                    inserted = updated = 0
                    for lead in unique:
                        _, is_new = upsert_lead(lead.model_dump(mode="json"))
                        inserted += int(is_new)
                        updated += int(not is_new)
                    export_leads(unique, Path(OUTPUT_DIR) / slug(config.cidade), config.cidade)
                    status.update(label="Captura concluída e sincronizada com o CRM", state="complete")
                    st.success(f"{len(unique)} leads únicos. {inserted} novos cadastros; {updated} registros atualizados.")
                except Exception as exc:
                    status.update(label="Erro na captura", state="error")
                    st.error(str(exc))

with tabs[3]:
    st.subheader("Análise de oportunidades com Gemini")
    st.write("A IA analisa todas as empresas, tenham site ou não. Ela separa fatos, hipóteses e dados que ainda precisam ser verificados.")
    if not os.getenv("GEMINI_API_KEY", "").strip():
        st.warning("Para ativar, adicione GEMINI_API_KEY ao arquivo .env. A chave é criada no Google AI Studio.")
        st.link_button("Abrir Google AI Studio", "https://aistudio.google.com/apikey")
    ai_df = get_leads()
    if not ai_df.empty:
        c1, c2 = st.columns(2)
        ai_city = c1.selectbox("Cidade para análise", ["Todas"] + sorted([x for x in ai_df["cidade"].dropna().unique() if x]))
        ai_scope = c2.selectbox("Empresas para analisar", ["Somente ainda não analisadas", "Todas", "Sem site identificado", "Com site identificado"])
        pending = ai_df.copy()
        if ai_city != "Todas":
            pending = pending[pending["cidade"] == ai_city]
        if ai_scope == "Somente ainda não analisadas":
            pending = pending[pending["analisado_em"] == ""]
        elif ai_scope == "Sem site identificado":
            pending = pending[pending["site"] == ""]
        elif ai_scope == "Com site identificado":
            pending = pending[pending["site"] != ""]
        st.metric("Empresas na fila", len(pending))
        batch_size = st.number_input("Limite por execução (controle de consumo)", 1, 50, 5)
        # O Streamlit reexecuta o script após interações; guardar erros em session_state
        # faz com que os detalhes permaneçam visíveis em vez de sumirem no rerun.
        if "gemini_errors" not in st.session_state:
            st.session_state["gemini_errors"] = []
        if "gemini_success_count" not in st.session_state:
            st.session_state["gemini_success_count"] = 0

        if st.session_state["gemini_errors"]:
            st.error("A última execução do Gemini teve erro. Os detalhes continuam visíveis abaixo.")
            with st.expander("Ver detalhes do erro", expanded=True):
                for item in st.session_state["gemini_errors"]:
                    st.markdown(f"**Empresa:** {item['empresa']}")
                    st.code(item["mensagem"], language="text")
                error_text = "\n\n".join(
                    f"Empresa: {item['empresa']}\nErro: {item['mensagem']}"
                    for item in st.session_state["gemini_errors"]
                )
                st.download_button("Baixar relatório de erros", data=error_text.encode("utf-8"),
                                   file_name="abmsol_erros_gemini.txt", mime="text/plain",
                                   key="download_gemini_errors")
            if st.button("Limpar avisos de erro", key="clear_gemini_errors"):
                st.session_state["gemini_errors"] = []
                st.rerun()

        if st.session_state["gemini_success_count"]:
            st.success(f"Última execução: {st.session_state['gemini_success_count']} empresa(s) analisada(s) com sucesso.")

        if st.button("Analisar próxima seleção com Gemini", type="primary", disabled=not bool(os.getenv("GEMINI_API_KEY", "").strip())):
            st.session_state["gemini_errors"] = []
            st.session_state["gemini_success_count"] = 0
            done, errors = 0, []
            total_to_process = min(len(pending), int(batch_size))
            progress = st.progress(0)
            status_box = st.empty()
            for idx, (_, row) in enumerate(pending.head(int(batch_size)).iterrows(), start=1):
                company = clean(row.get("empresa")) or f"Lead #{row.get('id')}"
                status_box.info(f"Analisando {idx} de {total_to_process}: {company}")
                try:
                    gemini_analyze(row.to_dict())
                    done += 1
                except Exception as exc:
                    errors.append({"empresa": company, "mensagem": str(exc).strip() or repr(exc)})
                progress.progress(idx / max(total_to_process, 1))
            st.session_state["gemini_errors"] = errors
            st.session_state["gemini_success_count"] = done
            status_box.empty()
            st.rerun()
        analyzed_df = ai_df[ai_df["analisado_em"] != ""]
        if not analyzed_df.empty:
            st.markdown("**Resultados recentes**")
            st.dataframe(analyzed_df[["empresa", "cidade", "site", "score_ia", "diagnostico_ia",
                                      "justificativa_score", "analisado_em"]].head(50),
                         use_container_width=True, hide_index=True)
    st.caption("A análise depende dos dados disponíveis. Para avaliar qualidade real do site e posição nas buscas, será necessária uma etapa adicional de verificação.")

with tabs[4]:
    st.subheader("Exportar dados e fazer backup")
    export_df = get_leads()
    if not export_df.empty:
        export_df = export_df.drop(columns=["id"], errors="ignore")
        excel_buffer = BytesIO()
        export_df.to_excel(excel_buffer, index=False, engine="openpyxl")
        st.download_button("Baixar CRM completo em Excel",
                           excel_buffer.getvalue(),
                           file_name="ABMSOL_CRM_exportado.xlsx",
                           mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
        st.download_button("Baixar CRM completo em CSV",
                           export_df.to_csv(index=False).encode("utf-8-sig"),
                           file_name="ABMSOL_CRM_exportado.csv", mime="text/csv")
    if DB_PATH.exists():
        st.download_button("Baixar backup do banco de dados",
                           DB_PATH.read_bytes(), file_name="abmsol_crm_backup.sqlite3",
                           mime="application/octet-stream")
    st.info("O banco principal fica em data/abmsol_crm.sqlite3. Faça backup regularmente. Os arquivos antigos em output/ são preservados.")
