from __future__ import annotations

import json
import re
from datetime import datetime
from typing import Any

import requests


BRASILAPI_CNPJ_URL = "https://brasilapi.com.br/api/cnpj/v1/{cnpj}"


def normalize_cnpj(value: str) -> str:
    raw = re.sub(r"[^0-9A-Za-z]", "", str(value or "")).upper()
    if len(raw) != 14 or not re.fullmatch(r"[0-9A-Z]{12}[0-9]{2}", raw):
        raise ValueError("Informe um CNPJ válido com 14 caracteres.")
    return raw


def _phone(value: str | None, ddd: str | None = None) -> str:
    digits = re.sub(r"\D", "", str(value or ""))
    if not digits:
        return ""
    if len(digits) in (8, 9) and ddd:
        digits = re.sub(r"\D", "", ddd) + digits
    if len(digits) in (10, 11):
        return f"({digits[:2]}) {digits[2:]}"
    return str(value).strip()


def lookup_google_places(name: str, city: str, api_key: str, timeout: int = 20) -> list[dict[str, Any]]:
    if not str(api_key or "").strip():
        raise ValueError("Configure GOOGLE_PLACES_API_KEY no arquivo .env.")
    query = " ".join(part.strip() for part in (name, city, "Brasil") if part and part.strip())
    if not name or not city:
        raise ValueError("Nome da empresa e cidade são necessários para pesquisar no Google Maps.")
    endpoint = "https://places.googleapis.com/v1/places:searchText"
    headers = {
        "Content-Type": "application/json",
        "X-Goog-Api-Key": api_key.strip(),
        "X-Goog-FieldMask": (
            "places.id,places.displayName,places.formattedAddress,"
            "places.nationalPhoneNumber,places.websiteUri,places.googleMapsUri,"
            "places.rating,places.userRatingCount"
        ),
    }
    try:
        response = requests.post(
            endpoint, headers=headers,
            json={"textQuery": query, "languageCode": "pt-BR", "regionCode": "BR", "pageSize": 5},
            timeout=timeout,
        )
    except requests.RequestException as exc:
        raise RuntimeError(f"Falha ao pesquisar no Google Maps: {exc}") from exc
    if response.status_code == 400:
        raise RuntimeError("O Google rejeitou a consulta. Confira se Places API (New) está habilitada.")
    if response.status_code == 403:
        raise RuntimeError("A chave não tem permissão para Places API (New) ou o faturamento não está habilitado.")
    if response.status_code == 429:
        raise RuntimeError("Limite de consultas do Google Places atingido. Aguarde e tente novamente.")
    if response.status_code >= 500:
        raise RuntimeError("Google Places está temporariamente indisponível.")
    response.raise_for_status()
    payload = response.json()
    results = []
    for place in payload.get("places", [])[:5]:
        display = place.get("displayName") or {}
        results.append({
            "nome": str(display.get("text") or "").strip(),
            "endereco": str(place.get("formattedAddress") or "").strip(),
            "telefone": str(place.get("nationalPhoneNumber") or "").strip(),
            "site": str(place.get("websiteUri") or "").strip(),
            "perfil_google": str(place.get("googleMapsUri") or "").strip(),
            "place_id": str(place.get("id") or "").strip(),
            "avaliacao_google": place.get("rating"),
            "numero_avaliacoes": place.get("userRatingCount"),
            "fonte": "Google Places API (New)",
            "fonte_url": endpoint,
            "consultado_em": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        })
    return results


