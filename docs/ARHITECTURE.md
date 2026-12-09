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
              api: FastAPI (read-only) ──► web: Next.js + TypeScript (template Efferd dashboard-3)
                                                          ▲
                                   /api/ask: text-to-SQL cu Claude Sonnet
```
Totul rulează **local**, în 3 procese (`web`, `api`, `worker`) care împart folderul `./data`: fie cu `docker compose up`, fie nativ, fără Docker (comenzile sunt în `README.md`). Laptopul de lucru nu are Docker, așa că pornirea în containere se verifică pe alt calculator (RISKS R-28).

## 2. Stack
| Zonă | Alegere |
|---|---|
| Backend (`api`, `worker`) | Python 3.12, FastAPI, Pydantic v2, httpx, `apify-client`, `google-api-python-client`, `anthropic`, APScheduler, `langdetect` |
| Frontend (`web`) | **TypeScript**, Next.js 16 (App Router), template Efferd `dashboard-3` (arhiva `dashboard-3-v1.zip`), Tailwind v4, shadcn. Grafice: `recharts` (din template) + `d3-sankey` pentru migrare + `d3-geo` pentru harta choropleth a județelor (`frontend/public/geo/ro_counties.geojson`, din geoBoundaries, licență CC BY 4.0: atribuirea apare pe ecranul Geografie). Fonturile vin din pachetul local `geist`, fără cereri către Google Fonts |
| Tipuri comune | `backend/db/models.py` (Pydantic) → `backend/scripts/export_openapi.py` scrie schema OpenAPI a FastAPI în `backend/openapi.json` (se comite) → `npm run gen:types` (`openapi-typescript`) generează `frontend/types/api.ts`. Nu le scrie de mână. Frontend-ul nu are folder `src/`; aliasul `@/*` indică rădăcina `frontend/` |
| DB | SQLite `data/voc.db` (WAL). SQL simplu, fără ORM greu |
| LLM | Configurabil prin `.env`: `EXTRACT_MODEL=claude-sonnet-5-5` și `CHAT_MODEL=claude-sonnet-5-5` (decizia echipei din 09.12; comparația cu Haiku pe gold set rămâne, vezi §7.4). Codul nu are valori implicite pentru modele |
| Containere | `docker-compose.yml`: `web` (port 3000), `api` (port 8000), `worker` (scheduler + CLI). `backend/Dockerfile` e comun pentru api și worker; `frontend/Dockerfile` e separat |

## 3. Surse de date (Lane 1)
Se configurează în `backend/config/sources.yaml` (`enabled`, `paused`, `tier`, `actor`, `fallback_actor`, prețuri, `max_items_cap`, `refresh_limit`). O sursă cu `paused` (un text cu motivul) nu poate fi pornită de niciun apelant, iar rândurile ei nu intră în snapshot și nici în eșantionul gold; Softpedia e în starea asta (RISKS R-43). Restricție geografică și de limbă: **doar România, doar limba română**.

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

**Clientul Apify comun** (`collectors/apify.py`) e singurul loc din care pornește o rulare de actor. Fiecare rulare primește `max_items` (obligatoriu; fără el rularea e refuzată), `personalData=false` în input și un plafon de taxare (`max_total_charge_usd`). Înainte de rulare se verifică `APIFY_BUDGET_USD` față de costurile deja logate; după rulare, costul real raportat de platformă (sau estimarea: taxa de pornire + rezultate × preț) se scrie în `collection_runs.est_cost_usd`, inclusiv la rulările eșuate. Dacă actorul principal eșuează, pornește o singură dată actorul de rezervă. Din payload-ul salvat în `raw_json` se scot câmpurile de autor, profil și media. Reddit face o singură rulare cu URL-uri de căutare (câte unul pe pereche interogare–subreddit); Trustpilot face câte o rulare pe pagină de companie și pornește doar pentru paginile marcate `verified: true`.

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
Runner-ul (`scripts/collect.py`) face upsert, scrie în `collection_runs`, calculează `author_hash` și `text_norm_hash` și aplică pre-filtrul. La upsert pe o mențiune existentă se actualizează doar `likes`, `replies`, `rating` și `collected_at`; textul și starea analizei rămân neschimbate.

**Pre-filtrul.** O mențiune e candidat (`is_candidate=1`, `analysis_status='pending'`) dacă îndeplinește toate cele trei condiții:
1. un alias de brand apare în text **sau** colectorul a setat `brand_hint` (de exemplu comentariile de pe pagina oficială Orange, care rar scriu numele operatorului);
2. limba e româna: `langdetect` o dă printre limbile probabile (p ≥ 0,25) sau, pentru româna scurtă și fără diacritice pe care `langdetect` o citește greșit, textul are cel puțin două cuvinte românești uzuale care fac ≥ 20 % din cuvinte (`collectors/prefilter.py`);
3. textul are cel puțin 15 caractere.

Restul primesc `analysis_status='skipped'` și un `skip_reason`: `too_short`, `not_romanian`, `no_brand` sau `duplicate` (același `text_norm_hash` ca o mențiune mai veche, al cărei id se trece în `duplicate_of`). Așa, `pending` înseamnă mereu „de analizat”.

## 5. Contractul de date (`backend/db/schema.sql`)
Sursa de adevăr e fișierul `backend/db/schema.sql`. E idempotent (`CREATE … IF NOT EXISTS`), iar `db.init_db()` îl rulează la fiecare pornire. Mai jos e conținutul lui, fără `IF NOT EXISTS`.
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
  skip_reason TEXT,                  -- too_short|not_romanian|no_brand|duplicate (doar la skipped)
  duplicate_of TEXT,                 -- id-ul primei mențiuni cu același text_norm_hash
  raw_json TEXT                      -- payload-ul complet al sursei; DOAR LOCAL (nu în snapshot-uri, API sau view-uri)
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
  summary TEXT, mention_ids TEXT,    -- mention_ids: array JSON
  created_at TEXT
);

CREATE TABLE collection_runs (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  source TEXT, started_at TEXT, finished_at TEXT,
  items_new INTEGER, items_total INTEGER,
  est_cost_usd REAL, status TEXT,    -- running|done|failed
  error TEXT
);

CREATE TABLE llm_usage (             -- buget Claude
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  model TEXT, purpose TEXT,          -- extract|chat|alert_summary|eval
  input_tokens INTEGER, output_tokens INTEGER,
  cache_read_tokens INTEGER, cache_write_tokens INTEGER,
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

CREATE TABLE collect_requests (      -- coada „Refresh live”: API-ul inserează, worker-ul execută
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  source TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'queued',   -- queued|running|done|failed
  requested_at TEXT NOT NULL, started_at TEXT, finished_at TEXT,
  items_new INTEGER, items_analyzed INTEGER,
  error TEXT
);

CREATE TABLE ask_cache (             -- răspunsurile „Întreabă datele”, refolosite offline (§9)
  question_norm TEXT PRIMARY KEY,    -- db.normalize_text(question)
  question TEXT NOT NULL,
  response_json TEXT NOT NULL,       -- {answer, sql, rows, chart, quotes[]}
  model TEXT,
  created_at TEXT NOT NULL
);

CREATE TABLE mention_embeddings (    -- indexul vectorial pentru căutarea semantică (§9.1, analysis/rag.py)
  mention_id TEXT PRIMARY KEY REFERENCES raw_mentions(id),  -- doar mențiuni relevante din surse neoprite
  model TEXT NOT NULL,               -- EMBED_MODEL care a produs vectorul; căutarea citește doar modelul curent
  dim INTEGER NOT NULL,
  vector BLOB NOT NULL,              -- float32 little-endian, normalizat L2
  text_hash TEXT NOT NULL,           -- sha1 al textului vectorizat: un text schimbat se recalculează
  created_at TEXT NOT NULL
);

CREATE INDEX idx_raw_created ON raw_mentions(created_at);
CREATE INDEX idx_raw_status ON raw_mentions(analysis_status, is_candidate);
CREATE INDEX idx_raw_source ON raw_mentions(source);
CREATE INDEX idx_raw_text_hash ON raw_mentions(text_norm_hash);
CREATE INDEX idx_op_brand_cat ON opinions(brand, category);
CREATE INDEX idx_op_mention ON opinions(mention_id);
CREATE INDEX idx_an_county ON analyses(county);
CREATE INDEX idx_an_migration ON analyses(migration_status);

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

**Gold set și mențiunile cu mai multe opinii.** `gold_labels` are un rând per câmp și descrie **opinia principală** a mențiunii (cea despre care e, în principal, comentariul). Câmpurile: `is_relevant`, `brand`, `category`, `sentiment` în 3 clase (`neg` < −0,3 · `neu` · `pos` > 0,3), `driver` și `migration` (`from>to` sau `none`). `eval_predictions` folosește aceleași câmpuri, pentru fiecare model comparat; regula de potrivire dintre opinia etichetată și opiniile prezise stă în `analysis/gold_eval.py`: dintre opiniile prezise se alege cea cu brandul din gold, apoi cu categoria din gold, apoi cu sentimentul cel mai puternic. Forme canonice: un rând nerelevant se salvează doar ca `is_relevant=0`; latura nenumită a unei migrări e `unknown` (`unknown>digi`); o predicție „nerelevant” e greșită pe celelalte cinci câmpuri; o mențiune fără predicție rămâne în numitor. `is_relevant` se măsoară pe toate mențiunile gold, celelalte câmpuri pe cele etichetate relevante.

**Cine scrie unde.**
- Worker-ul (colectare și analiză) e singurul care scrie în tabelele de date.
- API-ul citește printr-o conexiune read-only (`db.connect(read_only=True)`) și scrie doar în trei tabele tehnice: `collect_requests`, `llm_usage` și `ask_cache`.
- `raw_json` rămâne doar în `data/voc.db` de pe calculatorul local. Nu apare în snapshot-urile comise, în răspunsurile API sau în view-uri. Snapshot-ul nu conține nici `author_hash`.

**Funcțiile comune** stau în `backend/db/db.py` și se folosesc de toate lane-urile, ca să nu existe SQL de scriere duplicat: `connect`, `init_db`, `mention_id`, `author_hash`, `normalize_text`, `text_norm_hash`, `to_utc_iso`, `upsert_raw_mention`, `start_collection_run` / `finish_collection_run`, `collection_spend_usd` (costul Apify logat), `enqueue_collect_request` / `claim_collect_request` / `finish_collect_request` / `fail_interrupted_collect_requests` (coada „Refresh live”), `save_analysis` (idempotent: rescrie analiza și opiniile mențiunii), `mark_analysis_failed`, `save_gold_labels`, `save_eval_predictions`, `log_llm_usage`, `llm_spend_usd`. Textul scris în coloanele `error` trece prin redactarea cheilor. Setările se citesc cu `from settings import settings` (`backend/settings.py`), nu direct din `os.environ`.

**Chei și loguri.** `settings.redact()` înlocuiește cu `***` valorile cheilor configurate și parametrii de tip `key=` / `token=` din URL-uri. `install_log_redaction()` pune un filtru pe handler-ele de log, care acoperă mesajele și traceback-urile; îl apelează `scripts/_bootstrap.py` și worker-ul (RISKS R-48).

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

**Cum se aplică, de la promptul v2 (mie 09.12):** driverul spune ce înseamnă opinia pentru alegerea unui operator și nu cere ca autorul să declare că pleacă. Modelul decide în ordinea aceasta, iar ordinea are prioritate față de definițiile scurte de mai sus:

1. `NONE`: întrebări, cereri de ajutor, depanare, sfaturi, știri, glume, comentarii despre companie ca afacere (chiar negative).
2. `BARRIER`: ce îl oprește pe autor să schimbe operatorul, fie să plece de la unul (contract, taxă de reziliere, rate), fie să treacă la altul (nu are acoperire sau fibră la adresă, ofertă prea scumpă). Brandul e al operatorului de care ține obstacolul.
3. `PUSH`: orice plângere sau experiență proastă cu un operator, inclusiv sfatul de a-l evita. **Nu înseamnă intenție de plecare**: aceasta rămâne în `churn_intent` și `migration_*`.
4. `PULL`: ceva pozitiv prezentat ca motiv de a alege un operator: recomandare, ofertă lăudată, comparație câștigată.
5. `STAY`: mulțumirea față de operatorul propriu, fără recomandare sau comparație.

Convenția vine din gold set (RISKS R-61). Textele din `taxonomy.yaml` au rămas cele cu care a fost măsurat promptul v2; nu se schimbă fără o nouă evaluare, fiindcă intră în prompt.

## 7. Analiza LLM (Lane 2)

### 7.1 Apelul
- Batch de 20 de mențiuni `{id, source, parent_title, brand_hint, place_city, text}`.
- Output structurat, validat cu schema Pydantic `BatchAnalysis` din `models.py`, prin SDK-ul oficial `anthropic`: `client.messages.create()` cu schema în `output_config.format` (aceeași cerere pe care o construiește `messages.parse()`), apoi `BatchAnalysis.model_validate_json`. Nu folosim `parse()` direct, fiindcă validează în SDK și aruncă eroarea înainte să întoarcă răspunsul, iar consumul unui răspuns invalid nu s-ar mai putea loga. În schema trimisă, toate câmpurile sunt obligatorii, ca valorile implicite din contract să nu treacă drept analiză. Pe Sonnet 5.5 **nu** se trimit `temperature`, `tool_choice` forțat, `budget_tokens` sau prefill: API-ul le respinge cu eroarea 400. Efort scăzut (`output_config.effort`) pentru extracție, `max_tokens` dimensionat generos, iar `stop_reason` se verifică la fiecare răspuns (`refusal`, `max_tokens`). Lane 2 citește documentația din skill-ul `claude-api` înainte să scrie apelul (RISKS R-25).
- System prompt-ul conține: taxonomia, driverele, `brands.yaml` (inclusiv contextul Telekom) și 19 exemple few-shot românești inventate, niciunul din gold set (fără diacritice, argou, sarcasm, comparații între operatori, localități, operatori din afara României, conținut TV). Versiunea curentă e `PROMPT_VERSION = "v2"`, ~13.000 de tokeni. E marcat pentru **prompt caching**.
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
**Decizia echipei (09.12):** extracția pornește direct pe `EXTRACT_MODEL=claude-sonnet-5-5`. `scripts/gold_eval.py --models claude-haiku-5-5,claude-sonnet-5-5` rulează în continuare ambele modele pe gold set și compară acuratețea pe brand, categorie, sentiment, driver și migrare, plus costul per 1.000 de mențiuni. Pașii: `--import-labels <csv>` (validează tot fișierul și salvează totul sau nimic), `--models <id-uri> --estimate` (costul, fără apel), `--models <id-uri>` (aceeași cerere ca în producție, scrie doar în `eval_predictions`, apelurile se loghează cu `purpose=eval` și intră în `ANALYSIS_BUDGET_USD`), `--report [--json]` (acuratețe pe câmp față de pragurile din PRD §7, cost la 1.000 de mențiuni, matrice de confuzie, recomandare). Rezultatul apare pe ecranul „Calitatea datelor” și pe slide-ul „Utilizare AI”. Dacă Sonnet nu încape în buget pentru volumul țintă, orchestratorul propune trecerea pe Haiku (RISKS R-26).

**Măsurat pe gold set (150 de mențiuni, 103 relevante), mie 09.12:** cu promptul v1 niciun model nu trecea pragurile; cu v2 trec amândouă. Sonnet 5.5: relevanță 96,7%, brand 96,1%, categorie 83,5%, sentiment 87,4%, driver 89,3%, ~2,78 $ la 1.000 de mențiuni. Haiku 5.5: 88,0% / 93,2% / 75,7% / 87,4% / 83,5%, ~0,15 $ la 1.000. Rămânem pe Sonnet: Haiku marchează ca relevante 12 din 47 de mențiuni nerelevante, iar la categorie e la doar 5,7 puncte peste prag. Cifrele sunt optimiste, fiindcă regulile v2 au fost scrise pe același set (RISKS R-61).

### 7.5 Buget
Fiecare apel scrie în `llm_usage` prin `db.log_llm_usage()`, cu tokenii din `response.usage`. `input_tokens` nu include tokenii din cache; aceștia se trec separat în `cache_read_tokens` și `cache_write_tokens`. Prețurile stau în `.env`, în USD per milion de tokeni, verificate pe pagina de prețuri Anthropic la 09.12.2026:

| Model | Input | Output | Scriere cache (5 min) | Citire cache |
|---|---|---|---|---|
| `claude-sonnet-5-5` | 2 | 10 | 2,50 | 0,10 |
| `claude-haiku-5-5` | 0,10 | 0,50 | 0,125 | 0,01 |

Din cei 100 $ disponibili: `ANALYSIS_BUDGET_USD=70` pentru extracție, `CHAT_BUDGET_USD=10` pentru „Întreabă datele” și rezumatele de alerte, restul e rezervă pentru demo. Worker-ul se oprește și loghează când ajunge la buget. `scripts/analyze.py --pending --estimate` afișează costul estimat înainte de o rulare mare, fără să apeleze API-ul.

## 8. Agregări
- **Volum (brand B)** = mențiunile relevante distincte care au cel puțin o opinie despre B. E numitorul pentru „% churn” și numărătorul pentru share of voice și zgomot.
- **Share of voice** = volumul brandului / toate mențiunile relevante din filtru. O mențiune poate cita mai multe branduri, deci procentele nu însumează 100%; filtrul `brands` nu schimbă numitorul.
- **Zgomot normalizat** = volumul brandului / clienți (milioane), din `market.yaml`, pe perioada selectată (nu e anualizat). Se raportează și varianta negativă: mențiunile cu cel puțin o opinie sub −0,3. YOXO nu are o cifră separată de clienți, deci zgomotul lui e `null`.
- **Sentiment brand × categorie** = medie(`opinions.sentiment`), cu n. Matricea întoarce doar celulele cu n ≥ 1; interfața completează grila cu „n/a”.
- **Trend** = volum și sentiment mediu pe brand, pe săptămâni care încep lunea (UTC).
- **Subiecte în creștere** = categoriile cu mai multe mențiuni distincte în ultimele 7 zile decât în cele 7 dinainte, primele 5 după creșterea absolută. Fereastra se termină la `to` sau, în lipsa lui, la cea mai nouă mențiune relevantă; pentru un subiect nou, creșterea procentuală e `null`.
- **Rămân / Pleacă** = distribuția categoriilor per driver pentru fiecare brand + citatul cu `confidence` maxim.
- **Migrare** = `analyses` cu `migration_status IN ('declared','considering')` grupate pe (from, to). Motivul dominant = categoria cea mai frecventă printre opiniile PUSH (brand = from) și PULL (brand = to).
- **% churn (brand B)** = mențiunile relevante cu `churn_intent IN ('considering','decided','done')` în care B e operatorul părăsit, împărțite la mențiunile relevante care au cel puțin o opinie despre B. B e „operatorul părăsit” dacă `migration_from = B` sau, când `migration_from` lipsește, dacă B are o opinie cu driver `PUSH` în acea mențiune. Exemplu: din 200 de mențiuni cu opinii despre Vodafone, 30 spun că pleacă sau se gândesc să plece de la Vodafone → 15%.
- **Geografie** = sentiment și % churn pe județ, plus categoria dominantă negativă pe județ. Județele cu n < 10 se estompează.
- **Anomalii** = pe (brand, categorie) și pe (brand, județ): numărul de opinii negative (< −0,3) în ferestre de 6h, comparat cu ultimele 7 zile. z = (x − μ)/σ, cu σ minim 1; alertă dacă z ≥ 2,5 și x ≥ 5. Lungimea ferestrei și a perioadei de referință sunt parametri, ca să poată fi lărgite dacă datele sunt rare (RISKS R-34). Rezumatul se generează cu Sonnet din până la 20 de citate.
- **Date estimate:** mențiunile cu `created_at_estimated=1` nu intră în trenduri și în anomalii, dar rămân în toate celelalte agregări.

## 9. „Întreabă datele” (text-to-SQL)
1. Sonnet primește schema view-urilor `v_mentions` (raw + analyses) și `v_opinions` (opinions + created_at + source + county), dicționarele de branduri, categorii și județe și întrebarea.
2. Generează un singur `SELECT`, care se validează: doar SELECT, doar view-urile permise, `LIMIT 500`.
3. Se execută pe o conexiune SQLite read-only (`mode=ro`).
4. Sonnet formulează răspunsul în română + 3 citate + tipul de grafic (`bar|line|table|map`).
5. Răspunsul se salvează în `ask_cache`, cu întrebarea normalizată drept cheie. Cu internet, răspunsul se recalculează de fiecare dată și suprascrie cache-ul. Cu `DEMO_MODE` sau la o eroare de rețea, se servește răspunsul salvat, marcat în UI ca „răspuns salvat”; pentru o întrebare care nu e în cache, UI-ul spune că e nevoie de internet.

Costul fiecărui apel intră în `llm_usage` cu `purpose='chat'`, iar ruta refuză întrebări noi după ce se atinge `CHAT_BUDGET_USD`.

**Limite de siguranță (mie 09.12, după review):** interogarea trece prin validator, prin autorizatorul SQLite și printr-o conexiune read-only cu limită de timp (5 s). SQLite refuză orice valoare peste 100 KB, tiparele LIKE peste 1.000 de caractere și rezultatele cu peste 100 de coloane; celulele de text se taie la 4.000 de caractere (se termină cu „…”), iar un rezultat peste ~1 milion de caractere se oprește la primele rânduri și răspunsul spune asta. Răspunsurile prea mari nu se salvează în `ask_cache`. Bugetul chat-ului se rezervă înaintea fiecărui apel, sub lacăt.

### 9.1 Căutare semantică (RAG)
- `analysis/rag.py` ține un index vectorial peste mențiunile **relevante**: textul, titlul firului (când textul e scurt) și rezumatul din analiză. Autorul nu intră niciodată în textul vectorizat.
- Modelul de embeddings e local (`EMBED_MODEL`, implicit `google/embeddinggemma-300m`, prin `fastembed`, pe CPU, fără cheie). E descărcat în imaginea Docker la build (`/opt/fastembed`); la rulare nu se descarcă nimic (`HF_HUB_OFFLINE=1`), deci merge și offline. Alt model = imagine reconstruită + `build_index.py --rebuild`.
- Vectorii stau în `mention_embeddings`, în aceeași bază, deci ajung în snapshot. Căutarea e exactă (cosinus calculat în `numpy` peste toți vectorii), cu un adaos lexical fără diacritice; filtre: brand, categorie, sursă, interval de date.
- Comenzi: `python scripts/build_index.py` (incremental; `--status`, `--rebuild`) și `python scripts/search.py "<întrebare>" -k 5`.
- Măsurat pe 15 întrebări reale: 54 din 75 de rezultate (primele 5 pe întrebare) sunt la subiect. Slab la întrebările de tip „brand + acțiune” (portare, prelungire cu telefon).
- Legarea în `ask()`: modelul propune și o frază de căutare, iar rezultatele intră doar ca exemple de citate, nu ca cifre. Orice eroare a căutării înseamnă „fără rezultate”, nu o întrebare eșuată. *(în lucru, mie 21:45)*

## 10. API (FastAPI, prefix `/api`)
| Metodă | Rută | Răspuns |
|---|---|---|
| GET | `/overview?from&to&brands&sources` | `kpis[]` per brand (`n`, `avg_sentiment`, `churn_pct`, `share_of_voice_pct`, `noise_per_million`, `negative_noise_per_million`, `customers_m`, `customers_as_of`), `trend[]` săptămânal, `rising_topics[]` cu `rising_window`, `relevant_total`; `totals` cu `collected`, `candidates`, `analyzed`, `relevant` (starea bazei, cu filtrele de perioadă, sursă și județ) |
| GET | `/matrix?from&to` | `[{brand, category, avg_sentiment, n}]`, doar celulele cu n ≥ 1 |
| GET | `/retention?brand` | `brand` e obligatoriu. `{brand, label, n, stay[], push[], pull[], barrier[]}` + `stay_n`, `push_n`, `pull_n`, `barrier_n`; fiecare motiv are `{category, pct, n, quote, url}` |
| GET | `/migrations?from&to` | `{nodes[], links[{source, target, value, top_reason, top_reason_n}], flows[], declared_n, considering_n, in_chart_n}`. Graficul (`nodes`, `links`) conține doar migrările **declarate** între doi operatori numiți și diferiți; `flows[]` are toate perechile, inclusiv cele „în considerare”, cu latura necunoscută sau cu aceeași origine și destinație, fiecare cu `status` și `in_chart` (pentru tabel) |
| GET | `/geo?brand` | `{coverage, counties[{county, n, avg_sentiment, churn_pct, top_negative_category}], problems[]}`: `coverage` = câte mențiuni au județ cunoscut, `problems` = județele cu probleme per brand. Nu are parametrul `metric`: interfața alege ce colorează |
| GET | `/geo/compare?counties=B,CJ,IS&brand` | `{counties[{county, operators[]}], national{county: null, operators[]}}`: aceleași cifre ca `/geo`, pe operator, pentru 2–4 județe (coduri din `geo_ro.yaml`, în ordinea cerută), alături de toată țara. `national` numără toate mențiunile operatorului, cu sau fără județ cunoscut |
| GET | `/alerts?hours=24` | `{hours, since, as_of, items[], older_n}`: alertele a căror fereastră s-a încheiat (`window_end`) în ultimele `hours` ore; `older_n` = câte alerte mai vechi există |
| GET | `/mentions?brand&category&driver&source&county&q&page&page_size` | `{items[], total, page, page_size, pages}`: mențiuni relevante și analizate, cele mai noi întâi, fiecare cu toate opiniile ei. Acceptă și `migration_from`, `migration_to`, `migration_status` (comentariile din spatele unui flux de migrare). `brand`, `category` și `driver` trebuie să se potrivească pe aceeași opinie; `q` caută fără diacritice în text și în rezumat; `page_size` implicit 20, maximum 100 |
| POST | `/ask` `{question}` | `AskResponse` din `analysis/ask.py`: `{question, answer, sql, columns[], rows[][], chart, quotes[{mention_id, text, url, source, created_at}], cached, model, created_at}`. Erorile vin ca `detail = {code, message, reason}`: 422 = întrebare invalidă sau respinsă, 503 = indisponibil (`reason`: `demo_mode`, `no_api_key`, `budget_exhausted`, `network_error`) |
| POST | `/collect/{source}` | „Refresh live”: inserează o cerere în `collect_requests` și răspunde imediat, cu 202 și `{request_id, status, already_active}` (`already_active` = exista deja o cerere în lucru pentru sursă). Worker-ul o preia și face colectarea și analiza. 409 = `DEMO_MODE` sau sursă oprită; 503 = baza e ocupată |
| GET | `/collect/sources` | `{demo_mode, sources[{source, enabled}]}`: ce surse pot fi reîmprospătate acum |
| GET | `/collect/requests/{id}` | starea cererii: `queued|running|done|failed`, `items_new`, `items_analyzed`, `error` |
| GET | `/market` | conținutul `market.yaml`, plus `segments_meta` = `{as_of, unit, source}` pentru cifrele pe segmente (`null` dacă blocul lipsește) |
| GET | `/quality` | `{sources[], skipped[], runs[], runs_total, llm[], llm_total_usd, budgets, extraction_models[], extract_cost_per_1000_usd, gold}`: volum per sursă, mențiuni sărite pe motiv, rulări, cost Claude pe scop, bugete, metricile gold set și comparația de modele (`analysis.gold_eval.accuracy_report`) |
| GET | `/health` | `{status, demo_mode, mentions, analyzed}` (există din Faza 0) |

API-ul nu apelează colectorii și nu rulează analiza: doar citește și scrie în cele trei tabele tehnice din §5.

**Convenții comune pentru API și frontend.**
- **Filtrele globale** au aceleași nume în URL-ul paginii și în query-ul API: `from` și `to` (zile calendaristice `YYYY-MM-DD`, UTC, ambele incluse; lipsă = fără limită), `brands` și `sources` (liste separate prin virgulă, cu id-urile din `brands.yaml` și din `models.SOURCES`; lipsă = toate), `county` (codul județului din `geo_ro.yaml`, de exemplu `BC`; lipsă = toată țara). Rutele de agregare acceptă toate filtrele, chiar dacă tabelul de mai sus arată doar o parte.
- **Brandurile din KPI-uri** sunt `orange`, `yoxo`, `digi` și `vodafone`, raportate separat; răspunsul include și `parent`, ca interfața să poată grupa YOXO sub Orange. `telekom` (legacy) apare doar în `/migrations` și în `/mentions`.
- **Fără date:** orice agregat vine cu `n`; o valoare care nu se poate calcula e `null`, nu 0, iar listele sunt goale. Baza de date goală înseamnă răspuns 200.
- **Timpul** circulă ca ISO 8601 UTC (cu `Z`); conversia în Europe/Bucharest se face în interfață.
- Un parametru invalid (brand necunoscut, dată greșită, `from` după `to`, cod de județ scris cu litere mici) primește 422.
- **Unități:** procentele sunt în 0..100, cu o zecimală; sentimentul e în −1..1, cu trei zecimale.
- **Etichetele** categoriilor și ale județelor nu vin din API: interfața le ține în `frontend/lib/` (copiate din `taxonomy.yaml` și din GeoJSON-ul județelor).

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

Structura (fără folder `src/`): `frontend/app/` (rutele), `frontend/components/`, `frontend/lib/`, `frontend/types/api.ts` (generat), `frontend/public/geo/` (harta județelor). Doar tema întunecată. Conținutul demonstrativ al template-ului (persoane, companii și cifre fictive) se șterge: pe ecrane apar doar date din API.

Filtrele globale (perioadă, branduri, surse, județ) stau în header și se păstrează în URL. Paleta: fundal `#000000` / `#0A0A0A`, suprafețe `#141414`, borduri `#262626`, accent `#FF7900`, text `#FFFFFF` / `#A3A3A3`.

## 12. Snapshot și demo offline
`scripts/snapshot.py --export [--keep 2]` (logica e în `worker/snapshot.py`):
1. copiază `voc.db` prin API-ul de backup al SQLite într-un fișier temporar din `data/` (în afara folderului comis); merge și cât worker-ul scrie;
2. în copie, scoate sursele oprite (`paused` în `sources.yaml`) cu analizele, opiniile, etichetele, alertele și rulările lor, plus răspunsurile din `ask_cache` care citează o mențiune scoasă și pointerii `duplicate_of` spre ea; golește `raw_json` și `author_hash` și rulează `VACUUM`;
3. trece copia în `journal_mode=DELETE`, ca să fie un singur fișier care se poate deschide read-only;
4. verifică copia: numărătorile pe tabele, `integrity_check`, niciun rând cu `raw_json` sau `author_hash`, nicio valoare scoasă care să se mai poată citi în octeții fișierului;
5. abia apoi mută fișierul în `data/snapshots/voc_<timestamp UTC>.db` și scrie `data/snapshots/latest.json` = `{"file", "created_at", "counts", "excluded_sources"}`; păstrează ultimele `--keep` snapshot-uri.

Un export întrerupt sau cu verificarea eșuată nu lasă nimic în `data/snapshots/`. O bază fără mențiuni (sau doar cu mențiuni din surse oprite) dă eroare și niciun fișier.

`scripts/snapshot.py --import [--file voc_<timestamp>.db] [--force]` instalează un snapshot ca `voc.db`, ca punct de pornire pe altă mașină. Refuză să înlocuiască o bază care are mențiuni fără `--force`; cu `--force`, baza veche rămâne ca `data/voc.bak-<timestamp>.db`. Se oprește fără să mute nimic dacă baza e folosită de alt proces (worker sau API pornit).

Cu `DEMO_MODE=true`, API-ul citește snapshot-ul indicat de `latest.json` (`db.read_path()`), nu face niciun apel în rețea, iar „Întreabă datele” răspunde din `ask_cache` (§9). Frontend-ul nu are dependențe externe la rulare: fonturile și harta sunt locale.

## 13. Pornire: Docker sau nativ
Fișierul real e `docker-compose.yml` din rădăcină. Pe scurt:
```yaml
services:
  api:    {build: ./backend, command: uvicorn api.main:app --host 0.0.0.0 --port 8000, env_file: .env, environment: {DB_PATH: /app/data/voc.db}, volumes: ["./data:/app/data"], ports: ["8000:8000"]}
  worker: {build: ./backend, command: python -m worker.main, env_file: .env, environment: {DB_PATH: /app/data/voc.db}, volumes: ["./data:/app/data"]}
  web:    {build: {context: ./frontend, args: {NEXT_PUBLIC_API_URL: "http://localhost:8000/api"}}, environment: {API_INTERNAL_URL: "http://api:8000/api"}, ports: ["3000:3000"], depends_on: [api]}
```
Browserul cheamă API-ul la `NEXT_PUBLIC_API_URL` (fixat la build). Paginile randate pe server rulează în containerul `web`, unde `localhost` nu e API-ul, așa că serverul Next.js folosește `API_INTERNAL_URL`, citit la rulare; nativ variabila lipsește și se folosește aceeași adresă ca în browser.

**Worker-ul** (`python -m worker.main`) închide la pornire cererile rămase `running`, apoi verifică la 10 secunde coada `collect_requests`: pentru fiecare cerere colectează sursa (`refresh_limit`, `refresh_since_days` din `sources.yaml`), apoi pornește `analysis.extract.run_pending(batch_size=20, concurrency=5)` pe mențiunile în așteptare și scrie starea finală (`done` / `failed`, `items_new`, `items_analyzed`, `error`). Cu `DEMO_MODE=true` nu colectează și nu analizează.

**Colectarea programată** (`worker/schedule.py`) e opțională, pe sursă: `schedule_minutes` (≥ 15) în `sources.yaml`; implicit e oprită. E pornită doar la YouTube: o rulare pe oră, cu 2 interogări din listă prin rotație (fiecare interogare revine la 6 ore), cel mult 20 de videoclipuri și un plafon de 6.500 de unități de cotă pe zi pentru rulările programate (rămân ~3.000 pentru „Refresh live”, din 9.500 utilizabile). Rulările programate trec prin `get_collector` și `run_collector`, deci `enabled`, `paused` și `DEMO_MODE` se aplică la fel; sursele plătite (Apify) cer în plus `schedule_allow_paid: true`, care nu e pus nicăieri. **O rulare programată doar colectează, nu pornește analiza** (RISKS R-53; comutatorul e `ANALYZE_AFTER_SCHEDULED_RUN`). Coada „Refresh live” și rulările programate împart un singur lacăt (un singur proces care scrie): cine îl găsește ocupat sare peste runda aceea. Prima rulare programată pornește la 60–120 de secunde după start. Contorul de cotă e în memorie și se resetează la repornirea worker-ului.
**Nativ, fără Docker** (așa se lucrează pe laptopul de dezvoltare): un mediu virtual Python 3.12 în `.venv/` din rădăcină și `npm install` în `frontend/`, apoi trei terminale:
```powershell
cd backend; ..\.venv\Scripts\python -m uvicorn api.main:app --port 8000 --reload
cd backend; ..\.venv\Scripts\python -m worker.main
cd frontend; npm run dev
```
Scripturile din `backend/scripts/` încep cu `import _bootstrap`, care pune `backend/` pe `sys.path` și trece consola pe UTF-8 (consola Windows e implicit cp1250 și crapă la „ș” și „ț”).

## 14. Variabile de mediu (`.env.example`)
Sursa de adevăr e `.env.example` din rădăcină. Se citesc prin `backend/settings.py`; o valoare goală înseamnă „nesetat”.
```
ANTHROPIC_API_KEY=                    # se acceptă și sub numele PMH_ANTHROPIC_API_KEY, care are prioritate
CLAUDE_API_BASE_URL=                  # implicit https://api.anthropic.com; dat explicit clientului (RISKS R-46)
APIFY_TOKEN=
YOUTUBE_API_KEY=
BRAND24_API_KEY=                      # opțional: Brand24 intră ca export Excel în data/imports/brand24/
AUTHOR_HASH_SALT=
EXTRACT_MODEL=claude-sonnet-5-5
CHAT_MODEL=claude-sonnet-5-5
PRICE_{IN,OUT,CACHE_WRITE,CACHE_READ}_PER_MTOK_{SONNET,HAIKU}=   # 8 variabile, valorile din §7.5
ANALYSIS_BUDGET_USD=70
CHAT_BUDGET_USD=10
APIFY_BUDGET_USD=10
DEMO_MODE=false
DB_PATH=                              # implicit <repo>/data/voc.db; docker-compose pune /app/data/voc.db
NEXT_PUBLIC_API_URL=http://localhost:8000/api   # citit de Next.js la build
API_INTERNAL_URL=                     # doar în Docker: adresa API-ului văzută din containerul web (§13)
```
Bugetele trebuie să fie numere finite, ≥ 0.
`scripts/check_env.py` afișează numele setărilor care lipsesc, niciodată valorile.
