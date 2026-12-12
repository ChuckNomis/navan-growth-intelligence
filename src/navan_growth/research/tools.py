"""Tavily Search and Extract behind a code-enforced budget (ADR-007, MASTER_PLAN §6.1, docs/security.md T4, T9, T10).

The session keeps every retrieved page, so a timeout of the agent does not lose the work done.
The Tavily client is injected, so the unit tests make no network call.
"""

import hashlib
import ipaddress
import re
import socket
import threading
import time
from email.utils import parsedate_to_datetime
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from typing import Any
from urllib.parse import unquote, urlsplit, urlunsplit

from navan_growth.domain.enums import EntityScope, EvidenceType, RetrievalStatus, SourceType, ValidationStatus
from navan_growth.domain.schemas import SourceDocument

# ADR-013: the budget that the research needs. The site map step uses up to MAX_SEED_PAGES of MAX_EXTRACTS.
MAX_SEARCHES = 10
MAX_EXTRACTS = 14  # Counted in URLs, not in calls.
MAX_SEED_PAGES = 6  # The home page, one page of each SEED_KINDS kind, and the www or apex copy of the careers page (ADR-022).
# ADR-019: job boards whose first path segment is the company slug. The board root lists the open roles.
JOB_BOARDS = ("greenhouse.io", "lever.co", "ashbyhq.com", "workable.com")
# ADR-025: job boards whose first host label is the company slug, and the path of the page that lists the roles.
TENANT_BOARDS = {"jobs.personio.com": "", "jobs.personio.de": "", "teamtailor.com": "/jobs"}
BOARD_DOMAINS = [*JOB_BOARDS, "personio.com", "personio.de", "teamtailor.com"]  # The job search is limited to these.
MAX_JOB_BOARDS = 2  # Board roots that the job step extracts, from the MAX_EXTRACTS budget.
MAX_BOARD_JOBS = 4  # ADR-025: single job pages that the job step extracts when a board root has no text.
RESERVED_EXTRACTS = 3  # The job step leaves these for the employee count step, the LinkedIn page and the agent.
MIN_BOARD_CHARS = 100  # "You need to enable JavaScript to run this app." is 46 characters (P-020).
MAP_LIMIT = 60  # URLs that the site map returns. shortcut: one level deep; a large site can hide a page.
# The site map step picks the shortest official path whose segment starts with one of these words.
SEED_KINDS = {"about": ("about", "company", "who-we-are", "our-story"), "careers": ("careers", "jobs", "join"),
              "locations": ("locations", "offices"), "press": ("press", "news")}
MAX_PAGE_CHARS = 20_000  # About 5,000 tokens (docs/architecture.md §10). Longer pages are cut.
SNIPPET_CHARS = 300  # What the agent sees of a page. The full page goes to extraction only.
# Personal profiles are out of scope (docs/security.md T9). Checked on the decoded, lower-case path.
_PROFILE_PATH = re.compile(r"^/+(in|pub|people|profile)(/|$)")
# On LinkedIn only the company page itself is allowed: /company/<name>/people is an employee list (MASTER_PLAN §6.1).
_LINKEDIN_COMPANY = re.compile(r"^/+company/[^/]+(/about)?/*$")
# shortcut: regex redaction of e-mail addresses and phone numbers only. Names stay. Phase 4 adds the guardrail PII filter.
_EMAIL = re.compile(r"(?<![\w.+-])[\w.+-]{1,64}@[\w-]+(\.[\w-]+)+")  # Bounded: no slow scan of long pages.
_PHONE = re.compile(r"(?<![\w.,])\+?\d[\d ().-]{7,}\d(?![\w,])")
# Tavily errors that no retry can fix: the session stops all tool calls and research is blocked.
BLOCKING_ERRORS = {"InvalidAPIKeyError", "MissingAPIKeyError", "ForbiddenError", "UsageLimitExceededError"}
REGISTRY_HOSTS = ("find-and-update.company-information.service.gov.uk", "opencorporates.com")


