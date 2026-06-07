# Grafové databáze pro OSINT a pasivní průzkum
### Praktická cvičení s Neo4j

---

## Sekce 1 - Proč grafová databáze?

### Problém s tradičními databázemi

Při průzkumu cíle typicky nesbíráme tabulku. Sbíráme síť vztahů: stránky odkazují na jiné stránky, e-mailové adresy se objevují u lidí, telefonní čísla se opakují napříč profily, dokumenty visí pod konkrétními sekcemi webu.

Relační databáze taková data zvládne, ale často nás nutí vztahy zploštit do řádků a spojovat je přes JOINy nebo rekurzivní CTE. Čím více nás zajímají vazby, tím méně přirozeně se takové dotazy píšou.

Grafová databáze ukládá data podobně, jako o nich přemýšlíme: **uzly** propojené **hranami**. Stránka je uzel. E-mail je vlastnost nebo samostatný artefakt. Odkaz je hrana. Dotaz pak neříká "spoj tyto tabulky", ale "najdi cestu, sousedy, společný výskyt nebo vazbu".

### Alternativy k Neo4j

| Nástroj | Typ | V čem je dobrý | Nevýhoda pro toto cvičení |
|---|---|---|---|
| **Neo4j** | Nativní grafová databáze | Čitelné dotazy v Cypheru, lokální Docker, Neo4j Browser s vizualizací | Vyžaduje samostatnou databázi |
| **ArangoDB** | Multi-model databáze | Kombinuje grafy, JSON dokumenty, key-value úložiště a vyhledávání | Pro výuku Cypheru a ekosystému Neo4j je méně přímočará |
| **Amazon Neptune** | Plně spravovaná cloudová grafová databáze | Produkční nasazení v AWS, Gremlin/openCypher/SPARQL | Vyžaduje AWS účet, stojí peníze a není vhodná pro lokální cvičení |
| **TigerGraph** | Enterprise grafová analytika | Velké distribuované grafy a real-time analytika | Zbytečně těžké pro lokální výuku |
| **SQLite + rekurzivní CTE** | Relační databáze s grafovými dotazy | Jednoduchý lokální soubor | Složitější průchody grafem rychle bolí |
| **NetworkX** | Python knihovna v paměti | Analýza a algoritmy ve skriptu | Není to databáze ani trvalé úložiště |

Neo4j se sem hodí, protože běží lokálně, má hotovou grafovou vizualizaci a Cypher je čitelný i pro lidi, kteří grafové databáze vidí poprvé.

### Podobné OSINT nástroje

**Maltego** je známý komerční nástroj pro analýzu vazeb a OSINT pracovní postupy. Aktuální cena už není prostých "asi 5 000 USD ročně": podle oficiálního ceníku má Maltego bezplatný plán Basic, placený plán Entry za 3 000 EUR ročně, plán Professional za 7 500 EUR ročně a Enterprise podle dohody.

**SpiderFoot** je open-source framework pro automatizaci OSINT, který sbírá a propojuje informace z velkého počtu veřejných i komerčních zdrojů.

**Recon-ng** je modulární framework pro průzkum. Pracuje podobně jako konzolové nástroje pro penetrační testování: vybíráte moduly, nastavujete vstupy a ukládáte výsledky do pracovního prostoru.

**theHarvester** se zaměřuje na sběr veřejných artefaktů k doméně, například jmen, e-mailů, IP adres, subdomén a URL.

Tyto nástroje mají společné to, že ze zdánlivě oddělených drobků skládají vztahy. V tomto cvičení stavíme menší a cílenější variantu: crawler, tedy webový procházeč, který ukládá strukturu webu a nalezené kontakty přímo do Neo4j.

### Proč to dává smysl tady

- **Rozsah je kontrolovaný** - pracujeme jen s cíli, ke kterým máme oprávnění, a s veřejně dostupnými nebo výukově připravenými stránkami.
- **Web je přirozený graf** - stránky, obrázky, dokumenty a odkazy jsou síť, ne tabulka.
- **Dotazy nad vztahy jsou jednoduché** - "kde se tato adresa objevuje a co na ty stránky odkazuje" je v Cypheru krátký dotaz.
- **Lokální práce** - data zůstávají ve vašem prostředí, bez API klíčů a bez vendor lock-inu.
- **Dobrá výuka** - výsledek je vidět v grafu, takže studenti rychle pochopí, proč vztahy mění způsob analýzy.

