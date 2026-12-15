from __future__ import annotations

import base64
import ipaddress
import json
import re
import socket
import sqlite3
from datetime import datetime
from pathlib import Path
from urllib.parse import urlparse

import requests
from playwright.sync_api import sync_playwright, TimeoutError as PlaywrightTimeoutError


def _is_public_host(host: str) -> bool:
    if not host:
        return False
    if host.lower() in {"localhost", "localhost.localdomain"}:
        return False
    try:
        addresses = {ipaddress.ip_address(host.split("%")[0])}
    except ValueError:
        try:
            addresses = {
                ipaddress.ip_address(item[4][0].split("%")[0])
                for item in socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)
            }
        except Exception:
            return False
    return bool(addresses) and all(
        ip.is_global and not ip.is_private and not ip.is_loopback and
        not ip.is_link_local and not ip.is_reserved and not ip.is_multicast
        for ip in addresses
    )


def _validate_url(raw_url: str) -> str:
    url = (raw_url or "").strip()
    if not url:
        raise ValueError("Esta empresa não possui um endereço de site cadastrado.")
    if not re.match(r"^https?://", url, flags=re.I):
        url = "https://" + url
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"}:
        raise ValueError("O endereço precisa usar HTTP ou HTTPS.")
    if not parsed.hostname or not _is_public_host(parsed.hostname):
        raise ValueError("Por segurança, a auditoria só acessa domínios públicos. Endereço local ou privado bloqueado.")
    return url


def _safe_route(route):
    try:
        parsed = urlparse(route.request.url)
        if parsed.scheme not in {"http", "https", "data", "blob", "about"}:
            route.abort()
            return
        if parsed.hostname and not _is_public_host(parsed.hostname):
            route.abort()
            return
        route.continue_()
    except Exception:
        route.abort()


def _image_part(path: Path) -> dict:
    return {
        "inlineData": {
            "mimeType": "image/png",
            "data": base64.b64encode(path.read_bytes()).decode("ascii"),
        }
    }


