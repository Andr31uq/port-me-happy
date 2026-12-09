# PRD — Port Me Happy!

## 0. Descriere (500 de caractere)
> Transformăm vocea clienților din social media în avantaj competitiv. Analizăm comportamentul de migrare între DIGI, Orange și Vodafone pentru a înțelege de ce clienții rămân, pleacă și ce îi atrage către concurență. Identificăm tipare de migrare, factori de loialitate și semnale timpurii ale intenției de plecare. Proiectul oferă o bază concretă pentru strategii proactive de retenție, atragere și recâștigare a clienților, valorificând oportunități comerciale reale direct din vocea consumatorilor.

## 1. Problema
Orange Romania are nevoie de o imagine clară și continuă asupra percepției clienților despre ea și despre competitori (Digi, Vodafone), pornind de la ce spun oamenii online. Un raport de tipul „38% negativ” nu ajută la decizii: nu spune **despre ce** se plâng clienții, **de ce** rămân sau pleacă și **încotro** pleacă.

**Provocarea:** „Construiți o soluție care colectează, analizează și interpretează Voice of Customer din social media, oferind o imagine clară asupra percepției clienților despre compania noastră și despre competitori.”

**Context de piață** (date furnizate de echipă, `config/market.yaml`):
- Clienți de telefonie mobilă: Orange 9 mil. (30.06.2026), Digi 8,8 mil. (30.09.2026), Vodafone 7,548 mil. (30.09.2026).
- Segmente, estimare din cotele ANCOM pentru finalul lui 2025: Digi domină B2C (6,9 mil.), iar Orange domină B2B (1,28 mil.) și prepay (2,5 mil.).
- Piața a trecut de la 4 la 3 jucători după preluarea Telekom Mobile (1 octombrie 2025), deci migrările sunt un subiect fierbinte.

## 2. Soluția
Un radar care colectează **automat** mențiuni reale din 8 surse și extrage din fiecare, cu un LLM, **brandul, serviciul, categoria, sentimentul, rolul în decizia de a rămâne sau a pleca (PUSH / PULL / STAY / BARRIER), migrarea declarată și localizarea**. Rezultatele devin comparații competitive, fluxuri de migrare, hărți pe județe și alerte timpurii.

## 3. Utilizatori
| Persona | Ce vrea să afle |
|---|---|
| Retenție / Churn | De ce pleacă clienții, la cine se duc, ce barieră îi mai ține |
| Customer Care | Ce probleme cresc acum, ce e urgent, în ce județe |
| Marketing / Produs | Ce laudă clienții la competitori, ce oferte atrag (PULL) |
| Rețea / NOC | Vârfuri de plângeri pe semnal sau internet pe județe, adică semnale timpurii de avarie |

## 4. Criteriile juriului
| Criteriu | Ce arătăm |
|---|---|
| Inovare și originalitate | Analiză pe aspecte + cadrul PUSH / PULL / STAY / BARRIER + Sankey de migrare (inclusiv efectul Telekom) + hartă pe județe |
| Relevanță pentru provocare | Date reale din România, în română, despre Orange, Digi și Vodafone; 15 categorii specifice telecom |
| Fezabilitate tehnică și operațională | Docker, pipeline idempotent, colectare programată, cost per 1.000 de mențiuni, acuratețe pe gold set, GDPR by design |
| Valoare adăugată și potențial | Alerte timpurii, motive de churn acționabile, zgomot normalizat la 1M clienți, citate reale ca dovezi |
| Utilizare AI și tehnologie | Extracție structurată validată, comparație Haiku vs Sonnet pe gold set, text-to-SQL, rezumate automate ale anomaliilor, dezvoltare cu agenți în paralel |
| Pitch și demonstrație | Demo live, „Refresh live”, întrebare pusă de juriu direct în chat |

## 5. Scope

### MVP (obligatoriu până joi la 15:00)
1. Colectare reală din **Tier 1 + Tier 2** (ARHITECTURE.md §3), cât mai multe mențiuni (țintă ≥ 5.000 relevante), din ultimele 6–12 luni, doar în română și doar din România.
2. Analiză LLM pe fiecare mențiune candidat (ARHITECTURE.md §7).
3. Gold set de 150 de mențiuni + comparația Haiku vs Sonnet + acuratețea afișată.
4. Dashboard cu 8 ecrane (§6), rulat local cu Docker.
5. Snapshot pentru demo offline + „Refresh live”.

### Nice-to-have
- Alerte pe județe; export PDF al unui raport săptămânal; TikTok.

