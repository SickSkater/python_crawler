"""
Web Crawler → Neo4j Graph
Crawls sites up to depth n, storing pages, images, and documents
as nodes with LINKS_TO relationships in Neo4j.
"""

import re
import json
import time
import logging
import hashlib
import argparse
import threading
from queue import Queue, Empty
from urllib.parse import urljoin, urlparse, urldefrag
from dataclasses import dataclass, field
from typing import Optional
from datetime import datetime, timezone

try:
    from curl_cffi import requests  # TLS fingerprint impersonation
    _CURL_CFFI = True
except ImportError:
    import requests                 # fallback — won't bypass Cloudflare
    _CURL_CFFI = False
from bs4 import BeautifulSoup
from neo4j import GraphDatabase

# ── Logging ──────────────────────────────────────────────────────────────────
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(threadName)s - %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger("crawler")

# ── Constants ─────────────────────────────────────────────────────────────────
DOCUMENT_EXTENSIONS = {
    ".pdf", ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx",
    ".odt", ".ods", ".odp", ".zip", ".tar", ".gz", ".rar",
    ".epub", ".mobi", ".csv", ".json", ".xml", ".txt",
}
IMAGE_EXTENSIONS = {
    ".jpg", ".jpeg", ".png", ".gif", ".webp", ".svg",
    ".bmp", ".ico", ".tiff", ".avif",
}
DEFAULT_TIMEOUT  = 10   # seconds per request
DEFAULT_WORKERS  = 8    # crawler threads
DEFAULT_DELAY    = 0.5  # politeness delay (seconds)
MAX_CONTENT_SIZE = 5 * 1024 * 1024  # 5 MB — skip larger bodies

# ── Contact-info regexes ─────────────────────────────────────────────────────
# Email: anything with @ that looks like a real address
_RE_EMAIL = re.compile(
    r'[a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,}',
    re.IGNORECASE,
)

# Phone matching uses a two-step approach:
#   Step 1 — _RE_PHONE_CANDIDATE captures spans that look phone-like:
#            optional '+' (with optional trailing whitespace), then digits
#            optionally separated by spaces/tabs, anchored so a 10-digit
#            run is one candidate (rejected below) not a 9-digit sub-match.
#   Step 2 — _phone_valid() strips whitespace, counts digits, accepts:
#              * exactly  9 digits                 (local format)
#              * '+' followed by exactly 12 digits  (international format)
#
# Accepted:  '+420 555 666 777' → +420555666777
#            '+ 420 555 666 777' → +420555666777
#            '5 55 555555'       → 555555555
# Rejected:  '7894567'           (7 digits)
#            '1234567890'        (10 digits)
_RE_PHONE_CANDIDATE = re.compile(
    # International: '+' (optional space) then exactly 12 digits with optional spaces
    r'(?<!\d)\+[ \t]*\d(?:[ \t]*\d){11}(?!\d)'
    r'|'
    # Local: exactly 9 digits optionally separated by spaces/tabs
    r'(?<!\d)\d(?:[ \t]*\d){8}(?!\d)',
)


def _phone_valid(raw: str) -> str | None:
    """Return normalised phone string if valid, else None.

    The candidate regex already enforces digit count for simple patterns;
    this function strips whitespace to produce the canonical storage form.
    """
    has_plus = raw.lstrip().startswith('+')
    digits   = re.sub(r'\D', '', raw)
    if has_plus and len(digits) == 12:
        return '+' + digits
    if not has_plus and len(digits) == 9:
        return digits
    return None

# ── Data classes ──────────────────────────────────────────────────────────────
@dataclass
class CrawlTask:
    url:   str
    depth: int
    parent_url: Optional[str] = None


@dataclass
class PageResult:
    url:         str
    node_type:   str                  # "link" | "img" | "document"
    status_code: Optional[int]        = None
    title:       Optional[str]        = None
    description: Optional[str]        = None
    keywords:    Optional[str]        = None
    content_type: Optional[str]       = None
    crawled_at:  str                  = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    error:       Optional[str]        = None
    parent_url:  Optional[str]        = None
    outbound_urls: list[str]          = field(default_factory=list)
    emails:        list[str]          = field(default_factory=list)
    phones:        list[str]          = field(default_factory=list)


