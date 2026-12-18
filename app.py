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
from gemini_worker import build_queue, get_queue_status, start_worker, pause_worker, retry_failed, retry_one, retry_selected, get_recent_jobs, get_failed_jobs
from site_audit import run_site_audit, run_presence_audit, get_site_audits
from src.enrichment import lookup_cnpj, gemini_grounded_research
from src.maps_scraper import MapsScraper
from urllib.parse import quote_plus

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





def normalize_match_text(value: str) -> str:
    value = unicodedata.normalize("NFKD", str(value or ""))
    value = "".join(ch for ch in value if not unicodedata.combining(ch))
    return re.sub(r"[^a-z0-9]+", " ", value.casefold()).strip()


def validate_company_contacts(contacts, evidence, company_name: str, city: str, cnpj: str):
    """Só mantém contato cuja própria fonte vincule telefone, empresa e cidade."""
    company = normalize_match_text(company_name)
    city_norm = normalize_match_text(city)
    cnpj_digits = re.sub(r"\\D", "", str(cnpj or ""))
    company_tokens = [x for x in company.split() if len(x) > 2 and x not in {"clinica", "veterinaria", "empresa", "me", "epp"}]
    verified = []
    rejected = 0
    for contact in contacts or []:
        phone_digits = re.sub(r"\\D", "", str(contact.get("telefone_profissional") or ""))
        source_url = str(contact.get("fonte_url") or "").strip()
        matched_source = None
        for source in evidence or []:
            if not source_url or str(source.get("url") or "").rstrip("/") != source_url.rstrip("/"):
                continue
            source_text = normalize_match_text(str(source.get("title") or "") + " " + str(source.get("text") or ""))
            source_digits = re.sub(r"\\D", "", str(source.get("text") or ""))
            has_city = bool(city_norm and city_norm in source_text)
            has_company = bool(company and company in source_text) or bool(cnpj_digits and cnpj_digits in source_digits)
            has_phone = bool(phone_digits and len(phone_digits) >= 10 and phone_digits in source_digits)
            if has_city and has_company and has_phone:
                matched_source = source
                break
        if matched_source:
            item = dict(contact)
            item["_vinculo_verificado"] = True
            verified.append(item)
        else:
            rejected += 1
    return verified, rejected


def is_empresario_individual(natureza: str = "", codigo: str = "") -> bool:
    """Reconhece Empresário Individual por descrição ou código oficial 213-5."""
    normalized = unicodedata.normalize("NFKD", str(natureza or ""))
    normalized = "".join(ch for ch in normalized if not unicodedata.combining(ch))
    normalized = re.sub(r"[^a-z0-9]+", "", normalized.casefold())
    code = re.sub(r"\D", "", str(codigo or ""))
    return "empresarioindividual" in normalized or code == "2135"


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
        # Additive migrations: preserve every existing lead and its analysis history.
        enrichment_columns = {
            "cnpj": "TEXT DEFAULT ''",
            "razao_social": "TEXT DEFAULT ''",
            "nome_fantasia": "TEXT DEFAULT ''",
            "endereco": "TEXT DEFAULT ''",
            "email_publico": "TEXT DEFAULT ''",
            "cnae_principal": "TEXT DEFAULT ''",
            "situacao_cadastral": "TEXT DEFAULT ''",
            "qsa_json": "TEXT DEFAULT '[]'",
            "cnpj_source": "TEXT DEFAULT ''",
            "cnpj_checked_at": "TEXT DEFAULT ''",
            "owner_name": "TEXT DEFAULT ''",
            "owner_role": "TEXT DEFAULT ''",
            "owner_professional_phone": "TEXT DEFAULT ''",
            "owner_professional_email": "TEXT DEFAULT ''",
            "owner_contact_source": "TEXT DEFAULT ''",
            "owner_contact_verified_at": "TEXT DEFAULT ''",
            "enrichment_pending_json": "TEXT DEFAULT '[]'",
            "dados_complementares_json": "TEXT DEFAULT '{}'",
            "gemini_research_json": "TEXT DEFAULT '{}'"
        }
        existing_columns = {row["name"] for row in con.execute("PRAGMA table_info(leads)")}
        for column, declaration in enrichment_columns.items():
            if column not in existing_columns:
                con.execute(f"ALTER TABLE leads ADD COLUMN {column} {declaration}")
        con.execute("""
        CREATE TABLE IF NOT EXISTS lead_enrichment_history (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            lead_id INTEGER NOT NULL,
            checked_at TEXT NOT NULL,
            provider TEXT NOT NULL,
            cnpj TEXT DEFAULT '',
            result_json TEXT NOT NULL DEFAULT '{}',
            applied_fields_json TEXT NOT NULL DEFAULT '[]'
        )
        """)
        con.execute("CREATE INDEX IF NOT EXISTS idx_lead_enrichment_history ON lead_enrichment_history(lead_id,id)")
        con.execute("""
        CREATE TABLE IF NOT EXISTS site_audit_history (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            lead_id INTEGER NOT NULL,
            audited_at TEXT NOT NULL,
            site_url TEXT NOT NULL DEFAULT '',
            final_url TEXT DEFAULT '',
            http_status INTEGER,
            model TEXT DEFAULT '',
            result_json TEXT NOT NULL DEFAULT '{}',
            page_data_json TEXT NOT NULL DEFAULT '{}',
            desktop_screenshot TEXT DEFAULT '',
            mobile_screenshot TEXT DEFAULT ''
        )
        """)
        con.execute("""
        CREATE TABLE IF NOT EXISTS sales_interactions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            lead_id INTEGER NOT NULL,
            created_at TEXT NOT NULL,
            stage TEXT DEFAULT '',
            channel TEXT DEFAULT '',
            direction TEXT DEFAULT 'outbound',
            message_sent TEXT DEFAULT '',
            reply_received TEXT DEFAULT '',
            outcome TEXT DEFAULT '',
            objection_reason TEXT DEFAULT '',
            learning TEXT DEFAULT '',
            next_action TEXT DEFAULT '',
            followup_date TEXT DEFAULT '',
            ai_guidance_json TEXT DEFAULT '{}'
        )
        """)
        con.execute("CREATE INDEX IF NOT EXISTS idx_sales_interactions_lead ON sales_interactions(lead_id,id)")
        con.execute("CREATE INDEX IF NOT EXISTS idx_site_audit_lead ON site_audit_history(lead_id,id)")

        con.execute("""
        CREATE TABLE IF NOT EXISTS gemini_analysis_history (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            lead_id INTEGER NOT NULL,
            analyzed_at TEXT NOT NULL,
            analysis_version TEXT DEFAULT '',
            old_diagnostico TEXT DEFAULT '',
            old_score INTEGER,
            old_justificativa TEXT DEFAULT '',
            old_mensagem TEXT DEFAULT '',
            new_result_json TEXT DEFAULT '',
            source TEXT DEFAULT 'worker'
        )
        """)
        con.execute("""
        CREATE TABLE IF NOT EXISTS gemini_analysis_queue (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            campaign_id TEXT NOT NULL,
            lead_id INTEGER NOT NULL,
            priority INTEGER NOT NULL DEFAULT 1,
            status TEXT NOT NULL DEFAULT 'pending',
            attempts INTEGER NOT NULL DEFAULT 0,
            next_attempt_epoch REAL NOT NULL DEFAULT 0,
            last_error TEXT DEFAULT '',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            UNIQUE(campaign_id, lead_id)
        )
        """)
        con.execute("""
        CREATE TABLE IF NOT EXISTS gemini_worker_control (
            id INTEGER PRIMARY KEY CHECK (id=1),
            state TEXT NOT NULL DEFAULT 'idle',
            message TEXT DEFAULT '',
            updated_at TEXT NOT NULL
        )
        """)
        con.execute("INSERT OR IGNORE INTO gemini_worker_control(id,state,message,updated_at) VALUES(1,'idle','',datetime('now'))")
        con.execute("CREATE INDEX IF NOT EXISTS idx_gemini_queue_state ON gemini_analysis_queue(campaign_id,status,priority,id)")
        # Recover interrupted work safely after app restart.
        con.execute("""UPDATE gemini_analysis_queue SET status='pending', updated_at=?
                       WHERE status='processing'""", (now_text(),))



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
        "cnpj": ["cnpj"],
        "razao_social": ["razão social", "razao social"],
        "nome_fantasia": ["nome fantasia"],
        "endereco": ["endereço", "endereco"],
        "email_publico": ["e-mail público", "email publico", "email"],
        "cnae_principal": ["atividade principal", "cnae principal"],
        "situacao_cadastral": ["situação cadastral", "situacao cadastral"],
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
                      "link_alternativo", "place_id", "origem", "data_coleta", "cnpj",
                      "razao_social", "nome_fantasia", "endereco", "email_publico",
                      "cnae_principal", "situacao_cadastral"]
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
        query += " AND (empresa LIKE ? OR telefone LIKE ? OR site LIKE ? OR cnpj LIKE ? OR razao_social LIKE ?)"
        args += [f"%{search}%"] * 5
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


def update_lead_profile(lead_id: int, values: dict) -> None:
    allowed = {
        "cnpj", "razao_social", "nome_fantasia", "empresa", "telefone", "site",
        "perfil_google", "endereco", "email_publico", "cnae_principal",
        "situacao_cadastral", "owner_name", "owner_role",
        "owner_professional_phone", "owner_professional_email",
        "owner_contact_source", "observacoes"
    }
    updates = {key: clean(value) for key, value in values.items() if key in allowed}
    if not updates:
        return
    updates["atualizado_em"] = now_text()
    assignments = ", ".join(f"{key}=?" for key in updates)
    with db() as con:
        con.execute(f"UPDATE leads SET {assignments} WHERE id=?",
                    (*updates.values(), int(lead_id)))


