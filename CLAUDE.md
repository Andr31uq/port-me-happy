# CLAUDE.md — Port Me Happy!

> Reguli pentru Claude Code. Le citești la începutul fiecărei sesiuni.
> Ordinea de citire: **acest fișier → `docs/ARHITECTURE-ESSENTIALS.md` → secțiunea relevantă din `docs/ARHITECTURE.md` → task-ul tău din `docs/PRD.md` §9 → `docs/RISKS.md`.**

## Ce construim
Colectăm **date reale** în română, din România, de pe social media și site-uri de recenzii, despre Orange (inclusiv YOXO), Digi și Vodafone. Fiecare mențiune trece prin Claude, care extrage brandul, serviciul, categoria, sentimentul, driverul de decizie (PUSH / PULL / STAY / BARRIER), migrarea declarată și județul. Rezultatele se afișează într-un dashboard comparativ cu hartă, alerte și chat „Întreabă datele”.

**Deadline: joi 10.12.2026, 17:00.** Code freeze la 15:00. Rulăm **doar local**: nativ (fără Docker) sau cu `docker compose`. Laptopul de lucru nu are Docker, deci acolo se lucrează nativ; pornirea în containere se verifică pe alt calculator.

## Documente
| Fișier | Rol |
|---|---|
| `CLAUDE.md` | reguli, lane-uri, comenzi (acesta) |
| `docs/PRD.md` | produs, ecrane, criterii de acceptare, **plan de execuție cu checkbox-uri (§9)** |
| `docs/ARHITECTURE.md` | arhitectura completă: surse, schema DB, prompt, API, Docker |
| `docs/ARHITECTURE-ESSENTIALS.md` | rezumatul de o pagină |
| `docs/RISKS.md` | riscuri, buguri probabile, decizii, cereri între lane-uri |
| `docs/ORCHESTRATOR.md` | starea curentă, regulile de orchestrare, deciziile și echipa de agenți |
| `README.md` | pornire nativă și cu Docker, comenzi uzuale |

## Structura repo-ului
```
/backend                 # Python 3.12
  /collectors            # Lane 1
  /analysis              # Lane 2: prompt, extract, gold_eval, anomalies, ask (text-to-SQL)
  /api                   # Lane 3: FastAPI; citește read-only, scrie doar în collect_requests, llm_usage, ask_cache
  /worker                # scheduler (APScheduler) care apelează collectors + analysis
  /db                    # CONTRACT: schema.sql, models.py, db.py (orchestrator)
  /config                # brands.yaml, taxonomy.yaml, sources.yaml, market.yaml, geo_ro.yaml, geo/ (GeoJSON județe + surse)
  /scripts               # collect.py, analyze.py, gold_eval.py, snapshot.py, export_openapi.py, check_env.py, _bootstrap.py
  /tests                 # fiecare lane își adaugă fișierele: test_collectors_*, test_analysis_*, test_api_*
  settings.py            # setările din .env: `from settings import settings` (orchestrator)
  openapi.json           # GENERAT de scripts/export_openapi.py, se comite
  Dockerfile
/frontend                # Lane 3: TypeScript, Next.js 16, template Efferd dashboard-3; fără folder src/
  /app                   # rutele (App Router)
  /components
  /types/api.ts          # GENERAT din OpenAPI, nu se editează de mână
  /public/geo            # ro_counties.geojson (harta județelor)
  Dockerfile
/data                    # voc.db (nu se comite), snapshots/ (se comite, fără raw_json), imports/ (nu se comite)
/docs
docker-compose.yml
.env.example
```

## Comenzi
```bash
docker compose up --build                                   # tot: web :3000, api :8000, worker
docker compose run --rm worker python scripts/collect.py --source youtube --limit 500
docker compose run --rm worker python scripts/collect.py --all
docker compose run --rm worker python scripts/analyze.py --pending --batch-size 20
docker compose run --rm worker python scripts/gold_eval.py --models claude-haiku-5-5,claude-sonnet-5-5
docker compose run --rm worker python scripts/snapshot.py --export
docker compose run --rm worker pytest                             # codul din imagine (după build)
docker compose run --rm dev pytest                                # codul din folderul de lucru, necomis (profil dev)
docker compose run --rm worker python scripts/export_openapi.py   # după orice schimbare de rută în API, apoi:
cd frontend && npm run gen:types
cd frontend && npm run typecheck && npm run lint
```

**Nativ, fără Docker** (PowerShell, din rădăcina repo-ului; mediul virtual e `.venv/`). Aceleași scripturi, rulate din `backend/` cu Python-ul din `.venv`:
```powershell
cd backend; ..\.venv\Scripts\python -m uvicorn api.main:app --port 8000 --reload   # api
cd backend; ..\.venv\Scripts\python -m worker.main                                # worker
cd frontend; npm run dev                                                          # web
cd backend; ..\.venv\Scripts\python scripts\collect.py --source youtube --limit 500
cd backend; ..\.venv\Scripts\python scripts\check_env.py                          # ce chei lipsesc (doar nume)
cd backend; ..\.venv\Scripts\python -X utf8 -m pytest
```

