# RISKS — Port Me Happy!

> Registrul de riscuri, buguri probabile și decizii. Orice agent care dă peste o problemă o trece aici (în secțiunea §4 sau §5) **înainte** să o ocolească.
> Severitate: 🔴 blochează demo-ul · 🟠 afectează calitatea · 🟡 cosmetic

## 1. Riscuri de date și surse
| ID | Sev. | Risc | Mitigare | Responsabil |
|---|---|---|---|---|
| R-01 | 🔴 | API-ul oficial Reddit cere aprobare manuală pentru aplicații noi | Reddit doar prin actori Apify (principal + rezervă) | Lane 1 |
| R-02 | 🟠 | Un actor Apify cade, își schimbă input-ul sau output-ul | `fallback_actor` în `sources.yaml`; mapare defensivă a câmpurilor (`.get()`), testată pe un sample salvat | Lane 1 |
| R-03 | 🟠 | Volum mic pentru un brand sau pentru un județ | Surse suplimentare (Google Maps în toate județele, Softpedia); UI-ul estompează n < 10 | Lane 1 / 3 |
| R-04 | 🟠 | Comentariile de pe paginile oficiale sunt dominate de concursuri („particip”, tag-uri) | Pre-filtru: lungime ≥ 15 caractere, fără comentarii doar cu mențiuni @; LLM `is_relevant` | Lane 1 / 2 |
| R-05 | 🟠 | Duplicate între surse (Brand24 vs Apify, repostări) | `text_norm_hash` + dedup înainte de analiză | Lane 1 |
| R-06 | 🟡 | Quota YouTube (10.000 unități/zi) se termină din cauza `search.list` | Cache pe ID-urile de video; căutări puține, comentarii multe | Lane 1 |
| R-07 | 🟠 | **Vârsta autorilor**: nu e disponibilă public pe nicio sursă, iar estimarea ei din text sau poze e nesigură și înseamnă profilare cu date personale (GDPR) | **Nu colectăm și nu estimăm vârsta.** Alternativă: `life_stage` și `segment`, doar când sunt **declarate explicit** de autor („sunt student”, „am firmă”) | Lane 2 |
| R-08 | 🟠 | Geografia lipsește pentru majoritatea comentariilor de pe social media | Sursa sigură e Google Maps (adresa magazinului); din text, doar localități explicite. Afișăm „% mențiuni cu județ cunoscut” | Lane 1 / 2 |
| R-09 | 🟠 | Datele de piață au date de referință diferite (Orange 30.06.2026; Digi și Vodafone 30.09.2026), iar suma segmentelor nu e egală cu totalul raportat (probabil SIM-uri IoT/M2M și diferențe de metodologie) | Afișăm sursa și data lângă fiecare cifră; folosim totalurile doar pentru normalizare, nu adunăm segmentele cu totalurile | Lane 3 |
| R-10 | 🟡 | „Telekom” apare în comentarii vechi ca operator activ | Brand `telekom` marcat `legacy`, doar ca origine de migrare; nu apare în KPI-uri | Lane 2 / 3 |

## 2. Riscuri de analiză (LLM)
| ID | Sev. | Risc | Mitigare |
|---|---|---|---|
| R-11 | 🟠 | Sarcasm („mersi Orange, iar n-am semnal 🙃”) clasificat pozitiv | Few-shot cu sarcasm, câmpul `sarcasm`, verificare pe gold set |
| R-12 | 🟠 | „orange” = fructul sau culoarea | `is_relevant` + exemple negative în few-shot |
| R-13 | 🟠 | Migrare inventată din aluzii vagi | Migrare doar dacă e afirmată explicit; `evidence` verificat ca fragment exact |
| R-14 | 🟠 | Confuzie între brand-ul despre care se vorbește și brand-ul paginii pe care e comentariul | Opiniile sunt per brand menționat; `brand_hint` e doar context |
| R-15 | 🔴 | Bugetul Claude (100 $) se consumă înainte de demo | `llm_usage` + `ANALYSIS_BUDGET_USD=70`; pre-filtrul taie textele irelevante; prompt caching; batch de 20 |
| R-16 | 🟠 | Output JSON invalid sau trunchiat la batch-uri mari | Tool use cu schema; `max_tokens` dimensionat; batch-ul se împarte la jumătate la eșec |
| R-17 | 🟠 | Text-to-SQL generează interogări greșite sau periculoase | Doar SELECT pe view-uri, conexiune RO, `LIMIT`; SQL-ul se afișează pentru transparență; 10 întrebări de test |

