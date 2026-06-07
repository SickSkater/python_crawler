# Graph Databases for OSINT and Passive Reconnaissance
### A Hands-On Lab with Neo4j

---

## Section 1 — Why a Graph Database?

### The problem with traditional databases

When you're doing recon on a target, the data you collect is not a table. It's a web — pages link to pages, emails belong to users, users appear on multiple pages, phone numbers cluster around specific profiles. A relational database forces you to flatten that structure into rows and joins. The more complex the relationship, the uglier the query.

A **graph database** stores data the way it actually is: nodes connected by edges. No joins. No foreign keys. Just *"this thing is connected to that thing, and here's why."*

### Alternatives to Neo4j

| Tool | Type | Good for | Drawback |
|---|---|---|---|
| **Neo4j** | Native graph DB | Complex relationship queries, visualization | Heavier setup |
| **ArangoDB** | Multi-model (graph + document) | Flexibility | Less mature graph query language |
| **Amazon Neptune** | Managed cloud graph DB | AWS-integrated production workloads | Costly, no local option |
| **TigerGraph** | Enterprise graph DB | Massive-scale analytics | Overkill for most tasks, expensive |
| **SQLite + recursive CTEs** | Relational with graph hacks | Quick and dirty traversal | Painful for anything complex |
| **NetworkX (Python)** | In-memory graph library | Analysis and scripting | Not a database, no persistence |

Neo4j wins for this use case because it runs locally, has a built-in browser with graph visualization, and its query language (Cypher) is readable enough to teach in an afternoon.

### Similar commercial tools — and why we're building our own

**Maltego** is the industry standard for OSINT graph analysis. It can automatically crawl websites, correlate email addresses, map social networks, and visualize the result as an interactive graph. A commercial license costs around **$5,000 per year**. It is the tool professional pentesters and threat intelligence analysts use every day.

**SpiderFoot** is an open-source alternative that automates OSINT collection across dozens of data sources. **Recon-ng** is a modular recon framework similar in spirit to Metasploit but for passive reconnaissance. **theHarvester** specializes specifically in harvesting emails and hostnames.

What all of these tools have in common: they collect data and present it in a graph so you can see relationships a spreadsheet would hide.

We are building a targeted, lightweight version of the same thing — a web crawler that feeds directly into Neo4j, so you can run the same kinds of relationship queries these commercial tools run, without spending $5,000 or depending on third-party APIs.

### Why this approach fits our use case

- **Passive reconnaissance only** — we only read publicly available pages. No exploits, no scanners, no active probing. Legally clean.
- **Graph structure matches the data** — the web is literally a graph. Pages link to pages. Storing it in a graph database is the natural representation.
- **Relationship queries become trivial** — finding all pages two hops from a known email address is one line of Cypher. In SQL it is a recursive CTE that nobody wants to write.
- **Local and offline** — no API keys, no rate limits imposed by a vendor, no data leaving your machine.

---

## Section 2 — What You Can Actually Do With This

The crawler stores every page it visits as a node, with extracted metadata including all email addresses and phone numbers found on the page. Every link between pages becomes an edge. This simple structure enables a surprising range of reconnaissance scenarios.

### Contact harvesting at scale

The most immediate use: **automatically extract every email address and phone number from an entire website in minutes.** A manual review of a 500-page site would take days. The crawler does it while you have coffee. The results land in Neo4j where you can query, filter, and pivot on them instantly.

**Example:** crawl a company's public website, then query for all email domains. If `@company.cz` appears on 40 pages but `@gmail.com` appears on 3 of them, those Gmail addresses belong to people who broke the corporate email policy — potentially careless users, contractors, or shadow IT.

### Staff identification and organizational mapping

Email addresses follow patterns: `firstname.lastname@company.cz`, `f.lastname@company.cz`, `firstname@department.company.cz`. Once you have a corpus of real addresses from a target organization, you can **reverse-engineer the naming convention** and generate a list of probable addresses for any employee — even ones who never posted their email publicly.

Phone numbers on public profiles often belong to mobile phones, which are registered to individuals. A single phone number appearing on multiple pages across different contexts is a strong signal that you've found a significant person in the organization.

### Hidden page discovery

The graph structure reveals pages that exist but are not linked from the main navigation — **orphaned pages**. These are often:

