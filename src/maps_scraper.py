from __future__ import annotations

import re
import time
import urllib.parse
from typing import Any

from rich.console import Console

from .models import Lead, SearchConfig

console = Console()


def _clean_phone(text: str) -> str:
    text = (text or "").strip()
    if not text:
        return ""
    # Mantém formatação BR comum
    return re.sub(r"\s+", " ", text)


def _looks_like_website(href: str) -> bool:
    if not href:
        return False
    low = href.lower()
    blocked = (
        # Google e mapas
        "google.com",
        "google.com.br",
        "maps.google",
        "goo.gl",
        "g.page",
        # Redes sociais e mensageiros
        "youtube.com",
        "facebook.com",
        "fb.com",
        "wa.me/",
        "://whatsapp.com",
        "whatsapp.com",
        "instagram.com",
        "tiktok.com",
        "twitter.com",
        "x.com",
        "linkedin.com",
        "pinterest.com",
        "reddit.com",
        # Agregadores de links (bio)
        "linktr.ee",
        "linktree.com",
        "bio.link",
        "beacons.ai",
        "campsite.bio",
        "taplink.cc",
        "heylink.me",
        "allmylinks.com",
        "instabio.cc",
        "linkin.bio",
        "canva.site",
        # Diretórios, agendamentos e delivery (não são sites próprios)
        "doctoralia.com.br",
        "doctoralia.com",
        "boa-consulta.com",
        "boaconsulta.com",
        "ifood.com.br",
        "getninjas.com.br",
        "habitissimo.com.br",
        "guiamais.com.br",
        "telelistas.net",
        "solutudo.com.br",
        "econodata.com.br",
        "cnpj.biz",
        "negocio.site",  # Antigos sites gratuitos descontinuados do Google
        # Plataformas de dev/texto
        "github.com",
        "stackoverflow.com",
        "medium.com",
    )
    return not any(b in low for b in blocked)


