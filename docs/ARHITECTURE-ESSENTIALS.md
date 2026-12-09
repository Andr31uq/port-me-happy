# ARHITECTURE-ESSENTIALS — Port Me Happy! (o pagină)

> Rezumatul pe care îl citește orice agent înainte de un task. Detaliile sunt în `ARHITECTURE.md` (secțiunea e trecută în paranteză).

## Fluxul
**Surse → Collectors → `raw_mentions` → pre-filtru (brand + limba ro) → Claude (JSON validat) → `analyses` + `opinions` → FastAPI → Next.js/TS.**
Rulează local, nativ sau cu `docker compose up` (procese: `web` :3000, `api` :8000, `worker`). DB: SQLite în `./data/voc.db`. (§1, §13)
Pre-filtrul: (alias de brand în text **sau** `brand_hint`) + limba română + cel puțin 15 caractere. Restul devin `skipped`, cu `skip_reason`. (§4)

## Surse (§3)
- **Tier 1:** YouTube (API oficial), Reddit (Apify), Trustpilot (Apify), Google Maps magazine (Apify), Facebook (Apify), Instagram (Apify), Brand24 (import export).
- **Tier 2:** Forum Softpedia (scraper propriu, cu robots.txt și 1 req/2 s). **Oprită** până la decizia din RISKS R-43: nu se colectează și nu intră în snapshot.
- Doar România, doar limba română. Reddit **nu** prin API oficial.

## Branduri (§3)
Orange (+ YOXO ca sub-brand), Digi, Vodafone. **Telekom** apare doar ca nod de origine în migrări: din 1 octombrie 2025, abonații lui au trecut la Vodafone, iar cei prepaid la Digi.

## Ce extrage LLM-ul din fiecare mențiune (§7)
`is_relevant`, `emotion`, `urgency`, `churn_intent`, `migration{from,to,status}`, `segment` (b2c/b2b/prepay), `life_stage`, `location_mentioned` → `county`, `sarcasm`, `summary`, `confidence` + o listă de **opinii** `{brand, service, category, sentiment, driver, evidence}`.
- 15 categorii (preț, rețea, internet, customer care, …); drivere: **PUSH / PULL / STAY / BARRIER / NONE**.
- `evidence` = citat exact din text. Câmpurile „declarate” rămân `unknown` dacă nu sunt spuse explicit. **Vârsta nu se extrage.**

## Modele și buget (§7.4, §7.5)
`EXTRACT_MODEL` și `CHAT_MODEL` = Sonnet 5.5 (decizia echipei); comparația Haiku vs Sonnet pe gold set rămâne pentru ecranul de calitate și pentru slide. Apelul folosește output structurat prin SDK-ul `anthropic`, fără `temperature` și fără tool forțat. Fiecare apel se loghează în `llm_usage`. Worker-ul se oprește la `ANALYSIS_BUDGET_USD=70`, chat-ul la `CHAT_BUDGET_USD=10`.

## Cod comun (§5, §14)
- `backend/db/db.py`: conexiuni, upsert, `save_analysis`, `log_llm_usage`. Nu scrie SQL de inserare în altă parte.
- `backend/settings.py`: `from settings import settings`. Nu citi `.env` sau `os.environ` direct.
- API-ul citește read-only și scrie doar în `collect_requests`, `llm_usage`, `ask_cache`.

## Date de piață (§3)
`market.yaml`: clienți mobil (Orange 9 mil. la 30.06.2026; Digi 8,8 mil. și Vodafone 7,548 mil. la 30.09.2026) + segmente B2C/B2B/prepay (ANCOM, final 2025). Se folosesc pentru **zgomot per 1M clienți** și context pe segmente. Datele de referință diferă, deci afișăm data lângă fiecare cifră.

## Ecrane (§11)
Overview · Matrice competitivă · Rămân/Pleacă · Migrare (Sankey) · Geografie (hartă pe județe) · Alerte · Explorer + Chat (text-to-SQL) · Calitatea datelor.

## Reguli de aur
1. Doar date reale; fixtures doar exportate din DB.
2. Contractul `backend/db/schema.sql` + `models.py` nu se schimbă fără orchestrator.
3. Tipurile TS se generează din OpenAPI, nu se scriu de mână.
4. Autor = hash; fără nume, poze, profiluri sau vârstă. `raw_json` rămâne doar în DB-ul local.
5. Fiecare lane lucrează doar în folderele lui (CLAUDE.md).