- Old admin interfaces that were forgotten rather than deleted
- Staging or test environments accidentally left public
- API documentation meant for internal use
- Former employee profiles that were de-listed but not removed

A query for nodes with no incoming edges, at a depth reachable from the seed, surfaces all of them instantly.

### Relationship pivoting

This is where graph databases genuinely beat every other approach. **Given a known email address, find every page it appears on. From those pages, find every other email address that co-occurs. From those addresses, find the pages they appear on.** This is a two-hop traversal that takes one Cypher query and produces a map of who is connected to whom, through which pages.

In a corporate context: you find one employee's personal Gmail on the company forum. That Gmail appears alongside five other addresses on the same thread. Three of those addresses appear together on a different page. You've just mapped a team without ever logging in or triggering a single alert.

### Temporal attack surface analysis

Every node is timestamped when it was crawled. Run the crawler weekly against the same target. **New nodes that appear between runs represent new pages** — product launches, job postings, new employee profiles, newly exposed API endpoints. Changes in existing nodes (new emails, new phone numbers) represent updated content. Automated diffing of the graph across time is a lightweight continuous monitoring setup.

### Cross-site correlation

Run the crawler against multiple related targets — a company's main site, their careers page, their LinkedIn company page (public portions), their GitHub organization page. The same email address appearing across multiple sites, or the same phone number format appearing on unrelated domains, **links those identities together** even when the person didn't intend them to be connected.

---

## Section 3 — The Tool

### Source code

> **GitHub:** `[PLACEHOLDER — INSERT REPOSITORY URL HERE]`

Clone the repository and install dependencies:

```bash
git clone [REPOSITORY URL]
cd [REPOSITORY NAME]
pip install -r requirements.txt
```

Requirements: Python 3.10+, a running Neo4j instance (local Docker or installed), and `curl-cffi` for Cloudflare-bypass TLS fingerprinting.

Start Neo4j locally with Docker:

```bash
docker compose up -d
```

Neo4j Browser is then available at `http://localhost:7474` (default login: `neo4j` / `password`).

### How to run it

```bash
python3 crawler.py [OPTIONS] [URL ...]
```

Basic example — crawl a site two levels deep:

```bash
python3 crawler.py https://www.example.com --depth 2
```

With cookies (required for sites behind Cloudflare or login):

```bash
python3 crawler.py https://www.example.com --depth 2 --cookies-file cookie.json
```

Targeted extraction from a known list of URLs (no link following):

```bash
python3 crawler.py --url-list suspicious_profiles.txt --cookies-file cookie.json
```

### All arguments

| Argument | Default | Description |
|---|---|---|
| `URL [URL ...]` | — | One or more seed URLs. Not required when `--url-list` is used. |
| `-d N`, `--depth N` | `2` | Maximum crawl depth. `0` fetches seed pages only. |
| `-w N`, `--workers N` | `8` | Number of parallel crawler threads. |
| `--timeout N` | `10` | HTTP request timeout in seconds. |
| `--delay N` | `0.5` | Per-domain politeness delay in seconds between requests. |
| `--same-domain` | off | Only follow links within the seed domain(s). |
| `--url-filter SUBSTRING [...]` | — | Only follow links whose URL contains **all** given substrings. |
| `--url-deny SUBSTRING [...]` | — | Skip any link whose URL contains **any** given substring. Deny takes priority over allow. |
| `--url-list PATH` | — | Path to a plain-text file with one URL per line. Fetches each URL exactly once — no link following, no depth traversal. |
| `--cookies-file PATH` | — | Path to a JSON file with cookies exported from Firefox (`{"name": "value", ...}`). |
| `--neo4j-uri URI` | `bolt://localhost:7687` | Neo4j Bolt connection URI. |
| `--neo4j-user USER` | `neo4j` | Neo4j username. |
| `--neo4j-password PASS` | `password` | Neo4j password. |
| `--reset-db` | off | Delete all nodes and relationships before crawling. Add `--yes` to skip confirmation. |
| `-v`, `--verbose` | off | Enable debug logging. |

### What gets stored in Neo4j

Every crawled URL becomes a node with one of three labels:

- **`link`** — an HTML page
- **`img`** — an image resource
- **`document`** — a downloadable file (PDF, DOCX, ZIP, etc.)

Every hyperlink or resource reference found on a page becomes a `LINKS_TO` relationship between nodes.