def _resolve(host: str) -> list[str]:
    return [info[4][0] for info in socket.getaddrinfo(host, 443, proto=socket.IPPROTO_TCP)]


def check_url(url: str, resolve: Callable[[str], list[str]] = _resolve) -> str | None:
    """Return the reason to block the URL, or None. HTTPS only, public addresses only (T4).

    Tavily fetches the pages, so this is defense in depth: it stops the agent from sending an
    internal or personal URL to Tavily, and it keeps such a URL out of the bundle.
    """
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError:
        return "malformed URL"
    if parts.scheme != "https":
        return "not https"
    if parts.username or parts.password:
        return "credentials in URL"
    if port not in (None, 443):
        return "non-standard port"
    host = (parts.hostname or "").rstrip(".")
    if not host or "." not in host:
        return "no public host name"
    if host == "linkedin.com" or host.endswith(".linkedin.com"):
        path = unquote(parts.path).lower()
        if _PROFILE_PATH.match(path):
            return "personal profile"
        if not _LINKEDIN_COMPANY.match(path):
            return "not a LinkedIn company page"
    try:
        addresses = [host] if _is_ip(host) else resolve(host)
    except OSError:
        return "host does not resolve"
    for address in addresses:
        if not ipaddress.ip_address(address.split("%")[0]).is_global:
            return f"non-public address {address}"
    return None


def safe_url(url: str) -> str:
    """The URL without user info, query or fragment, for a trace of a refused URL (no secret in artifacts)."""
    try:
        parts = urlsplit(url)
        return urlunsplit((parts.scheme, parts.hostname or "", parts.path, "", ""))
    except ValueError:
        return "<malformed URL>"


def redact(text: str) -> str:
    """Remove contact data before a model or an artifact sees the page (T9)."""
    return _PHONE.sub("[phone]", _EMAIL.sub("[email]", text))


def _is_ip(host: str) -> bool:
    try:
        ipaddress.ip_address(host)
        return True
    except ValueError:
        return False


def on_domain(url: str, domain: str) -> bool:
    host = (urlsplit(url).hostname or "").lower()
    return host == domain or host.endswith("." + domain)


def source_type(url: str, domain: str) -> SourceType:
    """A conservative type from the URL only. The model never sets it."""
    parts = urlsplit(url)
    host, path = (parts.hostname or "").lower(), parts.path.lower()
    if host.endswith(REGISTRY_HOSTS):
        return SourceType.COMPANY_REGISTRY
    if (host == "linkedin.com" or host.endswith(".linkedin.com")) and path.startswith("/company/"):
        return SourceType.COMPANY_PAGE
    if any(k in host or k in path for k in ("careers", "jobs", "greenhouse.io", "lever.co", "ashbyhq", "workable", "teamtailor.com")):
        return SourceType.JOB_POSTING
    if on_domain(url, domain):
        return SourceType.PRESS_RELEASE if any(k in path for k in ("/press", "/news")) else SourceType.OFFICIAL_SITE
    return SourceType.OTHER


# ADR-019: words that show a role that is not open now. A match fails closed.
_NOT_OPEN = re.compile(r"\b(closed|expired|no longer|filled|archived)\b", re.IGNORECASE)


# A whole path segment of an official careers page. A story segment ("blog", "press-releases") fails closed.
_JOB_SEGMENTS = {"careers", "career", "jobs", "job", "vacancies", "vacancy", "join", "join-us", "work-with-us"}
_STORY_SEGMENTS = ("press", "news", "blog", "media", "stories", "insights")


