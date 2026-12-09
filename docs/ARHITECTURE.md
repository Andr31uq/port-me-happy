# ARHITECTURE — Port Me Happy!

> Documentul complet de arhitectură. Pentru un rezumat de o pagină, vezi `ARHITECTURE-ESSENTIALS.md`.

## 1. Vedere de ansamblu
```
 [Surse Tier 1 + Tier 2] ──► worker: Collectors ──► raw_mentions (SQLite, volum Docker)
                                                          │
                                    pre-filtru: brand (keywords) + limba română
                                                          ▼
                          worker: Analysis (Claude, batch, JSON validat)
                                                          │
                          analyses + opinions + alerts (SQLite)
                                                          ▼
              api: FastAPI (read-only) ──► web: Next.js + TypeScript (template 21st.dev)
                                                          ▲
                                   /api/ask: text-to-SQL cu Claude Sonnet
```
Totul rulează **local** cu `docker compose up`, în 3 servicii (`web`, `api`, `worker`) care împart volumul `./data`.

## 2. Stack
| Zonă | Alegere |
|---|---|
| Backend (`api`, `worker`) | Python 3.12, FastAPI, Pydantic v2, httpx, `apify-client`, `google-api-python-client`, `anthropic`, APScheduler, `langdetect` |
| Frontend (`web`) | **TypeScript**, Next.js (template 21st.dev `@shaban/dashboard-3`), Tailwind. Grafice: librăria din template + `d3-sankey` pentru migrare + hartă choropleth a județelor (GeoJSON public) |
| Tipuri comune | `backend/db/models.py` (Pydantic) → tipurile TypeScript se generează din schema OpenAPI a FastAPI (`npm run gen:types` cu `openapi-typescript`) în `frontend/src/types/api.ts`. Nu le scrie de mână |
| DB | SQLite `data/voc.db` (WAL). SQL simplu, fără ORM greu |
| LLM | Configurabil prin `.env`: `EXTRACT_MODEL` (implicit `claude-haiku-5-5`, se trece pe `claude-sonnet-5-5` dacă acuratețea pe gold set e semnificativ mai bună, vezi §7.4) și `CHAT_MODEL=claude-sonnet-5-5` |
| Containere | `docker-compose.yml`: `web` (port 3000), `api` (port 8000), `worker` (scheduler + CLI). `backend/Dockerfile` e comun pentru api și worker; `frontend/Dockerfile` e separat |

## 3. Surse de date (Lane 1)
Se configurează în `backend/config/sources.yaml` (`enabled`, `tier`, `actor`, `fallback_actor`, `input`, `maxItems`). Restricție geografică și de limbă: **doar România, doar limba română**.

| # | Tier | Sursă | Metodă | Actor / endpoint (principal → rezervă) | Restricție RO |
|---|---|---|---|---|---|
| 1 | 1 | **YouTube** | API oficial (quota 10.000 unități/zi; `search.list` = 100, `commentThreads.list` = 1) | Data API v3 | `regionCode=RO`, `relevanceLanguage=ro` |
| 2 | 1 | **Reddit** | Apify (API-ul oficial cere aprobare manuală, deci nu e o opțiune) | `automation-lab/reddit-scraper` → `harshmaur/reddit-scraper` | r/Romania, r/CasualRO + căutări pe aliasuri |
| 3 | 1 | **Trustpilot** | Apify | `automation-lab/trustpilot` → `blackfalcondata/trustpilot-reviews-scraper` | `languages=[ro]`, țara recenzentului RO |
| 4 | 1 | **Google Maps** (magazine) | Apify | `memo23/google-maps-reviews-scraper` (are `searchQueries`) → `compass/Google-Maps-Reviews-Scraper` (pe URL-uri) | magazine din toate județele, `language=ro`, `personalData=false` |
| 5 | 1 | **Facebook** | Apify | `apify/facebook-comments-scraper` → `thedoor/facebook-comment-scraper` | postările recente de pe paginile oficiale RO |
| 6 | 1 | **Instagram** | Apify | `apify/instagram-comment-scraper` → `apify/instagram-scraper` (`resultsType=comments`) | conturile oficiale RO |
| 7 | 1 | **Brand24** | Import fișier exportat (CSV/XLSX); API doar dacă e inclus în trial | `collectors/brand24_import.py --file` | filtru țară/limbă în proiectul Brand24 |
| 8 | 2 | **Forum Softpedia** | Scraper propriu (httpx + BeautifulSoup), respectă robots.txt, ≤ 1 req/2 s, User-Agent identificabil | — | implicit RO |