## Lane-uri (agenți în paralel)
| Lane | Agent | Deține | Nu atinge |
|---|---|---|---|
| 0 | **Orchestrator (Andrei)** | `backend/db/`, `backend/config/` (în afară de `sources.yaml`), `backend/settings.py`, `scripts/_bootstrap.py`, `scripts/check_env.py`, `scripts/export_openapi.py`, `backend/requirements.*`, Dockerfile-urile, `docker-compose.yml`, `docs/`, `CLAUDE.md`, `README.md`, `.env.example`, `.claude/` | — |
| 1 | **Collector** | `backend/collectors/`, `backend/config/sources.yaml`, `scripts/collect.py`, `scripts/snapshot.py`, `backend/worker/` | analysis, api, frontend |
| 2 | **Analyst** | `backend/analysis/`, `scripts/analyze.py`, `scripts/gold_eval.py` | collectors, frontend |
| 3 | **Dashboard** | `backend/api/`, `frontend/` | collectors, analysis (doar citește din DB) |

Ai nevoie de ceva din alt lane (inclusiv o dependență nouă în `requirements.in` sau o setare nouă în `settings.py`)? Scrii în `docs/RISKS.md` §6 („Cereri între lane-uri”) și continui cu altceva. **Contractul** (`backend/db/schema.sql` + `models.py`) nu se modifică fără orchestrator, iar orice schimbare se trece în ARHITECTURE.md.

## Reguli obligatorii
1. **Doar date reale.** Fără date generate sau mock pe ecrane. Fixtures doar exportate din DB-ul real.
2. **Doar România, doar limba română.** Mențiunile non-ro se marchează nerelevante.
3. **Secrete doar în `.env`**, care nu se comite niciodată.
4. **GDPR:** autorul se salvează doar ca hash. Fără nume, poze, profiluri. **Nu colectăm și nu estimăm vârsta** (RISKS.md R-07). `segment`, `life_stage` și localitatea se extrag doar când sunt declarate explicit în text. `personalData=false` la actorii Apify. Payload-ul brut al surselor (`raw_json`) rămâne doar în `data/voc.db` local: nu ajunge în snapshot-uri, în răspunsurile API sau în view-uri. `data/imports/` nu se comite.
5. **Scraping responsabil:** Meta, Reddit, Trustpilot și Google Maps doar prin actori Apify, fără conturi proprii. Softpedia: robots.txt, ≤ 1 req/2 s, User-Agent identificabil.
6. **Buget:** fiecare apel Claude se loghează în `llm_usage`. Worker-ul se oprește la `ANALYSIS_BUDGET_USD`, iar chat-ul la `CHAT_BUDGET_USD`. Fiecare rulare Apify are `maxItems`, iar costul estimat se loghează în `collection_runs`.
7. **Idempotență:** upsert după `id = sha1(source:external_id)`.
8. **LLM:** modelele se citesc din `.env` (`EXTRACT_MODEL`, `CHAT_MODEL`), nu sunt hardcodate. Output-ul e validat cu Pydantic, cu un retry. Rezultatele nu se inventează niciodată.
9. **TypeScript strict** în frontend (`"strict": true`), fără `any` pe datele din API; tipurile vin din `npm run gen:types`.
10. **Limba:** UI-ul în română; codul, variabilele și commit-urile în engleză.
11. **Commit-uri mici, cu prefixul lane-ului:** `[collect]`, `[analysis]`, `[api]`, `[ui]`, `[infra]`.
12. **Nu bloca alt lane.** Dacă o sursă sau un API nu merge după 2 încercări, notezi în RISKS.md §5 și treci mai departe.

## Definition of Done
- Rulează nativ și cu `docker compose`, fără pași manuali nedocumentați.
- Are cel puțin un test sau un script de verificare.
- Erorile de rețea și API sunt prinse și logate, fără să oprească tot pipeline-ul.
- Task-ul e bifat în `docs/PRD.md` §9, iar bugurile găsite sunt trecute în `docs/RISKS.md` §4.

## Design (Lane 3)
- Paleta: fundal `#000000` / `#0A0A0A`, suprafețe `#141414`, borduri `#262626`, accent `#FF7900`, text `#FFFFFF` / `#A3A3A3`.
- Culorile brandurilor doar pentru serii de date: Orange `#FF7900`, YOXO `#FFB066`, Digi `#1E88E5`, Vodafone `#E60000`, Telekom (legacy) `#E20074`.
- Pornim de la template-ul Efferd `dashboard-3` din `/frontend`: păstrăm layout-ul și componentele și înlocuim conținutul cu cele 8 ecrane din PRD §6. Conținutul demonstrativ al template-ului (persoane, companii și cifre fictive) se șterge.
- Doar tema întunecată. Fonturi și hartă locale, fără resurse încărcate de pe internet la rulare.
- Înainte de a scrie cod în `/frontend`, citește `frontend/AGENTS.md`: versiunea de Next.js e nouă și diferă de ce știi.