def job_page(url: str, domain: str, company_name: str) -> bool:
    """ADR-019: an official careers page (a careers or jobs host or path segment on the domain), or this company's
    job board (`job_board`). Aggregators and other sites fail closed."""
    host = (urlsplit(url).hostname or "").lower()
    segments = [s for s in unquote(urlsplit(url).path).lower().split("/") if s]
    if any(s.startswith(_STORY_SEGMENTS) for s in segments):
        return False
    if job_board(url, domain, company_name):
        return True
    return on_domain(url, domain) and (host.split(".")[0] in ("careers", "jobs")
                                       or any(s in _JOB_SEGMENTS for s in segments))


# Exact names: "company-acquisition" is an article about another company, not the company's own about page.
_ABOUT_SEGMENTS = {"about", "about-us", "company", "our-company", "who-we-are", "our-story"}
_CONTACT_SEGMENTS = {"contact", "contact-us"}


def identity_page(url: str) -> str | None:
    """ADR-024, ADR-026: "about" or "contact" when the path ends with such a name, else None. Before it, only a
    locale ("en", "en-gb") or an about name can stand: /customers/acme/contact is about a customer."""
    *parents, last = [s for s in unquote(urlsplit(url).path).lower().split("/") if s] or [""]
    if not all(p in _ABOUT_SEGMENTS or re.fullmatch(r"[a-z]{2}(-[a-z]{2})?", p) for p in parents):
        return None
    return "about" if last in _ABOUT_SEGMENTS else "contact" if last in _CONTACT_SEGMENTS else None


def job_listing(url: str, domain: str) -> bool:
    """ADR-024: an official page or a job board root that lists the open roles. The date that a search gives for it
    is the date of the page, not of its roles, so it is not used. A labelled date in the page text still
    counts. A URL with a query can be one role: not a listing."""
    parts = urlsplit(url)
    host = (parts.hostname or "").lower()
    segments = [s for s in unquote(parts.path).lower().split("/") if s]
    if parts.query or any(s.startswith(_STORY_SEGMENTS) for s in segments):
        return False
    if any(host == b or host.endswith("." + b) for b in JOB_BOARDS):
        return len(segments) == 1
    if (tenant := host.partition(".")[2]) in TENANT_BOARDS:
        return segments in ([], ["jobs"]) if TENANT_BOARDS[tenant] else not segments
    if not on_domain(url, domain):
        return False
    return segments[-1] in (_JOB_SEGMENTS | {"openings"}) - {"job", "vacancy"} if segments else host.split(".")[0] in ("careers", "jobs")


def observed_open(e, domain: str, company_name: str) -> date | None:
    """ADR-019: a verified hiring item from a live job page of this company is current hiring evidence, observed
    open on its retrieval date. It is not a publication date: published_at and the freshness label stay unknown.
    None if any check fails, or if the excerpt says that the role is closed, expired or filled.
    shortcut: the words check reads the excerpt only; read the page status if closed roles show as open."""
    if (e.validation_status == ValidationStatus.VERIFIED and e.evidence_type == EvidenceType.HIRING
            and e.published_at is None and job_page(e.source_url, domain, company_name)
            and not _NOT_OPEN.search(e.excerpt)):
        return e.retrieved_at.date()
    return None


_LEGAL = re.compile(r"(?:[-\s](?:ltd|limited|inc|llc|plc|gmbh|uk|hq)\.?)+$")