### Out of scope
- Deploy online, autentificare, răspuns automat la comentarii, date private sau DM-uri, **vârsta autorilor** (RISKS.md R-07), alte țări sau limbi.

## 6. Ecrane și criterii de acceptare
| # | Ecran | Ce conține | Acceptare |
|---|---|---|---|
| 6.1 | **Overview** | KPI per brand: volum, sentiment, % churn, share of voice, **zgomot / 1M clienți**; trend săptămânal; subiecte în creștere; cardul cu datele de piață | Filtrele (perioadă, branduri, surse, județ) actualizează toate cardurile; datele de piață au sursa și data afișate |
| 6.2 | **Matrice competitivă** | Heatmap brand × 15 categorii (sentiment + n); click → citate | n < 10 estompat cu tooltip „eșantion mic” |
| 6.3 | **Rămân / Pleacă** | Pentru fiecare operator: De ce rămân (STAY), De ce pleacă (PUSH), Ce îi atrage (PULL), Ce îi ține (BARRIER), cu % și citate | Fiecare motiv are n și cel puțin un citat real cu link |
| 6.4 | **Migrare** | Sankey origine → destinație (inclusiv Telekom → Vodafone/Digi) + tabel Migrare / Cazuri / Motiv dominant / Status | Doar migrări declarate explicit; click pe un flux → comentariile sursă |
| 6.5 | **Geografie** | Hartă choropleth pe județe (sentiment, % churn, categoria negativă dominantă) + top județe cu probleme per brand | Afișează „% mențiuni cu județ cunoscut”; județele cu n < 10 estompate |
| 6.6 | **Alerte** | Anomalii pe brand × categorie și brand × județ, cu z-score, rezumat LLM și citate | Recalculate la fiecare colectare; în demo arătăm o anomalie reală din istoric (backtest), fără să o fabricăm |
| 6.7 | **Explorer + Întreabă datele** | Tabel filtrabil; chat → SQL (vizibil la cerere) → răspuns + grafic + 3 citate | „Care sunt principalele motive pentru care clienții Vodafone trec la Digi?” primește un răspuns corect cu cifre din DB |
| 6.8 | **Calitatea datelor** | Volum per sursă, rulări, cost Apify și Claude, acuratețea per câmp, Haiku vs Sonnet | Cifrele se potrivesc cu `collection_runs` și `llm_usage` |

## 7. Metrici de succes
- ≥ 5.000 de mențiuni relevante analizate, din ≥ 6 surse.
- Acuratețe pe gold set: brand ≥ 90%, sentiment ≥ 80%, categorie ≥ 70%, driver ≥ 70%.
- Cost Claude total ≤ 70 $ pentru analiză.
- Chat < 10 s; dashboard < 2 s din snapshot.

## 8. Scenariul de demo (5 minute)
1. **Problema** (30 s): „Orange nu are nevoie să afle că 38% sunt negative, ci de ce pleacă clienții și încotro.”
2. **Overview** (30 s): X mențiuni reale din Y surse, normalizate la numărul de clienți. Apăsăm „Refresh live”.
3. **Matrice** (40 s): unde câștigă și unde pierde Orange.
4. **Rămân/Pleacă + Migrare** (60 s): fluxurile reale, inclusiv efectul Telekom, cu motivul dominant pe fiecare.
5. **Geografie + Alertă** (40 s): un județ cu probleme și o anomalie reală cu rezumatul generat automat.
6. **Chat** (40 s): juriul pune o întrebare.
7. **Fezabilitate** (40 s): Docker, cost per 1.000 de mențiuni, Haiku vs Sonnet pe gold set, GDPR.
8. **Next steps** (20 s): integrare cu ticketing, alerte în Teams, extindere la alte piețe Orange.

## 9. Plan de execuție
> Deadline **joi 10.12, 17:00** · snapshot final la 13:00 · code freeze la 15:00. Lane-urile sunt descrise în CLAUDE.md.