> Prețurile actorilor (USD per 1.000 de rezultate) se verifică în Apify Store înainte de rulare și se trec în `sources.yaml` (`price_per_1k`) pentru estimarea costului.

### Branduri (`backend/config/brands.yaml`)
```yaml
orange:   {label: Orange,   parent: orange,   color: "#FF7900", aliases: [orange, "orange romania", "my orange", "orange tv", "love orange"]}
yoxo:     {label: YOXO,     parent: orange,   color: "#FFB066", aliases: [yoxo]}
digi:     {label: Digi,     parent: digi,     color: "#1E88E5", aliases: [digi, rcs, rds, "rcs-rds", "rcs&rds", "digi mobil", "digi net"]}
vodafone: {label: Vodafone, parent: vodafone, color: "#E60000", aliases: [vodafone, "vodafone romania", "my vodafone"]}
telekom:  {label: "Telekom (preluat)", parent: vodafone, color: "#E20074", legacy: true,
           aliases: [telekom, "telekom mobile", "telekom romania", "tkrm"]}
```
**De ce e Telekom în listă:** Telekom Romania Mobile a fost preluat pe 1 octombrie 2025. Clienții cu abonament și cei business au trecut la Vodafone, iar cei prepaid la Digi. Fuziunea legală cu Vodafone s-a încheiat pe 30 iunie 2026. Comentariile despre migrarea forțată Telekom → Vodafone / Digi sunt un semnal valoros, așa că `telekom` apare **doar ca nod de origine** în Sankey și nu ca brand separat în KPI-uri.

Pre-filtrul `is_candidate` folosește regex cu limite de cuvânt, case-insensitive, pe textul normalizat (fără diacritice). Cuvântul „orange” poate fi și fructul sau culoarea; LLM-ul decide prin câmpul `is_relevant`.

### Date de piață (`backend/config/market.yaml`)
Furnizate de echipă: raportările financiare ale operatorilor pentru numărul total de clienți și raportul ANCOM pentru finalul lui 2025 pentru segmente. **Datele nu au aceeași dată de referință**, iar UI-ul afișează sursa și data lângă fiecare cifră.
```yaml
mobile_customers_total:   # milioane
  orange:   {value: 9.0,   as_of: 2026-06-30, source: "raportare financiară operator"}
  digi:     {value: 8.8,   as_of: 2026-09-30, source: "raportare financiară operator"}
  vodafone: {value: 7.548, as_of: 2026-09-30, source: "raportare financiară operator"}
segments_end_2025:         # număr cartele SIM, estimare din cotele ANCOM
  orange:   {b2c: 3877000, b2b: 1281000, prepay_active: 2499000}
  vodafone: {b2c: 2441000, b2b: 1078000, prepay_active: 1836000}
  digi:     {b2c: 6893000, b2b: 404000,  prepay_active: 408000}
```
**Cum se folosesc:**
- **Indice de zgomot normalizat** = mențiuni relevante (sau negative) per 1 milion de clienți. Așa comparăm corect un operator mare cu unul mai mic.
- **Context pe segmente**: ponderea B2C / B2B / prepay se afișează lângă distribuția segmentelor declarate în comentarii (§6, câmpul `segment`).
- Nu se folosesc ca date de antrenare și nu se amestecă în statisticile din social media.

### Geografie (`backend/config/geo_ro.yaml`)
Conține cele 41 de județe + București (cod, nume, variante fără diacritice), plus cele ~320 de orașe și municipii cu județul lor. Județul unei mențiuni se determină în ordinea de prioritate de mai jos:
1. **Google Maps**: adresa magazinului (cea mai sigură).
2. **Localitate menționată explicit în text** („la mine în Bacău nu e semnal”), extrasă de LLM în `location_mentioned` și normalizată prin `geo_ro.yaml`.
3. Altfel `county = NULL`. **Nu ghicim.**

