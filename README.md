# Web Crawler → Neo4j

A multi-threaded Python web crawler that maps site link-graphs into a Neo4j
graph database. Every page, image, and downloadable file becomes a node; every
discovered link becomes a directed edge.

---

## Graph Schema

### Node labels

| Label      | Represents                                      |
|------------|-------------------------------------------------|
| `link`     | HTML pages and generic HTTP resources           |
| `img`      | Images (jpg, png, gif, svg, webp, …)            |
| `document` | Downloadable files (pdf, docx, xlsx, zip, …)   |

### Node properties

| Property       | Description                                  |
|----------------|----------------------------------------------|
| `url`          | Canonical URL (unique key)                   |
| `title`        | `<title>` tag content                        |
| `description`  | `<meta name="description">` or OG equivalent|
| `keywords`     | `<meta name="keywords">`                     |
| `content_type` | HTTP Content-Type (e.g. `text/html`)         |
| `status_code`  | HTTP status (200, 404, …)                    |
| `crawled_at`   | ISO-8601 timestamp (UTC)                     |
| `error`        | Fetch error message, if any                  |

### Relationship

```
(a)-[:LINKS_TO]->(b)
```

One relationship type connects **any** node to **any** other node,
mirroring the actual hyperlink or resource reference on the page.

---

## Quick start

### 1 — Start Neo4j

```bash
docker compose up -d
```

Neo4j Browser is then available at http://localhost:7474
(login: `neo4j` / `password`).

### 2 — Install dependencies

```bash
pip install -r requirements.txt
```

### 3 — Run the crawler

```bash
# Crawl a single site, depth 2, 8 threads (defaults)
python crawler.py https://example.com --depth 2

# Crawl two seeds, stay within their domains, depth 3, 16 threads
python crawler.py https://site-a.com https://site-b.com \
    --depth 3 \
    --same-domain \
    --workers 16

# Connect to a remote Neo4j instance
python crawler.py https://example.com \
    --neo4j-uri bolt://db.example.com:7687 \
    --neo4j-user admin \
    --neo4j-password secret

# Debug mode — see every URL and error
python crawler.py https://example.com --verbose
```

### All options

```
positional:
  URL                    Seed URLs (one or more)

optional:
  -d, --depth N          Max crawl depth (default: 2)
  -w, --workers N        Crawler threads  (default: 8)
  --timeout N            HTTP timeout in seconds (default: 10)
  --delay N              Per-domain politeness delay, seconds (default: 0.5)
  --same-domain          Only follow links within the seed domain(s)
  --no-robots            Ignore robots.txt
  --neo4j-uri URI        Bolt URI (default: bolt://localhost:7687)
  --neo4j-user USER      (default: neo4j)
  --neo4j-password PASS  (default: password)
  -v, --verbose          Debug logging
```

---

## Example Cypher queries

```cypher
// ── All nodes and relationships (small graph) ─────────────────────────────
MATCH p=(a)-[:LINKS_TO]->(b) RETURN p LIMIT 100;

// ── Count nodes by type ───────────────────────────────────────────────────
MATCH (n)
RETURN labels(n)[0] AS type, count(*) AS total
ORDER BY total DESC;

// ── Top 10 most-linked-to pages ───────────────────────────────────────────
MATCH (a)-[:LINKS_TO]->(b)
RETURN b.url AS url, count(a) AS in_degree
ORDER BY in_degree DESC LIMIT 10;

// ── Find all images referenced from a given page ─────────────────────────
MATCH (page:link {url: "https://example.com"})-[:LINKS_TO]->(img:img)
RETURN img.url;

// ── Find broken links (non-2xx responses) ─────────────────────────────────
MATCH (n) WHERE n.status_code IS NOT NULL AND NOT n.status_code STARTS WITH "2"
RETURN n.url, n.status_code ORDER BY n.status_code;

// ── Shortest path between two pages ──────────────────────────────────────
MATCH (a:link {url: "https://example.com"}),
      (b:link {url: "https://example.com/about"})
MATCH p = shortestPath((a)-[:LINKS_TO*]->(b))
RETURN p;

// ── All documents reachable within 3 hops from the seed ──────────────────
MATCH (seed:link {url: "https://example.com"}),
      (doc:document)
MATCH p = (seed)-[:LINKS_TO*1..3]->(doc)
RETURN doc.url, length(p) AS hops ORDER BY hops;

// ── Delete everything (reset) ─────────────────────────────────────────────
MATCH (n) DETACH DELETE n;
```

---

## Architecture notes

- **Thread pool**: a fixed pool of worker threads each pull `CrawlTask`
  objects from a `queue.Queue`. The main thread enqueues seeds and calls
  `queue.join()` to wait for completion.
- **Visited set**: a shared `set[str]` guarded by a `threading.Lock`
  prevents duplicate fetches and crawl loops.
- **robots.txt**: a per-domain `RobotFileParser` cache honours
  `Disallow` rules. Bypass with `--no-robots` if needed.
- **Politeness delay**: per-domain timestamps ensure at most one request
  per `--delay` seconds to any single host, even across threads.
- **Node types**: determined first from URL path extension, then from
  the HTTP `Content-Type` header after the request returns.
- **Redirect handling**: `requests` follows redirects automatically;
  the final URL is stored (and deduped) rather than the original.
- **Neo4j writes**: a single `GraphWriter` instance serialises all
  database operations through a lock. `MERGE` semantics make the
  crawler idempotent — re-runs only update changed properties.
