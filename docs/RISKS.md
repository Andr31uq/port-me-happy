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
| R-43 | 🟠 | `robots.txt` de la Softpedia interzice complet crawlerele AI numite (`ClaudeBot`, `GPTBot`, `CCBot` ș.a.), dar permite `*` pe paginile de forum. Colectorul are propriul User-Agent și intră la `*`, deci respectă litera fișierului; intenția site-ului față de un proiect care trimite textele la un LLM e neclară | Colectarea de pe Softpedia e **oprită** până decide Andrei. Cele 51 de postări de probă rămân doar în `data/voc.db` local, pentru dezvoltarea pipeline-ului. Dacă se continuă: volum mic, 1 request / 2 s, fără antrenare de modele, citate scurte cu link spre sursă | Lane 0 / 1 |
| R-44 | 🟡 | Softpedia răspunde intermitent cu 403 de la Cloudflare („Just a moment...”) | Protecția nu se ocolește: o reîncercare după 10 s, oprire după 3 eșecuri la rând. Volumul de pe Softpedia poate fi mai mic decât cel planificat | Lane 1 |
| R-45 | 🟠 | User-Agent-ul colectorului Softpedia conținea adresa personală de e-mail a lui Andrei; a plecat în antetul cererilor din cele trei rulări de probă (câteva zeci de cereri) și rămâne în jurnalele serverului | Adresa a fost scoasă din cod și din `sources.yaml` înainte de primul commit. În antete și în configuri nu se pun date personale; o adresă de contact se adaugă doar dacă o cere Andrei | Lane 0 / 1 |

## 2. Riscuri de analiză (LLM)
| ID | Sev. | Risc | Mitigare |
|---|---|---|---|
| R-11 | 🟠 | Sarcasm („mersi Orange, iar n-am semnal 🙃”) clasificat pozitiv | Few-shot cu sarcasm, câmpul `sarcasm`, verificare pe gold set |
| R-12 | 🟠 | „orange” = fructul sau culoarea | `is_relevant` + exemple negative în few-shot |
| R-13 | 🟠 | Migrare inventată din aluzii vagi | Migrare doar dacă e afirmată explicit; `evidence` verificat ca fragment exact |
| R-14 | 🟠 | Confuzie între brand-ul despre care se vorbește și brand-ul paginii pe care e comentariul | Opiniile sunt per brand menționat; `brand_hint` e doar context |
| R-15 | 🔴 | Bugetul Claude (100 $) se consumă înainte de demo | `llm_usage` + `ANALYSIS_BUDGET_USD=70`; pre-filtrul taie textele irelevante; prompt caching; batch de 20 |
| R-16 | 🟠 | Output JSON invalid sau trunchiat la batch-uri mari | Output structurat (`client.messages.create()` cu schema în `output_config.format`), validat cu `BatchAnalysis`; consumul se loghează înainte de validare; `max_tokens` generos și `stop_reason` verificat; batch-ul se împarte la jumătate la eșec |
| R-17 | 🟠 | Text-to-SQL generează interogări greșite sau periculoase | Doar SELECT pe view-uri, conexiune RO, `LIMIT`; SQL-ul se afișează pentru transparență; 10 întrebări de test |
| R-25 | 🔴 | Apelul către Claude e scris după un tipar vechi: pe Sonnet 5.5, `temperature`, `tool_choice` forțat, `budget_tokens` și prefill-ul dau eroare 400 | SDK-ul oficial `anthropic`: `client.messages.create()` cu schema modelului Pydantic `BatchAnalysis` în `output_config.format` (aceeași cerere pe care o construiește `parse()`); corpul cererii e testat pe SDK-ul real cu transport fals; **neverificat live** — primul test live se face pe 5 mențiuni |
| R-26 | 🟠 | Sonnet la extracție costă de ~20 de ori mai mult decât Haiku și poate depăși bugetul | Costul se măsoară pe primele 300 de mențiuni și se extrapolează; prompt caching; Batch API (−50 %) dacă extrapolarea trece de 50 $; worker-ul se oprește la `ANALYSIS_BUDGET_USD` |
| R-34 | 🟠 | Alerte slabe: multe surse dau doar date relative („acum 3 luni”), iar istoricul pe zile e rar | `created_at_estimated=1` se exclude din trenduri și anomalii; fereastră configurabilă (zi sau săptămână); σ minim 1; backtest înainte de a afișa o alertă |
| R-35 | 🟠 | „% churn” poate fi citit ca rată reală de churn | Definiția din ARHITECTURE.md §8 (pondere din mențiunile analizate) e afișată lângă cifră, în tooltip |
| R-42 | 🟠 | Chat-ul consumă bugetul la demo (întrebări repetate, juriu) | `ask_cache` + plafonul `CHAT_BUDGET_USD=10`; la depășire, chat-ul răspunde doar din cache |

