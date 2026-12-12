from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

import pandas as pd

from .models import Lead


def _slug(text: str) -> str:
    keep = []
    for ch in text.lower():
        if ch.isalnum():
            keep.append(ch)
        elif ch in {" ", "-", "_", ","}:
            keep.append("-")
    slug = "".join(keep).strip("-")
    while "--" in slug:
        slug = slug.replace("--", "-")
    return slug[:60] or "leads"


def export_leads(
    leads: list[Lead],
    output_dir: Path,
    cidade: str,
    nicho: str = "",
    formats: tuple[str, ...] = ("csv", "xlsx", "json"),
) -> dict[str, Path]:
    output_dir.mkdir(parents=True, exist_ok=True)
    data_str = datetime.now().strftime("%d-%m-%Y")

    # Se o nicho não for passado explicitamente, pega das categorias dos leads
    if not nicho and leads:
        categorias_unicas = list(dict.fromkeys(l.categoria for l in leads if l.categoria))
        nicho = "-".join(categorias_unicas)

    partes_nome = []
    if nicho:
        partes_nome.append(_slug(nicho))
    if cidade:
        partes_nome.append(_slug(cidade))
    partes_nome.append(data_str)

    base = "-".join(partes_nome)

    rows = [lead.model_dump(mode="json") for lead in leads]
    df = pd.DataFrame(rows)

    preferred = [
        "nome",
        "categoria",
        "cidade",
        "telefone",
        "whatsapp",
        "endereco",
        "website",
        "link_alternativo",
        "tem_site",
        "avaliacao",
        "total_avaliacoes",
        "maps_url",
        "place_id",
        "fonte",
        "capturado_em",
    ]
    cols = [c for c in preferred if c in df.columns] + [
        c for c in df.columns if c not in preferred
    ]
    if not df.empty:
        df = df[cols]

    saved: dict[str, Path] = {}

    if "csv" in formats:
        path = output_dir / f"{base}.csv"
        df.to_csv(path, index=False, encoding="utf-8-sig")
        saved["csv"] = path

    if "xlsx" in formats:
        path = output_dir / f"{base}.xlsx"
        df.to_excel(path, index=False)
        saved["xlsx"] = path

    if "json" in formats:
        path = output_dir / f"{base}.json"
        path.write_text(
            json.dumps(rows, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        saved["json"] = path

    return saved


def dedupe_leads(leads: list[Lead]) -> list[Lead]:
    seen: set[str] = set()
    unique: list[Lead] = []
    for lead in leads:
        key = (lead.place_id or f"{lead.nome}|{lead.telefone}|{lead.endereco}").lower()
        if key in seen:
            continue
        seen.add(key)
        unique.append(lead)
    return unique