### Faza 0 — Fundație (miercuri 13:15–14:45) · Orchestrator
- [x] Monorepo + `.gitignore` + `docker-compose.yml` + `backend/Dockerfile` + `frontend/Dockerfile` *(mie 18:45, PC-ul de acasă: `docker compose up --build` pe clona curată, fără proxy — `api`, `worker` și `web` pornesc, testele trec în imagine, SQLite WAL merge pe volumul montat: RISKS R-28 închis)*
- [x] Template-ul Efferd `dashboard-3` în `/frontend` (TypeScript), pornește nativ *(pornește și în container, verificat în sesiunea din cloud: RISKS R-28)*
- [x] `backend/db/schema.sql` + `models.py` + `db.py`; `config/brands.yaml`, `taxonomy.yaml`, `market.yaml`, `geo_ro.yaml`
- [x] `.env` cu cheile Anthropic, Apify și YouTube *(mie 19:12: completat de Andrei pe PC-ul de acasă, `check_env.py` arată toate grupurile prezente. Înainte: fișierul există pe laptop, cheile lipsesc; în mediul din cloud lipsesc toate variabilele; pe PC-ul de acasă `.env` a fost creat din `.env.example` și are toate cheile goale: RISKS R-31, R-47)*; trial Brand24 pornit pe Orange, YOXO, Digi și Vodafone *(pornit)*
- [x] Agenții sunt porniți cu: „Citește CLAUDE.md și docs/, lucrează doar în lane-ul tău, începe cu Faza 1” *(mie 15:50, cu brief complet pe agent)*

### Faza 1 — Primul flux cap-coadă (miercuri 14:45–19:00)
- [ ] **L1:** interfața Collector + runner; YouTube; Reddit (Apify); Trustpilot (Apify) *(mie 16:17: interfața, runner-ul, pre-filtrul, `collect.py` și Softpedia sunt gata și testate; YouTube e doar cod + teste, nerulat live — lipsește cheia. Mie 17:31: clientul Apify comun, Reddit și Trustpilot sunt scrise și testate cu client fals, tot nerulate live; ambele surse rămân `enabled: false` până la proba ≤ 50 de rezultate, iar paginile Trustpilot sunt neconfirmate. Mie 18:25: paginile `orange.ro`, `digi.ro` și `vodafone.ro` sunt confirmate și `verified: true`; `yoxo.ro` nu are profil Trustpilot)*
- [x] **L1 🚩 16:00:** ~300 de mențiuni reale în DB, anunțate în RISKS.md §6 *(mie 19:20, PC-ul de acasă: prima colectare YouTube live. Mie 20:00: 6.441 de mențiuni brute din YouTube, Reddit și Trustpilot, 706 trec de pre-filtru; primul snapshot e comis. Înainte: ratat la 16:00: în DB-ul de pe laptop sunt 51 de postări Softpedia de probă; colectarea reală așteaptă cheile și decizia R-43; în sesiunea din cloud nu există nicio cheie, deci nici acolo nu s-a colectat nimic)*
- [x] **L2:** prompt v1 + `extract.py` + `analyze.py` pe primele 300 de mențiuni *(mie 19:57: 706 mențiuni analizate live pe Sonnet 5.5, zero eșecuri, 1,85 $ (~2,6 $ la 1.000); 459 relevante, 593 de opinii. Înainte: mie 16:17: codul și testele sunt gata, `--estimate` merge pe baza reală; niciun apel live la Claude — lipsește cheia)*
- [ ] **L2 + echipa:** etichetarea gold set-ului de 150 de mențiuni (~45 min) → `gold_eval.py` Haiku vs Sonnet → decizia `EXTRACT_MODEL` *(mie 17:31: `gold_eval.py` e gata și testat cu client fals — `--import-labels`, `--models`, `--estimate`, `--report`; etichetarea și rularea live rămân. Mie 19:58: eșantionul de 150 de mențiuni din trei surse e exportat și comis în `data/gold/gold_sample.csv`; așteaptă etichetarea. Mie 20:20: etichetat, importat și evaluat pe v1 — niciun model nu trece pragurile (driver 28% la Sonnet, 48% la Haiku: R-61); promptul v2 e în lucru, decizia `EXTRACT_MODEL` vine după el)*
- [x] **L3:** template adaptat (paletă Orange, sidebar cu 8 ecrane, filtre) + `/overview` și `/matrix` + generarea tipurilor TS *(mie 16:17; mie 17:31: livrate și citatele la click pe celulă din Matrice și cardul cu datele de piață din Overview)*