## 3. Riscuri tehnice și de demo
| ID | Sev. | Risc | Mitigare |
|---|---|---|---|
| R-18 | 🔴 | Internetul pică la eveniment | Snapshot + `DEMO_MODE=true`, testat offline |
| R-19 | 🟠 | Conflicte între agenții care lucrează în paralel | Lane-uri pe foldere separate; contractul DB e deținut de orchestrator; commit-uri mici cu prefix |
| R-20 | 🟠 | `database is locked` în SQLite (worker scrie, api citește) | WAL, `busy_timeout=5000`, un singur writer (worker-ul) |
| R-21 | 🟠 | Tipurile TS se desincronizează de API | `npm run gen:types` din OpenAPI după fiecare schimbare de rută |
| R-22 | 🟡 | Docker lent pe laptop (build-uri Next.js) | În dev: volum pe cod + hot reload; build-ul de producție doar pentru demo |
| R-23 | 🟠 | Cifrele de pe slide-uri nu se potrivesc cu dashboard-ul | Slide-urile se fac din snapshot-ul final, nu din date intermediare |
| R-24 | 🟡 | ~~Numele „Port Me Maybe” face trimitere la un titlu de melodie~~ | **Închis:** numele final e „Port Me Happy!” |
| R-27 | 🔴 | Discul C: al laptopului de lucru e aproape plin (sub 0,5 GB) | Uneltele, mediul virtual, cache-urile și `TEMP` sunt pe D: (`D:\pmh-tools`); nu se instalează nimic pe C: |
| R-28 | 🔴 | Laptopul de lucru nu are Docker sau WSL: `docker-compose.yml` și Dockerfile-urile sunt scrise, dar **nerulate**. Necunoscute: `package-lock.json` generat pe Windows și folosit de `npm ci` pe Linux; SQLite WAL pe un volum montat | Poarta de pornire e cea nativă. Docker se verifică pe PC-ul de acasă, pe o clonă curată (task 3.6), cât mai devreme. Dacă nu pornește până joi 12:00, demo-ul rulează nativ |
| R-29 | 🟡 | Template-ul Efferd are licență restrictivă, iar snapshot-urile conțin text real din surse | Repo privat |
| R-30 | 🟠 | Plafonul Apify e 10 $: nu ajunge pentru toate sursele plătite | Ordinea Google Maps → Reddit → Trustpilot; volumul vine din YouTube, Softpedia și Brand24; Facebook și Instagram sunt primele tăiate; fiecare rulare are `maxItems` |
| R-31 | 🔴 | Cheile lipsesc din `.env` (`YOUTUBE_API_KEY`, `ANTHROPIC_API_KEY`, `APIFY_TOKEN`): fără ele nu pornesc colectarea prin API și analiza | `.env` există local, cu `AUTHOR_HASH_SALT` generat; `scripts/check_env.py` arată numele cheilor lipsă; `YOUTUBE_API_KEY` e prima necesară; până atunci se lucrează la ce nu cere chei (Softpedia, API, UI, teste cu client fals). Aceeași sare trebuie folosită pe orice altă mașină, altfel hash-urile de autor nu se mai potrivesc |
| R-32 | 🔴 | Faza 0 a durat mai mult decât în calendar; rulările lungi nu pot sta pe laptop peste noapte | Calendarul e orientativ; colectarea mare și analiza completă rulează pe PC-ul de acasă sau în cloud; dacă nu ne încadrăm, orchestratorul propune ce tăiem |
| R-33 | 🟠 | Actorii Apify pentru Facebook și Instagram cer URL-uri de postări, nu cuvinte-cheie | URL-urile paginilor oficiale stau în `sources.yaml`; sursele acestea se fac doar dacă rămâne buget (R-30) |
| R-36 | 🔴 | Demo-ul offline încarcă ceva de pe internet (fonturi, hărți, CDN) | Fonturi din pachetul local `geist`, GeoJSON local, fără CDN; test cu rețeaua oprită la snapshot-ul final |
| R-37 | 🔴 | `raw_json` (payload complet, poate conține nume) ajunge într-un snapshot comis | `snapshot.py` golește `raw_json` și face `VACUUM`; test care verifică snapshot-ul; review GDPR înainte de commit |
| R-38 | 🟠 | Definițiile din `.claude/agents/` se încarcă doar la pornirea sesiunii; limitele de utilizare pot opri agenții în paralel | Până la repornire, agenții se lansează ca `general-purpose`, cu modelul, efortul și regulile în brief; maximum 4 simultan |
| R-39 | 🟠 | Formatul exportului Brand24 nu e verificat. Structura forumului Softpedia e verificată live (mie 16:10): IPB 3, date ISO, 51 de postări colectate | Importul Brand24 se scrie pe exportul real primit de la Andrei; parserul Softpedia are teste pe pagini reale trunchiate, cu autorii înlocuiți |
| R-40 | 🟡 | Calea proiectului conține un spațiu (`D:\HACK 2026`); consola Windows e cp1250 | Căi între ghilimele; scripturile importă `_bootstrap` (UTF-8 la ieșire); pytest cu `-X utf8` |
| R-41 | 🟠 | Contextul se pierde la mutarea pe alt calculator sau în cloud | `docs/ORCHESTRATOR.md` ține starea, regulile și deciziile; push la fiecare pas mare |