# ── URL helpers ───────────────────────────────────────────────────────────────
def normalize_url(url: str) -> str:
    """Strip fragment, trailing slash, and lower-case scheme+host."""
    url, _ = urldefrag(url)
    parsed = urlparse(url)
    # lower-case scheme and host; keep path case as-is
    normalized = parsed._replace(
        scheme=parsed.scheme.lower(),
        netloc=parsed.netloc.lower(),
    )
    return normalized.geturl().rstrip("/") or url


def url_node_type(url: str, content_type: str = "") -> str:
    """Determine node type from URL extension or HTTP content-type."""
    path = urlparse(url).path.lower()
    ext  = "." + path.rsplit(".", 1)[-1] if "." in path.split("/")[-1] else ""

    if ext in IMAGE_EXTENSIONS or content_type.startswith("image/"):
        return "img"
    if ext in DOCUMENT_EXTENSIONS or any(
        ct in content_type for ct in ("application/pdf", "application/zip",
                                       "application/msword", "spreadsheet")
    ):
        return "document"
    return "link"


def url_fingerprint(url: str) -> str:
    return hashlib.sha1(url.encode()).hexdigest()[:12]


# ── Neo4j writer ──────────────────────────────────────────────────────────────
class GraphWriter:
    """Thread-safe Neo4j writer; batches upserts for efficiency."""

    _UPSERT_NODE = """
        MERGE (n {url: $url})
        SET n:`%s`,
            n.url          = $url,
            n.title        = $title,
            n.description  = $description,
            n.keywords     = $keywords,
            n.content_type = $content_type,
            n.status_code  = $status_code,
            n.crawled_at   = $crawled_at,
            n.error        = $error,
            n.emails       = $emails,
            n.phones       = $phones
    """

    _UPSERT_REL = """
        MATCH (a {url: $src})
        MATCH (b {url: $dst})
        MERGE (a)-[:LINKS_TO]->(b)
    """

    def __init__(self, uri: str, user: str, password: str):
        self._driver = GraphDatabase.driver(uri, auth=(user, password))
        self._lock   = threading.Lock()
        self._ensure_constraints()

    def _ensure_constraints(self):
        with self._driver.session() as s:
            # Unique URL across all node types
            for label in ("link", "img", "document"):
                try:
                    s.run(
                        f"CREATE CONSTRAINT unique_url_{label} IF NOT EXISTS "
                        f"FOR (n:`{label}`) REQUIRE n.url IS UNIQUE"
                    )
                except Exception:
                    pass  # older Neo4j versions — ignore

    def write_result(self, result: PageResult):
        label = result.node_type
        with self._lock:
            with self._driver.session() as s:
                s.run(
                    self._UPSERT_NODE % label,
                    url          = result.url,
                    title        = result.title,
                    description  = result.description,
                    keywords     = result.keywords,
                    content_type = result.content_type,
                    status_code  = result.status_code,
                    crawled_at   = result.crawled_at,
                    error        = result.error,
                    emails       = result.emails,
                    phones       = result.phones,
                )
                if result.parent_url:
                    try:
                        s.run(self._UPSERT_REL, src=result.parent_url, dst=result.url)
                    except Exception:
                        pass  # parent not yet written — relationship added on retry

    def write_relationship(self, src: str, dst: str):
        with self._lock:
            with self._driver.session() as s:
                try:
                    s.run(self._UPSERT_REL, src=src, dst=dst)
                except Exception as e:
                    log.debug("rel %s -> %s skipped: %s", src, dst, e)

    def url_exists(self, url: str) -> bool:
        """Return True if a node with this URL already exists in the database."""
        with self._lock:
            with self._driver.session() as s:
                result = s.run(
                    "MATCH (n {url: $url}) RETURN n LIMIT 1",
                    url=url,
                )
                return result.single() is not None

    def load_visited_urls(self) -> set[str]:
        """Return the set of all URL strings already stored in the database.

        Called once at crawler startup to pre-populate the in-memory visited
        set, ensuring URLs present from a previous run are never re-fetched.
        """
        with self._lock:
            with self._driver.session() as s:
                result = s.run("MATCH (n) WHERE n.url IS NOT NULL RETURN n.url AS url")
                return {record["url"] for record in result}

    def reset_db(self):
        """Delete every node and relationship, then drop crawler constraints."""
        with self._lock:
            with self._driver.session() as s:
                # Count what we're about to delete so the user can see it.
                result  = s.run("MATCH (n) RETURN count(n) AS nodes")
                n_nodes = result.single()["nodes"]
                result  = s.run("MATCH ()-[r]->() RETURN count(r) AS rels")
                n_rels  = result.single()["rels"]

                s.run("MATCH (n) DETACH DELETE n")

                for label in ("link", "img", "document"):
                    try:
                        s.run(f"DROP CONSTRAINT unique_url_{label} IF EXISTS")
                    except Exception:
                        pass

        log.info(
            "Database reset: deleted %d node(s) and %d relationship(s); "
            "constraints dropped.",
            n_nodes, n_rels,
        )

    def close(self):
        self._driver.close()