def run_site_audit(db_path: Path, lead: dict, api_key: str, model: str, output_dir: Path) -> dict:
    url = _validate_url(str(lead.get("site") or ""))
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    audit_dir = output_dir / "audits" / f"lead_{int(lead['id'])}"
    audit_dir.mkdir(parents=True, exist_ok=True)
    desktop_path = audit_dir / f"{stamp}_desktop.png"
    mobile_path = audit_dir / f"{stamp}_mobile.png"

    page_data = {}
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(
            viewport={"width": 1440, "height": 1000},
            device_scale_factor=1,
            ignore_https_errors=True,
            locale="pt-BR",
        )
        page = context.new_page()
        page.route("**/*", _safe_route)
        response = None
        try:
            response = page.goto(url, wait_until="domcontentloaded", timeout=45000)
            try:
                page.wait_for_load_state("networkidle", timeout=8000)
            except PlaywrightTimeoutError:
                pass
            page.wait_for_timeout(1200)
            final_url = page.url
            if not _is_public_host(urlparse(final_url).hostname or ""):
                raise ValueError("O site redirecionou para um endereço não público. Auditoria bloqueada por segurança.")
            desktop_path.parent.mkdir(parents=True, exist_ok=True)
            page.screenshot(path=str(desktop_path), full_page=True, animations="disabled", timeout=30000)
            page_data = page.evaluate("""() => {
              const text = (document.body?.innerText || '').replace(/\\s+/g, ' ').trim();
              const meta = document.querySelector('meta[name="description"]')?.content || '';
              const viewport = document.querySelector('meta[name="viewport"]')?.content || '';
              const headings = [...document.querySelectorAll('h1,h2,h3')].slice(0,30).map(x => x.innerText.trim()).filter(Boolean);
              const links = [...document.querySelectorAll('a[href]')];
              const ctas = links.filter(a => /whatsapp|wa\\.me|contato|contact|orçamento|orcamento|agendar|ligar|telefone/i.test((a.innerText || '') + ' ' + a.href)).slice(0,20).map(a => ({text:(a.innerText||'').trim().slice(0,100),href:a.href}));
              return {
                title: document.title || '',
                description: meta,
                viewport,
                language: document.documentElement.lang || '',
                headings,
                text_excerpt: text.slice(0,12000),
                link_count: links.length,
                image_count: document.images.length,
                form_count: document.forms.length,
                ctas,
                canonical: document.querySelector('link[rel="canonical"]')?.href || '',
                robots: document.querySelector('meta[name="robots"]')?.content || ''
              };
            }""")
            status_code = response.status if response else None
            # Mobile capture in a separate context, preserving the same destination and safety routing.
            mobile = context.new_page()
            mobile.set_viewport_size({"width": 390, "height": 844})
            mobile.goto(final_url, wait_until="domcontentloaded", timeout=45000)
            try:
                mobile.wait_for_load_state("networkidle", timeout=6000)
            except PlaywrightTimeoutError:
                pass
            mobile.wait_for_timeout(700)
            mobile.screenshot(path=str(mobile_path), full_page=True, animations="disabled", timeout=30000)
            mobile.close()
        finally:
            context.close()
            browser.close()

    prompt = f"""Você é auditor de presença digital da ABMSOL. Avalie o site com rigor e sem inventar fatos.
Use as capturas desktop/mobile e os dados extraídos do HTML. Diferencie observação visual, evidência técnica e hipótese.
Não afirme posição no Google, indexação, velocidade medida ou acessibilidade completa se isso não foi medido.
Não confunda ausência de um botão visível na captura com inexistência em todo o site.
Avalie: impressão visual e profissionalismo, clareza da proposta, navegação, experiência mobile visível,
conteúdo e hierarquia, chamadas para ação/contato, sinais de confiança e SEO on-page básico observável.
Retorne JSON válido com:
resumo (até 100 palavras),
pontos_fortes (lista),
problemas_observados (lista de objetos com problema, evidencia e impacto_comercial),
oportunidades (lista),
avaliacao (objeto com design, clareza, navegacao, mobile, conversao, conteudo, seo_on_page; valores entre 0 e 5 ou null),
dados_nao_verificados (lista),
servicos_abmsol_sugeridos (lista limitada a sites sob medida, presença no Google e nas IAs, sistemas sob medida,
suporte de TI, plano mensal, Instagram básico),
abordagem_comercial (até 80 palavras).
Se algo não puder ser verificado, escreva isso explicitamente. Não prometa ranking, vendas ou prazos.
FOCO COMERCIAL DA ABMSOL: a prospecção prioriza empresas sem site identificado no CRM ou com site claramente fraco. Se houver problemas observáveis, explique o impacto prático e sugira criação ou melhoria do site. Se o site for adequado, não invente defeitos nem force uma oferta. Presença no Google e nas IAs só deve ser sugerida quando houver evidência pertinente. Não sugira sistemas, suporte, plano mensal ou Instagram básico sem evidência específica.
A abordagem comercial deve ser curta, respeitosa e baseada em um problema visível; não diga que a empresa perde clientes ou vendas sem prova.
Empresa: {lead.get('empresa')}
Cidade: {lead.get('cidade')}
Segmento: {lead.get('segmento')}
CNPJ: {lead.get('cnpj')}
Razão social: {lead.get('razao_social')}
Responsável cadastrado: {lead.get('owner_name')} | {lead.get('owner_role')}
Telefone comercial: {lead.get('telefone')}
Contato profissional: {lead.get('owner_professional_phone')} | {lead.get('owner_professional_email')}
QSA: {lead.get('qsa_json')}
URL final: {page.url if 'page' in locals() else url}
HTTP status inicial: {status_code}
Dados extraídos: {json.dumps(page_data, ensure_ascii=False)}
"""
    api_url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    payload = {
        "contents": [{
            "parts": [
                {"text": prompt},
                _image_part(desktop_path),
                _image_part(mobile_path),
            ]
        }],
        "generationConfig": {"temperature": 0.2, "responseMimeType": "application/json"},
    }
    response = requests.post(api_url, params={"key": api_key}, json=payload, timeout=120)
    if response.status_code != 200:
        try:
            message = response.json().get("error", {}).get("message", response.text)
        except Exception:
            message = response.text
        raise RuntimeError(f"Gemini HTTP {response.status_code}: {str(message)[:1200]}")
    body = response.json()
    result_text = body["candidates"][0]["content"]["parts"][0]["text"]
    result = json.loads(result_text)
    audit = {
        "url": url,
        "final_url": page.url if 'page' in locals() else url,
        "http_status": status_code,
        "captured_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "desktop_screenshot": str(desktop_path.relative_to(output_dir.parent)),
        "mobile_screenshot": str(mobile_path.relative_to(output_dir.parent)),
        "page_data": page_data,
        "result": result,
        "model": model,
    }
    with sqlite3.connect(str(db_path), timeout=30) as con:
        con.execute("""INSERT INTO site_audit_history
          (lead_id,audited_at,site_url,final_url,http_status,model,result_json,page_data_json,desktop_screenshot,mobile_screenshot)
          VALUES(?,?,?,?,?,?,?,?,?,?)""", (
            int(lead["id"]), audit["captured_at"], url, audit["final_url"], status_code, model,
            json.dumps(result, ensure_ascii=False), json.dumps(page_data, ensure_ascii=False),
            str(desktop_path), str(mobile_path)
        ))
    return audit