## 3. Riscuri tehnice și de demo
| ID | Sev. | Risc | Mitigare |
|---|---|---|---|
| R-18 | 🔴 | Internetul pică la eveniment | Snapshot + `DEMO_MODE=1`, testat offline |
| R-19 | 🟠 | Conflicte între agenții care lucrează în paralel | Lane-uri pe foldere separate; contractul DB e deținut de orchestrator; commit-uri mici cu prefix |
| R-20 | 🟠 | `database is locked` în SQLite (worker scrie, api citește) | WAL, `busy_timeout=5000`, un singur writer (worker-ul) |
| R-21 | 🟠 | Tipurile TS se desincronizează de API | `npm run gen:types` din OpenAPI după fiecare schimbare de rută |
| R-22 | 🟡 | Docker lent pe laptop (build-uri Next.js) | În dev: volum pe cod + hot reload; build-ul de producție doar pentru demo |
| R-23 | 🟠 | Cifrele de pe slide-uri nu se potrivesc cu dashboard-ul | Slide-urile se fac din snapshot-ul final, nu din date intermediare |
| R-24 | 🟡 | ~~Numele „Port Me Maybe” face trimitere la un titlu de melodie~~ | **Închis:** numele final e „Port Me Happy!” |

## 4. Buguri probabile (de verificat explicit)
- [ ] Fusuri orare: sursele dau ore UTC sau locale amestecate. Totul se normalizează în UTC la ingestie și se afișează în Europe/Bucharest.
- [ ] Diacritice: ș/ş și ț/ţ (cedilla vs comma). Normalizare înainte de regex și de hash.
- [ ] Emoji și caractere speciale care rup CSV-ul Brand24 la import.
- [ ] Paginare Apify: datasetul se citește complet (`offset`/`limit`), nu doar primele 1.000 de rânduri.
- [ ] Mențiuni cu `created_at` lipsă: se folosește data postării părinte, cu flag; altfel se exclud din trenduri.
- [ ] Sankey cu bucle (from == to) sau noduri `unknown` → se exclud din grafic, dar rămân în tabel.
- [ ] Heatmap cu celule goale → afișăm „n/a”, nu 0.
- [ ] Z-score cu σ = 0 (baseline constant) → împărțire la zero; folosim σ minim 1.

## 5. Blocaje și decizii
<!-- Format: [zi oră] problema → decizia · cine -->
- [mie 13:00] API Reddit închis pentru aplicații noi → Reddit prin Apify · orchestrator
- [mie 13:10] Vârsta autorilor nu se colectează (R-07) → `life_stage` / `segment` doar declarate · orchestrator
- [mie 13:10] Rulăm doar local, fără deploy · echipa
- [mie 13:10] Limba: doar română; geografie: doar România · echipa
- [mie 14:03] Numele final e „Port Me Happy!” (R-24 închis) · echipa
- [mie 14:03] Documentele stau în `docs/`; template-ul de frontend e arhiva `dashboard-3-v1.zip` din rădăcină · echipa
- [mie 14:03] Calendarul din PRD §9 e orientativ deocamdată · echipa
- [mie 14:03] `POST /ask` și `POST /collect/{source}`: Lane 2 și Lane 1 livrează funcțiile, Lane 3 leagă rutele în `backend/api/` · echipa
- [mie 14:03] `raw_json` păstrează payload-ul complet al sursei → de reconciliat cu regula 4 din CLAUDE.md (GDPR) · echipa
- [mie 14:03] Contract completat în ARHITECTURE.md §5: `created_at_estimated`, `eval_predictions`, view-urile `v_mentions` și `v_opinions`, convenția gold set pe opinia principală · orchestrator
- [mie 14:03] Nu fixăm o ordine de tăiere a scope-ului; dacă e nevoie, orchestratorul întreabă · echipa

## 6. Cereri între lane-uri
<!-- Format: [zi oră] [Lane X → Lane Y] cererea · status -->
