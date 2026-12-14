from __future__ import annotations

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
        "observacao_fonte": "A fonte pode ter defasagem. Confirme dados críticos antes de contato comercial.",
    }