### Faza 2 — Volum + ecranele principale (miercuri 19:00–24:00)
- [ ] **L1:** Google Maps (magazine din toate județele), Facebook, Instagram, Softpedia; colectare mare; dedup *(mie 20:00: YouTube 6.152 de comentarii, Reddit 202, Trustpilot 87, toate live; Google Maps e în lucru la agentul „Lane 1b”; Softpedia e blocată de Cloudflare de pe PC-ul de acasă (R-44); Facebook și Instagram neîncepute. Volumul relevant e 459, mult sub țintă: R-59. Mie 20:50: colectorul Google Maps e livrat și unit, rularea pe toate județele e în curs; după a doua trecere YouTube + Reddit sunt 1.813 mențiuni analizate, 581 relevante)*
- [x] **L2:** prompt v2 pe erorile găsite; analiză pe tot volumul cu bugetul monitorizat; `anomalies.py` + backtest *(mie 21:15: v2 trece toate pragurile pe gold set cu ambele modele, toate mențiunile sunt re-analizate cu v2 pe Sonnet (2.431 analizate, 1.184 relevante, 7,78 $ analiză în total din 70 $), 6 alerte reale scrise în bază. Înainte: mie 20:00: tot ce e colectat e analizat (706 mențiuni, 1,85 $ din 70 $); `anomalies.py` e în lucru la agentul „Lane 2b”; prompt v2 așteaptă gold set-ul. Mie 20:50: `anomalies.py` + backtest livrate și unite (60 de teste; 4 alerte săptămânale reale cu cel puțin două fire de discuție), legate în worker; promptul v2 e în lucru)*
- [x] **L3:** Rămân/Pleacă, Migrare (Sankey), Geografie (hartă), Alerte, Explorer *(mie 19:10, agentul de Lane 3, ramura `claude/lane3-screens`, unită în `afc9cc1`: rutele `/retention`, `/migrations`, `/geo`, `/alerts` și ecranele lor; verificate în browser pe rânduri `[TEST]` într-o bază temporară, **neverificate pe date reale** — nu există încă nicio mențiune colectată. `/alerts` citește tabelul `alerts`, pe care îl va umple `anomalies.py`)*

### Faza 3 — AI avansat + calitate (joi 08:00–12:00)
- [x] **L2:** `ask.py` (text-to-SQL) + `POST /ask` *(mie 19:28, `d5ce0f1`: un singur SELECT peste cele două view-uri, validator + autorizator SQLite + conexiune read-only cu limită de timp, `LIMIT 500`, `ask_cache`, plafon `CHAT_BUDGET_USD`, 221 de teste cu interogări ostile. Verificat live: cele patru întrebări de demo au răspuns în 5–8 s, 0,09 $ în total. Reviewul de siguranță e în curs)*
- [x] **L3:** Întreabă datele + Calitatea datelor *(mie 19:10: ecranele, `/quality`, `POST /ask` și butonul „Refresh live” sunt livrate și unite în `afc9cc1`; un răspuns real de la `/ask` așteaptă implementarea `analysis/ask.py` și cheia Claude)*
- [x] **L1:** import Brand24 + scheduler orar + `POST /collect/{source}` *(mie 20:30: toate trei livrate — importul Brand24 e unit (`collectors/brand24_import.py`, rulat pe exportul real: 48 de rânduri, 41 de candidați), colectarea programată a rulat live din worker. Înainte: mie 17:31: worker-ul execută deja coada `collect_requests` și pornește analiza. Mie 19:10: ruta `POST /collect/{source}`, starea cererii și butonul „Refresh live” sunt livrate de agentul de Lane 3; colectarea programată din worker e livrată (`e6a9165`: opțională pe sursă, YouTube din oră în oră, fără analiză automată), nerulată live — lipsește cheia. Rămâne importul Brand24. Mie 20:00: importul Brand24 e în lucru la agentul „Lane 1b”; worker-ul stă oprit pe PC-ul de acasă, deci colectarea programată nu a rulat încă live)*
- [ ] Toți: tratarea stărilor goale și verificarea bugurilor din RISKS.md §4

### Faza 4 — Îngheț și pitch (joi 12:00–17:00)
- [ ] 12:00 ultima colectare și analiză · 13:00 snapshot + test offline cu `DEMO_MODE=1` *(mie 17:31: `snapshot.py --export / --import` e gata și testat pe baze temporare; niciun snapshot real încă. Mie 19:58: primul snapshot real e exportat, citit și comis — `voc_20261209T175829Z.db`, 6.441 de mențiuni, fără `raw_json` și fără `author_hash`; testul offline cu `DEMO_MODE=1` rămâne)*
- [ ] 13:00–15:00 polish · **15:00 code freeze**
- [ ] Slide-uri făcute din snapshot-ul final; 2 repetiții cronometrate
- [ ] 17:00 predare

### Checklist demo
- [ ] Cifrele de pe slide-uri sunt identice cu cele din dashboard
- [ ] O alertă reală pregătită pentru prezentare
- [ ] 3 întrebări de chat testate + una lăsată pentru juriu
- [ ] „Refresh live” testat pe rețeaua de la eveniment
- [ ] `docker compose up` pornește curat după un restart al laptopului *(verificat mie 18:45 pe PC-ul de acasă, pe o clonă curată; laptopul de la eveniment nu are Docker — demo-ul rulează acolo nativ sau pe PC-ul cu Docker)*