Poznámka k bezpečnosti: "pasivní" neznamená "bez pravidel". Crawler pořád posílá HTTP požadavky. Používejte ho jen se souhlasem, s rozumně nastaveným `--delay`, v omezeném rozsahu a s vědomím, že tento nástroj sám nevynucuje `robots.txt`.

---

## Sekce 2 - Co s tím lze dělat

Crawler ukládá navštívené stránky jako uzly, z HTML extrahuje e-mailové adresy a telefonní čísla a mezi stránkami zapisuje vztahy `LINKS_TO`. I takhle jednoduchý model stačí na užitečné scénáře.

### Audit veřejně vystavených kontaktů

První použití je přímočaré: zjistit, kolik e-mailů a telefonních čísel organizace veřejně vystavuje.

Ruční kontrola stovek stránek trvá dlouho. Crawler data projde, uloží je do Neo4j a analytik je může okamžitě filtrovat podle domén, počtu výskytů nebo konkrétních stránek.

Příklad: na firemním webu se očekává doména `@company.cz`, ale objevují se i osobní adresy `@gmail.com` nebo `@seznam.cz`. To nemusí být incident, ale je to dobrý kandidát na interní kontrolu, úpravu webu nebo školení.

### Mapování osob a organizačních vzorců

E-mailové adresy často prozradí konvenci: `jmeno.prijmeni@company.cz`, `p.prijmeni@company.cz`, `jmeno@oddeleni.company.cz`.

Pokud máme dost veřejných příkladů, můžeme pochopit vzor a lépe chránit organizaci před hádáním adres, sociálním inženýrstvím a úniky kontaktů. Cílem tohoto cvičení není útočit, ale ukázat, jak snadno lze z veřejných dat vyčíst strukturu organizace.

Telefonní čísla jsou podobně citlivá. Jedno číslo na více stránkách může ukazovat na konkrétní roli, tým, kancelář nebo osobu, která se opakovaně objevuje v důležitých kontextech.

### Hledání zapomenutých nebo hluboko zanořených stránek

Graf pomáhá odhalit stránky s nízkým počtem příchozích odkazů, velkou vzdáleností od titulní stránky nebo nečekaným umístěním v hierarchii webu.

Takové stránky často bývají:

- staré kontaktní nebo profilové stránky,
- dokumentace, která měla být interní,
- testovací nebo staging odkazy omylem ponechané veřejně,
- historické soubory, které už nikdo neudržuje.

Ne každá taková stránka je problém. Graf ale rychle ukáže, co stojí za ruční kontrolu.

### Pivotování přes vztahy

Tady grafová databáze opravdu vynikne.

Začneme známým artefaktem, třeba e-mailovou adresou. Najdeme všechny stránky, kde se objevuje. Z těchto stránek získáme další e-maily a telefony. Pak najdeme stránky, kde se tyto nové artefakty opakují. Výsledkem je mapa souvislostí, kterou by tabulka zobrazovala mnohem hůř.

V obranném scénáři to pomáhá odpovědět na otázky:

- Které stránky vystavují nejvíce osobních údajů?
- Které kontakty se objevují spolu?
- Kde se opakují osobní e-mailové domény?
- Jaké stránky odkazují na citlivější profily nebo dokumenty?

### Časová analýza

Každý uzel obsahuje čas `crawled_at`. Pro skutečnou časovou analýzu je potřeba ukládat oddělené snímky, používat samostatné databáze nebo data před každým během resetovat a exportovat.

Důvod: crawler při startu načte URL, které už v databázi existují, a standardně je znovu nestahuje. To je dobré pro navázání na předchozí běh, ale samo o sobě to není plnohodnotný systém pro porovnávání změn v obsahu.

Použitelný postup pro monitoring:

- spustit procházení do čisté databáze,
- exportovat seznam URL, kontaktů a vztahů,
- další týden postup zopakovat do nového snímku,
- porovnat nové a zmizelé uzly, kontakty a vztahy.

### Korelace mezi více weby

Crawler umí přijmout více počátečních URL. V rámci povoleného rozsahu tak lze porovnat hlavní web, kariérní sekci, dokumentační web nebo veřejnou organizaci na GitHubu.

Stejný e-mail, telefon nebo dokument na více webech může ukazovat na vztah mezi týmy, projekty nebo dodavateli. U externích platforem je potřeba respektovat jejich podmínky použití a právní rámec.

---

## Sekce 3 - Nástroj

### Zdrojový kód

> **GitHub:** `https://github.com/Blacki005/python_crawler`

Instalace:

```bash
git clone https://github.com/Blacki005/python_crawler.git
cd python_crawler
pip install -r requirements.txt
```

Požadavky:

- Python 3.10 nebo novější,
- běžící Neo4j instance,
- `curl-cffi` pro TLS fingerprinting podobný běžnému prohlížeči,
- `beautifulsoup4` a `lxml` pro parsování HTML,
- `neo4j` Python driver pro zápis do grafu.

`curl-cffi` umí napodobovat TLS/JA3 fingerprinty prohlížečů, ale nezaručuje obejití Cloudflare ani jiné ochrany. U chráněných stránek nebo stránek vyžadujících přihlášení obvykle potřebujete platné cookies a oprávnění. V této verzi crawler posílá cookies jen na počáteční hostitele a jejich subdomény.

Start lokální Neo4j databáze:

```bash
docker compose up -d
```

Neo4j Browser pak běží na `http://localhost:7474` s výchozím přihlášením `neo4j` / `password`.

### Spuštění

```bash
python crawler.py [OPTIONS] [URL ...]
```

Základní příklad - projít web do hloubky 2:

```bash
python crawler.py https://www.example.com --depth 2 --same-domain
```

S cookies pro autorizovanou relaci:

```bash
python crawler.py https://www.example.com --depth 2 --same-domain --cookies-file cookies.json
```

Cílená extrakce ze známého seznamu URL bez následování odkazů:

```bash
python crawler.py --url-list suspicious_profiles.txt --cookies-file cookies.json
```

### Argumenty

| Argument | Výchozí hodnota | Popis |
|---|---:|---|
| `URL [URL ...]` | - | Jedna nebo více počátečních URL. Není povinné, pokud používáte `--url-list`. |
| `-d N`, `--depth N` | `2` | Maximální hloubka procházení. `0` stáhne jen počáteční stránky. |
| `-w N`, `--workers N` | `8` | Počet paralelních vláken crawleru. |
| `--timeout N` | `10` | Timeout HTTP požadavku v sekundách. |
| `--delay N` | `0.5` | Pauza mezi požadavky na stejnou doménu. |
| `--same-domain` | vypnuto | Následuje pouze odkazy v doménách počátečních URL. |
| `--url-filter SUBSTRING [...]` | - | Následuje jen URL obsahující všechny zadané podřetězce. |
| `--url-deny SUBSTRING [...]` | - | Přeskočí URL obsahující libovolný zadaný podřetězec. Deny má přednost. |
| `--url-list PATH` | - | Textový soubor s jednou URL na řádek. Každá URL se stáhne jednou, bez rekurze. |
| `--cookies-file PATH` | - | JSON objekt s cookies: `{"name": "value", "name2": "value2"}`. |
| `--neo4j-uri URI` | `bolt://localhost:7687` | Bolt URI Neo4j databáze. |
| `--neo4j-user USER` | `neo4j` | Uživatelské jméno do Neo4j. |
| `--neo4j-password PASS` | `password` | Heslo do Neo4j. |
| `--reset-db` | vypnuto | Smaže všechny uzly, vztahy a databázová omezení vytvořená crawlerem, potom skončí. |
| `--yes` | vypnuto | Přeskočí potvrzení pro `--reset-db`. |
| `-v`, `--verbose` | vypnuto | Zapne debug logování. |

### Co se ukládá do Neo4j

Každá stažená URL se uloží jako uzel s jedním z těchto štítků:

- **`link`** - HTML stránka nebo obecný webový zdroj,
- **`img`** - obrázek,
- **`document`** - soubor ke stažení, například PDF, DOCX, XLSX nebo ZIP.

Odkazy a zdroje, které crawler v rámci nastavené hloubky a filtrů následuje, se ukládají jako vztahy:

```cypher
(a)-[:LINKS_TO]->(b)
```

Vlastnosti uzlu:

| Vlastnost | Popis |
|---|---|
| `url` | Kanonická URL bez fragmentu |
| `title` | Obsah HTML tagu `<title>` |
| `description` | Meta description nebo Open Graph description |
| `keywords` | Meta keywords |
| `content_type` | HTTP Content-Type |
| `status_code` | HTTP status kód |
| `crawled_at` | Časové razítko ve formátu ISO-8601 |
| `emails` | Pole nalezených e-mailových adres |
| `phones` | Pole nalezených telefonních čísel, například `777123456` nebo `+420777123456` |
| `error` | Zkrácená chyba, pokud požadavek selhal |

---

## Sekce 4 - Úkoly