def _key(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", _LEGAL.sub("", text.strip().lower()))


def linked_company_page(url: str, domain: str, company_name: str) -> bool:
    """A LinkedIn company page whose slug is the domain or the company name (ADR-018), by code.
    The Tavily text of the page has no website link, so the model cannot see the link and often sets scope unknown.
    shortcut: a slug match, not a website link; a same-name company with the same slug passes. Human approval is the guard."""
    path = unquote(urlsplit(url).path).lower()
    match = re.match(r"^/+company/([^/]+)", path)
    if source_type(url, domain) != SourceType.COMPANY_PAGE or not match or not _LINKEDIN_COMPANY.match(path):
        return False  # The same exact-path rule as check_url: no /people, no showcase page.
    slug = _key(match.group(1))
    return bool(slug) and slug in {_key(domain), _key(domain.split(".")[0]), _key(company_name)}


def job_board(url: str, domain: str, company_name: str) -> str | None:
    """ADR-019: the board root of a job board page whose slug is the domain or the company name, else None.
    ADR-025: on Personio and Teamtailor the slug is the first host label, not the first path segment.
    shortcut: a slug match, as linked_company_page; a same-name company with the same slug passes."""
    parts = urlsplit(url)
    host = (parts.hostname or "").lower()
    label, _, tenant = host.partition(".")
    if parts.scheme != "https":
        return None
    if tenant in TENANT_BOARDS:
        slug, root = label, f"https://{host}{TENANT_BOARDS[tenant]}"
    elif any(host == b or host.endswith("." + b) for b in JOB_BOARDS):
        slug = parts.path.strip("/").split("/")[0]  # Not decoded: "%23" or "%2F" must not change the tenant.
        root = f"https://{host}/{slug}"
    else:
        return None
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]*", slug):
        return None
    key = _key(slug)
    if key and key in {_key(domain), _key(domain.split(".")[0]), _key(company_name)}:
        return root
    return None


def effective_scope(e, domain: str, company_name: str) -> EntityScope:
    """ADR-018: the scope that every stage uses. A linked LinkedIn page item of scope unknown is entity.
    The stored item keeps its original scope for the audit."""
    if e.scope == EntityScope.UNKNOWN and linked_company_page(e.source_url, domain, company_name):
        return EntityScope.ENTITY
    return e.scope


