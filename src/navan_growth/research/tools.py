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
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from typing import Any
from urllib.parse import unquote, urlsplit, urlunsplit

from navan_growth.domain.enums import EntityScope, RetrievalStatus, SourceType
from navan_growth.domain.schemas import SourceDocument

# ADR-013: the budget that the research needs. The site map step uses up to MAX_SEED_PAGES of MAX_EXTRACTS.
MAX_SEARCHES = 10
MAX_EXTRACTS = 14  # Counted in URLs, not in calls.
MAX_SEED_PAGES = 5  # The home page and one page of each SEED_KINDS kind.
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
    if any(k in host or k in path for k in ("careers", "jobs", "greenhouse.io", "lever.co", "ashbyhq", "workable")):
        return SourceType.JOB_POSTING
    if on_domain(url, domain):
        return SourceType.PRESS_RELEASE if any(k in path for k in ("/press", "/news")) else SourceType.OFFICIAL_SITE
    return SourceType.OTHER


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
            return self._extract(picks[:MAX_SEED_PAGES]).get("results", [])

    def fill(self) -> list[dict]:
        """After the agent (ADR-015): extract the search results that nobody extracted, up to the remaining extract
        budget. Official pages first, then one LinkedIn company page, then job boards. Other sites are left out."""
        with self._lock:
            if self.blocked_reason or self._over_time():
                return []
            tried = {s.url for s in self.sources}
            has_linkedin = any(s.source_type == SourceType.COMPANY_PAGE for s in self.sources)
            ranked: list[tuple[int, str]] = []
            for url in self._seen:  # Search order: the best result of each query first.
                kind = source_type(url, self.domain)
                if url in tried:
                    continue
                if on_domain(url, self.domain):
                    ranked.append((0, url))
                elif kind == SourceType.COMPANY_PAGE and not has_linkedin:
                    ranked.append((1, url))
                    has_linkedin = True  # One only: a search can also give the page of a company with a similar name.
                elif kind == SourceType.JOB_POSTING:
                    ranked.append((2, url))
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
            response = self.client.search(query, search_depth="basic", max_results=5, timeout=20, **options)
        except Exception as error:
            name = self._failed(error)
            self.trace.append({"tool": "search", "query": query, "status": "failed", "error": name})
            return {"error": f"search failed: {name}"}
        if self.closed:
            return {"error": "research deadline reached"}
        results = []
        for r in response.get("results", []):
            url = r.get("url", "")
            if reason := check_url(url, self.resolve):
                self.trace.append({"tool": "search_result", "url": safe_url(url), "status": "blocked", "reason": reason})
                continue
            self._seen[url] = r
            self._date_from_search(url, r)
            results.append({"url": url, "title": r.get("title"), "snippet": redact(r.get("content") or "")[:SNIPPET_CHARS]})
        self.trace.append({"tool": "search", "query": query, "status": "ok", "urls": [r["url"] for r in results]})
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
                                   truncated=len(raw) > MAX_PAGE_CHARS)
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
            if s.url == url and s.published_at is None and published is not None and published <= s.retrieved_at.date():
                self.sources[i] = s.model_copy(update={"published_at": published})

    def _record(self, url: str, status: RetrievalStatus, text: str | None, reason: str | None,
                truncated: bool = False) -> str:
        sid = f"S{len(self.sources) + 1}"
        meta = self._seen.get(url, {})
        ok = status == RetrievalStatus.OK
        retrieved = self.now()
        published = _date(meta.get("published_date"))
        if published is not None and published > retrieved.date():
            published = None  # A future date is not known yet.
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


def _date(value: Any) -> date | None:
    """Tavily gives a publication date for some results. Anything that does not parse is unknown."""
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00")).date() if value else None
    except ValueError:
        return None
