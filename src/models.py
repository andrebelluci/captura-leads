from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional

from pydantic import BaseModel, Field, field_validator

class Lead(BaseModel):
    nome: str
    categoria: str = ""
    cidade: str = ""
    endereco: str = ""
    telefone: str = ""
    whatsapp: str = ""
    website: str = ""
    link_alternativo: str = ""  # <-- Novo campo para Linktree, Instagram, Doctoralia
    tem_site: bool = False
    avaliacao: Optional[float] = None
    total_avaliacoes: Optional[int] = None
    maps_url: str = ""
    place_id: str = ""
    fonte: str = ""
    capturado_em: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

    @field_validator("website", mode="before")
    @classmethod
    def normalize_website(cls, value: object) -> str:
        if value is None:
            return ""
        text = str(value).strip()
        if not text or text.lower() in {"n/a", "none", "-", "null"}:
            return ""
        return text

    def model_post_init(self, __context: object) -> None:
        self.tem_site = bool(self.website)
        if self.telefone and not self.whatsapp:
            digits = "".join(ch for ch in self.telefone if ch.isdigit())
            if digits.startswith("55") and len(digits) >= 12:
                self.whatsapp = digits
            elif len(digits) >= 10:
                self.whatsapp = f"55{digits}"


class SearchConfig(BaseModel):
    cidade: str = "São José do Rio Preto, SP"
    pais: str = "Brasil"
    categorias: list[str] = Field(default_factory=list)
    apenas_sem_site: bool = True
    max_por_categoria: int = 60
    modo: str = "scraper"  # scraper | api
    headless: bool = True
    delay_segundos: float = 1.2
