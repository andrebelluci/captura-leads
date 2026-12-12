from __future__ import annotations

import json
from pathlib import Path

from dotenv import load_dotenv
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = ROOT / "data"
OUTPUT_DIR = ROOT / "output"
CATEGORIAS_FILE = DATA_DIR / "categorias.json"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(ROOT / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    google_places_api_key: str = ""
    default_city: str = "São José do Rio Preto, SP"
    default_country: str = "Brasil"


def load_settings() -> Settings:
    load_dotenv(ROOT / ".env")
    return Settings()


def load_categorias(grupo: str = "padrao") -> list[str]:
    data = json.loads(CATEGORIAS_FILE.read_text(encoding="utf-8"))
    if grupo not in data:
        disponiveis = ", ".join(sorted(data.keys()))
        raise KeyError(f"Grupo '{grupo}' não existe. Disponíveis: {disponiveis}")
    return list(data[grupo])


def list_grupos() -> list[str]:
    data = json.loads(CATEGORIAS_FILE.read_text(encoding="utf-8"))
    return sorted(data.keys())
