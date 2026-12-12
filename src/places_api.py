from __future__ import annotations

import time
from typing import Any

import requests
from rich.console import Console

from .models import Lead, SearchConfig

console = Console()

TEXT_SEARCH_URL = "https://places.googleapis.com/v1/places:searchText"
FIELD_MASK = (
    "places.id,places.displayName,places.formattedAddress,"
    "places.nationalPhoneNumber,places.internationalPhoneNumber,"
    "places.websiteUri,places.googleMapsUri,places.rating,"
    "places.userRatingCount,places.types"
)


class PlacesApiClient:
    """Busca leads via Google Places API (New)."""

    def __init__(self, api_key: str):
        if not api_key:
            raise ValueError(
                "GOOGLE_PLACES_API_KEY não configurada. "
                "Copie .env.example para .env e preencha a chave."
            )
        self.api_key = api_key
        self.session = requests.Session()

    def _headers(self) -> dict[str, str]:
        return {
            "Content-Type": "application/json",
            "X-Goog-Api-Key": self.api_key,
            "X-Goog-FieldMask": FIELD_MASK,
        }

    def search_text(
        self,
        query: str,
        *,
        page_token: str | None = None,
        page_size: int = 20,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "textQuery": query,
            "languageCode": "pt-BR",
            "regionCode": "BR",
            "pageSize": min(page_size, 20),
        }
        if page_token:
            payload["pageToken"] = page_token

        response = self.session.post(
            TEXT_SEARCH_URL,
            headers=self._headers(),
            json=payload,
            timeout=45,
        )
        if response.status_code >= 400:
            raise RuntimeError(
                f"Places API erro {response.status_code}: {response.text[:500]}"
            )
        return response.json()

    def collect(self, config: SearchConfig) -> list[Lead]:
        leads: list[Lead] = []
        for categoria in config.categorias:
            query = f"{categoria} em {config.cidade}, {config.pais}"
            console.print(f"[cyan]API[/] {query}")
            page_token: str | None = None
            collected = 0

            while collected < config.max_por_categoria:
                data = self.search_text(query, page_token=page_token)
                places = data.get("places") or []
                if not places:
                    break

                for place in places:
                    lead = self._to_lead(place, categoria, config.cidade)
                    if config.apenas_sem_site and lead.tem_site:
                        continue
                    leads.append(lead)
                    collected += 1
                    if collected >= config.max_por_categoria:
                        break

                page_token = data.get("nextPageToken")
                if not page_token:
                    break
                time.sleep(config.delay_segundos)

            console.print(
                f"  → {collected} lead(s) nesta categoria "
                f"({'sem site' if config.apenas_sem_site else 'todos'})"
            )
            time.sleep(config.delay_segundos)

        return leads

    @staticmethod
    def _to_lead(place: dict[str, Any], categoria: str, cidade: str) -> Lead:
        display = place.get("displayName") or {}
        nome = display.get("text") if isinstance(display, dict) else str(display or "")
        website = place.get("websiteUri") or ""
        telefone = (
            place.get("nationalPhoneNumber")
            or place.get("internationalPhoneNumber")
            or ""
        )
        place_id = place.get("id") or ""
        if place_id.startswith("places/"):
            place_id = place_id.split("/", 1)[1]

        return Lead(
            nome=nome or "Sem nome",
            categoria=categoria,
            cidade=cidade,
            endereco=place.get("formattedAddress") or "",
            telefone=telefone,
            website=website,
            avaliacao=place.get("rating"),
            total_avaliacoes=place.get("userRatingCount"),
            maps_url=place.get("googleMapsUri") or "",
            place_id=place_id,
            fonte="google_places_api",
        )