## 4. Interfața colectorilor
```python
class Collector(Protocol):
    source: str
    def collect(self, since: datetime, limit: int) -> Iterator[RawMention]: ...
```
Runner-ul (`scripts/collect.py`) face upsert, scrie în `collection_runs`, setează `is_candidate` (brand și limba ro prin `langdetect`; textele sub 15 caractere se marchează `skipped`) și calculează `author_hash` și `text_norm_hash`.

## 5. Contractul de date (`backend/db/schema.sql`)
```sql
CREATE TABLE raw_mentions (
  id TEXT PRIMARY KEY,               -- sha1(source:external_id)
  source TEXT NOT NULL,              -- youtube|reddit|trustpilot|google_maps|facebook|instagram|brand24|softpedia
  external_id TEXT NOT NULL,
  url TEXT, parent_url TEXT, parent_title TEXT,
  text TEXT NOT NULL,
  text_norm_hash TEXT,
  lang TEXT,
  author_hash TEXT,                  -- sha256(source+author_id+SALT)
  rating REAL, likes INTEGER, replies INTEGER,
  place_county TEXT,                 -- doar Google Maps: județul magazinului
  place_city TEXT,
  brand_hint TEXT, query TEXT,
  created_at TEXT NOT NULL, collected_at TEXT NOT NULL,
  created_at_estimated INTEGER DEFAULT 0,   -- 1 = data lipsea; s-a folosit data postării părinte (RISKS §4)
  is_candidate INTEGER DEFAULT 0,
  analysis_status TEXT DEFAULT 'pending',   -- pending|done|failed|skipped
  raw_json TEXT
);

CREATE TABLE analyses (
  mention_id TEXT PRIMARY KEY REFERENCES raw_mentions(id),
  model TEXT, prompt_version TEXT,
  is_relevant INTEGER, language TEXT,
  emotion TEXT,                      -- anger|frustration|disappointment|confusion|neutral|satisfaction|joy
  urgency INTEGER,                   -- 1..5
  churn_intent TEXT,                 -- none|considering|decided|done
  migration_from TEXT, migration_to TEXT,
  migration_status TEXT,             -- none|considering|declared
  segment TEXT,                      -- b2c|b2b|prepay|unknown (doar dacă e declarat explicit)
  life_stage TEXT,                   -- student|parent|retiree|unknown (doar dacă e declarat explicit)
  location_mentioned TEXT,           -- localitatea exact cum apare în text
  county TEXT,                       -- cod județ normalizat (din place_county sau location_mentioned)
  sarcasm INTEGER,
  summary TEXT, confidence REAL,
  input_tokens INTEGER, output_tokens INTEGER,
  analyzed_at TEXT
);

CREATE TABLE opinions (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  mention_id TEXT REFERENCES raw_mentions(id),
  brand TEXT NOT NULL,               -- orange|yoxo|digi|vodafone|telekom|other
  service TEXT,                      -- mobile|5g|fixed_internet|fiber|tv|roaming|esim|app|store|general
  category TEXT NOT NULL,
  sentiment REAL NOT NULL,           -- -1..1
  driver TEXT NOT NULL,              -- PUSH|PULL|STAY|BARRIER|NONE
  evidence TEXT
);

CREATE TABLE alerts (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  brand TEXT, category TEXT, county TEXT,
  window_start TEXT, window_end TEXT,
  neg_count INTEGER, baseline_mean REAL, baseline_std REAL, z REAL,
  summary TEXT, mention_ids TEXT, created_at TEXT
);

CREATE TABLE collection_runs (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  source TEXT, started_at TEXT, finished_at TEXT,
  items_new INTEGER, items_total INTEGER,
  est_cost_usd REAL, status TEXT, error TEXT
);

CREATE TABLE llm_usage (             -- buget Claude
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  model TEXT, purpose TEXT,          -- extract|chat|alert_summary|eval
  input_tokens INTEGER, output_tokens INTEGER, cache_read_tokens INTEGER,
  est_cost_usd REAL, created_at TEXT
);

CREATE TABLE gold_labels (
  mention_id TEXT, field TEXT, value TEXT, labeler TEXT,
  PRIMARY KEY (mention_id, field)
);

CREATE TABLE eval_predictions (      -- predicțiile fiecărui model pe gold set (gold_eval.py)
  mention_id TEXT, model TEXT, prompt_version TEXT,
  field TEXT, value TEXT,            -- aceleași câmpuri ca în gold_labels
  created_at TEXT,
  PRIMARY KEY (mention_id, model, prompt_version, field)
);

CREATE INDEX idx_raw_created ON raw_mentions(created_at);
CREATE INDEX idx_op_brand_cat ON opinions(brand, category);
CREATE INDEX idx_an_county ON analyses(county);

-- View-urile pentru „Întreabă datele” (§9): doar mențiuni relevante, fără raw_json și author_hash
CREATE VIEW v_mentions AS
SELECT m.id, m.source, m.url, m.parent_title, m.text, m.rating, m.likes, m.replies,
       m.created_at, m.created_at_estimated,
       a.emotion, a.urgency, a.churn_intent,
       a.migration_from, a.migration_to, a.migration_status,
       a.segment, a.life_stage, a.location_mentioned, a.county,
       a.sarcasm, a.summary, a.confidence
FROM raw_mentions m JOIN analyses a ON a.mention_id = m.id
WHERE a.is_relevant = 1;

CREATE VIEW v_opinions AS
SELECT o.id, o.mention_id, o.brand, o.service, o.category, o.sentiment, o.driver, o.evidence,
       m.source, m.url, m.created_at, a.county
FROM opinions o
JOIN raw_mentions m ON m.id = o.mention_id
JOIN analyses a ON a.mention_id = o.mention_id
WHERE a.is_relevant = 1;
```