# ── HTTP fetcher ──────────────────────────────────────────────────────────────
class Fetcher:
    def __init__(self, timeout: int = DEFAULT_TIMEOUT, delay: float = DEFAULT_DELAY,
                 cookies: Optional[dict[str, str]] = None,
                 cookie_domains: Optional[set[str]] = None):
        self.timeout = timeout
        self.delay   = delay
        self._cookie_header = ""
        self._cookie_domains = {
            domain.lower()
            for domain in (cookie_domains or set())
            if domain
        }
        if _CURL_CFFI:
            # curl_cffi replicates Chrome's exact TLS fingerprint (JA3),
            # which is required for cf_clearance cookies to be accepted.
            self.session = requests.Session(impersonate='chrome124')
            log.debug('Using curl_cffi with Chrome TLS fingerprint')
        else:
            log.warning(
                'curl_cffi not available - falling back to requests. '
                'Cloudflare-protected sites will likely return 403. '
                'Install with: pip install curl_cffi'
            )
            self.session = requests.Session()
        self.session.headers.update({
            # Mimic a real browser so CDN/bot-protection layers don't
            # immediately challenge or block the crawler.
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/124.0.0.0 Safari/537.36"
            ),
            "Accept": (
                "text/html,application/xhtml+xml,application/xml;"
                "q=0.9,image/avif,image/webp,*/*;q=0.8"
            ),
            "Accept-Language": "en-US,en;q=0.9",
            "Accept-Encoding": "gzip, deflate, br",
            "DNT": "1",
            "Upgrade-Insecure-Requests": "1",
            "Sec-Fetch-Dest": "document",
            "Sec-Fetch-Mode": "navigate",
            "Sec-Fetch-Site": "none",
            "Sec-Fetch-User": "?1",
        })
        if cookies:
            # The JSON format used by --cookies-file does not include domain
            # metadata, so keep cookies scoped to the seed host(s). Otherwise
            # a crawl that leaves the target domain could leak session cookies
            # to unrelated sites.
            self._cookie_header = "; ".join(f"{k}={v}" for k, v in cookies.items())
            log.debug(
                "Loaded %d cookie(s) for seed domain(s) %s: %s",
                len(cookies),
                ", ".join(sorted(self._cookie_domains)) or "(none)",
                ", ".join(cookies.keys()),
            )
        self._domain_last: dict[str, float] = {}
        self._domain_lock  = threading.Lock()

    def _polite_delay(self, url: str):
        domain = urlparse(url).netloc
        with self._domain_lock:
            last = self._domain_last.get(domain, 0.0)
            wait = self.delay - (time.time() - last)
            if wait > 0:
                time.sleep(wait)
            self._domain_last[domain] = time.time()

    def _cookie_headers_for(self, url: str) -> Optional[dict[str, str]]:
        if not self._cookie_header:
            return None
        host = (urlparse(url).hostname or "").lower()
        if any(host == domain or host.endswith("." + domain) for domain in self._cookie_domains):
            return {"Cookie": self._cookie_header}
        log.debug("Cookie header withheld for non-seed domain: %s", host)
        return None

    def fetch(self, url: str) -> PageResult:
        self._polite_delay(url)
        result = PageResult(url=url, node_type="link")
        try:
            resp = self.session.get(
                url,
                timeout=self.timeout,
                stream=True,
                allow_redirects=True,
                headers=self._cookie_headers_for(url),
            )
            result.status_code = resp.status_code
            ct = resp.headers.get("Content-Type", "")
            result.content_type = ct.split(";")[0].strip()
            result.node_type    = url_node_type(resp.url, result.content_type)
            result.url          = normalize_url(resp.url)  # follow redirects

            # Non-2xx: record the status but don't try to parse the body
            # (error pages / bot-challenge pages contain no useful links).
            if not (200 <= result.status_code < 300):
                log.warning("HTTP %s for %s - skipping link extraction",
                            result.status_code, result.url)
                return result

            # Only parse HTML; skip large / binary responses
            if (
                result.node_type == "link"
                and "html" in ct
                and int(resp.headers.get("Content-Length", 0) or 0) < MAX_CONTENT_SIZE
            ):
                body = b""
                for chunk in resp.iter_content(chunk_size=65536):
                    body += chunk
                    if len(body) > MAX_CONTENT_SIZE:
                        break
                result.outbound_urls = self._extract_links(resp.url, body)
                result.title, result.description, result.keywords = self._extract_meta(body)
                result.emails, result.phones = self._extract_contacts(body)

                # Warn if the page looks like a bot-protection challenge
                # (real content was blocked even though status was 2xx).
                if result.title and any(
                    phrase in result.title.lower()
                    for phrase in ("just a moment", "are you human", "ddos protection",
                                   "checking your browser", "please wait", "access denied")
                ):
                    log.warning(
                        "Bot-protection challenge page detected at %s "
                        "(title: %r) - links extracted may be empty. "
                        "Consider adding cookies/session tokens or using "
                        "a headless browser for this domain.",
                        result.url, result.title,
                    )

        except requests.exceptions.RequestException as exc:
            result.error = str(exc)[:200]
            log.debug("fetch error %s: %s", url, exc)
        return result

    @staticmethod
    def _extract_meta(html: bytes) -> tuple[Optional[str], Optional[str], Optional[str]]:
        try:
            soup  = BeautifulSoup(html, "lxml")
            title = soup.title.string.strip() if soup.title and soup.title.string else None

            def meta(name_or_prop: str) -> Optional[str]:
                tag = soup.find("meta", attrs={"name": name_or_prop}) or \
                      soup.find("meta", attrs={"property": name_or_prop})
                return (tag.get("content") or "").strip() or None if tag else None

            desc = meta("description") or meta("og:description") or meta("twitter:description")
            kw   = meta("keywords")
            return title, desc, kw
        except Exception:
            return None, None, None

    @staticmethod
    def _extract_links(base_url: str, html: bytes) -> list[str]:
        urls: list[str] = []
        try:
            soup = BeautifulSoup(html, "lxml")
            for tag in soup.find_all(True):
                for attr in ("href", "src", "data-src", "action"):
                    raw = tag.get(attr)
                    if not raw or not isinstance(raw, str):
                        continue
                    raw = raw.strip()
                    if raw.startswith(("javascript:", "mailto:", "tel:", "#", "data:")):
                        continue
                    full = urljoin(base_url, raw)
                    parsed = urlparse(full)
                    if parsed.scheme in ("http", "https"):
                        urls.append(normalize_url(full))
        except Exception:
            pass
        return urls

    @staticmethod
    def _extract_contacts(html: bytes) -> tuple[list[str], list[str]]:
        """Return (emails, phones) found in the page text and href/mailto attrs."""
        try:
            soup = BeautifulSoup(html, "lxml")

            # Build the text corpus for scanning:
            # - Raw decoded HTML: preserves '+' signs that BeautifulSoup can
            #   mangle into private-use Unicode when it misreads the encoding.
            # - mailto: href values extracted cleanly.
            # Each source is scanned independently so span-based dedup works
            # correctly (mixing sources would put the same number at different
            # offsets and break the sub-span check).
            raw_html_text = html.decode("utf-8", errors="replace")
            mailto_texts: list[str] = []
            for tag in soup.find_all(href=True):
                href = tag["href"]
                if href.startswith("mailto:"):
                    mailto_texts.append(href[7:].split("?")[0])

            # Emails: scan all sources merged (order doesn't matter for emails)
            all_text = " ".join([raw_html_text] + mailto_texts)
            emails = sorted(set(m.lower() for m in _RE_EMAIL.findall(all_text)))

            # Phones: scan each source independently, merge normalised results.
            # Within each source, discard local (9-digit) matches whose span
            # falls entirely inside an international (+12-digit) match span —
            # e.g. '+420 555 666 777' yields both an intl match and a local
            # match for '555 666 777'; the local one is dropped.
            def _phones_from_text(t: str) -> set[str]:
                raw: list[tuple[int, int, str]] = []
                for m in _RE_PHONE_CANDIDATE.finditer(t):
                    normed = _phone_valid(m.group())
                    if normed is not None:
                        raw.append((m.start(), m.end(), normed))
                intl = [(s, e) for s, e, v in raw if v.startswith('+')]
                return {
                    v for s, e, v in raw
                    if v.startswith('+') or
                       not any(s >= is_ and e <= ie for is_, ie in intl)
                }

            found_phones: set[str] = set()
            for source in [raw_html_text] + mailto_texts:
                found_phones |= _phones_from_text(source)
            phones = sorted(found_phones)
            return emails, phones
        except Exception:
            return [], []