@dataclass
class ResearchSession:
    """One lead. `search` and `extract` are the agent's only tools. They never raise."""

    domain: str
    client: Any  # tavily.TavilyClient or a test double.
    deadline_s: float = 300  # The site map step, then the agent (agent.DEADLINE_S).
    resolve: Callable[[str], list[str]] = _resolve
    now: Callable[[], datetime] = lambda: datetime.now(UTC)
    searches: int = 0
    extracts: int = 0
    sources: list[SourceDocument] = field(default_factory=list)
    contents: dict[str, str] = field(default_factory=dict)  # source_id -> page text, for extraction.
    trace: list[dict] = field(default_factory=list)  # Queries and tool results metadata, no page text.
    home_url: str | None = None  # Set by seed(). Extraction checks the entity on this page.
    blocked_reason: str | None = None  # Set by a credential or quota error. Then every tool call stops.
    closed: bool = False  # Set at the agent deadline. A tool still running then records nothing.
    _lock: threading.Lock = field(default_factory=threading.Lock)  # Budget checks and updates are atomic.
    _seen: dict[str, dict] = field(default_factory=dict)  # URL -> search result metadata.
    _start: float = field(default_factory=time.monotonic)

    def _over_time(self) -> bool:
        return self.closed or time.monotonic() - self._start > self.deadline_s

    def close(self) -> None:
        self.closed = True

    def _failed(self, error: Exception) -> str:
        name = type(error).__name__
        if name in BLOCKING_ERRORS:
            self.blocked_reason = f"Tavily {name}"
        return name

    def search(self, query: str) -> dict:
        """Search the web. Returns titles, URLs and short snippets."""
        with self._lock:
            return self._search(query)

    def extract(self, urls: list[str]) -> dict:
        """Retrieve the text of up to the remaining extract budget of URLs. Returns source IDs and snippets."""
        with self._lock:
            return self._extract(urls)

    def seed(self) -> list[dict]:
        """The site map step, before the agent: map the official site, then extract the home page and the first
        page of each SEED_KINDS kind. A failed map still extracts the home page. Returns the extract results.

        ADR-022: the careers page is extracted from both hosts (www and apex): Tavily can give the open roles on one only.

        ADR-015: if the map gives no URL, map https://www.<domain>; if still none, one search limited to the
        domain (from the search budget) gives the candidate pages."""
        with self._lock:
            self.home_url = f"https://{self.domain}"
            if self.blocked_reason or self._over_time():
                return []
            found = self._map(self.home_url)
            if found is None:
                return []  # The official domain is not public: no map, no extract.
            if not found and not self.blocked_reason:
                found = self._map(f"https://www.{self.domain}") or []
            if not found and not self.blocked_reason:
                response = self._search(f"{self.domain} about careers locations", include_domains=[self.domain])
                found = [r["url"] for r in response.get("results", []) if on_domain(r["url"], self.domain)]
            picks = [self.home_url]
            for words in SEED_KINDS.values():
                for url in sorted(found, key=lambda u: (len(urlsplit(u).path), u)):
                    segments = urlsplit(url).path.lower().strip("/").split("/")
                    if url not in picks and any(seg.startswith(w) for seg in segments for w in words):
                        picks.append(url)
                        break
            # After the loop: the careers page can be the "about" pick (/company/careers).
            careers = next((u for u in picks if _seed_kind(u, "careers")), None)
            if careers and (other := _other_host(careers, self.domain)):
                picks.append(other)
            return self._extract(picks[:MAX_SEED_PAGES]).get("results", [])

    def jobs(self, company_name: str) -> list[dict]:
        """ADR-019: one search on the job boards, then extract the board root of this company (its open roles and
        their places). Uses the search and extract budgets. Returns the extract results.

        ADR-025: a board root can fail or have no text (Ashby needs JavaScript). Then the single job pages of that
        board from the same search are extracted, at most MAX_BOARD_JOBS."""
        with self._lock:
            if self.blocked_reason or self._over_time():
                return []
            response = self._search(f"{company_name} jobs", include_domains=BOARD_DOMAINS)
            found = [(r["url"], b) for r in response.get("results", [])
                     if (b := job_board(r["url"], self.domain, company_name))]
            boards = [b for _, b in found]
            boards = list(dict.fromkeys(boards))[:MAX_JOB_BOARDS]
            if not boards:
                return []
            self.trace.append({"tool": "jobs", "status": "ok", "urls": boards})
            out = self._extract(boards).get("results", [])
            with_text = {s.url for s in self.sources if len(self.contents.get(s.source_id, "")) >= MIN_BOARD_CHARS}
            tried = {_page_key(s.url) for s in self.sources}
            jobs = {_page_key(u): u for u, b in found if b in boards and b not in with_text and _page_key(u) not in tried
                    and not urlsplit(u).path.rstrip("/").endswith("/apply")}
            picks = list(jobs.values())[:max(min(MAX_BOARD_JOBS, MAX_EXTRACTS - self.extracts - RESERVED_EXTRACTS), 0)]
            if picks:
                self.trace.append({"tool": "board_jobs", "status": "ok", "urls": picks})
                out += self._extract(picks).get("results", [])
            return out

    def headcount(self, company_name: str) -> list[dict]:
        """ADR-024: one search on the official domain for the employee count, then extract the first result. The
        agent finds a statement with a count in some runs only (P-025). Uses the search and extract budgets.
        shortcut: the first result only; it can be a page without a count."""
        with self._lock:
            if self.blocked_reason or self._over_time():
                return []
            response = self._search(f"{company_name} number of employees", include_domains=[self.domain])
            urls = [r["url"] for r in response.get("results", []) if on_domain(r["url"], self.domain)][:1]
            tried = {_page_key(s.url) for s in self.sources}
            if not urls or _page_key(urls[0]) in tried:
                return []
            self.trace.append({"tool": "headcount", "status": "ok", "urls": urls})
            return self._extract(urls).get("results", [])

    def fill(self, company_name: str) -> list[dict]:
        """After the agent (ADR-015): extract the search results that nobody extracted, up to the remaining extract
        budget. Official pages first, then one LinkedIn company page, then this company's job boards. Other sites are
        left out, also the job pages of other companies (ADR-025: 32 pages in 8 rows of run 20261212T101219Z)."""
        with self._lock:
            if self.blocked_reason or self._over_time():
                return []
            tried = {_page_key(s.url) for s in self.sources}
            has_linkedin = any(s.source_type == SourceType.COMPANY_PAGE for s in self.sources)
            ranked: list[tuple[int, str]] = []
            for url in self._seen:  # Search order: the best result of each query first.
                kind, key = source_type(url, self.domain), _page_key(url)
                if key in tried or unquote(urlsplit(url).path).rstrip("/").lower().endswith(_NOT_PAGES):
                    continue
                tried.add(key)  # One copy of a page: www and apex, a query or a slash are the same page.
                if on_domain(url, self.domain):
                    ranked.append((0 if _seed_kind(url) else 1, url))
                elif kind == SourceType.COMPANY_PAGE and not has_linkedin:
                    ranked.append((2, url))
                    has_linkedin = True  # One only: a search can also give the page of a company with a similar name.
                elif job_board(url, self.domain, company_name):
                    ranked.append((3, url))
            picks = [url for _, url in sorted(ranked, key=lambda r: r[0])][:max(MAX_EXTRACTS - self.extracts, 0)]
            if not picks:
                return []
            self.trace.append({"tool": "fill", "status": "ok", "urls": picks})
            return self._extract(picks).get("results", [])

    def _map(self, url: str) -> list[str] | None:
        """The official URLs of a site map. None if the URL is refused; [] if the map fails or is empty."""
        if reason := check_url(url, self.resolve):
            self.trace.append({"tool": "map", "url": safe_url(url), "status": "blocked", "reason": reason})
            return None
        if self._over_time():
            return []
        try:
            response = self.client.map(url, max_depth=1, limit=MAP_LIMIT, timeout=30)
        except Exception as error:
            self.trace.append({"tool": "map", "url": url, "status": "failed", "error": self._failed(error)})
            return []
        found = [u for u in response.get("results", []) if isinstance(u, str) and on_domain(u, self.domain)]
        self.trace.append({"tool": "map", "url": url, "status": "ok", "urls": len(found)})
        return found

    def _search(self, query: str, **options: Any) -> dict:
        if self.blocked_reason:
            return {"error": f"research tools unavailable ({self.blocked_reason}): stop and write the summary"}
        if self.searches >= MAX_SEARCHES or self._over_time():
            self.trace.append({"tool": "search", "query": query, "status": "budget_exhausted"})
            return {"error": "search budget used: stop searching and write the summary"}
        self.searches += 1
        try:
            # ADR-019: Tavily returns published_date only when asked, except for topic "news".
            response = self.client.search(query, search_depth="basic", max_results=5, timeout=20,
                                          include_published_date=True, **options)
        except Exception as error:
            name = self._failed(error)
            self.trace.append({"tool": "search", "query": query, "status": "failed", "error": name})
            return {"error": f"search failed: {name}"}
        if self.closed:
            return {"error": "research deadline reached"}
        results, dates = [], []
        for r in response.get("results", []):
            url = r.get("url", "")
            if reason := check_url(url, self.resolve):
                self.trace.append({"tool": "search_result", "url": safe_url(url), "status": "blocked", "reason": reason})
                continue
            self._seen[url] = r
            self._date_from_search(url, r)
            results.append({"url": url, "title": r.get("title"), "snippet": redact(r.get("content") or "")[:SNIPPET_CHARS]})
            dates.append(r.get("published_date"))  # ADR-020: the raw Tavily value, to see why dates are missing.
        self.trace.append({"tool": "search", "query": query, "status": "ok", "urls": [r["url"] for r in results],
                           "published_dates": dates})
        return {"results": results, "searches_left": MAX_SEARCHES - self.searches}

    def _extract(self, urls: list[str]) -> dict:
        if self.blocked_reason:
            return {"error": f"research tools unavailable ({self.blocked_reason}): stop and write the summary"}
        out, allowed = [], []
        tried = {s.url: s.source_id for s in self.sources}
        for url in dict.fromkeys(urls):
            if url in tried:  # No second credit for a page already retrieved (or failed).
                out.append({"url": url, "source_id": tried[url], "status": "already_extracted"})
            elif reason := check_url(url, self.resolve):
                self.trace.append({"tool": "extract", "url": safe_url(url), "status": "blocked", "reason": reason})
                out.append({"url": safe_url(url), "status": "blocked", "reason": reason})
            elif self.extracts + len(allowed) >= MAX_EXTRACTS or self._over_time():
                out.append({"url": url, "status": "budget_exhausted"})
            else:
                allowed.append(url)
        if allowed:
            self.extracts += len(allowed)
            try:
                response = self.client.extract(allowed, extract_depth="basic", format="text", timeout=30)
            except Exception as error:
                response = {"results": [], "failed_results": [{"url": u, "error": self._failed(error)} for u in allowed]}
            if self.closed:
                return {"error": "research deadline reached"}
            done = set()
            for r in response.get("results", []):
                url, raw = r.get("url"), r.get("raw_content") or ""
                text = redact(raw[:MAX_PAGE_CHARS])
                if url not in allowed or url in done:
                    continue  # Tavily returned a URL that was not asked for: not evidence.
                done.add(url)
                status = RetrievalStatus.OK if text.strip() else RetrievalStatus.FAILED
                sid = self._record(url, status, text, None if text.strip() else "empty page",
                                   truncated=len(raw) > MAX_PAGE_CHARS, raw_text=raw[:MAX_PAGE_CHARS])
                out.append({"url": url, "source_id": sid, "status": status.value, "snippet": text[:SNIPPET_CHARS]})
            errors = {r.get("url"): str(r.get("error"))[:200] for r in response.get("failed_results", [])}
            for url in allowed:
                if url not in done:
                    self._record(url, RetrievalStatus.FAILED, None, errors.get(url, "not retrieved"))
                    out.append({"url": url, "status": "failed"})
        return {"results": out, "extracts_left": MAX_EXTRACTS - self.extracts}

    def _date_from_search(self, url: str, meta: dict) -> None:
        """A page that the site map step retrieved before any search gets the date that a later search gives."""
        published = _date(meta.get("published_date"))
        for i, s in enumerate(self.sources):
            if job_listing(s.url, self.domain):
                continue  # The stored page decides: a search alias (?utm_source=x) must not add the date again.
            if _page_key(s.url) == _page_key(url) and s.published_at is None and published is not None and published <= s.retrieved_at.date():
                self.sources[i] = s.model_copy(update={"published_at": published})

    def _record(self, url: str, status: RetrievalStatus, text: str | None, reason: str | None,
                truncated: bool = False, raw_text: str = "") -> str:
        sid = f"S{len(self.sources) + 1}"
        meta = self._seen.get(url, {})
        ok = status == RetrievalStatus.OK
        retrieved = self.now()
        # ADR-024: P-009, the search date 2024-11-27 of the careers page made 12 open roles stale.
        published = None if job_listing(url, self.domain) else _date(meta.get("published_date"))
        if published is not None and published > retrieved.date():
            published = None  # A future date is not known yet.
        if published is None and ok:  # Before redaction: the phone mask hides an ISO date. Only the date is kept.
            published = page_date(raw_text, retrieved.date())
        self.sources.append(SourceDocument(
            source_id=sid, url=url,
            title=meta.get("title"), source_type=source_type(url, self.domain), publisher=urlsplit(url).hostname,
            retrieved_at=retrieved, published_at=published,
            scope=EntityScope.ENTITY if on_domain(url, self.domain) else EntityScope.UNKNOWN,
            content_sha256=hashlib.sha256(text.encode("utf-8")).hexdigest() if ok else None,
            artifact_ref=None, retrieval_status=status))
        if ok:
            self.contents[sid] = text
        self.trace.append({"tool": "extract", "url": url, "source_id": sid, "status": status.value,
                           "reason": reason, "truncated": truncated, "chars": len(text or "")})
        return sid