> **Než začnete:** Otevřete Neo4j Browser na `http://localhost:7474` a přihlaste se. Lektor už crawler spustil proti výukovému cíli. Pracujete s lokální databází, neposíláte požadavky na žádný cizí web.
>
> **Jak spustit dotaz:** Vložte dotaz v Cypheru do horního vstupního pole v Neo4j Browseru a stiskněte `Ctrl+Enter` nebo tlačítko play.
>
> **Minimum z Cypheru:**
> - `MATCH` hledá vzory v grafu
> - `WHERE` filtruje výsledky
> - `RETURN` říká, co se má zobrazit
> - `n.emails` je pole e-mailů uložené na uzlu `n`
> - `size(n.emails)` je počet položek v poli
> - `UNWIND` rozbalí pole na jednotlivé řádky
> - `coalesce(n.emails, [])` použije prázdné pole, pokud vlastnost chybí

---

### Úkol 1 - Kdo najde nejvíce kontaktních údajů?

**Cíl:** Zjistěte celkový počet unikátních e-mailů a telefonních čísel v celé databázi.

Začněte tím, že se podíváte, co v datech je:

```cypher
MATCH (n)
WHERE size(coalesce(n.emails, [])) > 0
   OR size(coalesce(n.phones, [])) > 0
RETURN n.url, n.emails, n.phones
LIMIT 20
```

Pak spočítejte unikátní hodnoty. Budete potřebovat `UNWIND` a `count(DISTINCT ...)`.

> **Tip:** `UNWIND n.emails AS email` změní pole `["a@b.com", "c@d.com"]` na dva řádky.

---

### Úkol 2 - Najděte tři stránky s největším únikem kontaktů

**Cíl:** Seřaďte stránky podle počtu vystavených kontaktů. Stránka s největším únikem je ta, na které je nejvyšší součet e-mailů a telefonů.

Nápověda: spočítejte `size(emails) + size(phones)`, seřaďte sestupně a vezměte první tři výsledky.

Užitečná slova: `ORDER BY`, `DESC`, `LIMIT`

---

### Úkol 3 - Opakují se některé e-mailové domény na více stránkách?

**Cíl:** Najděte domény za znakem `@`, které se objevují na více než jedné stránce.

Postup:

1. Rozbalte e-maily pomocí `UNWIND`.
2. Rozdělte e-mail podle `@`: `split(email, '@')[1]`.
3. Seskupte podle domény.
4. Spočítejte, na kolika různých URL se doména objevuje.

> **Tip:** `collect(DISTINCT n.url)` vytvoří seznam unikátních URL.

---

### Úkol 4 - Najděte osobu podle telefonního čísla

**Cíl:** Máte telefonní číslo osoby, která vás zajímá. Najděte všechny stránky, kde se číslo objevuje, a pak všechny stránky, které na ně odkazují.

**Číslo k hledání:** *(lektor ho doplní na tabuli)*

Formát v databázi je bez mezer:

- české číslo v lokálním formátu: `'777123456'`
- mezinárodní číslo: `'+420777123456'`

Krok 1 - najděte stránku:

```cypher
MATCH (n)
WHERE 'PHONE_NUMBER_HERE' IN coalesce(n.phones, [])
RETURN n.url, n.emails, n.phones
```

Krok 2 - najděte, co na stránku odkazuje:

```cypher
MATCH (n)
WHERE 'PHONE_NUMBER_HERE' IN coalesce(n.phones, [])
MATCH (src)-[:LINKS_TO]->(n)
RETURN src.url AS linked_from, n.url AS target_page
```

> **Bonus:** Najdete na stejných stránkách další e-maily nebo telefony? Co to říká o souvislostech mezi lidmi, týmy nebo rolemi?

---

## Sekce 5 - Řešení

### Úkol 1 - Celkový počet unikátních kontaktů

```cypher
CALL {
  MATCH (n)
  UNWIND coalesce(n.emails, []) AS email
  RETURN count(DISTINCT toLower(email)) AS unique_emails
}
CALL {
  MATCH (n)
  UNWIND coalesce(n.phones, []) AS phone
  RETURN count(DISTINCT phone) AS unique_phones
}
RETURN unique_emails,
       unique_phones,
       unique_emails + unique_phones AS total_unique_contacts
```

Seznam unikátních e-mailů:

```cypher
MATCH (n)
UNWIND coalesce(n.emails, []) AS email
RETURN DISTINCT toLower(email) AS email
ORDER BY email
```

Seznam unikátních telefonních čísel:

```cypher
MATCH (n)
UNWIND coalesce(n.phones, []) AS phone
RETURN DISTINCT phone
ORDER BY phone
```

---

### Úkol 2 - Tři stránky s největším počtem kontaktů