# ── Crawler orchestrator ──────────────────────────────────────────────────────
class Crawler:
    def __init__(
        self,
        seeds: list[str],
        max_depth: int,
        neo4j_uri: str,
        neo4j_user: str,
        neo4j_password: str,
        workers: int         = DEFAULT_WORKERS,
        timeout: int         = DEFAULT_TIMEOUT,
        delay: float         = DEFAULT_DELAY,
        same_domain: bool    = False,
        cookies: Optional[dict[str, str]] = None,
        url_filters: list[str] = [],
        url_deny:    list[str] = [],
        flat_list:   bool      = False,
    ):
        self.seeds          = [normalize_url(s) for s in seeds]
        self.max_depth      = max_depth
        # flat_list=True: every seed is fetched exactly once, no recursion.
        self.flat_list      = flat_list
        self.workers        = workers
        self.same_domain    = same_domain
        # Allow list: child URL must contain ALL of these (case-insensitive).
        self.url_filters    = [f.lower() for f in url_filters]
        # Deny list: child URL must contain NONE of these. Deny has priority.
        self.url_deny       = [f.lower() for f in url_deny]

        self._seed_domains  = {urlparse(s).netloc for s in self.seeds}
        self._seed_cookie_domains = {
            parsed.hostname.lower()
            for parsed in (urlparse(s) for s in self.seeds)
            if parsed.hostname
        }
        self._visited: set[str]    = set()
        self._visited_lock         = threading.Lock()
        self._queue: Queue         = Queue()
        self._fetcher              = Fetcher(
            timeout=timeout,
            delay=delay,
            cookies=cookies,
            cookie_domains=self._seed_cookie_domains,
        )
        self._graph                = GraphWriter(neo4j_uri, neo4j_user, neo4j_password)
        self._stats                = {"crawled": 0, "errors": 0, "skipped": 0}
        self._stats_lock           = threading.Lock()
        self._stop                 = threading.Event()  # set to request shutdown

    # ── public entry point ────────────────────────────────────────────────────
    def run(self):
        if self.flat_list:
            log.info(
                "Flat-list mode - fetching %d URL(s) exactly once, no link "
                "following. Workers: %d",
                len(self.seeds), self.workers,
            )
        else:
            log.info("Starting crawl - seeds: %s, depth: %d, workers: %d",
                     self.seeds, self.max_depth, self.workers)
        log.info("Press Ctrl+C to stop gracefully.")

        # Pre-populate the visited set from Neo4j so URLs stored in a
        # previous run are never re-fetched — only new relationships to
        # them are written.
        existing = self._graph.load_visited_urls()
        if existing:
            log.info(
                "Resuming - %d URL(s) already in database will be skipped "
                "(only new relationships will be recorded).",
                len(existing),
            )
        with self._visited_lock:
            self._visited.update(existing)

        for seed in self.seeds:
            self._enqueue(CrawlTask(url=seed, depth=0))

        threads = [
            threading.Thread(target=self._worker, name=f"Worker-{i+1}", daemon=True)
            for i in range(self.workers)
        ]
        for t in threads:
            t.start()

        # Wait for completion or Ctrl+C.  We poll instead of blocking on
        # queue.join() so KeyboardInterrupt is delivered promptly on all
        # platforms (on Windows queue.join() swallows SIGINT).
        try:
            while not self._stop.is_set():
                # unfinished_tasks is an implementation detail but stable
                # across CPython 3.x; avoids a busy-wait.
                if self._queue.unfinished_tasks == 0:
                    break
                self._stop.wait(timeout=0.25)
        except KeyboardInterrupt:
            pass  # handled below

        if self._stop.is_set():
            log.warning(
                "Shutdown requested - waiting for in-flight requests to finish "
                "(%d task(s) still queued will be discarded)...",
                self._queue.qsize(),
            )
            # Drain the queue so workers don't pick up new tasks.
            try:
                while True:
                    self._queue.get_nowait()
                    self._queue.task_done()
            except Exception:
                pass

        # Send poison pills and join.
        for t in threads:
            self._queue.put(None)
        for t in threads:
            t.join(timeout=DEFAULT_TIMEOUT + 2)

        self._graph.close()
        log.info(
            "Crawl finished - crawled: %d, errors: %d, skipped: %d",
            self._stats["crawled"], self._stats["errors"], self._stats["skipped"],
        )

    def stop(self):
        """Signal the crawler to stop after current in-flight requests finish."""
        self._stop.set()

    # ── internal helpers ──────────────────────────────────────────────────────
    def _enqueue(self, task: CrawlTask):
        url = normalize_url(task.url)
        with self._visited_lock:
            if url in self._visited:
                return
            self._visited.add(url)
        self._queue.put(task)

    def _worker(self):
        while not self._stop.is_set():
            try:
                task = self._queue.get(timeout=0.5)
            except Empty:
                continue

            if task is None:          # poison pill
                self._queue.task_done()
                break

            self._process(task)
            self._queue.task_done()

    def _process(self, task: CrawlTask):
        url = task.url

        log.info("[depth %d] %s", task.depth, url)
        result = self._fetcher.fetch(url)
        result.parent_url = task.parent_url

        # Update URL after redirect resolution
        if result.url != url:
            with self._visited_lock:
                self._visited.add(result.url)

        # Write to Neo4j
        self._graph.write_result(result)

        with self._stats_lock:
            if result.error:
                self._stats["errors"] += 1
            else:
                self._stats["crawled"] += 1

        # Recurse only from HTML pages within depth budget.
        # In flat-list mode recursion is always disabled.
        if self.flat_list or result.node_type != "link" or task.depth >= self.max_depth:
            return

        for child_url in result.outbound_urls:
            # Domain filter
            if self.same_domain:
                if urlparse(child_url).netloc not in self._seed_domains:
                    continue

            # URL filters — seeds always bypass so depth-0 is never blocked.
            if child_url not in self.seeds:
                child_lower = child_url.lower()
                # Deny is checked first (higher priority than allow).
                if self.url_deny and any(f in child_lower for f in self.url_deny):
                    log.debug("deny skip: %s", child_url)
                    continue
                # Allow: URL must contain every required substring.
                if self.url_filters and not all(f in child_lower for f in self.url_filters):
                    log.debug("allow skip: %s", child_url)
                    continue

            child_task = CrawlTask(
                url        = child_url,
                depth      = task.depth + 1,
                parent_url = result.url,
            )

            # If already visited, just record the relationship
            with self._visited_lock:
                already = child_url in self._visited

            if already:
                self._graph.write_relationship(result.url, child_url)
            else:
                self._enqueue(child_task)


