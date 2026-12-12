from __future__ import annotations

from pathlib import Path
from typing import Optional

import typer
from rich.console import Console
from rich.table import Table

from src.config import OUTPUT_DIR, list_grupos, load_categorias, load_settings
from src.exporter import dedupe_leads, export_leads
from src.models import SearchConfig

app = typer.Typer(
    add_completion=False,
    help="Captura leads de negócios (idealmente sem site) via Google Maps/Places.",
)
console = Console()


@app.command("grupos")
def grupos() -> None:
    """Lista grupos de categorias em data/categorias.json."""
    for nome in list_grupos():
        cats = load_categorias(nome)
        console.print(f"[bold]{nome}[/] ({len(cats)} categorias)")
        for c in cats:
            console.print(f"  - {c}")


@app.command("buscar")
def buscar(
    cidade: str = typer.Option(
        None,
        "--cidade",
        "-c",
        help="Cidade alvo. Ex: 'Mirassol, SP' ou 'São José do Rio Preto, SP'",
    ),
    categorias: Optional[str] = typer.Option(
        None,
        "--categorias",
        "-k",
        help="Categorias separadas por vírgula. Se omitir, usa o grupo.",
    ),
    grupo: str = typer.Option(
        "padrao",
        "--grupo",
        "-g",
        help="Grupo de categorias em data/categorias.json",
    ),
    modo: str = typer.Option(
        "scraper",
        "--modo",
        "-m",
        help="scraper (Maps/Playwright, sem chave) ou api (Places API)",
    ),
    max_por_categoria: int = typer.Option(
        40,
        "--max",
        help="Máximo de resultados por categoria",
    ),
    todos: bool = typer.Option(
        False,
        "--todos",
        help="Inclui também negócios que JÁ têm site",
    ),
    headless: bool = typer.Option(
        True,
        "--headless/--no-headless",
        help="No modo scraper, roda o Chrome sem janela",
    ),
    delay: float = typer.Option(
        1.2,
        "--delay",
        help="Pausa entre ações (segundos)",
    ),
    pais: str = typer.Option(
        None,
        "--pais",
        help="País (padrão: Brasil)",
    ),
) -> None:
    """
    Pesquisa negócios na cidade e exporta CSV/XLSX/JSON em output/.

    Exemplos:

      python main.py buscar -c "São José do Rio Preto, SP" -g saude

      python main.py buscar -c "Mirassol, SP" -k "dentista,salão de beleza" --max 30

      python main.py buscar -c "José Bonifácio, SP" -m api
    """
    settings = load_settings()
    cidade_final = cidade or settings.default_city
    pais_final = pais or settings.default_country

    if categorias:
        cats = [c.strip() for c in categorias.split(",") if c.strip()]
    else:
        cats = load_categorias(grupo)

    if not cats:
        console.print("[red]Nenhuma categoria definida.[/]")
        raise typer.Exit(1)

    modo = modo.lower().strip()
    if modo not in {"scraper", "api"}:
        console.print("[red]--modo deve ser 'scraper' ou 'api'.[/]")
        raise typer.Exit(1)

    config = SearchConfig(
        cidade=cidade_final,
        pais=pais_final,
        categorias=cats,
        apenas_sem_site=not todos,
        max_por_categoria=max_por_categoria,
        modo=modo,
        headless=headless,
        delay_segundos=delay,
    )

    console.rule("[bold]Captura de Leads[/]")
    console.print(f"Cidade: [cyan]{config.cidade}[/]")
    console.print(f"Modo: [cyan]{config.modo}[/]")
    console.print(f"Categorias: [cyan]{len(config.categorias)}[/]")
    console.print(
        f"Filtro: [cyan]{'apenas sem site' if config.apenas_sem_site else 'todos'}[/]"
    )

    if modo == "api":
        from src.places_api import PlacesApiClient

        client = PlacesApiClient(settings.google_places_api_key)
        leads = client.collect(config)
    else:
        from src.maps_scraper import MapsScraper

        with MapsScraper(headless=headless) as scraper:
            leads = scraper.collect(config)

    leads = dedupe_leads(leads)
    sem_site = [l for l in leads if not l.tem_site]
    com_site = [l for l in leads if l.tem_site]

    export_set = sem_site if config.apenas_sem_site else leads
    saved = export_leads(export_set, Path(OUTPUT_DIR), config.cidade)

    table = Table(title="Resumo")
    table.add_column("Métrica")
    table.add_column("Valor", justify="right")
    table.add_row("Total únicos", str(len(leads)))
    table.add_row("Sem site", str(len(sem_site)))
    table.add_row("Com site", str(len(com_site)))
    table.add_row("Exportados", str(len(export_set)))
    console.print(table)

    for fmt, path in saved.items():
        console.print(f"[green]{fmt.upper()}[/]: {path}")

    if export_set:
        preview = Table(title="Prévia (até 10)")
        preview.add_column("Nome")
        preview.add_column("Telefone")
        preview.add_column("Categoria")
        for lead in export_set[:10]:
            preview.add_row(lead.nome[:40], lead.telefone or "-", lead.categoria)
        console.print(preview)


@app.command("cidade-rapida")
def cidade_rapida(
    cidade: str = typer.Argument(..., help="Ex: 'Bady Bassitt, SP'"),
    grupo: str = typer.Option("padrao", "--grupo", "-g"),
    max_por_categoria: int = typer.Option(25, "--max"),
) -> None:
    """Atalho: scraper headless na cidade informada, grupo padrão."""
    buscar(
        cidade=cidade,
        categorias=None,
        grupo=grupo,
        modo="scraper",
        max_por_categoria=max_por_categoria,
        todos=False,
        headless=True,
        delay=1.2,
        pais=None,
    )


if __name__ == "__main__":
    app()