## 4. Buguri probabile (de verificat explicit)
- [ ] Fusuri orare: sursele dau ore UTC sau locale amestecate. Totul se normalizează în UTC la ingestie și se afișează în Europe/Bucharest.
- [ ] Diacritice: ș/ş și ț/ţ (cedilla vs comma). Normalizare înainte de regex și de hash.
- [ ] Emoji și caractere speciale care rup CSV-ul Brand24 la import.
- [ ] Paginare Apify: datasetul se citește complet (`offset`/`limit`), nu doar primele 1.000 de rânduri.
- [ ] Mențiuni cu `created_at` lipsă: se folosește data postării părinte, cu flag; altfel se exclud din trenduri.
- [ ] Sankey cu bucle (from == to) sau noduri `unknown` → se exclud din grafic, dar rămân în tabel.
- [ ] Heatmap cu celule goale → afișăm „n/a”, nu 0.
- [ ] Z-score cu σ = 0 (baseline constant) → împărțire la zero; folosim σ minim 1.
- [x] Consola Windows (cp1250) aruncă `UnicodeEncodeError` la diacritice → scripturile importă `_bootstrap`, care trece ieșirea pe UTF-8; pytest se rulează cu `-X utf8`.
- [x] O linie goală `CHEIE=` în `.env` era tratată ca valoare setată → `env_ignore_empty=True` în `settings.py`, cu test.
- [x] Nume de orașe care sunt și cuvinte sau nume uzuale (Roman, Victoria, Vulcan, Brad, Deva): potrivirea se face pe cuvânt întreg, iar județul se pune doar când localitatea e spusă explicit ca loc. *(în `analysis/geo.py`, cu teste; de urmărit pe date reale)*
- [x] Orașe cu același nume în județe diferite (de exemplu Ștefănești, în Argeș și în Botoșani) → județul rămâne necunoscut dacă textul nu îl precizează. *(în `analysis/geo.py`, cu teste)*
- [x] 19 orașe au numele județului lor (Arad, Brașov, Sibiu…) → potrivirea nu trebuie să numere localitatea de două ori. *(în `analysis/geo.py`, cu teste)*
- [ ] Mențiuni cu dată relativă („acum 3 luni”) → `created_at_estimated=1`; se exclud din trenduri și anomalii.
- [ ] `package-lock.json` e generat pe Windows → de verificat `npm ci` în containerul Linux (R-28).
- [x] `langdetect` citea româna scurtă, fără diacritice („La fel si la mine, doar in browser.”) și textul atașamentelor de forum ca altă limbă → atașamentele se scot din postare; româna e acceptată și când e doar printre limbile probabile, plus o verificare pe cuvinte românești uzuale (ARHITECTURE §4), cu teste.
- [ ] 11 postări Softpedia din prima rulare de probă au rămas `not_romanian` cu pre-filtrul vechi (upsert-ul nu reevaluează pre-filtrul) → înainte de prima analiză reală: fie se șterg rândurile Softpedia și se recolectează, fie se adaugă un pas de reevaluare.
- [x] `messages.parse()` validează în SDK și aruncă eroarea înainte să întoarcă răspunsul, deci costul unui răspuns invalid nu s-ar fi logat → `messages.create()` cu aceeași schemă și validare proprie după logare.
- [x] Modelele din contract au valori implicite (`emotion="neutral"`, `urgency=1`, `confidence=0.0`) care ar arăta ca o analiză dacă modelul sare un câmp → în schema trimisă, toate câmpurile sunt obligatorii.
- [ ] Lista de județe e copiată în `frontend/lib/filters.ts` (din GeoJSON) → de ținut în pas cu `geo_ro.yaml` dacă se schimbă un cod.
- [ ] Overview: selectorul „Județ” apare fără etichetă la prima afișare (în captura headless), deși pe Matrice arată „toată țara” → de verificat în browser.
- [ ] Matrice: descrierea ecranului promite citate la click pe celulă, dar click-ul nu e implementat încă (PRD §6.2).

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
- [mie 14:24] `raw_json` complet rămâne doar în `data/voc.db` local; nu ajunge în snapshot-uri, în API sau în view-uri (închide punctul de la 14:03) · echipa
- [mie 14:24] `POST /collect/{source}` doar pune o cerere în `collect_requests`; worker-ul o execută. API-ul scrie doar în `collect_requests`, `llm_usage`, `ask_cache` · echipa
- [mie 14:24] `EXTRACT_MODEL` și `CHAT_MODEL` = `claude-sonnet-5-5`; comparația Haiku vs Sonnet pe gold set rămâne (R-26) · Andrei
- [mie 14:24] Plafon Apify: 10 $ deocamdată (R-30); creditele Claude (100 $) sunt separate · Andrei
- [mie 14:24] Uneltele se instalează pe D: (`D:\pmh-tools`), C: e plin (R-27) · Andrei
- [mie 14:24] Offline: snapshot + `DEMO_MODE=true`; cu internet, „Refresh live” aduce date proaspete; chat-ul offline răspunde din `ask_cache` · echipa
- [mie 14:24] Gold set-ul îl etichetează echipa; orchestratorul pregătește fișierul · echipa
- [mie 14:58] Planul de execuție aprobat · Andrei
- [mie 14:58] Repo privat pe GitHub (R-29), push la fiecare pas mare · Andrei
- [mie 14:58] Fără Docker și WSL pe laptop → lucrăm nativ, Docker se verifică pe PC-ul de acasă (R-28) · Andrei
- [mie 14:58] Rulările lungi nu se fac pe laptop peste noapte → PC-ul de acasă sau cloud (R-32) · Andrei
- [mie 14:58] Începem local; continuarea pe altă mașină se face din repo și din `docs/ORCHESTRATOR.md` (R-41) · orchestrator
- [mie 15:22] Poarta Fazei 0 trecută nativ: `api` (`/api/health` 200), `worker` (heartbeat) și `web` (build de producție + `next start`) pornesc; 22 de teste trec · orchestrator
- [mie 15:22] Fonturile Google din template înlocuite cu pachetul local `geist` (R-36) · orchestrator
- [mie 15:50] Cheile încă lipsesc → grupul 1A pornește cu tot ce nu cere chei: Softpedia e adusă din Faza 2 în 1A (singura sursă verificabilă live fără cheie); YouTube și analiza se scriu și se testează cu clienți falși, verificarea live vine odată cu cheile · orchestrator
- [mie 15:50] `.env` creat local din `.env.example`, cu `AUTHOR_HASH_SALT` generat aleator (valoarea nu a fost afișată nicăieri); Andrei completează doar cele trei chei (R-31) · orchestrator
- [mie 15:50] Convenții comune API–frontend fixate în ARHITECTURE §10 (numele filtrelor, `n` + `null`, 422, timp UTC); `/overview` primește și blocul `totals` (colectate, candidate, analizate, relevante) · orchestrator
- [mie 15:50] Cât rulează patru agenți în paralel, aceștia nu editează `docs/`: cererile și bugurile vin în raportul lor, iar orchestratorul le trece aici (evită editări concurente pe același fișier, R-19) · orchestrator
- [mie 16:14] Livrările grupului 1A acceptate după verificare (teste rulate de orchestrator: toate cele 189 trec; API pornit pe baza reală; build de frontend): API `3b85b3b`, UI `84014fe` + `251328a`, colector `af0b69b`, analiză `359ae7c` · orchestrator
- [mie 16:14] Interpretările din ARHITECTURE §8 (volum, share of voice, zgomot, % churn, trend săptămânal, subiecte în creștere) sunt cele implementate în `/overview` și sunt scrise acum în §8 și §10; codul de județ e sensibil la majuscule (`bc` → 422); etichetele de categorii și județe stau în `frontend/lib/`, nu le servește API-ul · orchestrator
- [mie 16:14] Apelul de extracție folosește `messages.create()` cu `output_config.format`, nu `messages.parse()`: altfel costul răspunsurilor invalide nu se poate loga (regula 6). `ANALYSIS_BUDGET_USD` acoperă `extract` + `eval` · orchestrator
- [mie 16:14] Pre-filtrul de limbă primește o verificare pe cuvinte românești uzuale peste `langdetect` (ARHITECTURE §4 actualizat) · orchestrator
- [mie 16:14] Adresa personală de e-mail scoasă din User-Agent-ul Softpedia (R-45) · orchestrator
- [mie 16:14] Softpedia: colectarea se oprește până decide Andrei cum citim `robots.txt` (R-43); cele 51 de postări rămân local pentru dezvoltare · orchestrator, **așteaptă decizia lui Andrei**
- [mie 16:14] Fișierul de etichetare gold (`data/gold/gold_sample.csv`) se comite, după aceeași regulă ca snapshot-urile: doar text public, fără autor și fără `raw_json`. Se exportă abia când există mai multe surse · orchestrator

## 6. Cereri între lane-uri
<!-- Format: [zi oră] [Lane X → Lane Y] cererea · status -->
- [mie 16:14] [L2 → L1] Worker-ul pornește analiza prin `analysis.extract.run_pending(batch_size=20, concurrency=5)`; funcția își deschide singură baza și întoarce un `ExtractionReport` · deschisă (runda 2 a colectorului)
- [mie 16:14] [L0 → L3] Ecranul Matrice: citate la click pe celulă (PRD §6.2); Overview: cardul cu datele de piață (PRD §6.1) · deschisă (runda următoare de UI)