# ── CLI ───────────────────────────────────────────────────────────────────────
def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description="Web crawler that stores site adjacency in a Neo4j graph database.",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    p.add_argument(
        "seeds",
        nargs="*",
        metavar="URL",
        help=(
            "Seed URL(s) to crawl. Not required when --url-list is used. "
            "When combined with --url-list the seed URLs are added to the list."
        ),
    )
    p.add_argument(
        "--url-list",
        metavar="PATH",
        default="",
        help=(
            "Path to a plain-text file with one URL per line. "
            "Every URL in the file is fetched exactly once - no link "
            "following, no depth traversal. Blank lines and lines starting "
            "with '#' are ignored. Useful for targeted extraction of "
            "emails and phone numbers from a known list of pages."
        ),
    )
    p.add_argument(
        "-d", "--depth",
        type=int,
        default=2,
        metavar="N",
        help="Maximum crawl depth (0 = seed pages only).",
    )
    p.add_argument(
        "--neo4j-uri",
        default="bolt://localhost:7687",
        help="Neo4j Bolt URI.",
    )
    p.add_argument(
        "--neo4j-user",
        default="neo4j",
        help="Neo4j username.",
    )
    p.add_argument(
        "--neo4j-password",
        default="password",
        help="Neo4j password.",
    )
    p.add_argument(
        "-w", "--workers",
        type=int,
        default=DEFAULT_WORKERS,
        help="Number of concurrent crawler threads.",
    )
    p.add_argument(
        "--timeout",
        type=int,
        default=DEFAULT_TIMEOUT,
        help="HTTP request timeout in seconds.",
    )
    p.add_argument(
        "--delay",
        type=float,
        default=DEFAULT_DELAY,
        help="Politeness delay per domain in seconds.",
    )
    p.add_argument(
        "--same-domain",
        action="store_true",
        help="Only follow links within the seed domain(s).",
    )
    p.add_argument(
        "--url-filter",
        metavar="SUBSTRING",
        nargs="+",
        default=[],
        dest="url_filters",
        help=(
            "Only follow links whose URL contains every given substring "
            "(case-insensitive). Multiple substrings are ANDed together. "
            "Seed URLs always bypass the filter. "
            "Example: --url-filter /user/  "
            "         --url-filter /user/ profile"
        ),
    )
    p.add_argument(
        "--url-deny",
        metavar="SUBSTRING",
        nargs="+",
        default=[],
        dest="url_deny",
        help=(
            "Skip any link whose URL contains any of the given substrings "
            "(case-insensitive). Deny is evaluated before allow, so a URL "
            "matching both --url-filter and --url-deny is always skipped. "
            "Seed URLs bypass both filters. "
            "Example: --url-deny /logout/ /admin/"
        ),
    )
    p.add_argument(
        "--cookies-file",
        metavar="PATH",
        default="",
        help=(
            "Path to a JSON file containing cookies in Firefox export format: "
            "Expected structure: {\"name\": \"value\", \"name2\": \"value2\", ...}. "
            "In Firefox: DevTools (F12) -> Storage -> Cookies -> "
            "right-click the domain -> Copy All as JSON."
        ),
    )
    p.add_argument(
        "--reset-db",
        action="store_true",
        help=(
            "Delete ALL nodes, relationships, and crawler constraints from the "
            "Neo4j database before starting, then exit without crawling. "
            "Asks for confirmation unless --yes is also passed."
        ),
    )
    p.add_argument(
        "--yes",
        action="store_true",
        help="Skip the confirmation prompt for --reset-db.",
    )
    p.add_argument(
        "-v", "--verbose",
        action="store_true",
        help="Enable debug logging.",
    )
    return p