def run_presence_audit(db_path: Path, lead: dict, api_key: str, model: str) -> dict:
    """Create a preliminary no-website assessment using CRM evidence only."""
    stamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    try:
        qsa_data = json.loads(lead.get("qsa_json") or "[]")
    except (TypeError, ValueError):
        qsa_data = []
    qsa_summary = [
        {"nome": item.get("nome", ""), "qualificacao": item.get("qualificacao", "")}
        for item in qsa_data if isinstance(item, dict)
    ]
    try:
        gemini_research = json.loads(lead.get("gemini_research_json") or "{}")
    except (TypeError, ValueError):
        gemini_research = {}
    contact_research = gemini_research.get("contatos_socios", {}) if isinstance(gemini_research, dict) else {}
    digital_research = gemini_research.get("presenca_digital", []) if isinstance(gemini_research, dict) else []
    prompt = f"""Você é analista comercial de presença digital da ABMSOL. Faça uma AVALIAÇÃO PRELIMINAR, não uma auditoria de site.
A empresa está sem URL de site cadastrada no CRM. Isso NÃO significa que ela não tenha site.
Use exclusivamente os dados fornecidos, incluindo resultados e fontes públicas já coletados e armazenados pelo CRM. Não faça nova pesquisa externa nem diga que pesquisou agora Google, Maps, redes sociais, concorrentes ou respostas de IA.
Separe fatos cadastrados, lacunas do cadastro e hipóteses. Não transforme dado ausente em defeito confirmado da empresa.
Nota e quantidade de avaliações são apenas métricas de reputação informadas pelo CRM. Você pode descrevê-las literalmente como dados cadastrados, mas NÃO pode inferir nem afirmar "forte presença local", "relevância local", "autoridade local", "popularidade", visibilidade, posicionamento, liderança ou capacidade de atrair/converter clientes. Não use essas expressões nem equivalentes sem evidência externa específica — e esta avaliação não tem evidência externa.
IMPORTANTE SOBRE NÚMEROS: não reescreva, arredonde, divida, converta nem estime valores numéricos do CRM. Para evitar erros de transcrição, NÃO repita a quantidade de avaliações em resumo, pontos fortes ou abordagem comercial; refira-se apenas a "quantidade de avaliações informada no CRM". A interface exibirá os valores originais separadamente, diretamente do cadastro.
Se telefone ou perfil Google estiverem vazios, descreva apenas como 'não informado no CRM'.
FOCO DA PROSPECÇÃO: priorize Criação de sites quando houver evidência de que a empresa não possui site ou quando uma pesquisa armazenada confirmar essa ausência. Para site não cadastrado sem confirmação externa, trate como hipótese a verificar. Presença no Google e nas IAs só deve ser sugerida se os dados armazenados trouxerem evidência relevante. Não sugira Sistemas sob medida, Suporte de TI, Plano mensal ou Instagram básico sem evidência específica. Não recomende tráfego pago, gestão de redes sociais ou automação de marketing.
Não invente problemas, avaliações, resultados, contatos ou necessidades.
Retorne SOMENTE JSON válido com este esquema:
{{
 "resumo": "até 100 palavras",
 "pontos_fortes": ["fatos positivos sustentados pelos dados"],
 "lacunas_cadastrais": ["campos ausentes ou incompletos, sem tratá-los como falhas da empresa"],
 "oportunidades": ["somente verificações a realizar ou possibilidades condicionais; não apresente hipótese como necessidade ou problema confirmado"],
 "avaliacao": {{
   "qualidade_cadastral": número de 0 a 5 ou null,
   "reputacao_informada": número de 0 a 5 ou null,
   "completude_contato": número de 0 a 5 ou null,
   "potencial_de_prospeccao": número de 0 a 5 ou null
 }},
 "dados_nao_verificados": ["fatos que exigem pesquisa externa"],
 "servicos_abmsol_sugeridos": ["somente nomes exatos do catálogo acima"],
 "abordagem_comercial": "até 80 palavras, sem afirmar problemas não comprovados"
}}
Notas: use null quando não houver dados suficientes para pontuar; não atribua nota zero por falta de informação. Para qualidade_cadastral e completude_contato, baseie-se somente nos campos presentes. Para reputacao_informada, use a nota e o volume de avaliações se ambos estiverem disponíveis; caso contrário null. Potencial_de_prospeccao deve ser null se os dados não permitirem uma inferência prudente.
Empresa: {lead.get('empresa')}
Cidade: {lead.get('cidade')}
Segmento: {lead.get('segmento')}
CNPJ: {lead.get('cnpj')}
Razão social: {lead.get('razao_social')}
Nome fantasia: {lead.get('nome_fantasia')}
Telefone comercial: {lead.get('telefone')}
E-mail público: {lead.get('email_publico')}
Endereço cadastral: {lead.get('endereco')}
Atividade principal: {lead.get('cnae_principal')}
Situação cadastral: {lead.get('situacao_cadastral')}
Sócios e qualificações do QSA: {json.dumps(qsa_summary, ensure_ascii=False)}
Perfil Google/Maps: {lead.get('perfil_google')}
Site: {lead.get('site')}
Nota Google: {lead.get('avaliacao_google')}
Número de avaliações: {lead.get('numero_avaliacoes')}
Contato profissional do responsável: {lead.get('owner_name')} | {lead.get('owner_role')} | {lead.get('owner_professional_phone')} | {lead.get('owner_professional_email')}
Contatos públicos dos sócios pesquisados: {json.dumps(contact_research, ensure_ascii=False)}
Presença digital previamente pesquisada: {json.dumps(digital_research, ensure_ascii=False)}
Observações: {lead.get('observacoes')}
"""
    api_url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    response = requests.post(api_url, params={"key": api_key}, json={
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"temperature": 0.2, "responseMimeType": "application/json"},
    }, timeout=90)
    if response.status_code != 200:
        try:
            message = response.json().get("error", {}).get("message", response.text)
        except Exception:
            message = response.text
        raise RuntimeError(f"Gemini HTTP {response.status_code}: {str(message)[:1200]}")
    result_text = response.json()["candidates"][0]["content"]["parts"][0]["text"]
    result = json.loads(result_text)
    # Normalize the model response so the CRM always receives a predictable schema.
    allowed_services = {
        "Criação de sites", "Presença no Google e nas IAs", "Sistemas sob medida",
        "Suporte de TI", "Plano mensal", "Instagram básico",
    }
    result = result if isinstance(result, dict) else {}
    for key in ("pontos_fortes", "lacunas_cadastrais", "oportunidades", "dados_nao_verificados"):
        value = result.get(key, [])
        result[key] = value if isinstance(value, list) else []
    services = result.get("servicos_abmsol_sugeridos", [])
    result["servicos_abmsol_sugeridos"] = [
        item for item in services if isinstance(item, str) and item.strip() in allowed_services
    ] if isinstance(services, list) else []
    scores = result.get("avaliacao", {})
    score_keys = ("qualidade_cadastral", "reputacao_informada", "completude_contato", "potencial_de_prospeccao")
    result["avaliacao"] = {
        key: (max(0, min(5, float(scores[key]))) if isinstance(scores, dict)
              and isinstance(scores.get(key), (int, float)) else None)
        for key in score_keys
    }
    result["resumo"] = str(result.get("resumo") or "Avaliação preliminar sem resumo retornado pelo modelo.")
    result["abordagem_comercial"] = str(result.get("abordagem_comercial") or "")
    # Do not trust model-generated transcription of CRM metrics. Keep exact source values in structured data.
    page_data = {
        "empresa": lead.get("empresa"), "cidade": lead.get("cidade"),
        "segmento": lead.get("segmento"), "cnpj": lead.get("cnpj"),
        "razao_social": lead.get("razao_social"), "nome_fantasia": lead.get("nome_fantasia"),
        "telefone": lead.get("telefone"), "email_publico": lead.get("email_publico"),
        "endereco": lead.get("endereco"), "cnae_principal": lead.get("cnae_principal"),
        "situacao_cadastral": lead.get("situacao_cadastral"),
        "qsa": qsa_summary, "owner_name": lead.get("owner_name"),
        "owner_role": lead.get("owner_role"),
        "owner_professional_phone": lead.get("owner_professional_phone"),
        "owner_professional_email": lead.get("owner_professional_email"),
        "perfil_google": lead.get("perfil_google"), "site": lead.get("site"),
        "avaliacao_google": lead.get("avaliacao_google"),
        "numero_avaliacoes": lead.get("numero_avaliacoes"),
        "observacao": "Análise baseada apenas nos dados já cadastrados; não houve navegação externa."
    }
    with sqlite3.connect(str(db_path), timeout=30) as con:
        con.execute("""INSERT INTO site_audit_history
          (lead_id,audited_at,site_url,final_url,http_status,model,result_json,page_data_json,desktop_screenshot,mobile_screenshot)
          VALUES(?,?,?,?,?,?,?,?,?,?)""", (
            int(lead["id"]), stamp, "", "", None, model,
            json.dumps(result, ensure_ascii=False), json.dumps(page_data, ensure_ascii=False), "", ""
        ))
    return {"url": "", "final_url": "", "http_status": None, "captured_at": stamp,
            "desktop_screenshot": "", "mobile_screenshot": "", "page_data": page_data,
            "result": result, "model": model}


def get_site_audits(db_path: Path, lead_id: int) -> list[dict]:
    with sqlite3.connect(str(db_path), timeout=30) as con:
        con.row_factory = sqlite3.Row
        rows = con.execute("""SELECT * FROM site_audit_history WHERE lead_id=?
          ORDER BY id DESC""", (int(lead_id),)).fetchall()
    output = []
    for row in rows:
        item = dict(row)
        item["result"] = json.loads(item.pop("result_json") or "{}")
        item["page_data"] = json.loads(item.pop("page_data_json") or "{}")
        output.append(item)
    return output