**Gold set și mențiunile cu mai multe opinii.** `gold_labels` are un rând per câmp și descrie **opinia principală** a mențiunii (cea despre care e, în principal, comentariul). Câmpurile: `is_relevant`, `brand`, `category`, `sentiment` în 3 clase (`neg` < −0,3 · `neu` · `pos` > 0,3), `driver` și `migration` (`from>to` sau `none`). `eval_predictions` folosește aceleași câmpuri, pentru fiecare model comparat; regula de potrivire dintre opinia etichetată și opiniile prezise stă în `gold_eval.py`.

## 6. Taxonomie și drivere (`backend/config/taxonomy.yaml`)
| Cheie | Etichetă UI | Ce include |
|---|---|---|
| `pricing` | Preț | preț, raport calitate-preț, majorări |
| `network_quality` | Calitatea rețelei mobile | semnal, acoperire, 4G, 5G, apeluri picate |
| `internet_quality` | Calitatea internetului | viteză, stabilitate, latență (fix și date mobile) |
| `customer_care` | Customer care | atitudine, disponibilitate, rezolvarea problemelor, call center |
| `loyalty_benefits` | Beneficii de loialitate | beneficii pentru clienții existenți, telefon nou la prelungire, oferte de retenție |
| `trust` | Încredere | transparență, promisiuni respectate |
| `contract_flexibility` | Flexibilitate contractuală | perioadă contractuală, reziliere, penalități, amânare de plată |
| `billing` | Facturare | facturi, costuri ascunse, erori, taxări |
| `commercial_offers` | Oferte comerciale | promoții, discounturi, telefoane în rate |
| `roaming` | Roaming | costuri, acoperire internațională, activare |
| `convergence` | Pachete convergente | mobil + internet fix + TV |
| `digital_experience` | Experiență digitală | aplicație, cont online, plăți, eSIM, portare online |
| `convenience` | Comoditate | obișnuință, simplitate, efortul de a schimba operatorul |
| `family_social` | Familie și recomandări | abonamente de familie, recomandări |
| `installation_support` | Instalare și intervenții | instalare, tehnicieni |

| Driver | Definiție |
|---|---|
| `PUSH` | aspect negativ al operatorului actual care îl împinge să plece |
| `PULL` | aspect pozitiv al **altui** operator care îl atrage |
| `STAY` | aspect pozitiv al operatorului actual care îl ține |
| `BARRIER` | ce îl împiedică să plece (contract, rate la telefon, lipsa alternativelor, inerție) |
| `NONE` | opinie fără legătură cu decizia |

