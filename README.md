# Port Me Happy!

Radar „Voice of Customer” pentru Orange (inclusiv YOXO), Digi și Vodafone: mențiuni reale în limba română, din România, analizate cu Claude și afișate într-un dashboard comparativ cu hartă, alerte și chat „Întreabă datele”. Proiect de hackathon, rulează doar local.

| Vrei să afli | Citește |
|---|---|
| regulile proiectului și cine deține ce | [CLAUDE.md](CLAUDE.md) |
| arhitectura pe o pagină | [docs/ARHITECTURE-ESSENTIALS.md](docs/ARHITECTURE-ESSENTIALS.md) |
| arhitectura completă | [docs/ARHITECTURE.md](docs/ARHITECTURE.md) |
| ecranele și planul de execuție | [docs/PRD.md](docs/PRD.md) |
| riscuri, buguri, decizii | [docs/RISKS.md](docs/RISKS.md) |
| unde a rămas lucrul | [docs/ORCHESTRATOR.md](docs/ORCHESTRATOR.md) |

## 1. Chei

Copiază `.env.example` în `.env` și completează cheile. `.env` nu se comite niciodată.

Verificarea de mai jos afișează doar **numele** setărilor care lipsesc, niciodată valorile:

```powershell
cd backend
..\.venv\Scripts\python scripts\check_env.py
```

## 2a. Pornire cu Docker

```bash
docker compose up --build        # web :3000, api :8000, worker
```

## 2b. Pornire nativă (fără Docker)

Ai nevoie de Python 3.12 și Node.js 20.9 sau mai nou.

O singură dată, din rădăcina repo-ului:

```powershell
py -3.12 -m venv .venv
.venv\Scripts\python -m pip install -r backend\requirements.txt
npm --prefix frontend install
```

Apoi, în trei terminale:

```powershell
cd backend; ..\.venv\Scripts\python -m uvicorn api.main:app --port 8000 --reload
cd backend; ..\.venv\Scripts\python -m worker.main
cd frontend; npm run dev
```

Pe Linux sau macOS, înlocuiește `.venv\Scripts\python` cu `.venv/bin/python`.

Verificare: <http://localhost:8000/api/health> răspunde cu `"status": "ok"`, iar dashboard-ul e la <http://localhost:3000>.

## 3. Comenzi uzuale

Toate se rulează din `backend/`. În Docker, pune în față `docker compose run --rm worker` și folosește `python` simplu.

```powershell
..\.venv\Scripts\python scripts\collect.py --source youtube --limit 500
..\.venv\Scripts\python scripts\collect.py --all
..\.venv\Scripts\python scripts\analyze.py --pending --estimate                 # costul, fără apel
..\.venv\Scripts\python scripts\analyze.py --pending --batch-size 20
..\.venv\Scripts\python scripts\gold_eval.py --export-sample 150                # fișierul de etichetat
..\.venv\Scripts\python scripts\gold_eval.py --import-labels ..\data\gold\gold_sample.csv
..\.venv\Scripts\python scripts\gold_eval.py --models claude-haiku-5-5,claude-sonnet-5-5
..\.venv\Scripts\python scripts\gold_eval.py --report
..\.venv\Scripts\python scripts\snapshot.py --export
..\.venv\Scripts\python scripts\snapshot.py --import                            # pe o mașină nouă
..\.venv\Scripts\python -m pytest
```

`collect.py --all` pornește doar sursele cu `enabled: true` din `backend/config/sources.yaml`; o sursă cu `paused` nu pornește deloc.

După orice schimbare de rută în API:

```powershell
cd backend; ..\.venv\Scripts\python scripts\export_openapi.py
cd frontend; npm run gen:types
```

Înainte de commit în frontend: `npm run typecheck` și `npm run lint`.

## 4. Date

- `data/voc.db` este baza de date locală (SQLite). Nu se comite.
- `data/snapshots/` conține copiile care se comit: fără payload-ul brut al surselor, fără hash-urile de autor și fără sursele oprite. Cu `DEMO_MODE=true` în `.env`, API-ul citește ultimul snapshot și nu face niciun apel în rețea. Pe o mașină nouă, `snapshot.py --import` instalează ultimul snapshot ca `data/voc.db`.
- `data/imports/` este pentru exporturile primite manual (de exemplu Brand24). Nu se comite.

## 5. Surse pentru geografie

Lista județelor și a orașelor vine din [romania-geo-data](https://github.com/Gabrieldevro/romania-geo-data) (date INS SIRUTA). Contururile județelor vin din [geoBoundaries](https://www.geoboundaries.org) (gbOpen ROU ADM1, licență CC BY 4.0). Detalii în [backend/config/geo/README.md](backend/config/geo/README.md).