Node properties:

| Property | Description |
|---|---|
| `url` | Canonical URL (unique identifier, fragment stripped) |
| `title` | Page `<title>` tag content |
| `description` | Meta description or Open Graph description |
| `keywords` | Meta keywords |
| `content_type` | HTTP Content-Type |
| `status_code` | HTTP response status code |
| `crawled_at` | ISO-8601 timestamp |
| `emails` | Array of all email addresses found on the page |
| `phones` | Array of all phone numbers found on the page (9-digit local or +12-digit international) |
| `error` | Fetch error message if the request failed |

---

## Section 4 — Tasks

> **Before you start:** Open Neo4j Browser at `http://localhost:7474` and log in. The instructor has already run the crawler against the target site. You are working with a read-only local database — you are not sending any requests to the target, and you are not doing anything illegal.
>
> **How to run a query:** Type or paste it into the input bar at the top of Neo4j Browser and press `Ctrl+Enter` (or click the play button).
>
> **Cypher basics you need to know:**
> - `MATCH` finds things in the database
> - `WHERE` filters results
> - `RETURN` decides what you see
> - `n.emails` is the emails array stored on node `n`
> - `size(n.emails)` is how many emails are in that array
> - `UNWIND` expands an array into individual rows — like a for-each loop

---

### Task 1 — Who can harvest the most personal information?

**Goal:** Find the total number of unique emails and phone numbers you can collect from the entire crawled dataset. Compare your number with other students. Whoever finds the most wins.

**Hint:** You need to count distinct values across all nodes. The emails and phones are stored as arrays on each node, so you need to "unwind" them first to count individuals.

Start by just seeing what's there:

```cypher
MATCH (n)
WHERE size(n.emails) > 0 OR size(n.phones) > 0
RETURN n.url, n.emails, n.phones
LIMIT 20
```

Then try to count totals. You'll need `UNWIND` to expand the arrays, and `count(DISTINCT ...)` to avoid counting duplicates. Think about how you would count all unique emails across all nodes.

> **Tip:** `UNWIND n.emails AS email` turns the array `["a@b.com", "c@d.com"]` into two separate rows, each with one email address.

---

### Task 2 — Find the three pages leaking the most contact information

**Goal:** Rank pages by how much contact information they expose. The "leakiest" page is the one with the highest combined count of emails and phones.

**Hint:** You want to compute `size(n.emails) + size(n.phones)` for each node, then sort by that number in descending order and take the top 3.

Useful keywords: `ORDER BY`, `DESC`, `LIMIT`

Start by thinking about what you want each row to contain: the URL, the email count, the phone count, and the total. Then sort.

> **Tip:** In Cypher, you can sort by a computed value. If you name it in your `RETURN` clause, you can reference that name in `ORDER BY`.

---

### Task 3 — Are any email domains repeated across multiple pages?

**Goal:** Find email domains (the part after `@`) that appear on more than one page. A domain like `@company.cz` showing up on many pages suggests employees are posting work contact details publicly. A `@gmail.com` appearing on a company site is interesting for different reasons.

**Hint:** You need to:
1. Get every email from every node (`UNWIND`)
2. Split each email on `@` to get the domain (`split(email, '@')[1]`)
3. Group by domain and count how many distinct pages each domain appears on
4. Filter to only domains that appear on more than one page (`WHERE size(...) > 1`)

> **Tip:** `split("hello@example.com", "@")[1]` returns `"example.com"`. The `[1]` picks the second element (index starts at 0).
>
> **Tip:** `collect(DISTINCT n.url)` creates a list of unique URLs. You can use `size(...)` on that list to count them.

---

### Task 4 — Find a target user by their phone number

**Goal:** You have been given a phone number of a person of interest. Find every page on the crawled site where that number appears, and then find every other page that links to those pages.

**The number to search for:** *(the instructor will write it on the board)*

**Hint:** This is a two-step query.

Step 1 — find the page(s) where the number appears:

```cypher
MATCH (n)
WHERE 'PHONE_NUMBER_HERE' IN n.phones
RETURN n.url, n.emails, n.phones
```

Replace `PHONE_NUMBER_HERE` with the actual number. Note the format: `'420XXXXXXXXX'` for international, `'XXXXXXXXX'` for 9-digit local.