def apply_cnpj_enrichment(lead_id: int, result: dict) -> list[str]:
    mapping = {
        "cnpj": "cnpj",
        "razao_social": "razao_social",
        "nome_fantasia": "nome_fantasia",
        "telefone_publico": "telefone",
        "endereco": "endereco",
        "email_publico": "email_publico",
        "cnae_principal": "cnae_principal",
        "situacao_cadastral": "situacao_cadastral",
    }
    with db() as con:
        row = con.execute("SELECT * FROM leads WHERE id=?", (int(lead_id),)).fetchone()
        if not row:
            raise ValueError("Empresa não encontrada no CRM.")
        updates = {}
        applied = []
        for source_key, target_key in mapping.items():
            new_value = clean(result.get(source_key))
            if new_value and not clean(row[target_key]):
                updates[target_key] = new_value
                applied.append(target_key)
        qsa_items = result.get("qsa", []) or []
        complementary = result.get("dados_complementares", {}) or {}
        legal_nature = clean(result.get("natureza_juridica") or complementary.get("natureza_juridica"))
        updates["qsa_json"] = json.dumps(qsa_items, ensure_ascii=False)
        updates["dados_complementares_json"] = json.dumps(complementary, ensure_ascii=False)
        # Empresário Individual não possui QSA societário; a própria pessoa titular é o contato-alvo.
        individual_nature = is_empresario_individual(legal_nature, complementary.get("codigo_natureza_juridica"))
        if individual_nature and not qsa_items:
            # Razão social pode ser o nome empresarial, não o nome civil do titular.
            if not clean(row["owner_role"]):
                updates["owner_role"] = "Titular — nome civil não confirmado"
        updates["cnpj_source"] = clean(result.get("fonte"))
        updates["cnpj_checked_at"] = clean(result.get("consultado_em"))
        updates["atualizado_em"] = now_text()
        assignments = ", ".join(f"{key}=?" for key in updates)
        con.execute(f"UPDATE leads SET {assignments} WHERE id=?",
                    (*updates.values(), int(lead_id)))
        con.execute("""INSERT INTO lead_enrichment_history
            (lead_id,checked_at,provider,cnpj,result_json,applied_fields_json)
            VALUES(?,?,?,?,?,?)""", (
                int(lead_id), clean(result.get("consultado_em")),
                "BrasilAPI / dados públicos de CNPJ", clean(result.get("cnpj")),
                json.dumps(result, ensure_ascii=False),
                json.dumps(applied, ensure_ascii=False)
            ))
    return applied


def apply_google_place(lead_id: int, result: dict, provider: str = "Google Maps (Playwright)") -> list[str]:
    mapping = {
        "telefone": "telefone", "site": "site", "perfil_google": "perfil_google",
        "endereco": "endereco", "place_id": "place_id",
    }
    with db() as con:
        row = con.execute("SELECT * FROM leads WHERE id=?", (int(lead_id),)).fetchone()
        if not row:
            raise ValueError("Empresa não encontrada no CRM.")
        updates = {}
        applied = []
        for source_key, target_key in mapping.items():
            value = clean(result.get(source_key))
            # Telefone confirmado no Maps substitui o telefone antigo; outros campos preenchem lacunas.
            should_update = bool(value) and (target_key == "telefone" or not clean(row[target_key]))
            if should_update and value != clean(row[target_key]):
                updates[target_key] = value
                applied.append(target_key)
        for source_key, target_key in (("avaliacao_google", "avaliacao_google"),
                                       ("numero_avaliacoes", "numero_avaliacoes")):
            value = result.get(source_key)
            if value is not None and row[target_key] is None:
                updates[target_key] = value
                applied.append(target_key)
        updates["atualizado_em"] = now_text()
        assignments = ", ".join(f"{key}=?" for key in updates)
        con.execute(f"UPDATE leads SET {assignments} WHERE id=?",
                    (*updates.values(), int(lead_id)))
        con.execute("""INSERT INTO lead_enrichment_history
            (lead_id,checked_at,provider,cnpj,result_json,applied_fields_json)
            VALUES(?,?,?,?,?,?)""", (
                int(lead_id), clean(result.get("consultado_em")),
                provider, clean(row["cnpj"]),
                json.dumps(result, ensure_ascii=False),
                json.dumps(applied, ensure_ascii=False)
            ))
    return applied


def set_enrichment_pending(lead_id: int, fields: list[str]) -> None:
    with db() as con:
        con.execute(
            "UPDATE leads SET enrichment_pending_json=?, atualizado_em=? WHERE id=?",
            (json.dumps(fields, ensure_ascii=False), now_text(), int(lead_id))
        )


def get_enrichment_history(lead_id: int) -> list[dict]:
    with db() as con:
        rows = con.execute(
            """SELECT checked_at, provider, cnpj, applied_fields_json
               FROM lead_enrichment_history WHERE lead_id=? ORDER BY id DESC LIMIT 10""",
            (int(lead_id),)
        ).fetchall()
    return [dict(row) for row in rows]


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
CNPJ: {lead.get('cnpj')}
Razão social: {lead.get('razao_social')}
Nome fantasia: {lead.get('nome_fantasia')}
Endereço cadastral: {lead.get('endereco')}
E-mail público cadastrado: {lead.get('email_publico')}
Atividade principal: {lead.get('cnae_principal')}
Situação cadastral: {lead.get('situacao_cadastral')}
Sócios e qualificações informados no QSA: {lead.get('qsa_json')}
Contato profissional do responsável, se publicamente informado: {lead.get('owner_name')} | {lead.get('owner_role')} | {lead.get('owner_professional_phone')} | {lead.get('owner_professional_email')}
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
        st.dataframe(overview[show_cols].head(30), width='stretch', hide_index=True)
        st.caption("A pontuação da IA é preliminar e não representa posição no Google nem garantia de conversão.")