def lookup_cnpj(cnpj: str, timeout: int = 20) -> dict[str, Any]:
    normalized = normalize_cnpj(cnpj)
    url = BRASILAPI_CNPJ_URL.format(cnpj=normalized)
    try:
        response = requests.get(
            url,
            headers={"Accept": "application/json", "User-Agent": "ABMSOL-CRM/2.4"},
            timeout=timeout,
        )
    except requests.RequestException as exc:
        raise RuntimeError(f"Não foi possível consultar a base pública de CNPJ: {exc}") from exc

    if response.status_code == 404:
        raise ValueError("CNPJ não encontrado na base consultada. Confira o número.")
    if response.status_code == 400:
        raise ValueError("A consulta rejeitou o CNPJ. Confira os 14 caracteres.")
    if response.status_code == 429:
        raise RuntimeError("Limite temporário de consultas atingido. Aguarde e tente novamente.")
    if response.status_code >= 500:
        raise RuntimeError("O serviço público de consulta está temporariamente indisponível.")
    response.raise_for_status()
    data = response.json()
    if not isinstance(data, dict) or not data.get("cnpj"):
        raise RuntimeError("A fonte retornou uma resposta sem identificação de CNPJ.")

    ddd1 = data.get("ddd_telefone_1") or ""
    ddd2 = data.get("ddd_telefone_2") or ""
    phones = [_phone(ddd1), _phone(ddd2)]
    phones = [p for p in phones if p]
    address_parts = [
        data.get("descricao_tipo_de_logradouro") or "",
        data.get("logradouro") or "",
        data.get("numero") or "",
        data.get("complemento") or "",
        data.get("bairro") or "",
        data.get("cep") or "",
        data.get("municipio") or "",
        data.get("uf") or "",
    ]
    address = ", ".join(str(part).strip() for part in address_parts if str(part or "").strip())

    qsa = []
    for item in data.get("qsa") or []:
        if not isinstance(item, dict):
            continue
        qsa.append({
            "nome": str(item.get("nome_socio") or "").strip(),
            "qualificacao": str(item.get("qualificacao_socio") or "").strip(),
            "data_entrada": str(item.get("data_entrada_sociedade") or "").strip(),
            "representante_legal": str(item.get("nome_representante_legal") or "").strip(),
            "qualificacao_representante": str(item.get("qualificacao_representante_legal") or "").strip(),
        })

    return {
        "cnpj": normalized,
        "razao_social": str(data.get("razao_social") or "").strip(),
        "nome_fantasia": str(data.get("nome_fantasia") or "").strip(),
        "situacao_cadastral": str(data.get("descricao_situacao_cadastral") or "").strip(),
        "data_situacao_cadastral": str(data.get("data_situacao_cadastral") or "").strip(),
        "cnae_principal": str(data.get("cnae_fiscal_descricao") or "").strip(),
        "cnae_codigo": str(data.get("cnae_fiscal") or "").strip(),
        "endereco": address,
        "telefone_publico": phones[0] if phones else "",
        "telefones_publicos": phones,
        "email_publico": str(data.get("email") or "").strip(),
        "porte": str(data.get("porte") or data.get("descricao_porte") or "").strip(),
        "natureza_juridica": str(data.get("natureza_juridica") or "").strip(),
        "qsa": qsa,
        "fonte": "BrasilAPI — dados públicos de CNPJ (base de referência da Receita Federal)",
        "fonte_url": url,
        "consultado_em": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "dados_complementares": {
            "data_abertura": data.get("data_inicio_atividade") or "",
            "porte": data.get("porte") or "",
            "natureza_juridica": data.get("natureza_juridica") or "",
            "capital_social": data.get("capital_social"),
            "cnae_principal_codigo": data.get("cnae_fiscal"),
            "cnaes_secundarios": data.get("cnaes_secundarios") or [],
            "matriz_filial": data.get("descricao_identificador_matriz_filial") or "",
            "data_situacao_cadastral": data.get("data_situacao_cadastral") or "",
            "motivo_situacao_cadastral": data.get("descricao_motivo_situacao_cadastral") or "",
            "situacao_especial": data.get("situacao_especial") or "",
            "data_situacao_especial": data.get("data_situacao_especial") or "",
            "codigo_municipio": data.get("codigo_municipio") or "",
            "codigo_natureza_juridica": data.get("codigo_natureza_juridica") or "",
            "qualificacao_responsavel": data.get("qualificacao_do_responsavel") or "",
            "telefones_publicos": phones,
            "endereco_estruturado": {
                "tipo_logradouro": data.get("descricao_tipo_de_logradouro") or "",
                "logradouro": data.get("logradouro") or "",
                "numero": data.get("numero") or "",
                "complemento": data.get("complemento") or "",
                "bairro": data.get("bairro") or "",
                "cep": data.get("cep") or "",
                "municipio": data.get("municipio") or "",
                "uf": data.get("uf") or "",
            },
        },
        "observacao_fonte": "A fonte pode ter defasagem. Confirme dados críticos antes de contato comercial.",
    }


def gemini_grounded_research(prompt, api_key, model="gemini-2.5-flash", timeout=90):
    """Pesquisa web pública com Gemini Google Search grounding e retorna fontes."""
    if not str(api_key or "").strip():
        raise ValueError("Configure GEMINI_API_KEY no .env.")
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    payload = {
        "contents": [{"role": "user", "parts": [{"text": prompt}]}],
        "tools": [{"googleSearch": {}}],
        "generationConfig": {"temperature": 0.2, "responseMimeType": "application/json"},
    }
    try:
        response = requests.post(url, params={"key": api_key.strip()}, json=payload, timeout=timeout)
    except requests.RequestException as exc:
        raise RuntimeError(f"Falha na pesquisa Gemini: {exc}") from exc
    if response.status_code != 200:
        try:
            detail = response.json().get("error", {}).get("message") or response.text
        except Exception:
            detail = response.text
        raise RuntimeError(f"Gemini Search HTTP {response.status_code}: {str(detail)[:1000]}")
    data = response.json()
    candidates = data.get("candidates") or []
    if not candidates:
        raise RuntimeError("Gemini não retornou resposta.")
    candidate = candidates[0]
    parts = (candidate.get("content") or {}).get("parts") or []
    raw = "\n".join(str(p.get("text") or "") for p in parts if p.get("text")).strip()
    raw = re.sub(r"^\x60{3}(?:json)?\s*|\s*\x60{3}$", "", raw, flags=re.I)
    try:
        result = json.loads(raw)
    except (TypeError, ValueError) as exc:
        raise RuntimeError(f"Gemini não retornou JSON válido: {raw[:600]}") from exc
    meta = candidate.get("groundingMetadata") or {}
    sources = []
    for chunk in meta.get("groundingChunks") or []:
        web = chunk.get("web") or {}
        uri = web.get("uri")
        if uri:
            item = {"title": web.get("title") or uri, "url": uri}
            if item not in sources:
                sources.append(item)
    result["_fontes"] = sources
    result["_consultas_google"] = meta.get("webSearchQueries") or []
    result["_sugestoes_google_html"] = (meta.get("searchEntryPoint") or {}).get("renderedContent") or ""
    result["_grounded"] = bool(sources)
    return result