## 7. Analiza LLM (Lane 2)

### 7.1 Apelul
- Batch de 20 de mențiuni `{id, source, parent_title, brand_hint, place_city, text}`.
- Tool use cu JSON schema (un singur tool, `record_analyses`), `temperature=0`.
- System prompt-ul conține: taxonomia, driverele, `brands.yaml` (inclusiv contextul Telekom) și 10–12 exemple few-shot românești (fără diacritice, argou, sarcasm, comparații între operatori, localități). E marcat pentru **prompt caching**.
- Concurență: 5–8 request-uri paralele (asyncio), retry exponențial la 429/529.

### 7.2 Output per mențiune
```json
{
  "id": "…", "is_relevant": true, "language": "ro",
  "emotion": "frustration", "urgency": 3,
  "churn_intent": "decided",
  "migration": {"from": "vodafone", "to": "digi", "status": "declared"},
  "segment": "b2c", "life_stage": "unknown",
  "location_mentioned": "Bacău",
  "sarcasm": false,
  "summary": "Pleacă de la Vodafone la Digi din cauza majorării de preț.",
  "confidence": 0.86,
  "opinions": [
    {"brand": "vodafone", "service": "mobile", "category": "pricing", "sentiment": -0.8, "driver": "PUSH", "evidence": "iar mi-au marit abonamentul"},
    {"brand": "digi", "service": "mobile", "category": "pricing", "sentiment": 0.7, "driver": "PULL", "evidence": "la digi platesc jumatate"}
  ]
}
```

### 7.3 Reguli în prompt și în cod
- `evidence` trebuie să fie un fragment **exact** din text. Codul verifică; dacă fragmentul nu se găsește, opinia se elimină.
- `migration`, `segment`, `life_stage` și `location_mentioned` se completează **doar când sunt afirmate explicit**. Altfel rămân `none` / `unknown` / `null`.
- **Vârsta nu se extrage și nu se estimează** (vezi RISKS.md, R-07).
- Mențiunile cu `language != 'ro'` se marchează `is_relevant=false`.
- Output invalid → retry o dată → `analysis_status='failed'`.

### 7.4 Alegerea modelului (Faza 1)
`scripts/gold_eval.py --models claude-haiku-5-5,claude-sonnet-5-5` rulează ambele modele pe gold set și compară acuratețea pe brand, categorie, sentiment, driver și migrare, plus costul per 1.000 de mențiuni. **Regula:** dacă Sonnet e cu ≥ 5 puncte procentuale mai bun pe categorie sau driver, iar costul estimat pentru volumul țintă încape în buget, `EXTRACT_MODEL=claude-sonnet-5-5`. Comparația merge și pe slide la „Utilizare AI”.

### 7.5 Buget
Fiecare apel scrie în `llm_usage` (tokenii din `response.usage`; prețurile per token se trec în `.env` din pagina de prețuri Anthropic). `ANALYSIS_BUDGET_USD=70` (din cei 100 $ disponibili, cu 30 $ rezervă pentru chat și demo). Worker-ul se oprește și loghează când ajunge la buget.

## 8. Agregări
- **Share of voice** = mențiuni relevante per brand / total relevant.
- **Zgomot normalizat** = mențiuni (negative) per brand / clienți (milioane), din `market.yaml`.
- **Sentiment brand × categorie** = medie(`opinions.sentiment`), cu n.
- **Rămân / Pleacă** = distribuția categoriilor per driver pentru fiecare brand + citatul cu `confidence` maxim.
- **Migrare** = `analyses` cu `migration_status IN ('declared','considering')` grupate pe (from, to). Motivul dominant = categoria cea mai frecventă printre opiniile PUSH (brand = from) și PULL (brand = to).
- **Geografie** = sentiment și % churn pe județ, plus categoria dominantă negativă pe județ. Județele cu n < 10 se estompează.
- **Anomalii** = pe (brand, categorie) și pe (brand, județ): numărul de opinii negative (< −0,3) în ferestre de 6h, comparat cu ultimele 7 zile. z = (x − μ)/σ; alertă dacă z ≥ 2,5 și x ≥ 5. Rezumatul se generează cu Sonnet din până la 20 de citate.