Step 2 — find what links to those pages. You need a second `MATCH` that follows the `LINKS_TO` relationship backwards:

```cypher
MATCH (n)
WHERE 'PHONE_NUMBER_HERE' IN n.phones
MATCH (src)-[:LINKS_TO]->(n)
RETURN src.url AS linked_from, n.url AS target_page
```

> **Tip:** `(src)-[:LINKS_TO]->(n)` means "src has a link pointing to n". If you want to go the other direction — find what n links to — you would write `(n)-[:LINKS_TO]->(dst)`.
>
> **Bonus:** Can you also retrieve every other phone number and email that appears on the same pages as your target? What does that tell you about who else might be connected to this person?

---

## Section 5 — Answers

### Task 1 — Total unique contacts

```cypher
// Count unique emails
MATCH (n) WHERE size(n.emails) > 0
UNWIND n.emails AS email
WITH count(DISTINCT email) AS unique_emails

// Count unique phones in a separate pass
MATCH (m) WHERE size(m.phones) > 0
UNWIND m.phones AS phone
WITH unique_emails, count(DISTINCT phone) AS unique_phones

RETURN unique_emails, unique_phones,
       unique_emails + unique_phones AS total_unique_contacts
```

If you want to see all unique emails as a list:

```cypher
MATCH (n) WHERE size(n.emails) > 0
UNWIND n.emails AS email
RETURN DISTINCT email
ORDER BY email
```

And all unique phone numbers:

```cypher
MATCH (n) WHERE size(n.phones) > 0
UNWIND n.phones AS phone
RETURN DISTINCT phone
ORDER BY phone
```

---

### Task 2 — Top three leakiest pages

```cypher
MATCH (n)
WHERE size(n.emails) + size(n.phones) > 0
RETURN n.url,
       size(n.emails)              AS email_count,
       size(n.phones)              AS phone_count,
       size(n.emails) + size(n.phones) AS total_contacts
ORDER BY total_contacts DESC
LIMIT 3
```

---

### Task 3 — Repeated email domains

```cypher
MATCH (n) WHERE size(n.emails) > 0
UNWIND n.emails AS email
WITH split(email, '@')[1] AS domain,
     collect(DISTINCT n.url) AS pages
WHERE size(pages) > 1
RETURN domain,
       size(pages) AS page_count,
       pages
ORDER BY page_count DESC
```

What to look for in the results:

- **High-count domains** (`@gmail.com`, `@seznam.cz`) mean many users are posting personal addresses publicly.
- **Corporate domains appearing on many pages** mean employees are consistently using work addresses in public contexts — a phishing target list writes itself.
- **Domains you don't recognize** are worth investigating separately — they may be subsidiaries, contractors, or third-party services integrated into the site.

---

### Task 4 — Find target by phone number

Basic lookup — find the page:

```cypher
MATCH (n)
WHERE 'PHONE_NUMBER_HERE' IN n.phones
RETURN n.url, n.title, n.emails, n.phones
```

Find what links to that page:

```cypher
MATCH (n)
WHERE 'PHONE_NUMBER_HERE' IN n.phones
MATCH (src)-[:LINKS_TO]->(n)
RETURN src.url AS linked_from,
       n.url   AS target_page,
       n.emails AS emails_on_target,
       n.phones AS phones_on_target
```

Bonus — find co-occurring contacts on the same pages (who else appears alongside this person):

```cypher
MATCH (n)
WHERE 'PHONE_NUMBER_HERE' IN n.phones
UNWIND n.emails AS co_email
RETURN n.url AS page, collect(DISTINCT co_email) AS other_emails_on_same_page
```

And the full two-hop pivot — every page that references any email found alongside the target:

```cypher
MATCH (n)
WHERE 'PHONE_NUMBER_HERE' IN n.phones
UNWIND n.emails AS co_email
MATCH (m) WHERE co_email IN m.emails AND m <> n
RETURN n.url AS original_page,
       co_email AS shared_email,
       m.url AS also_appears_on
ORDER BY co_email
```

This last query is the core of what Maltego calls a "transform" — pivot from a known artifact (phone number) through a shared attribute (email) to discover related pages and identities. In a real engagement, you would keep pivoting until you either run out of data or find something actionable.

---

*Tool source: [PLACEHOLDER — INSERT REPOSITORY URL HERE]*
