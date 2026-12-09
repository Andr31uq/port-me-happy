# CLAUDE.md — Port Me Happy!

> Reguli pentru Claude Code. Le citești la începutul fiecărei sesiuni.
> Ordinea de citire: **acest fișier → `docs/ARHITECTURE-ESSENTIALS.md` → secțiunea relevantă din `docs/ARHITECTURE.md` → task-ul tău din `docs/PRD.md` §9 → `docs/RISKS.md`.**

## Ce construim
Colectăm **date reale** în română, din România, de pe social media și site-uri de recenzii, despre Orange (inclusiv YOXO), Digi și Vodafone. Fiecare mențiune trece prin Claude, care extrage brandul, serviciul, categoria, sentimentul, driverul de decizie (PUSH / PULL / STAY / BARRIER), migrarea declarată și județul. Rezultatele se afișează într-un dashboard comparativ cu hartă, alerte și chat „Întreabă datele”.

**Deadline: joi 10.12.2026, 17:00.** Code freeze la 15:00. Rulăm **doar local**.

## Documente
| Fișier | Rol |
|---|---|
| `CLAUDE.md` | reguli, lane-uri, comenzi (acesta) |
| `docs/PRD.md` | produs, ecrane, criterii de acceptare, **plan de execuție cu checkbox-uri (§9)** |
| `docs/ARHITECTURE.md` | arhitectura completă: surse, schema DB, prompt, API, Docker |
| `docs/ARHITECTURE-ESSENTIALS.md` | rezumatul de o pagină |
| `docs/RISKS.md` | riscuri, buguri probabile, decizii, cereri între lane-uri |

## Structura repo-ului
```
/backend                 # Python 3.12
  /collectors            # Lane 1
  /analysis              # Lane 2: prompt, extract, gold_eval, anomalies, ask (text-to-SQL)
  /api                   # Lane 3: FastAPI read-only
  /worker                # scheduler (APScheduler) care apelează collectors + analysis
  /db                    # CONTRACT: schema.sql, models.py, db.py (orchestrator)
  /config                # brands.yaml, taxonomy.yaml, sources.yaml, market.yaml, geo_ro.yaml
  /scripts               # collect.py, analyze.py, gold_eval.py, snapshot.py
  /tests
  Dockerfile
/frontend                # Lane 3: TypeScript, Next.js, template 21st.dev dashboard-3
  /src/types/api.ts      # GENERAT din OpenAPI, nu se editează de mână
  Dockerfile
/data                    # volum Docker: voc.db (nu se comite), snapshots/ (se comite)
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
docker compose run --rm worker pytest
cd frontend && npm run gen:types                            # după orice schimbare de rută în API
cd frontend && npm run typecheck && npm run lint
```

## Lane-uri (agenți în paralel)
| Lane | Agent | Deține | Nu atinge |
|---|---|---|---|
| 0 | **Orchestrator (Andrei)** | `backend/db/`, `backend/config/` (în afară de `sources.yaml`), `docker-compose.yml`, `docs/`, `CLAUDE.md`, `.env.example` | — |
| 1 | **Collector** | `backend/collectors/`, `backend/config/sources.yaml`, `scripts/collect.py`, `scripts/snapshot.py`, `backend/worker/` | analysis, api, frontend |
| 2 | **Analyst** | `backend/analysis/`, `scripts/analyze.py`, `scripts/gold_eval.py` | collectors, frontend |
| 3 | **Dashboard** | `backend/api/`, `frontend/` | collectors, analysis (doar citește din DB) |

Ai nevoie de ceva din alt lane? Scrii în `docs/RISKS.md` §6 („Cereri între lane-uri”) și continui cu altceva. **Contractul** (`backend/db/schema.sql` + `models.py`) nu se modifică fără orchestrator, iar orice schimbare se trece în ARHITECTURE.md.

## Reguli obligatorii
1. **Doar date reale.** Fără date generate sau mock pe ecrane. Fixtures doar exportate din DB-ul real.
2. **Doar România, doar limba română.** Mențiunile non-ro se marchează nerelevante.
3. **Secrete doar în `.env`**, care nu se comite niciodată.
4. **GDPR:** autorul se salvează doar ca hash. Fără nume, poze, profiluri. **Nu colectăm și nu estimăm vârsta** (RISKS.md R-07). `segment`, `life_stage` și localitatea se extrag doar când sunt declarate explicit în text. `personalData=false` la actorii Apify.
5. **Scraping responsabil:** Meta, Reddit, Trustpilot și Google Maps doar prin actori Apify, fără conturi proprii. Softpedia: robots.txt, ≤ 1 req/2 s, User-Agent identificabil.
6. **Buget:** fiecare apel Claude se loghează în `llm_usage`. Worker-ul se oprește la `ANALYSIS_BUDGET_USD`. Fiecare rulare Apify are `maxItems`, iar costul estimat se loghează în `collection_runs`.
7. **Idempotență:** upsert după `id = sha1(source:external_id)`.
8. **LLM:** modelele se citesc din `.env` (`EXTRACT_MODEL`, `CHAT_MODEL`), nu sunt hardcodate. Output-ul e validat cu Pydantic, cu un retry. Rezultatele nu se inventează niciodată.
9. **TypeScript strict** în frontend (`"strict": true`), fără `any` pe datele din API; tipurile vin din `npm run gen:types`.
10. **Limba:** UI-ul în română; codul, variabilele și commit-urile în engleză.
11. **Commit-uri mici, cu prefixul lane-ului:** `[collect]`, `[analysis]`, `[api]`, `[ui]`, `[infra]`.
12. **Nu bloca alt lane.** Dacă o sursă sau un API nu merge după 2 încercări, notezi în RISKS.md §5 și treci mai departe.

## Definition of Done
- Rulează cu `docker compose`, fără pași manuali nedocumentați.
- Are cel puțin un test sau un script de verificare.
- Erorile de rețea și API sunt prinse și logate, fără să oprească tot pipeline-ul.
- Task-ul e bifat în `docs/PRD.md` §9, iar bugurile găsite sunt trecute în `docs/RISKS.md` §4.

## Design (Lane 3)
- Paleta: fundal `#000000` / `#0A0A0A`, suprafețe `#141414`, borduri `#262626`, accent `#FF7900`, text `#FFFFFF` / `#A3A3A3`.
- Culorile brandurilor doar pentru serii de date: Orange `#FF7900`, YOXO `#FFB066`, Digi `#1E88E5`, Vodafone `#E60000`, Telekom (legacy) `#E20074`.
- Pornim de la template-ul 21st.dev din `/frontend`: păstrăm layout-ul și componentele și înlocuim conținutul cu cele 8 ecrane din PRD §6.