## 9. „Întreabă datele” (text-to-SQL)
1. Sonnet primește schema view-urilor `v_mentions` (raw + analyses) și `v_opinions` (opinions + created_at + source + county), dicționarele de branduri, categorii și județe și întrebarea.
2. Generează un singur `SELECT`, care se validează: doar SELECT, doar view-urile permise, `LIMIT 500`.
3. Se execută pe o conexiune SQLite read-only (`mode=ro`).
4. Sonnet formulează răspunsul în română + 3 citate + tipul de grafic (`bar|line|table|map`).

## 10. API (FastAPI, prefix `/api`)
| Metodă | Rută | Răspuns |
|---|---|---|
| GET | `/overview?from&to&brands&sources` | KPI per brand (volum, sentiment, % churn, SoV, zgomot / 1M clienți), trend, subiecte în creștere |
| GET | `/matrix?from&to` | `[{brand, category, avg_sentiment, n}]` |
| GET | `/retention?brand` | `{stay[], push[], pull[], barrier[]}`, fiecare cu `{category, pct, n, quote, url}` |
| GET | `/migrations?from&to` | `{nodes[], links[{source, target, value, top_reason}]}` |
| GET | `/geo?brand&metric` | `[{county, n, avg_sentiment, churn_pct, top_negative_category}]` |
| GET | `/alerts?hours=24` | alerte |
| GET | `/mentions?brand&category&driver&source&county&q&page` | mențiuni paginate cu opiniile lor |
| POST | `/ask` `{question}` | `{answer, sql, rows, chart, quotes[]}` |
| POST | `/collect/{source}` | „Refresh live”: colectare + analiză pe o sursă |
| GET | `/market` | conținutul `market.yaml` |
| GET | `/quality` | metrici gold set, comparația de modele, `collection_runs`, `llm_usage` |

## 11. Frontend (TypeScript)
| Ecran | Rută |
|---|---|
| Overview | `/` |
| Matrice competitivă | `/competitie` |
| Rămân / Pleacă | `/retentie` |
| Migrare | `/migrare` |
| Geografie | `/geografie` |
| Alerte | `/alerte` |
| Explorer + Chat | `/explorer`, `/intreaba` |
| Calitatea datelor | `/calitate` |

Filtrele globale (perioadă, branduri, surse, județ) stau în header și se păstrează în URL. Paleta: fundal `#000000` / `#0A0A0A`, suprafețe `#141414`, borduri `#262626`, accent `#FF7900`, text `#FFFFFF` / `#A3A3A3`.

## 12. Snapshot și demo offline
`scripts/snapshot.py --export` copiază `voc.db` în `data/snapshots/voc_<timestamp>.db` și generează `latest.json`. Cu `DEMO_MODE=1`, API-ul citește snapshot-ul.

## 13. Docker
```yaml
# docker-compose.yml (schiță)
services:
  api:    {build: ./backend, command: uvicorn api.main:app --host 0.0.0.0 --port 8000, env_file: .env, volumes: ["./data:/app/data"], ports: ["8000:8000"]}
  worker: {build: ./backend, command: python -m worker.main, env_file: .env, volumes: ["./data:/app/data"]}
  web:    {build: ./frontend, env_file: .env, ports: ["3000:3000"], depends_on: [api]}
```
În timpul dezvoltării, hot reload: `api` cu `--reload` și volum pe cod, `web` cu `npm run dev`.

## 14. Variabile de mediu (`.env.example`)
```
ANTHROPIC_API_KEY=
APIFY_TOKEN=
YOUTUBE_API_KEY=
BRAND24_API_KEY=
EXTRACT_MODEL=claude-haiku-5-5
CHAT_MODEL=claude-sonnet-5-5
PRICE_IN_PER_MTOK_HAIKU=
PRICE_OUT_PER_MTOK_HAIKU=
PRICE_IN_PER_MTOK_SONNET=
PRICE_OUT_PER_MTOK_SONNET=
ANALYSIS_BUDGET_USD=70
AUTHOR_HASH_SALT=
DB_PATH=/app/data/voc.db
DEMO_MODE=0
NEXT_PUBLIC_API_URL=http://localhost:8000/api
```
