# Captura de Leads (sem site)

Sistema em Python para achar negócios locais no Google Maps/Places e filtrar quem **não tem site** — ideal para prospecção em São José do Rio Preto ou em cidades menores.

## O que entrega

Para cada lead: nome, telefone, WhatsApp (quando possível), endereço, avaliação, link do Maps e se tem site. Exporta **CSV**, **XLSX** e **JSON** em `output/`.

## Dois modos

| Modo | Como | Precisa de chave? |
|------|------|-------------------|
| `scraper` (padrão) | Playwright no Google Maps | Não |
| `api` | Google Places API (New) | Sim (`GOOGLE_PLACES_API_KEY`) |

## Setup (Windows)

```powershell
cd d:\andre\Projetos\www\captura-leads
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python -m playwright install chromium
copy .env.example .env
```

## Uso

```powershell
# Rio Preto, grupo saúde, só quem não tem site
python main.py buscar -c "São José do Rio Preto, SP" -g saude --max 30

# Cidade menor promissora
python main.py buscar -c "Mirassol, SP" -g padrao --max 25

# Categorias manuais
python main.py buscar -c "José Bonifácio, SP" -k "dentista,salão de beleza,oficina mecânica"

# Ver browser (debug)
python main.py buscar -c "Bady Bassitt, SP" -g beleza --no-headless

# Places API oficial
python main.py buscar -c "São José do Rio Preto, SP" -m api -g servicos

# Listar grupos de categorias
python main.py grupos
```

## Categorias

Edite `data/categorias.json` para montar packs (saúde, beleza, serviços, etc.).

## Places API (opcional)

1. Google Cloud Console → ative **Places API (New)**
2. Crie uma API key
3. Coloque em `.env` como `GOOGLE_PLACES_API_KEY=`

## Dicas de prospecção

- Comece com cidades menores (menos concorrência de agências).
- Foque nichos que vendem bem site + WhatsApp: clínicas, estética, advogados, oficinas.
- Use `--max 20` primeiro para validar a cidade antes de varrer tudo.
- Respeite a LGPD: use os dados para contato comercial legítimo e ofereça opt-out.

## Observações

- O layout do Google Maps muda; se o scraper falhar, rode com `--no-headless` para ver o que acontece, ou use `--modo api`.
- Não abuse de volume/velocidade no scraper (use `--delay`).