with tabs[1]:
    st.subheader("Cadastro e acompanhamento")
    with db() as con:
        cities = [r["cidade"] for r in con.execute("SELECT DISTINCT cidade FROM leads WHERE cidade<>'' ORDER BY cidade")]
        segments = [r["segmento"] for r in con.execute("SELECT DISTINCT segmento FROM leads WHERE segmento<>'' ORDER BY segmento")]
    f1, f2, f3, f4 = st.columns(4)
    search = f1.text_input("Buscar empresa, telefone ou site")
    city_filter = f2.selectbox("Cidade", ["Todas"] + cities)
    segment_filter = f3.selectbox("Segmento", ["Todos"] + segments)
    status_filter = f4.selectbox("Status comercial", ["Todos", "Novo", "Pesquisar", "Qualificado", "Contato iniciado",
                                                      "Aguardando resposta", "Reunião", "Proposta", "Cliente",
                                                      "Não contatar", "Descartado"])
    opportunity_filter = st.selectbox("Oportunidade digital", ["Todas", "Sem site cadastrado", "Com site cadastrado"])
    leads_df = get_leads(search, city_filter, segment_filter, status_filter)
    if opportunity_filter == "Sem site cadastrado":
        leads_df = leads_df[leads_df["site"].fillna("").astype(str).str.strip() == ""]
    elif opportunity_filter == "Com site cadastrado":
        leads_df = leads_df[leads_df["site"].fillna("").astype(str).str.strip() != ""]
    st.caption(f"{len(leads_df)} empresas encontradas")
    if not leads_df.empty:
        display_cols = ["id", "empresa", "cnpj", "cidade", "segmento", "telefone", "site", "avaliacao_google",
                        "numero_avaliacoes", "score_ia", "prioridade", "status", "proxima_acao"]
        st.dataframe(leads_df[display_cols], width='stretch', hide_index=True)
        options = {f'{r["id"]} — {r["empresa"]} ({r["cidade"]})': int(r["id"])
                   for _, r in leads_df.iterrows()}
        selected_label = st.selectbox("Abrir cadastro para atualizar", list(options))
        selected_id = options[selected_label]
        selected = leads_df[leads_df["id"] == selected_id].iloc[0]
        crm_tabs = st.tabs(["Prospecção", "Cadastro", "Enriquecimento", "Auditoria", "Academia comercial"])
        with crm_tabs[0]:
            st.caption("Visão rápida para decidir quem abordar, por qual canal e com qual oportunidade.")
            try:
                saved_gemini = json.loads(clean(selected.get("gemini_research_json", "{}")) or "{}")
            except (TypeError, ValueError):
                saved_gemini = {}
            saved_contacts = saved_gemini.get("contatos_socios", {})
            contact_items = saved_contacts.get("contatos", []) if isinstance(saved_contacts, dict) else []
            try:
                qsa_preview = json.loads(clean(selected.get("qsa_json", "[]")) or "[]")
            except (TypeError, ValueError):
                qsa_preview = []
            site_exists = bool(clean(selected.get("site", "")))
            st.markdown("**Oportunidade principal**")
            if not site_exists:
                st.warning("Sem site cadastrado no CRM — verificar se a empresa realmente não possui site. Este é um alvo prioritário da prospecção.")
            else:
                st.info("A empresa possui site cadastrado. Consulte a auditoria para identificar problemas reais antes de abordar.")
            summary_cols = st.columns(3)
            summary_cols[0].metric("Telefone comercial", clean(selected.get("telefone")) or "Não encontrado")
            summary_cols[1].metric("E-mail público", clean(selected.get("email_publico")) or "Não encontrado")
            summary_cols[2].metric("Avaliação Google", str(selected.get("avaliacao_google")) if clean(selected.get("avaliacao_google")) else "Não informada")
            st.markdown("**Quem pode decidir**")
            if qsa_preview:
                for person in qsa_preview[:5]:
                    st.write(f"• {person.get('nome','Nome não informado')} — {person.get('qualificacao','Qualificação não informada')}")
            elif clean(selected.get("owner_name", "")):
                st.write(f"{clean(selected.get('owner_name'))} — {clean(selected.get('owner_role')) or 'Função não informada'}")
            else:
                st.info("Responsável ainda não identificado. Use a aba Enriquecimento para pesquisar o QSA.")
            st.markdown("**Canais profissionais identificados**")
            if clean(selected.get("owner_professional_phone", "")):
                st.write(f"Telefone do responsável: {clean(selected.get('owner_professional_phone'))}")
            if clean(selected.get("owner_professional_email", "")):
                st.write(f"E-mail do responsável: {clean(selected.get('owner_professional_email'))}")
            if contact_items:
                for person_contact in contact_items[:5]:
                    st.write(f"**{person_contact.get('nome_socio') or 'Sócio'}**")
                    st.write(f"Telefone profissional: {person_contact.get('telefone_profissional') or 'Não encontrado'} · WhatsApp: {person_contact.get('whatsapp_status') or 'não verificado'}")
                    st.write(f"E-mail: {person_contact.get('email_profissional') or 'Não encontrado'}")
                    if person_contact.get("url_profissional"):
                        st.markdown(f"[Abrir perfil profissional]({person_contact['url_profissional']})")
                    if person_contact.get("fonte_url"):
                        st.caption(f"Fonte: {person_contact['fonte_url']}")
            elif not clean(selected.get("owner_professional_phone", "")) and not clean(selected.get("owner_professional_email", "")):
                st.info("Ainda não há contato direto confirmado. Telefone comercial não deve ser tratado automaticamente como contato do decisor.")
            st.markdown("**Presença digital**")
            st.write(f"Site: {clean(selected.get('site')) or 'Não cadastrado'}")
            if clean(selected.get("perfil_google")):
                st.markdown(f"[Abrir perfil Google / Maps]({clean(selected.get('perfil_google'))})")
            digital_links = saved_gemini.get("presenca_digital", []) if isinstance(saved_gemini, dict) else []
            for link in digital_links[:8]:
                if link.get("url"):
                    st.markdown(f"- [{link.get('tipo') or 'Link'} — {link.get('nome') or link['url']}]({link['url']})")
            st.markdown("**Acompanhamento**")
            st.write(f"Status: {clean(selected.get('status')) or 'Novo'} · Prioridade: {clean(selected.get('prioridade')) or 'Não definida'}")
            st.write(f"Próxima ação: {clean(selected.get('proxima_acao')) or 'Definir próxima ação'}")
            if clean(selected.get("diagnostico_ia")):
                with st.expander("Último diagnóstico Gemini"):
                    st.write(selected.get("diagnostico_ia"))
                    st.write("Mensagem sugerida:", selected.get("mensagem_ia"))

            st.divider()
            st.markdown("### Assistente de conversa")
            st.caption("Roteiro guiado + copiloto Gemini. Use a sugestão como apoio; personalize e envie você mesmo.")
            sales_stage_options = [
                "Primeiro contato", "Aceitou conversar", "Explorar objetivo", "Explorar preocupação",
                "Pedir permissão para diagnóstico", "Enviar diagnóstico autorizado", "Depois do diagnóstico",
                "Descobrir interesse", "Apresentar proposta", "Cliente precisa pensar",
                "Cliente sem interesse", "Não é o momento", "Já tem site ou fornecedor",
                "Não quer mais contato", "Sem resposta", "Aceitou acompanhar conteúdo",
            ]
            sales_templates = {
                "Primeiro contato": "Olá, tudo bem? Meu nome é [nome], falo pela ABMSOL. Conheci a [empresa] enquanto pesquisava negócios de [segmento] em [cidade]. Gostaria de entender um pouco melhor o trabalho de vocês e como a empresa vem se desenvolvendo. Posso te fazer uma pergunta rápida?",
                "Aceitou conversar": "Obrigado! Para eu não partir de suposições: hoje, como a maioria dos clientes novos conhece a [empresa]?",
                "Explorar objetivo": "Entendi. E se pudesse melhorar uma coisa na divulgação ou na presença digital da empresa nos próximos meses, o que seria mais importante para vocês?",
                "Explorar preocupação": "Faz sentido. O que vocês já tentaram fazer para resolver isso? O que funcionou e o que acabou não trazendo o resultado esperado?",
                "Pedir permissão para diagnóstico": "Enquanto conhecia a presença digital da [empresa], observei um ponto que talvez mereça atenção: [descrever evidência objetiva]. Posso te mostrar uma comparação rápida e explicar por que isso pode ser uma oportunidade?",
                "Enviar diagnóstico autorizado": "Obrigado pela abertura! Preparei uma análise breve com [ponto observado] e [oportunidade]. A ideia não é criticar o que vocês já construíram, mas mostrar caminhos que talvez ajudem a empresa a apresentar melhor seu trabalho. Aqui está: [link].",
                "Depois do diagnóstico": "Oi, [nome]! Conseguiu olhar a análise que te enviei? Fiquei curioso para saber se o ponto que destaquei conversa com o momento e os objetivos da [empresa].",
                "Descobrir interesse": "Pelo que você comentou, parece que [objetivo/dificuldade] é o ponto mais importante agora. Posso te explicar algumas possibilidades e, se fizer sentido, preparar uma proposta adequada à realidade de vocês?",
                "Apresentar proposta": "Com base no que conversamos, minha sugestão é [solução], porque ela pode ajudar em [objetivo acordado]. A proposta contempla [escopo], [etapas] e investimento de [valor]. Posso explicar cada parte para você avaliar com tranquilidade?",
                "Cliente precisa pensar": "Claro, é importante avaliar com calma. Existe alguma dúvida sobre a solução, o investimento ou o momento de começar que eu possa esclarecer?",
                "Cliente sem interesse": "Sem problema, obrigado por me responder. Só para eu entender e melhorar minhas abordagens: hoje vocês já estão bem atendidos nessa parte ou esse tipo de investimento simplesmente não está entre as prioridades da empresa?",
                "Não é o momento": "Entendo perfeitamente. É uma questão de momento. Você gostaria que eu retomasse esse assunto em algum período específico ou prefere nos procurar quando fizer sentido?",
                "Já tem site ou fornecedor": "Que bom que vocês já cuidam dessa parte! Não quero sugerir uma mudança sem necessidade. Se algum dia quiserem uma segunda opinião sobre um ponto específico, ficamos à disposição.",
                "Não quer mais contato": "Compreendido. Obrigado por avisar. Não faremos novos contatos comerciais. Desejo sucesso à empresa.",
                "Sem resposta": "Olá, [nome]. Só retomando minha mensagem anterior para saber se faz sentido conversar sobre a presença digital da [empresa]. Se não for uma prioridade agora, tudo bem — agradeço pela atenção e não vou insistir.",
                "Aceitou acompanhar conteúdo": "Fico feliz! Aqui está nosso canal: [link]. Compartilhamos ideias sobre presença digital e oportunidades para negócios.",
            }
            stage = st.selectbox("Etapa da conversa", sales_stage_options, key=f"sales_stage_{selected_id}")
            base_message = sales_templates[stage].replace("[empresa]", clean(selected["empresa"])).replace("[segmento]", clean(selected["segmento"]) or "seu segmento").replace("[cidade]", clean(selected["cidade"]))
            if stage == "Primeiro contato" and not clean(selected.get("site")):
                base_message = (
                    f"Olá, tudo bem? Meu nome é [nome], falo pela ABMSOL. Conheci a {clean(selected['empresa'])} "
                    f"enquanto pesquisava empresas de {clean(selected['segmento']) or 'sua região'} em {clean(selected['cidade'])}. "
                    "Ao procurar informações sobre a empresa, não consegui identificar um site próprio. Pode ser que exista e eu não tenha localizado. "
                    "Vocês têm um site atualmente ou concentram a apresentação dos serviços em outros canais?"
                )
            elif stage == "Primeiro contato" and clean(selected.get("site")):
                latest_audits = get_site_audits(DB_PATH, selected_id)
                observed = []
                if latest_audits:
                    observed = latest_audits[0]["result"].get("problemas_observados", [])
                if observed:
                    first_problem = observed[0]
                    evidence_text = first_problem.get("problema", "") if isinstance(first_problem, dict) else str(first_problem)
                    base_message = (
                        f"Olá, tudo bem? Meu nome é [nome], falo pela ABMSOL. Conheci a {clean(selected['empresa'])} "
                        f"e dei uma olhada no site de vocês. Notei um ponto específico que talvez valha revisar: {evidence_text}. "
                        "Posso compartilhar uma observação rápida para vocês avaliarem?"
                    )
            st.text_area("Mensagem sugerida (edite antes de enviar)", value=base_message, height=135, key=f"sales_message_{selected_id}")
            st.caption("A mensagem é um ponto de partida. Use apenas fatos confirmados, faça uma pergunta por vez e não envie diagnóstico sem autorização.")
            with st.expander("Copiloto Gemini: recebi uma resposta do lead"):
                st.write("Cole a resposta recebida. O Gemini vai interpretar o contexto, sugerir uma resposta e indicar o que registrar.")
                received_reply = st.text_area("Resposta recebida", key=f"sales_reply_{selected_id}", height=100)
                sales_api_key = os.getenv("GEMINI_API_KEY", "").strip()
                sales_model = os.getenv("GEMINI_MODEL", "gemini-2.5-flash").strip()
                if st.button("Analisar resposta e sugerir próximo passo", key=f"sales_copilot_{selected_id}", disabled=not bool(sales_api_key and received_reply.strip())):
                    try:
                        current_audit = get_site_audits(DB_PATH, selected_id)
                        audit_summary = current_audit[0]["result"] if current_audit else {}
                        prompt = (
                            "Você é um treinador comercial consultivo da ABMSOL. Ajude uma pessoa iniciante em vendas a responder com naturalidade, "
                            "sem pressão, sem manipulação e sem inventar fatos. A ABMSOL prospecta principalmente empresas sem site identificado "
                            "ou com site ruim comprovado. Oferta prioritária: criação ou melhoria de sites; presença no Google/IA somente com evidência. "
                            "Use o método: conhecer, compreender, diagnosticar, contribuir, construir valor, decidir sem pressão, acompanhar. "
                            "Uma objeção é aprendizado, não algo a vencer. Respeite pedido de não contato. Faça no máximo uma pergunta por mensagem. "
                            "Não assuma que telefone comercial é contato direto ou WhatsApp. "
                            "Retorne JSON: {\"interpretacao\":\"\",\"tipo_resposta\":\"positiva|objeção|negativa|neutra|pedido_nao_contatar|sem_contexto\","
                            "\"possivel_motivo\":\"\",\"resposta_sugerida\":\"\",\"pergunta_de_aprendizado\":\"\","
                            "\"proximo_passo\":\"\",\"registro_recomendado\":\"\",\"followup_sugerido\":\"nenhum ou data/período\","
                            "\"nao_contatar\":false,\"aprendizado\":\"\"}. "
                            "Empresa: " + clean(selected["empresa"]) + "; cidade: " + clean(selected["cidade"])
                            + "; segmento: " + clean(selected["segmento"]) + "; site: " + clean(selected.get("site"))
                            + "; diagnóstico disponível: " + json.dumps(audit_summary, ensure_ascii=False)[:7000]
                            + "; etapa atual: " + stage + "; mensagem enviada: " + st.session_state.get(f"sales_message_{selected_id}", "")
                            + "; resposta recebida: " + received_reply
                        )
                        with st.spinner("Gemini analisando a conversa..."):
                            guidance = gemini_grounded_research(prompt, sales_api_key, sales_model)
                        st.session_state[f"sales_guidance_{selected_id}"] = guidance
                    except Exception as exc:
                        st.error(f"Não foi possível analisar a resposta: {exc}")
                guidance = st.session_state.get(f"sales_guidance_{selected_id}", {})
                if guidance:
                    st.markdown("**O que pode estar acontecendo**")
                    st.write(guidance.get("interpretacao", ""))
                    if guidance.get("possivel_motivo"):
                        st.caption("Possível motivo: " + guidance["possivel_motivo"])
                    if guidance.get("resposta_sugerida"):
                        st.markdown("**Resposta sugerida**")
                        st.code(guidance["resposta_sugerida"], language=None)
                    if guidance.get("pergunta_de_aprendizado"):
                        st.markdown("**Pergunta opcional para entender melhor**")
                        st.write(guidance["pergunta_de_aprendizado"])
                    if guidance.get("aprendizado"):
                        st.info("Aprendizado: " + guidance["aprendizado"])
                    if guidance.get("proximo_passo"):
                        st.write("Próximo passo: " + guidance["proximo_passo"])
                    if guidance.get("nao_contatar"):
                        st.error("Pedido de não contato detectado. Registre e bloqueie novas abordagens.")
            st.markdown("**Registrar interação**")
            interaction_reply = st.session_state.get(f"sales_reply_{selected_id}", "")
            guidance = st.session_state.get(f"sales_guidance_{selected_id}", {})
            with st.form(f"sales_log_form_{selected_id}"):
                channel = st.selectbox("Canal", ["WhatsApp", "Telefone", "E-mail", "LinkedIn", "Presencial", "Outro"], key=f"sales_channel_{selected_id}")
                direction = st.selectbox("Tipo de interação", ["outbound", "inbound"], format_func=lambda x: "Mensagem enviada" if x=="outbound" else "Resposta recebida")
                sent_text = st.text_area("O que foi enviado / conversado", value=st.session_state.get(f"sales_message_{selected_id}", ""), key=f"sales_sent_{selected_id}", height=90)
                reply_text = st.text_area("Resposta do lead", value=interaction_reply, key=f"sales_log_reply_{selected_id}", height=80)
                outcome = st.selectbox("Resultado", ["Positivo", "Negativo", "Neutro", "Sem resposta", "Não quer mais contato", "Avançou para proposta", "Cliente"], key=f"sales_outcome_{selected_id}")
                objection = st.selectbox("Motivo / objeção", ["Não identificado", "Já tem site", "Já tem fornecedor", "Não vê necessidade", "Sem orçamento", "Não é prioridade", "Não é o momento", "Não chegou ao decisor", "Não confia / não conhece", "Preço", "Precisa falar com sócio", "Outro"], key=f"sales_objection_{selected_id}")
                learning = st.text_area("O que aprendemos com essa resposta?", value=guidance.get("aprendizado", ""), key=f"sales_learning_{selected_id}")
                next_action = st.text_input("Próxima ação combinada", value=guidance.get("proximo_passo", ""), key=f"sales_next_{selected_id}")
                followup = st.text_input("Data de retorno (se autorizada, AAAA-MM-DD)", value="", key=f"sales_followup_{selected_id}")
                submitted = st.form_submit_button("Salvar interação")
                if submitted:
                    no_contact = outcome == "Não quer mais contato" or bool(guidance.get("nao_contatar"))
                    with db() as con:
                        con.execute(
                            """INSERT INTO sales_interactions
                            (lead_id,created_at,stage,channel,direction,message_sent,reply_received,outcome,objection_reason,learning,next_action,followup_date,ai_guidance_json)
                            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                            (int(selected_id), now_text(), stage, channel, direction, sent_text, reply_text, outcome, objection, learning, next_action, followup, json.dumps(guidance, ensure_ascii=False))
                        )
                        if no_contact:
                            con.execute("UPDATE leads SET status='Não contatar', proxima_acao='', atualizado_em=? WHERE id=?", (now_text(), int(selected_id)))
                        elif followup:
                            con.execute("UPDATE leads SET proxima_acao=?, atualizado_em=? WHERE id=?", (f"Retomar em {followup}: {next_action}", now_text(), int(selected_id)))
                    st.success("Interação registrada." + (" Lead marcado como Não contatar." if no_contact else ""))
                    st.rerun()
            with st.expander("Histórico de conversas deste lead"):
                with db() as con:
                    history = con.execute("SELECT * FROM sales_interactions WHERE lead_id=? ORDER BY id DESC LIMIT 30", (int(selected_id),)).fetchall()
                if not history:
                    st.info("Nenhuma interação registrada ainda.")
                else:
                    for item in history:
                        st.markdown(f"**{item['created_at']} · {item['stage']} · {item['channel']} · {item['outcome']}**")
                        if item["message_sent"]:
                            st.caption("Enviado: " + item["message_sent"])
                        if item["reply_received"]:
                            st.write("Resposta: " + item["reply_received"])
                        if item["objection_reason"] and item["objection_reason"] != "Não identificado":
                            st.write("Motivo: " + item["objection_reason"])
                        if item["learning"]:
                            st.info("Aprendizado: " + item["learning"])
                        if item["next_action"]:
                            st.write("Próxima ação: " + item["next_action"])
                        st.divider()
        with crm_tabs[1]:
            with st.form("edit_lead_form"):
                st.markdown("**Dados comerciais e cadastrais**")
                cnpj_col, legal_col = st.columns(2)
                profile_cnpj = cnpj_col.text_input("CNPJ", value=clean(selected.get("cnpj", "")))
                profile_legal = legal_col.text_input("Razão social", value=clean(selected.get("razao_social", "")))
                name_col, status_col = st.columns(2)
                profile_trade_name = name_col.text_input("Nome fantasia", value=clean(selected.get("nome_fantasia", "")))
                profile_company = status_col.text_input("Nome de exibição", value=clean(selected["empresa"]))
                phone_col, site_col = st.columns(2)
                profile_phone = phone_col.text_input("Telefone comercial", value=clean(selected["telefone"]))
                profile_site = site_col.text_input("Site oficial", value=clean(selected["site"]))
                maps_col, email_col = st.columns(2)
                profile_maps = maps_col.text_input("Perfil Google / Maps", value=clean(selected["perfil_google"]))
                profile_email = email_col.text_input("E-mail público da empresa", value=clean(selected.get("email_publico", "")))
                profile_address = st.text_input("Endereço", value=clean(selected.get("endereco", "")))
                cnae_col, legal_status_col = st.columns(2)
                profile_cnae = cnae_col.text_input("Atividade principal (CNAE)", value=clean(selected.get("cnae_principal", "")))
                profile_legal_status = legal_status_col.text_input("Situação cadastral CNPJ", value=clean(selected.get("situacao_cadastral", "")))
                st.markdown("**Responsável / contato profissional**")
                owner_col, role_col = st.columns(2)
                profile_owner = owner_col.text_input("Nome do sócio ou responsável", value=clean(selected.get("owner_name", "")))
                profile_owner_role = role_col.text_input("Qualificação / cargo", value=clean(selected.get("owner_role", "")))
                owner_phone_col, owner_email_col = st.columns(2)
                profile_owner_phone = owner_phone_col.text_input("Telefone profissional público do responsável", value=clean(selected.get("owner_professional_phone", "")))
                profile_owner_email = owner_email_col.text_input("E-mail profissional público do responsável", value=clean(selected.get("owner_professional_email", "")))
                profile_owner_source = st.text_input("Fonte do contato do responsável", value=clean(selected.get("owner_contact_source", "")))
                st.caption("Não registre telefones pessoais privados obtidos sem autorização. Prefira canais publicados para contato profissional.")
                st.divider()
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
                    update_lead_profile(selected_id, {
                        "cnpj": profile_cnpj, "razao_social": profile_legal,
                        "nome_fantasia": profile_trade_name, "empresa": profile_company,
                        "telefone": profile_phone, "site": profile_site,
                        "perfil_google": profile_maps, "email_publico": profile_email,
                        "endereco": profile_address, "cnae_principal": profile_cnae,
                        "situacao_cadastral": profile_legal_status,
                        "owner_name": profile_owner, "owner_role": profile_owner_role,
                        "owner_professional_phone": profile_owner_phone,
                        "owner_professional_email": profile_owner_email,
                        "owner_contact_source": profile_owner_source,
                        "observacoes": new_notes
                    })
                    st.success("Cadastro e contatos atualizados.")
                    st.rerun()
            if clean(selected["diagnostico_ia"]):
                st.markdown("**Último diagnóstico Gemini**")
                st.write(selected["diagnostico_ia"])
                st.write("Mensagem sugerida:", selected["mensagem_ia"])

            st.divider()

        with crm_tabs[2]:
            with st.expander("Enriquecimento completo da empresa", expanded=True):
                st.caption("O Playwright coleta páginas públicas; o Gemini analisa as evidências sem Search Grounding. Após sua confirmação, a BrasilAPI valida o CNPJ e retorna o QSA. O Google Maps atualiza os dados comerciais.")
                if st.button("Pesquisar CNPJ com Gemini e atualizar dados do Maps", type="primary", key=f"full_enrichment_run_{selected_id}"):
                    for prefix in ("full_cnpj_candidates_", "full_maps_results_", "full_cnpj_error_", "full_maps_error_", "full_cnpj_match_", "full_maps_match_"):
                        st.session_state.pop(prefix + str(selected_id), None)
                    cnpj_candidates = []
                    maps_results = []
                    try:
                        api_key = os.getenv("GEMINI_API_KEY", "").strip()
                        model = os.getenv("GEMINI_MODEL", "gemini-2.5-flash").strip()
                        with st.spinner("Coletando páginas públicas para análise do Gemini..."):
                            with MapsScraper(headless=True) as scraper:
                                evidence = scraper.search_web_evidence(
                                    f'"{clean(selected["empresa"])}" "{clean(selected["cidade"])}" CNPJ',
                                    max_pages=8,
                                )
                                evidence += scraper.search_web_evidence(
                                    f'"{clean(selected["empresa"])}" "{clean(selected["cidade"])}" site telefone contato',
                                    max_pages=5,
                                )
                        prompt = (
                            "Analise as evidências públicas coletadas abaixo. Não faça pesquisa externa nem presuma fatos "
                            "além do conteúdo fornecido. Identifique CNPJ somente quando o texto e a URL sustentarem "
                            "a associação com a empresa informada. Identifique também presença digital pública. "
                            "Empresa: " + clean(selected["empresa"]) + ". Cidade: " + clean(selected["cidade"]) + ". "
                            "Retorne JSON: {\"cnpj_candidatos\":[{\"cnpj\":\"14 dígitos\",\"razao_social\":\"\","
                            "\"nome_fantasia\":\"\",\"endereco\":\"\",\"evidencia\":\"\",\"fonte_url\":\"\","
                            "\"confianca\":\"alta|media|baixa\"}],\"presenca_digital\":[{\"tipo\":\"site|linktree|beacons|"
                            "doctoralia|instagram|facebook|linkedin|agendamento|diretorio|outro\",\"nome\":\"\","
                            "\"url\":\"\",\"descricao\":\"\",\"fonte_url\":\"\"}]}. Não invente dados. "
                            "EVIDÊNCIAS: " + json.dumps(evidence, ensure_ascii=False)[:42000]
                        )
                        with st.spinner("Gemini analisando evidências sem Search Grounding..."):
                            gemini_result = gemini_grounded_research(prompt, api_key, model)
                        gemini_result["_fontes"] = [{"title": x.get("title"), "url": x.get("url")} for x in evidence if x.get("url")]
                        gemini_result["_grounded"] = bool(evidence)
                        st.session_state[f"gemini_company_result_{selected_id}"] = gemini_result
                        cnpj_candidates = []
                        for item in gemini_result.get("cnpj_candidatos", []):
                            number = re.sub(r"\D", "", str(item.get("cnpj", "")))
                            if len(number) == 14:
                                cnpj_candidates.append({
                                    "cnpj": number, "cnpj_formatado": number,
                                    "titulo": item.get("razao_social") or item.get("nome_fantasia") or "Candidato Gemini",
                                    "trecho": item.get("evidencia") or "",
                                    "url": item.get("fonte_url") or "",
                                    "confianca": item.get("confianca") or "não informada",
                                })
                        if not evidence:
                            st.session_state[f"full_cnpj_error_{selected_id}"] = "Não foi possível coletar páginas públicas para análise."
                    except Exception as exc:
                        st.session_state[f"full_cnpj_error_{selected_id}"] = str(exc)
                    try:
                        with st.spinner("Pesquisando dados comerciais no Google Maps..."):
                            with MapsScraper(headless=True) as scraper:
                                maps_results = scraper.search_business(clean(selected["empresa"]), clean(selected["cidade"]), max_results=5, delay=1.5)
                    except Exception as exc:
                        st.session_state[f"full_maps_error_{selected_id}"] = str(exc)
                    existing_cnpj = clean(selected.get("cnpj", ""))
                    if existing_cnpj and not any(re.sub(r"\D", "", item.get("cnpj", "")) == re.sub(r"\D", "", existing_cnpj) for item in cnpj_candidates):
                        cnpj_candidates.insert(0, {"cnpj": existing_cnpj, "cnpj_formatado": existing_cnpj, "titulo": "CNPJ já cadastrado no CRM", "url": "", "trecho": "Número já existente no cadastro; confirme se pertence a esta empresa.", "fonte": "CRM"})
                    st.session_state[f"full_cnpj_candidates_{selected_id}"] = cnpj_candidates
                    st.session_state[f"full_maps_results_{selected_id}"] = maps_results
                    if not cnpj_candidates and not st.session_state.get(f"full_cnpj_error_{selected_id}"):
                        st.session_state[f"full_cnpj_error_{selected_id}"] = "O Google não retornou CNPJ identificável nos resultados."
                    if not maps_results and not st.session_state.get(f"full_maps_error_{selected_id}"):
                        st.session_state[f"full_maps_error_{selected_id}"] = "Nenhum resultado de empresa foi identificado no Google Maps."

                cnpj_candidates = st.session_state.get(f"full_cnpj_candidates_{selected_id}", [])
                maps_results = st.session_state.get(f"full_maps_results_{selected_id}", [])
                if st.session_state.get(f"full_cnpj_error_{selected_id}"):
                    st.warning("Pesquisa de CNPJ com Gemini: " + st.session_state[f"full_cnpj_error_{selected_id}"])
                if st.session_state.get(f"full_maps_error_{selected_id}"):
                    st.warning("Google Maps: " + st.session_state[f"full_maps_error_{selected_id}"])

                selected_cnpj_candidate = None
                if cnpj_candidates:
                    cnpj_labels = [
                        f"{item.get('cnpj_formatado') or item.get('cnpj')} — {item.get('titulo') or 'Resultado Google'}"
                        for item in cnpj_candidates
                    ]
                    cnpj_idx = st.selectbox("Confirme o CNPJ identificado pelo Gemini", range(len(cnpj_labels)), format_func=lambda x: cnpj_labels[x], key=f"full_cnpj_match_{selected_id}")
                    selected_cnpj_candidate = cnpj_candidates[cnpj_idx]
                    st.caption(selected_cnpj_candidate.get("trecho") or "Evidência não disponível.")
                    st.caption("Confiança indicada pelo Gemini: " + str(selected_cnpj_candidate.get("confianca", "não informada")))
                    gemini_sources = st.session_state.get(f"gemini_company_result_{selected_id}", {}).get("_fontes", [])
                    for source in gemini_sources[:10]:
                        st.markdown(f"- [{source.get('title')}]({source.get('url')})")
                    if selected_cnpj_candidate.get("url"):
                        st.markdown(f"[Abrir resultado original do Google]({selected_cnpj_candidate['url']})")

                if research := st.session_state.get(f"gemini_company_result_{selected_id}", {}):
                    digital_links = research.get("presenca_digital", [])
                    if digital_links:
                        st.markdown("**Links e presença digital encontrados pelo Gemini**")
                        for item in digital_links:
                            label = f"{item.get('tipo') or 'link'} — {item.get('nome') or item.get('url') or 'Resultado'}"
                            if item.get("url"):
                                st.markdown(f"- [{label}]({item['url']})")
                            if item.get("descricao"):
                                st.caption(item["descricao"])
                    for source in research.get("_fontes", [])[:12]:
                        st.markdown(f"- [{source.get('title')}]({source.get('url')})")
                    if research.get("_consultas_google"):
                        st.caption("Pesquisas do Gemini: " + " · ".join(research["_consultas_google"][:8]))
                    if research.get("_sugestoes_google_html"):
                        st.markdown(research["_sugestoes_google_html"], unsafe_allow_html=True)

                selected_map = None
                if maps_results:
                    labels = [f"{item.get('nome') or 'Nome não informado'} — {item.get('endereco') or 'Endereço não informado'}" for item in maps_results]
                    idx = st.selectbox("Confirme a empresa no Google Maps", range(len(labels)), format_func=lambda x: labels[x], key=f"full_maps_match_{selected_id}")
                    selected_map = maps_results[idx]
                    st.write(f"**Telefone Maps:** {selected_map.get('telefone') or 'Não encontrado'} · **Site:** {selected_map.get('website') or 'Não encontrado'}")
                    st.write(f"**Endereço:** {selected_map.get('endereco') or 'Não encontrado'} · **Perfil:** {selected_map.get('maps_url') or 'Não encontrado'}")

                if cnpj_candidates or maps_results:
                    if st.button("Confirmar resultado e salvar enriquecimento", type="primary", key=f"full_enrichment_apply_{selected_id}"):
                        applied = []
                        missing = []
                        if selected_cnpj_candidate:
                            try:
                                with st.spinner("Consultando dados cadastrais e quadro societário na BrasilAPI..."):
                                    cnpj_result = lookup_cnpj(selected_cnpj_candidate.get("cnpj", ""))
                                applied.extend(apply_cnpj_enrichment(selected_id, cnpj_result))
                            except Exception as exc:
                                missing.extend(["CNPJ", "situação cadastral", "quadro societário"])
                                st.warning(f"Não foi possível validar o CNPJ na BrasilAPI: {exc}")
                        else:
                            missing.extend(["CNPJ", "situação cadastral", "quadro societário"])

                        if selected_map:
                            payload = {
                                "telefone": selected_map.get("telefone"), "site": selected_map.get("website"),
                                "perfil_google": selected_map.get("maps_url"), "endereco": selected_map.get("endereco"),
                                "place_id": selected_map.get("place_id"), "avaliacao_google": selected_map.get("avaliacao"),
                                "numero_avaliacoes": selected_map.get("total_avaliacoes"), "consultado_em": now_text(),
                            }
                            applied.extend(apply_google_place(selected_id, payload, provider="Google Maps via Playwright (captura pública)"))
                            missing.extend([
                                label for label, key in (
                                    ("telefone comercial", "telefone"), ("site", "site"), ("perfil Google", "perfil_google"),
                                    ("endereço comercial", "endereco"), ("avaliação Google", "avaliacao_google"),
                                    ("quantidade de avaliações", "numero_avaliacoes"),
                                ) if payload.get(key) in (None, "")
                            ])
                        else:
                            missing.extend(["telefone comercial", "site", "perfil Google", "endereço comercial", "avaliação Google"])

                        missing = list(dict.fromkeys(missing))
                        set_enrichment_pending(selected_id, missing)
                        for prefix in ("full_cnpj_candidates_", "full_maps_results_", "full_cnpj_error_", "full_maps_error_", "full_cnpj_match_", "full_maps_match_"):
                            st.session_state.pop(prefix + str(selected_id), None)
                        st.success("Enriquecimento concluído. Campos atualizados: " + (", ".join(applied) if applied else "nenhum dado novo retornado."))
                        if missing:
                            st.warning("Ainda pendente para pesquisa manual: " + ", ".join(missing))
                        st.rerun()

                pending = st.session_state.get(f"full_enrichment_pending_{selected_id}")
                if pending is None:
                    try:
                        pending = json.loads(clean(selected.get("enrichment_pending_json", "[]")) or "[]")
                    except (TypeError, ValueError):
                        pending = []
                if pending:
                    st.warning("Informações pendentes: " + ", ".join(pending))
                try:
                    dossier = json.loads(clean(selected.get("dados_complementares_json", "{}")) or "{}")
                except (TypeError, ValueError):
                    dossier = {}
                if dossier:
                    with st.expander("Dossiê complementar já salvo"):
                        st.json(dossier)

            with st.expander("Quadro societário e histórico de consultas"):
                stored_qsa = selected.get("qsa_json", "[]")
                try:
                    qsa_items = json.loads(stored_qsa or "[]")
                except (TypeError, ValueError):
                    qsa_items = []
                try:
                    legal_dossier = json.loads(clean(selected.get("dados_complementares_json", "{}")) or "{}")
                except (TypeError, ValueError):
                    legal_dossier = {}
                legal_nature = clean(legal_dossier.get("natureza_juridica"))
                is_individual = is_empresario_individual(legal_nature, legal_dossier.get("codigo_natureza_juridica"))
                owner_name = clean(selected.get("owner_name"))
                if qsa_items:
                    for partner in qsa_items:
                        st.write(f"**{partner.get('nome','Nome não informado')}** — {partner.get('qualificacao','Qualificação não informada')}")
                    contact_targets = [{"nome": x.get("nome"), "qualificacao": x.get("qualificacao")} for x in qsa_items]
                    target_label = "sócios"
                elif is_individual:
                    legal_name = clean(selected.get("razao_social"))
                    owner_is_legal_name = bool(owner_name and legal_name and normalize_match_text(owner_name) == normalize_match_text(legal_name))
                    titular = "" if owner_is_legal_name else owner_name
                    if titular:
                        st.info(f"Esta empresa é Empresário Individual. Titular cadastrado: **{titular}**.")
                        contact_targets = [{"nome": titular, "qualificacao": "Titular — Empresário Individual"}]
                    else:
                        st.warning("A empresa é Empresário Individual, mas o nome civil do titular não está confirmado. A razão social não será tratada como pessoa nem usada para pesquisar telefone pessoal.")
                        contact_targets = []
                    target_label = "titular"
                else:
                    st.warning("A BrasilAPI não retornou integrantes do QSA nesta consulta. Isso não confirma que a empresa não tenha sócios. Confira a natureza jurídica ou tente consultar novamente.")
                    contact_targets = []
                    target_label = "responsável"
                st.divider()
                st.markdown(f"**Pesquisa de contatos profissionais de {target_label} com Gemini**")
                st.caption("Pesquisa apenas contatos profissionais publicados: telefone comercial, WhatsApp explicitamente divulgado, e-mail profissional e links públicos. Não tenta descobrir telefone pessoal privado.")
                api_key = os.getenv("GEMINI_API_KEY", "").strip()
                model = os.getenv("GEMINI_MODEL", "gemini-2.5-flash").strip()
                if contact_targets and st.button(f"Encontrar contatos públicos do {target_label}", key=f"gemini_partner_contacts_{selected_id}", disabled=not bool(api_key)):
                    people = contact_targets
                    prompt = (
                        "Pesquise nas evidências públicas coletadas contatos profissionais publicamente divulgados para as pessoas responsáveis "
                        + json.dumps(people, ensure_ascii=False) + " da empresa " + clean(selected["empresa"])
                        + ", CNPJ " + clean(selected.get("cnpj", "")) + ", cidade " + clean(selected["cidade"]) + ". "
                        + "Procure telefone de trabalho, WhatsApp somente se a fonte publicar link wa.me/api.whatsapp.com "
                        + "ou declarar explicitamente que atende por WhatsApp, e-mail profissional, site, LinkedIn, "
                        + "Doctoralia, Instagram profissional, Linktree, Beacons e páginas de agendamento. "
                        + "A evidência precisa vincular explicitamente o contato à empresa e à cidade informadas. Rejeite homônimos, resultados de outras cidades e páginas de outras clínicas, mesmo que o nome da pessoa coincida. A razão social não é nome de pessoa. Não procure CPF, endereço residencial ou telefone pessoal privado. Não infira WhatsApp pelo número. "
                        + "Retorne JSON válido: {\"contatos\":[{\"nome_socio\":\"\",\"qualificacao\":\"\",\"telefone_profissional\":\"\","
                        + "\"whatsapp_status\":\"confirmado|não confirmado|não encontrado\",\"whatsapp_url\":\"\","
                        + "\"email_profissional\":\"\",\"url_profissional\":\"\",\"tipo_url\":\"\",\"evidencia\":\"\","
                        + "\"fonte_url\":\"\",\"confianca\":\"alta|media|baixa\"}],\"presenca_digital\":[{\"tipo\":\"\","
                        + "\"url\":\"\",\"descricao\":\"\",\"fonte_url\":\"\"}],\"observacoes\":\"\"}. "
                        + "Não invente dados; inclua fonte_url para cada contato."
                    )
                    try:
                        with st.spinner("Coletando fontes públicas dos sócios e analisando com Gemini..."):
                            queries = []
                            for person in people:
                                pname = clean(person.get("nome", ""))
                                if pname:
                                    queries.append(f'"{pname}" "{clean(selected["cidade"])}" telefone contato profissional')
                                    queries.append(f'"{pname}" "{clean(selected["empresa"])}" WhatsApp email')
                            evidence = []
                            with MapsScraper(headless=True) as scraper:
                                for query in queries[:8]:
                                    evidence.extend(scraper.search_web_evidence(query, max_pages=3, delay=0.6))
                            prompt += " EVIDÊNCIAS PÚBLICAS COLETADAS: " + json.dumps(evidence, ensure_ascii=False)[:42000]
                            contact_result = gemini_grounded_research(prompt, api_key, model)
                            accepted, rejected = validate_company_contacts(
                                contact_result.get("contatos", []), evidence,
                                clean(selected.get("razao_social") or selected.get("empresa")),
                                clean(selected.get("cidade")), clean(selected.get("cnpj"))
                            )
                            contact_result["contatos"] = accepted
                            contact_result["_contatos_rejeitados_por_vinculo"] = rejected
                            contact_result["_validation_version"] = 2
                            contact_result["_fontes"] = [{"title": x.get("title"), "url": x.get("url")} for x in evidence if x.get("url")]
                        with db() as con:
                            row = con.execute("SELECT gemini_research_json FROM leads WHERE id=?", (int(selected_id),)).fetchone()
                            try:
                                saved = json.loads(row["gemini_research_json"] or "{}")
                            except (TypeError, ValueError):
                                saved = {}
                            saved["contatos_socios"] = contact_result
                            con.execute("UPDATE leads SET gemini_research_json=?, atualizado_em=? WHERE id=?",
                                        (json.dumps(saved, ensure_ascii=False), now_text(), int(selected_id)))
                        st.session_state[f"gemini_partner_result_{selected_id}"] = contact_result
                    except Exception as exc:
                        st.error(f"Pesquisa de contatos não concluída: {exc}")
                contact_result = st.session_state.get(f"gemini_partner_result_{selected_id}", {})
                if not contact_result:
                    try:
                        saved_research = json.loads(clean(selected.get("gemini_research_json", "{}")) or "{}")
                        contact_result = saved_research.get("contatos_socios", {})
                    except (TypeError, ValueError):
                        contact_result = {}
                if contact_result and contact_result.get("_validation_version") != 2:
                    st.warning("Os contatos exibidos anteriormente não passaram pela validação de vínculo empresa/cidade desta versão. Faça uma nova pesquisa antes de utilizá-los.")
                    contact_result = {}
                if contact_result:
                    if contact_result.get("_contatos_rejeitados_por_vinculo"):
                        st.warning(f"{contact_result['_contatos_rejeitados_por_vinculo']} contato(s) foram descartados por falta de comprovação de vínculo com esta empresa e cidade.")
                    if not contact_result.get("contatos"):
                        st.info("Nenhum contato pessoal foi confirmado com evidência suficiente. Isso é preferível a associar um telefone de outra empresa.")
                    for contact in contact_result.get("contatos", []):
                        st.markdown(f"**{contact.get('nome_socio') or 'Sócio'}** — {contact.get('qualificacao') or 'Qualificação não informada'}")
                        st.write(f"Telefone profissional: {contact.get('telefone_profissional') or 'Não encontrado'} · WhatsApp: {contact.get('whatsapp_status') or 'não confirmado'}")
                        st.write(f"E-mail: {contact.get('email_profissional') or 'Não encontrado'} · Link: {contact.get('url_profissional') or 'Não encontrado'}")
                        if contact.get("fonte_url"):
                            st.markdown(f"[Fonte do contato]({contact['fonte_url']})")
                    for source in contact_result.get("_fontes", [])[:10]:
                        st.markdown(f"- [{source.get('title')}]({source.get('url')})")

                st.caption(
                    f"Fonte CNPJ: {clean(selected.get('cnpj_source','')) or 'Não consultada'} · "
                    f"Última consulta: {clean(selected.get('cnpj_checked_at','')) or '—'}"
                )
                enrichment_history = get_enrichment_history(selected_id)
                if enrichment_history:
                    st.markdown("**Histórico de enriquecimento**")
                    for history_item in enrichment_history:
                        try:
                            applied_names = json.loads(history_item.get("applied_fields_json") or "[]")
                        except (TypeError, ValueError):
                            applied_names = []
                        applied_text = ", ".join(applied_names) if applied_names else "Consulta registrada; nenhum campo vazio foi alterado"
                        st.caption(
                            f"{history_item.get('checked_at')} · {history_item.get('provider')} · "
                            f"CNPJ {history_item.get('cnpj') or 'não informado'} · {applied_text}"
                        )

            st.divider()


        with crm_tabs[4]:
            st.markdown("### Academia de prospecção ABMSOL")
            st.caption("Método consultivo recuperado da planilha comercial: conhecer, compreender, diagnosticar, contribuir, construir valor, decidir sem pressão e acompanhar.")
            with db() as con:
                totals = con.execute("SELECT COUNT(*) AS total, SUM(CASE WHEN outcome IN ('Positivo','Avançou para proposta','Cliente') THEN 1 ELSE 0 END) AS positives, SUM(CASE WHEN outcome IN ('Negativo','Não quer mais contato') THEN 1 ELSE 0 END) AS negatives FROM sales_interactions").fetchone()
                common_reasons = con.execute("SELECT objection_reason, COUNT(*) AS n FROM sales_interactions WHERE objection_reason NOT IN ('','Não identificado') GROUP BY objection_reason ORDER BY n DESC LIMIT 5").fetchall()
            k1,k2,k3 = st.columns(3)
            k1.metric("Interações registradas", int(totals["total"] or 0))
            k2.metric("Retornos positivos", int(totals["positives"] or 0))
            k3.metric("Retornos negativos", int(totals["negatives"] or 0))
            if common_reasons:
                st.markdown("**Objeções mais registradas (para aprender, não pressionar)**")
                for item in common_reasons:
                    st.write(f"• {item['objection_reason']}: {item['n']}")
            else:
                st.caption("Ainda não há objeções registradas. Cada conversa registrada ajudará a identificar padrões.")
            method_rows = [
                ("1. Conhecer", "Criar conexão respeitosa. Pesquisar a empresa e personalizar com um detalhe verdadeiro.", "Como vocês começaram? Quais serviços são mais importantes?"),
                ("2. Compreender", "Entender objetivos, prioridades, clientes e dificuldades antes de sugerir serviço.", "Como os clientes novos conhecem vocês? O que gostariam de melhorar?"),
                ("3. Diagnosticar", "Validar sintomas e causas com evidências; separar hipótese de fato.", "Posso compartilhar algo que observei? Isso faz sentido para vocês?"),
                ("4. Contribuir", "Entregar uma percepção útil antes de pedir contratação.", "Isso seria útil? Qual oportunidade teria mais impacto agora?"),
                ("5. Construir valor", "Conectar criação ou melhoria do site ao objetivo declarado pelo cliente.", "Se melhorássemos esse ponto, o que mudaria? Faz sentido avaliar uma proposta?"),
                ("6. Decidir sem pressão", "Explicar escopo, etapas e investimento; respeitar o não e o momento.", "O que falta esclarecer: solução, investimento ou momento?"),
                ("7. Acompanhar", "Combinar próximos passos e aprender com os resultados.", "O que melhorou? Qual é o próximo objetivo?"),
            ]
            for title, description, questions in method_rows:
                with st.expander(title):
                    st.write(description)
                    st.caption("Perguntas possíveis: " + questions)
            st.markdown("**Princípios para a prospecção atual**")
            st.write("- Priorizar empresas sem site confirmado ou com problemas reais no site.")
            st.write("- Não afirmar que uma empresa não tem site apenas porque o CRM não encontrou um.")
            st.write("- Não começar criticando o site; pedir permissão para compartilhar uma observação específica.")
            st.write("- Não vender tecnologia: conectar a solução a um objetivo que o empresário declarou.")
            st.write("- Uma pergunta por vez. Ouvir mais do que falar.")
            st.write("- Não prometer posição no Google, vendas ou presença garantida em respostas de IA.")
            st.write("- Respeitar imediatamente pedidos de não contato.")
            st.markdown("**Como transformar uma objeção em aprendizado**")
            st.write("Agradeça a resposta, pergunte uma única vez se a pessoa se sentir confortável em explicar o motivo e registre o que aprendeu. Não tente reverter uma recusa clara nem pergunte novamente após pedido para não contatar.")
            objection_examples = [
                ("Está caro", "O investimento está fora do orçamento agora ou ainda não ficou claro o valor que isso poderia trazer?"),
                ("Já tenho site", "Ótimo! Ele atende ao que vocês esperam, especialmente apresentar os serviços e facilitar o contato?"),
                ("Já tenho fornecedor", "Que bom que têm alguém de confiança. Não quero sugerir uma mudança sem necessidade."),
                ("Não é prioridade", "Entendo. Você prefere que eu não retome ou faria sentido conversar em outro momento?"),
                ("Preciso falar com meu sócio", "Perfeito. Há alguma informação que ajude você a compartilhar a ideia com ele?"),
                ("Não tenho interesse", "Tudo bem, obrigado por me dizer. Se não for incômodo, posso perguntar se já estão bem atendidos ou se simplesmente não é uma prioridade?"),
            ]
            for objection_title, response in objection_examples:
                st.markdown(f"**{objection_title}**")
                st.write(response)
            st.info("Uma objeção é informação, não um obstáculo a vencer. O objetivo é compreender e respeitar a decisão.")

        with crm_tabs[3]:
            st.markdown("### Auditoria digital do site")
            st.caption("Avaliação sob demanda. Com site cadastrado: capturas desktop/mobile, dados públicos da página e Gemini. Sem site cadastrado: avaliação preliminar restrita aos dados do CRM, sem pesquisa externa.")
            audit_api_key = os.getenv("GEMINI_API_KEY", "").strip()
            audit_model = os.getenv("GEMINI_MODEL", "gemini-2.5-flash").strip()
            site_value = clean(selected["site"])
            if site_value:
                st.write(f"**Site cadastrado:** {site_value}")
                if st.button("Executar auditoria digital", type="primary", key=f"run_site_audit_{selected_id}", disabled=not bool(audit_api_key)):
                    if not audit_api_key:
                        st.error("Configure GEMINI_API_KEY no arquivo .env.")
                    else:
                        try:
                            with st.spinner("Acessando o site, capturando desktop e mobile e solicitando a avaliação ao Gemini..."):
                                audit = run_site_audit(DB_PATH, selected.to_dict(), audit_api_key, audit_model, OUTPUT_DIR)
                            st.success("Auditoria concluída e salva no histórico desta empresa.")
                            st.session_state[f"site_audit_latest_{selected_id}"] = audit
                            st.rerun()
                        except Exception as exc:
                            st.error(f"Não foi possível concluir a auditoria: {exc}")
                elif not audit_api_key:
                    st.warning("Configure GEMINI_API_KEY no .env para habilitar a auditoria.")
            else:
                st.warning("Esta empresa não possui site cadastrado. A ausência de site no cadastro não prova que ela não tenha um.")
                if st.button("Avaliar presença cadastrada", key=f"run_presence_audit_{selected_id}", disabled=not bool(audit_api_key)):
                    try:
                        with st.spinner("Analisando os dados de presença já cadastrados no CRM..."):
                            run_presence_audit(DB_PATH, selected.to_dict(), audit_api_key, audit_model)
                        st.success("Avaliação preliminar salva. Ela usa somente os dados cadastrados; não é uma pesquisa externa.")
                        st.rerun()
                    except Exception as exc:
                        st.error(f"Não foi possível concluir a avaliação: {exc}")
                if not audit_api_key:
                    st.warning("Configure GEMINI_API_KEY no .env para habilitar a avaliação.")
            audits = get_site_audits(DB_PATH, selected_id)
            if audits:
                st.markdown("**Histórico de auditorias**")
                audit_options = {f"{item['audited_at']} — {item['site_url']}": item for item in audits}
                chosen_audit_label = st.selectbox("Versão da auditoria", list(audit_options), key=f"audit_version_{selected_id}")
                chosen_audit = audit_options[chosen_audit_label]
                audit_result = chosen_audit["result"]
                if chosen_audit["desktop_screenshot"] and Path(chosen_audit["desktop_screenshot"]).exists():
                    left, right = st.columns(2)
                    with left:
                        st.image(chosen_audit["desktop_screenshot"], caption="Captura desktop", width="stretch")
                    with right:
                        if chosen_audit["mobile_screenshot"] and Path(chosen_audit["mobile_screenshot"]).exists():
                            st.image(chosen_audit["mobile_screenshot"], caption="Captura mobile", width="stretch")
                elif not chosen_audit["site_url"]:
                    st.info("Avaliação preliminar baseada apenas nos dados cadastrados no CRM. Não houve auditoria visual nem consulta externa.")
                is_preliminary = not bool(chosen_audit["site_url"])
                st.markdown("**Resumo**")
                st.write(audit_result.get("resumo", "Sem resumo retornado."))
                if is_preliminary:
                    source_data = chosen_audit["page_data"]
                    rating = source_data.get("avaliacao_google")
                    review_count = source_data.get("numero_avaliacoes")
                    if rating not in (None, "") or review_count not in (None, ""):
                        metric_parts = []
                        if rating not in (None, ""):
                            metric_parts.append(f"Nota informada no CRM: {rating}")
                        if review_count not in (None, ""):
                            try:
                                metric_parts.append(f"Avaliações informadas no CRM: {int(float(review_count)):,}".replace(",", "."))
                            except (TypeError, ValueError):
                                metric_parts.append(f"Avaliações informadas no CRM: {review_count}")
                        st.info(" · ".join(metric_parts))
                st.markdown("**Pontos fortes**")
                strengths = audit_result.get("pontos_fortes", [])
                if strengths:
                    for item in strengths:
                        st.write(f"• {item}")
                else:
                    st.info("Nenhum ponto forte pôde ser confirmado com os dados disponíveis.")
                if is_preliminary:
                    st.markdown("**Lacunas do cadastro (não são falhas confirmadas da empresa)**")
                    gaps = audit_result.get("lacunas_cadastrais", [])
                    if gaps:
                        for item in gaps:
                            st.write(f"• {item}")
                    else:
                        st.info("Nenhuma lacuna cadastral específica foi retornada.")
                else:
                    st.markdown("**Problemas observados e evidências**")
                    problems = audit_result.get("problemas_observados", [])
                    if problems:
                        for item in problems:
                            if isinstance(item, dict):
                                st.write(f"**{item.get('problema','Problema')}** — {item.get('evidencia','Evidência não informada')}")
                                if item.get("impacto_comercial"):
                                    st.caption(item["impacto_comercial"])
                            else:
                                st.write(f"• {item}")
                    else:
                        st.info("Nenhum problema específico foi apontado pelo modelo.")
                scores = audit_result.get("avaliacao", {})
                if isinstance(scores, dict) and scores:
                    st.markdown("**Avaliação por critério (0 a 5)**")
                    score_labels = {
                        "qualidade_cadastral": "Qualidade cadastral",
                        "reputacao_informada": "Reputação informada",
                        "completude_contato": "Completude do contato",
                        "potencial_de_prospeccao": "Potencial de prospecção",
                    }
                    score_keys = [key for key in score_labels if key in scores]
                    score_cols = st.columns(len(score_keys)) if score_keys else []
                    for col, key in zip(score_cols, score_keys):
                        value = scores.get(key)
                        display_value = f"{float(value):.1f}/5" if isinstance(value, (int, float)) else "Não avaliado"
                        col.metric(score_labels[key], display_value)
                st.markdown("**Oportunidades**")
                for item in audit_result.get("oportunidades", []):
                    st.write(f"• {item}")
                st.markdown("**Serviços ABMSOL sugeridos**")
                services = audit_result.get("servicos_abmsol_sugeridos", [])
                if services:
                    for item in services:
                        st.write(f"• {item}")
                else:
                    st.info("Os dados disponíveis não sustentam uma recomendação específica de serviço.")
                st.markdown("**Abordagem comercial sugerida**")
                st.write(audit_result.get("abordagem_comercial", ""))
                unverified = audit_result.get("dados_nao_verificados", [])
                if unverified:
                    st.markdown("**O que não foi possível verificar**")
                    for item in unverified:
                        st.write(f"• {item}")
                with st.expander("Dados cadastrados / dados técnicos"):
                    if is_preliminary:
                        technical_lines = []
                        for field_name, field_value in chosen_audit["page_data"].items():
                            label = field_name.replace("_", " ").title()
                            if field_name == "numero_avaliacoes" and field_value not in (None, ""):
                                try:
                                    display_value = f"{int(float(field_value)):,}".replace(",", ".")
                                except (TypeError, ValueError):
                                    display_value = str(field_value)
                            else:
                                display_value = "Não informado no CRM" if field_value in (None, "") else str(field_value)
                            technical_lines.append(f"{label}: {display_value}")
                        st.text("\n".join(technical_lines))
                    else:
                        st.json(chosen_audit["page_data"])
                if chosen_audit["http_status"] is None:
                    st.caption(f"Avaliação cadastral · sem requisição HTTP · Modelo {chosen_audit['model']} · {chosen_audit['audited_at']}")
                else:
                    st.caption(f"HTTP {chosen_audit['http_status']} · Modelo {chosen_audit['model']} · {chosen_audit['audited_at']}")
            else:
                st.info("Ainda não existe auditoria digital para esta empresa.")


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
    st.subheader("Análise contínua de oportunidades com Gemini")
    st.write(
        "Fila persistente: reanalisa primeiro os leads que já tinham análise e depois processa os ainda não analisados. "
        "O progresso fica salvo no SQLite e pode ser retomado após fechar e abrir o painel."
    )
    if not os.getenv("GEMINI_API_KEY", "").strip():
        st.warning("Para ativar, adicione GEMINI_API_KEY ao arquivo .env. A chave é criada no Google AI Studio.")
        st.link_button("Abrir Google AI Studio", "https://aistudio.google.com/apikey")

    ai_df = get_leads()
    if not ai_df.empty:
        with db() as con:
            cities = [r["cidade"] for r in con.execute(
                "SELECT DISTINCT cidade FROM leads WHERE cidade<>'' ORDER BY cidade"
            )]
        ai_city = st.selectbox("Cidade para a fila", ["Todas"] + cities, key="gemini_queue_city")
        selected = ai_df.copy()
        if ai_city != "Todas":
            selected = selected[selected["cidade"] == ai_city]

        batch_size = st.number_input(
            "Tamanho do lote (controle de consumo)", min_value=1, max_value=20, value=5, step=1
        )
        st.caption(
            "Padrão conservador: 5 empresas por lote, pausa entre chamadas e pausa maior entre lotes. "
            "Erros temporários 429/500/503 recebem até 3 tentativas adicionais com espera progressiva."
        )

        col_a, col_b = st.columns(2)
        if col_a.button("Preparar fila completa", type="primary", disabled=not bool(os.getenv("GEMINI_API_KEY", "").strip())):
            count = build_queue(DB_PATH, selected["id"].astype(int).tolist(), campaign_id="abmsol_gemini_v2")
            st.success(f"Fila preparada/atualizada. {count} empresas adicionadas sem duplicar tarefas existentes.")
            st.rerun()

        if col_b.button("Retomar / iniciar análise contínua", disabled=not bool(os.getenv("GEMINI_API_KEY", "").strip())):
            start_worker(DB_PATH, os.getenv("GEMINI_API_KEY", "").strip(),
                         os.getenv("GEMINI_MODEL", "gemini-2.5-flash").strip(),
                         campaign_id="abmsol_gemini_v2", batch_size=int(batch_size))
            st.success("Processador iniciado em segundo plano. Você pode atualizar esta tela para acompanhar.")
            st.rerun()

        col_c, col_d = st.columns(2)
        if col_c.button("Pausar processamento"):
            pause_worker(DB_PATH)
            st.info("Pausa solicitada. A chamada que já estiver em andamento será concluída.")
            st.rerun()
        if col_d.button("Tentar novamente falhas esgotadas"):
            n = retry_failed(DB_PATH, campaign_id="abmsol_gemini_v2")
            st.success(f"{n} empresa(s) devolvida(s) à fila.")
            st.rerun()

        if st.button("Atualizar andamento"):
            st.rerun()

        qstatus = get_queue_status(DB_PATH, campaign_id="abmsol_gemini_v2")
        total_q = qstatus.get("total", 0)
        completed = qstatus.get("succeeded", 0)
        pending_q = qstatus.get("pending", 0) + qstatus.get("retry_wait", 0)
        failed_q = qstatus.get("failed", 0)
        running_q = qstatus.get("processing", 0)
        st.markdown("**Andamento da fila**")
        m1, m2, m3, m4 = st.columns(4)
        m1.metric("Na fila", total_q)
        m2.metric("Concluídas", completed)
        m3.metric("Pendentes / aguardando", pending_q)
        m4.metric("Falhas esgotadas", failed_q)
        if total_q:
            st.progress(min(completed / total_q, 1.0), text=f"{completed} de {total_q} concluídas")
        worker_state = qstatus.get("worker_state", "idle")
        st.caption(f"Estado do processador: {worker_state} · Em execução: {running_q}")
        if worker_state == "quota_wait":
            resume_epoch = qstatus.get("retry_until_epoch", 0)
            if resume_epoch:
                resume_at = datetime.fromtimestamp(resume_epoch).strftime("%d/%m/%Y às %H:%M:%S")
                st.warning(f"Cota do Gemini atingida. A fila está pausada automaticamente e será retomada após {resume_at}. Não use retentativas manuais para esse caso.")
            else:
                st.warning("Cota do Gemini atingida. A fila está em pausa global para evitar novas chamadas e consumo de tentativas.")
        elif qstatus.get("worker_message"):
            st.info(qstatus["worker_message"])

        failed_jobs = get_failed_jobs(DB_PATH, campaign_id="abmsol_gemini_v2")
        if failed_jobs:
            st.markdown("**Empresas com falha — retentativa individual ou em grupo**")
            st.caption("Retentar uma empresa reabre a tarefa existente, sem criar duplicidade. O erro anterior permanece visível até a nova tentativa.")
            selected_ids = []
            for job in failed_jobs:
                c1, c2, c3, c4 = st.columns([0.6, 3.0, 1.0, 5.0])
                with c1:
                    checked = st.checkbox("Selecionar", key=f"retry_select_{job['queue_id']}", label_visibility="collapsed")
                    if checked:
                        selected_ids.append(job["queue_id"])
                with c2:
                    st.write(f"**{job['empresa']}**")
                    st.caption(job["cidade"] or "Cidade não informada")
                with c3:
                    st.caption(f"{job['attempts']} tentativas")
                with c4:
                    if st.button("Retentar", key=f"retry_one_{job['queue_id']}"):
                        if retry_one(DB_PATH, job["queue_id"], campaign_id="abmsol_gemini_v2"):
                            st.success(f"{job['empresa']} voltou para a fila.")
                        st.rerun()
                with st.expander("Ver erro"):
                    st.code(job["last_error"] or "Erro não detalhado")
                    st.caption(f"Última atualização: {job['updated_at']}")
            bulk_a, bulk_b = st.columns([1, 4])
            with bulk_a:
                if st.button("Retentar selecionadas", disabled=not selected_ids):
                    n = retry_selected(DB_PATH, selected_ids, campaign_id="abmsol_gemini_v2")
                    st.success(f"{n} empresa(s) devolvida(s) à fila.")
                    st.rerun()
            with bulk_b:
                if st.button("Retentar todas as falhas", type="secondary"):
                    st.session_state["confirm_retry_all"] = True
            if st.session_state.get("confirm_retry_all"):
                st.warning(f"Confirma devolver as {len(failed_jobs)} empresas com falha à fila?")
                yes, no = st.columns(2)
                with yes:
                    if st.button("Confirmar retentativa de todas", type="primary"):
                        n = retry_failed(DB_PATH, campaign_id="abmsol_gemini_v2")
                        st.session_state["confirm_retry_all"] = False
                        st.success(f"{n} empresa(s) devolvida(s) à fila.")
                        st.rerun()
                with no:
                    if st.button("Cancelar retentativa"):
                        st.session_state["confirm_retry_all"] = False
                        st.rerun()
        else:
            st.success("Nenhuma empresa com falha esgotada.")

        recent = get_recent_jobs(DB_PATH, campaign_id="abmsol_gemini_v2", limit=30)
        if recent:
            st.markdown("**Atividade recente**")
            st.dataframe(pd.DataFrame(recent), width="stretch", hide_index=True)

        with db() as con:
            history_count = con.execute("SELECT COUNT(*) n FROM gemini_analysis_history").fetchone()["n"]
        st.caption(f"Versões anteriores preservadas no histórico: {history_count}.")
    st.caption(
        "A análise depende dos dados disponíveis. A pontuação é potencial comercial preliminar; "
        "não representa posição no Google nem garantia de conversão. Faça backup do banco regularmente."
    )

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