_NOT_PAGES = (".txt", ".xml", ".json", ".csv", ".png", ".jpg", ".jpeg", ".svg", ".zip")  # Not a page to read.


def _page_key(url: str) -> tuple[str, str]:
    """The same page: no www, no query, no fragment, no end slash. The path keeps its case (it can be case-sensitive)."""
    parts = urlsplit(url)
    host = (parts.hostname or "").removeprefix("www.")
    return host, parts.path.rstrip("/")


def _other_host(url: str, domain: str) -> str | None:
    """The same URL on www.<domain> or on <domain>. None for another subdomain (jobs.<domain>)."""
    parts = urlsplit(url)
    other = {domain: f"www.{domain}", f"www.{domain}": domain}.get((parts.hostname or "").lower())
    return parts._replace(netloc=other).geturl() if other else None


def _seed_kind(url: str, *kinds: str) -> bool:
    """The path has a segment of one of these SEED_KINDS. No kinds: about, careers, locations or press."""
    segments = urlsplit(url).path.lower().strip("/").split("/")
    return any(seg.startswith(w) for seg in segments for kind in kinds or SEED_KINDS for w in SEED_KINDS[kind])


_MONTHS = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")
_MONTH = (r"(january|february|march|april|may|june|july|august|september|october|november|december"
          r"|jan|feb|mar|apr|jun|jul|aug|sept|sep|oct|nov|dec)\.?")