```cypher
MATCH (n)
WITH n,
     size(coalesce(n.emails, [])) AS email_count,
     size(coalesce(n.phones, [])) AS phone_count
WITH n, email_count, phone_count, email_count + phone_count AS total_contacts
WHERE total_contacts > 0
RETURN n.url AS url,
       email_count,
       phone_count,
       total_contacts
ORDER BY total_contacts DESC
LIMIT 3
```

---

### Úkol 3 - Opakované e-mailové domény

```cypher
MATCH (n)
UNWIND coalesce(n.emails, []) AS email
WITH toLower(split(email, '@')[1]) AS domain,
     collect(DISTINCT n.url) AS pages
WHERE domain IS NOT NULL AND size(pages) > 1
RETURN domain,
       size(pages) AS page_count,
       pages
ORDER BY page_count DESC
```

Čeho si ve výsledcích všímat:

- vysoký počet firemních domén ukazuje, kde se veřejně vystavují pracovní kontakty,
- osobní domény na firemním webu mohou být dobrými kandidáty na revizi,
- neznámé domény mohou patřit dceřiným firmám, dodavatelům nebo externím službám.

---

### Úkol 4 - Hledání podle telefonního čísla

Základní vyhledání:

```cypher
MATCH (n)
WHERE 'PHONE_NUMBER_HERE' IN coalesce(n.phones, [])
RETURN n.url, n.title, n.emails, n.phones
```

Stránky, které na výsledek odkazují:

```cypher
MATCH (n)
WHERE 'PHONE_NUMBER_HERE' IN coalesce(n.phones, [])
MATCH (src)-[:LINKS_TO]->(n)
RETURN src.url AS linked_from,
       n.url AS target_page,
       n.emails AS emails_on_target,
       n.phones AS phones_on_target
```

Kontakty, které se objevují na stejné stránce:

```cypher
MATCH (n)
WHERE 'PHONE_NUMBER_HERE' IN coalesce(n.phones, [])
RETURN n.url AS page,
       coalesce(n.emails, []) AS emails_on_same_page,
       [phone IN coalesce(n.phones, []) WHERE phone <> 'PHONE_NUMBER_HERE'] AS other_phones_on_same_page
```

Pivot přes dva kroky pomocí e-mailů nalezených vedle cílového čísla:

```cypher
MATCH (n)
WHERE 'PHONE_NUMBER_HERE' IN coalesce(n.phones, [])
UNWIND coalesce(n.emails, []) AS co_email
MATCH (m)
WHERE co_email IN coalesce(m.emails, []) AND m <> n
RETURN n.url AS original_page,
       co_email AS shared_email,
       m.url AS also_appears_on
ORDER BY co_email
```

Tohle je jádro grafové analýzy: začnete jedním artefaktem, přejdete přes sdílený atribut a objevíte další související stránky nebo identity.

---

## Sekce 6 - Ověřené zdroje

Tyto body byly při úpravě prezentace ověřeny proti aktuálním oficiálním zdrojům:

- Neo4j/Cypher: uzly a vztahy jsou základní prvky grafu; Cypher je dotazovací jazyk optimalizovaný pro grafy.
  https://neo4j.com/docs/getting-started/cypher/
  https://neo4j.com/docs/cypher-manual/current/queries/concepts/

- Ceník Maltego: Basic je zdarma, Entry stojí 3 000 EUR ročně, Professional 7 500 EUR ročně a Enterprise se řeší individuálně.
  https://www.maltego.com/pricing/

- curl-cffi: podporuje napodobování TLS/JA3 fingerprintů prohlížečů, ale není to záruka obejití konkrétní ochrany.
  https://curl-cffi.readthedocs.io/en/latest/

- Amazon Neptune: plně spravovaná grafová databázová služba v AWS s podporou Gremlin, openCypher a SPARQL.
  https://docs.aws.amazon.com/neptune/latest/userguide/intro.html

- ArangoDB: multi-model databáze kombinující grafový model, JSON dokumenty a další datové modely.
  https://docs.arango.ai/arangodb/

- SpiderFoot: open-source framework pro automatizaci OSINT.
  https://spiderfoot.org/

- Recon-ng: modulární framework pro průzkum, který rozlišuje pasivní reconnaissance a aktivní discovery.
  https://github.com/lanmaster53/recon-ng/wiki/Features

- theHarvester: nástroj pro OSINT sběr jmen, e-mailů, IP adres, subdomén a URL z veřejných zdrojů.
  https://github.com/laramies/theHarvester/blob/master/README.md

---

*Zdroj nástroje: https://github.com/Blacki005/python_crawler*