def main():
    args = build_parser().parse_args()
    if args.verbose:
        logging.getLogger().setLevel(logging.DEBUG)

    # ── Load cookies from JSON file ───────────────────────────────────────────
    cookies: dict[str, str] = {}

    if args.cookies_file:
        try:
            with open(args.cookies_file) as fh:
                data = json.load(fh)
            if not isinstance(data, dict):
                raise ValueError(f"Expected a JSON object, got {type(data).__name__}")
            cookies = {str(k): str(v) for k, v in data.items()}
            log.info("Loaded %d cookie(s) from %s: %s",
                     len(cookies), args.cookies_file, ", ".join(cookies.keys()))
        except (OSError, json.JSONDecodeError, ValueError) as exc:
            log.error("Failed to load cookies from %r: %s", args.cookies_file, exc)
            raise SystemExit(1)

    # ── Optional database reset ───────────────────────────────────────────────
    if args.reset_db:
        if not args.yes:
            answer = input(
                "WARNING: This will permanently delete ALL nodes and "
                "relationships in the Neo4j database.\n"
                "Type 'yes' to confirm: "
            ).strip().lower()
            if answer != "yes":
                print("Aborted.")
                raise SystemExit(0)
        graph = GraphWriter(args.neo4j_uri, args.neo4j_user, args.neo4j_password)
        graph.reset_db()
        graph.close()
        raise SystemExit(0)

    # ── Load URL list file ────────────────────────────────────────────────────
    flat_list = False
    if args.url_list:
        try:
            with open(args.url_list) as fh:
                file_urls = [
                    normalize_url(line.strip())
                    for line in fh
                    if line.strip() and not line.strip().startswith("#")
                ]
        except OSError as exc:
            log.error("Cannot read URL list %r: %s", args.url_list, exc)
            raise SystemExit(1)
        if not file_urls:
            log.error("URL list file %r is empty or contains only comments.", args.url_list)
            raise SystemExit(1)
        # Merge with any seeds given on the CLI, deduplicated.
        seen: set[str] = set()
        merged: list[str] = []
        for u in file_urls + [normalize_url(s) for s in args.seeds]:
            if u not in seen:
                seen.add(u)
                merged.append(u)
        args.seeds = merged
        flat_list  = True
        log.info("Flat-list mode: loaded %d URL(s) from %s", len(args.seeds), args.url_list)
    elif not args.seeds:
        log.error("Provide at least one seed URL or use --url-list.")
        raise SystemExit(1)

    # ── Start crawl ───────────────────────────────────────────────────────────
    if args.url_filters:
        log.info("URL allow filter(s) active - following only links containing: %s",
                 ", ".join(repr(f) for f in args.url_filters))
    if args.url_deny:
        log.info("URL deny filter(s) active - skipping links containing: %s",
                 ", ".join(repr(f) for f in args.url_deny))

    crawler = Crawler(
        seeds           = args.seeds,
        max_depth       = args.depth,
        neo4j_uri       = args.neo4j_uri,
        neo4j_user      = args.neo4j_user,
        neo4j_password  = args.neo4j_password,
        workers         = args.workers,
        timeout         = args.timeout,
        delay           = args.delay,
        same_domain     = args.same_domain,
        cookies         = cookies,
        url_filters     = args.url_filters,
        url_deny        = args.url_deny,
        flat_list       = flat_list,
    )

    import signal

    def _signal_handler(sig, frame):
        log.warning("Ctrl+C received - stopping after current requests finish...")
        crawler.stop()

    signal.signal(signal.SIGINT, _signal_handler)
    if hasattr(signal, "SIGTERM"):
        signal.signal(signal.SIGTERM, _signal_handler)

    crawler.run()


if __name__ == "__main__":
    main()