# ADR-019: a label at the start of a line, then the date: "Published 3 March 2026", "Date posted: 2026-03-03",
# "FOR IMMEDIATE RELEASE 31 March 2026". "Last updated" is a change date, not a publication date.
# A date in a sentence ("the plan, published in 2019") or a numeric d/m date does not match: fail closed.
_PAGE_DATE = re.compile(
    r"^[ \t]*(?:(?:date[ \t]+)?(?:published|posted)(?:[ \t]+(?:on|date))?|(?:for[ \t]+)?immediate[ \t]+release)[ \t]*:?[ \t]*"
    r"(?:(\d{4})-(\d{2})-(\d{2})"
    rf"|(\d{{1,2}})(?:st|nd|rd|th)?[ \t]+{_MONTH},?[ \t]+(\d{{4}})"
    rf"|{_MONTH}[ \t]+(\d{{1,2}})(?:st|nd|rd|th)?,?[ \t]+(\d{{4}}))(?![\w/-])", re.IGNORECASE | re.MULTILINE)
PAGE_DATE_CHARS = 2000  # Near the title only. A date lower on the page can be about another item.


def page_date(text: str, retrieved: date) -> date | None:
    """The page's own publication date from its text, or None. Two different dates, an invalid date or a date
    after the retrieval date give None."""
    found = set()
    for m in _PAGE_DATE.finditer(text[:PAGE_DATE_CHARS]):
        y1, m1, d1, d2, mon2, y2, mon3, d3, y3 = m.groups()
        try:
            found.add(date(int(y1), int(m1), int(d1)) if y1 else
                      date(int(y2), _MONTHS.index(mon2[:3].lower()) + 1, int(d2)) if y2 else
                      date(int(y3), _MONTHS.index(mon3[:3].lower()) + 1, int(d3)))
        except ValueError:
            return None
    return found.pop() if len(found) == 1 and min(found) <= retrieved else None


def _date(value: Any) -> date | None:
    """Tavily gives a publication date for some results. Anything that does not parse is unknown."""
    if not value:
        return None
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00")).date()
    except ValueError:
        pass
    try:  # ADR-020: Tavily search sends RFC 2822, for example "Thu, 09 Jul 2026 00:00:00 GMT".
        return parsedate_to_datetime(str(value)).date()
    except (TypeError, ValueError, IndexError, OverflowError):
        return None