class MapsScraper:
    """
    Captura leads a partir dos resultados públicos do Google Maps (Playwright).

    Observação: o layout do Maps muda com frequência. Se algum seletor quebrar,
    ajuste os candidatos em _extract_from_panel / _collect_result_links.
    """

    def __init__(self, headless: bool = True):
        self.headless = headless
        self._playwright: Any = None
        self._browser: Any = None
        self._page: Any = None

    def __enter__(self) -> "MapsScraper":
        from playwright.sync_api import sync_playwright

        self._playwright = sync_playwright().start()
        self._browser = self._playwright.chromium.launch(
            headless=self.headless,
            args=["--disable-blink-features=AutomationControlled"],
        )
        context = self._browser.new_context(
            locale="pt-BR",
            timezone_id="America/Sao_Paulo",
            user_agent=(
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/122.0.0.0 Safari/537.36"
            ),
            viewport={"width": 1365, "height": 900},
        )
        self._page = context.new_page()
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        try:
            if self._browser:
                self._browser.close()
        finally:
            if self._playwright:
                self._playwright.stop()

    def search_business(self, name: str, city: str, *, max_results: int = 5, delay: float = 1.5) -> list[dict[str, Any]]:
        """Pesquisa uma empresa específica no Maps e retorna candidatos para confirmação manual."""
        if self._page is None: raise RuntimeError("Use MapsScraper como context manager.")
        if not name.strip() or not city.strip(): raise ValueError("Nome da empresa e cidade são necessários.")
        query = f"{name.strip()} {city.strip()}"
        url = "https://www.google.com/maps/search/" + urllib.parse.quote_plus(query)
        self._page.goto(url, wait_until="domcontentloaded", timeout=90_000)
        self._dismiss_consent()
        self._page.wait_for_timeout(2500)
        feed = self._page.locator('div[role="feed"]').first
        if feed.count() == 0:
            lead = self._extract_from_panel("Empresa", city.strip())
            return [lead.model_dump(mode="json")] if lead else []
        hrefs = self._collect_result_links(feed, max_items=max_results, delay=delay)
        results: list[dict[str, Any]] = []
        for href in hrefs:
            try:
                self._page.goto(href, wait_until="domcontentloaded", timeout=60_000)
                self._page.wait_for_timeout(1500)
                lead = self._extract_from_panel("Empresa", city.strip())
                if lead: results.append(lead.model_dump(mode="json"))
            except Exception as exc:
                console.print(f"    [yellow]Falha ao abrir candidato do Maps:[/] {exc}")
            time.sleep(delay)
        return results

    def search_web_evidence(self, query: str, *, max_pages: int = 8, delay: float = 1.0) -> list[dict[str, str]]:
        """Coleta trechos públicos do Google e texto de páginas externas para análise posterior."""
        if self._page is None:
            raise RuntimeError("Use MapsScraper como context manager.")
        if not str(query or "").strip():
            raise ValueError("Informe o que deve ser pesquisado.")
        search_url = "https://www.google.com/search?q=" + urllib.parse.quote_plus(query.strip())
        self._page.goto(search_url, wait_until="domcontentloaded", timeout=90_000)
        self._dismiss_consent()
        self._page.wait_for_timeout(1500)
        evidence: list[dict[str, str]] = []
        body = self._page.locator("body").inner_text(timeout=10_000)
        evidence.append({"title": "Trechos dos resultados do Google", "url": search_url, "text": body[:12000]})
        links = []
        for anchor in self._page.locator("a").all():
            try:
                href = anchor.get_attribute("href") or ""
                title = (anchor.inner_text(timeout=500) or "").strip()
                if href.startswith("http") and "google." not in href and title and href not in [x["url"] for x in links]:
                    links.append({"title": title[:200], "url": href})
            except Exception:
                continue
        for item in links[:max_pages]:
            try:
                self._page.goto(item["url"], wait_until="domcontentloaded", timeout=25000)
                self._page.wait_for_timeout(700)
                text = self._page.locator("body").inner_text(timeout=8000)
                if text.strip():
                    evidence.append({"title": item["title"], "url": self._page.url, "text": text[:9000]})
            except Exception:
                evidence.append({"title": item["title"], "url": item["url"], "text": "Não foi possível ler o conteúdo desta página."})
            time.sleep(delay)
        return evidence

    def search_cnpj_google(self, name: str, city: str, *, max_results: int = 8) -> list[dict[str, Any]]:
        """Pesquisa o CNPJ no Google e também abre páginas de resultados para localizar o número."""
        if self._page is None:
            raise RuntimeError("Use MapsScraper como context manager.")
        if not name.strip() or not city.strip():
            raise ValueError("Nome da empresa e cidade são necessários.")

        pattern = re.compile(r"(?<!\d)(\d{2}\.?\d{3}\.?\d{3}/?\d{4}-?\d{2})(?!\d)")
        candidates: list[dict[str, Any]] = []
        seen_cnpj: set[str] = set()
        visited_urls: set[str] = set()

        def extract_from_text(text: str, source_url: str, source_title: str) -> None:
            for match in pattern.finditer(text or ""):
                digits = re.sub(r"\D", "", match.group(1))
                if len(digits) != 14 or digits in seen_cnpj:
                    continue
                seen_cnpj.add(digits)
                start = max(0, match.start() - 260)
                end = min(len(text), match.end() + 260)
                snippet = re.sub(r"\s+", " ", text[start:end]).strip()
                candidates.append({
                    "cnpj": digits,
                    "cnpj_formatado": f"{digits[:2]}.{digits[2:5]}.{digits[5:8]}/{digits[8:12]}-{digits[12:]}",
                    "titulo": source_title or "Resultado público do Google",
                    "url": source_url,
                    "trecho": snippet,
                    "fonte": "Pesquisa Google",
                })

        queries = [
            f'"{name.strip()}" "{city.strip()}" CNPJ',
            f'"{name.strip()}" CNPJ',
            f'{name.strip()} {city.strip()} CNPJ',
            f'{name.strip()} {city.strip()} razão social CNPJ',
        ]

        for query in queries:
            search_url = "https://www.google.com/search?q=" + urllib.parse.quote_plus(query)
            try:
                self._page.goto(search_url, wait_until="domcontentloaded", timeout=90_000)
                self._dismiss_consent()
                self._page.wait_for_timeout(1600)
                body = self._page.locator("body").inner_text(timeout=10_000)
                extract_from_text(body, search_url, "Trecho exibido pelo Google")

                result_links: list[dict[str, str]] = []
                for anchor in self._page.locator("a").all():
                    try:
                        href = anchor.get_attribute("href") or ""
                        title = (anchor.inner_text(timeout=400) or "").strip()
                        parsed_href = urllib.parse.urlparse(href)
                        if href.startswith("/url?") or (parsed_href.path == "/url" and "google." in parsed_href.netloc):
                            params = urllib.parse.parse_qs(parsed_href.query)
                            href = (params.get("q") or params.get("url") or [""])[0]
                        if href.startswith("http") and "google." not in urllib.parse.urlparse(href).netloc:
                            if href not in visited_urls and title:
                                visited_urls.add(href)
                                result_links.append({"url": href, "title": title[:240]})
                    except Exception:
                        continue

                # O número frequentemente está na página de diretório, não no snippet do Google.
                for item in result_links[:10]:
                    try:
                        self._page.goto(item["url"], wait_until="domcontentloaded", timeout=25_000)
                        self._page.wait_for_timeout(900)
                        page_text = self._page.locator("body").inner_text(timeout=5_000)
                        extract_from_text(page_text, item["url"], item["title"])
                        if len(candidates) >= max_results:
                            break
                    except Exception:
                        continue
                if len(candidates) >= max_results:
                    break
            except Exception:
                continue

        return candidates[:max_results]

    def collect(self, config: SearchConfig) -> list[Lead]:
        if self._page is None:
            raise RuntimeError("Use MapsScraper como context manager.")

        leads: list[Lead] = []
        for categoria in config.categorias:
            query = f"{categoria} em {config.cidade}"
            console.print(f"[magenta]Maps[/] {query}")
            batch = self._search_category(query, categoria, config)
            leads.extend(batch)
            console.print(
                f"  → {len(batch)} lead(s) nesta categoria "
                f"({'sem site' if config.apenas_sem_site else 'todos'})"
            )
            time.sleep(config.delay_segundos)
        return leads

    def _search_category(
        self,
        query: str,
        categoria: str,
        config: SearchConfig,
    ) -> list[Lead]:
        page = self._page
        url = (
            "https://www.google.com/maps/search/"
            + urllib.parse.quote_plus(query)
        )
        page.goto(url, wait_until="domcontentloaded", timeout=90_000)
        self._dismiss_consent()
        page.wait_for_timeout(2500)

        feed = page.locator('div[role="feed"]').first
        if feed.count() == 0:
            # Às vezes cai direto em um único resultado
            lead = self._extract_from_panel(categoria, config.cidade)
            if lead and (not config.apenas_sem_site or not lead.tem_site):
                return [lead]
            console.print("  [yellow]Nenhum feed de resultados encontrado.[/]")
            return []

        hrefs = self._collect_result_links(
            feed,
            max_items=config.max_por_categoria,
            delay=config.delay_segundos,
        )

        leads: list[Lead] = []
        for idx, href in enumerate(hrefs, start=1):
            try:
                page.goto(href, wait_until="domcontentloaded", timeout=60_000)
                page.wait_for_timeout(1500)
                lead = self._extract_from_panel(categoria, config.cidade)
                if not lead:
                    continue
                if config.apenas_sem_site and lead.tem_site:
                    continue
                leads.append(lead)
                console.print(f"    [{idx}/{len(hrefs)}] {lead.nome}")
            except Exception as exc:  # noqa: BLE001
                console.print(f"    [red]Falha ao abrir resultado:[/] {exc}")
            time.sleep(config.delay_segundos)

        return leads

    def _dismiss_consent(self) -> None:
        page = self._page
        candidates = [
            'button:has-text("Aceitar tudo")',
            'button:has-text("Aceitar")',
            'button:has-text("Concordo")',
            'button:has-text("Accept all")',
            'button:has-text("I agree")',
        ]
        for sel in candidates:
            btn = page.locator(sel).first
            try:
                if btn.count() and btn.is_visible():
                    btn.click(timeout=1500)
                    page.wait_for_timeout(800)
                    return
            except Exception:  # noqa: BLE001
                continue

    def _collect_result_links(
        self,
        feed,
        *,
        max_items: int,
        delay: float,
    ) -> list[str]:
        page = self._page
        seen: list[str] = []
        stagnant = 0

        while len(seen) < max_items and stagnant < 4:
            anchors = feed.locator('a[href*="/maps/place/"]')
            count = anchors.count()
            before = len(seen)

            for i in range(count):
                href = anchors.nth(i).get_attribute("href") or ""
                if "/maps/place/" not in href:
                    continue
                full = href if href.startswith("http") else f"https://www.google.com{href}"
                # Remove parâmetros voláteis para dedupe
                clean = full.split("&")[0]
                if clean not in seen:
                    seen.append(clean)
                    if len(seen) >= max_items:
                        break

            if len(seen) == before:
                stagnant += 1
            else:
                stagnant = 0

            # Scroll do painel de resultados
            try:
                feed.evaluate(
                    "el => { el.scrollTop = el.scrollHeight; }"
                )
            except Exception:  # noqa: BLE001
                page.mouse.wheel(0, 2400)
            page.wait_for_timeout(int(max(delay, 0.8) * 1000))

        return seen[:max_items]

    def _extract_from_panel(self, categoria: str, cidade: str) -> Lead | None:
        page = self._page

        nome = ""
        for sel in ["h1", 'h1[class*="fontHeadline"]', 'div[role="main"] h1']:
            loc = page.locator(sel).first
            if loc.count():
                try:
                    text = (loc.inner_text(timeout=2000) or "").strip()
                    if text:
                        nome = text
                        break
                except Exception:  # noqa: BLE001
                    continue
        if not nome:
            return None

        endereco = self._aria_or_button_text(
            [
                'button[data-item-id="address"]',
                'button[aria-label*="Endereço"]',
                'button[aria-label*="Address"]',
            ]
        )
        telefone = self._aria_or_button_text(
            [
                'button[data-item-id^="phone"]',
                'button[aria-label*="Telefone"]',
                'button[aria-label*="Phone"]',
            ]
        )
        telefone = _clean_phone(self._phone_from_label(telefone) or telefone)

        website = ""
        link_alternativo = ""
        for sel in [
            'a[data-item-id="authority"]',
            'a[aria-label*="Site"]',
            'a[aria-label*="Website"]',
            'a[aria-label*="página da Web"]',
        ]:
            loc = page.locator(sel).first
            if loc.count():
                href = loc.get_attribute("href") or ""
                if href:
                    if _looks_like_website(href):
                        website = href
                    else:
                        link_alternativo = href
                    break

        # --- Extração robusta de Avaliação e Total de Avaliações ---
        avaliacao = None
        total = None

        # 1. Busca pelo container de estrelas (ex: aria-label="4,9 estrelas")
        star_el = page.locator('div[role="main"] span[role="img"][aria-label*="estrela"], div[role="main"] span[role="img"][aria-label*="star"]').first
        try:
            if star_el.count():
                label = star_el.get_attribute("aria-label") or ""
                m_nota = re.search(r"(\d+[.,]\d+|\d+)", label)
                if m_nota:
                    avaliacao = float(m_nota.group(1).replace(",", "."))
        except Exception:  # noqa: BLE001
            pass

        # Fallback para a nota caso o seletor acima não encontre
        if avaliacao is None:
            for span in page.locator('div[role="main"] span[aria-hidden="true"]').all()[:6]:
                try:
                    raw = (span.inner_text(timeout=500) or "").strip().replace(",", ".")
                    if re.fullmatch(r"[1-5]\.\d", raw):
                        avaliacao = float(raw)
                        break
                except Exception:  # noqa: BLE001
                    continue

        # 2. Busca pelo total de avaliações (ex: "(142)" ou "142 avaliações")
        reviews_el = page.locator('div[role="main"] button[aria-label*="avalia"], div[role="main"] span[aria-label*="avalia"], div[role="main"] button[aria-label*="review"]').first
        try:
            if reviews_el.count():
                label = reviews_el.get_attribute("aria-label") or reviews_el.inner_text(timeout=500) or ""
                digits = re.sub(r"[^\d]", "", label)
                if digits:
                    total = int(digits)
        except Exception:  # noqa: BLE001
            pass

        maps_url = page.url.split("?")[0]
        place_id = ""
        m = re.search(r"!1s(0x[0-9a-f]+:0x[0-9a-f]+)", page.url, re.I)
        if m:
            place_id = m.group(1)

        return Lead(
            nome=nome,
            categoria=categoria,
            cidade=cidade,
            endereco=endereco,
            telefone=telefone,
            website=website,
            link_alternativo=link_alternativo,
            avaliacao=avaliacao,
            total_avaliacoes=total,
            maps_url=maps_url,
            place_id=place_id,
            fonte="google_maps_scraper",
        )

    def _aria_or_button_text(self, selectors: list[str]) -> str:
        page = self._page
        for sel in selectors:
            loc = page.locator(sel).first
            if not loc.count():
                continue
            try:
                aria = loc.get_attribute("aria-label") or ""
                if aria:
                    return aria.strip()
                text = (loc.inner_text(timeout=1000) or "").strip()
                if text:
                    return text
            except Exception:  # noqa: BLE001
                continue
        return ""

    @staticmethod
    def _phone_from_label(label: str) -> str:
        if not label:
            return ""
        # Ex.: "Telefone: (17) 99999-9999" ou "Phone: +55 17 99999-9999"
        m = re.search(
            r"(\(?\+?\d[\d\s\-\(\)]{7,}\d)",
            label,
        )
        if not m:
            return label
        phone = m.group(1).strip()
        # Se veio "17) 3231-4425", recoloca o "("
        if phone.endswith(")") and "(" not in phone:
            phone = f"({phone}"
        return phone
