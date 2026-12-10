# ORCHESTRATOR — Port Me Happy!

> Regulile, deciziile și starea orchestratorului (Lane 0). Fișierul există ca o sesiune nouă de Claude Code — pe PC-ul de acasă sau în cloud — să poată continua **doar din repo**, fără memoria sesiunii anterioare.
> Ordinea de citire pentru orchestrator: `CLAUDE.md` → **acest fișier** → `docs/ARHITECTURE-ESSENTIALS.md` → `docs/PRD.md` §9 → `docs/RISKS.md`.

## 1. Stare curentă
*Se actualizează la fiecare pas mare, înainte de push.*

**Ultima actualizare:** mie 09.12, 23:35 (sesiunea de pe PC-ul de acasă, Docker) · **Faza:** 1 încheiată în afară de gold set, Faza 2 în lucru. Cheile sunt în `.env`; colectarea și analiza au rulat live; **primul snapshot real e comis**. Volumul relevant e mult sub țintă (459 față de ≥ 5.000: R-59) · **Planul:** aprobat de Andrei (mie 09.12)

**Ramura de unit în `main`:** `claude/eloquent-archimedes-icm3yd` (sesiunea din cloud nu face push direct pe `main`).

| Task | Stare |
|---|---|
| 0.1 Repo git, `.gitignore`, `.claude/settings.json`, acest fișier, primul push | gata |
| 0.2 Reconcilierea documentelor (CLAUDE.md, ARHITECTURE, RISKS R-25..R-42) | gata |
| 0.3 Python 3.12 + venv pe D:, cache-uri pe D: | gata |
| 0.4 Schelet monorepo, `requirements.txt`, Dockerfile-uri, `docker-compose.yml`, `.env.example` | gata; Docker validat pe PC-ul de acasă (mie 18:45), pe clona curată, fără proxy și cu Dockerfile-urile comise (R-28 închis; detalii mai jos) |
| 0.5 Contract DB (`schema.sql`, `models.py`, `db.py`) + pytest | gata (22 de teste trec) |
| 0.6 Configuri (`brands`, `taxonomy`, `market`, `geo_ro` + GeoJSON județe) | gata; `sources.yaml` îl scrie Lane 1 |
| 0.7 Template în `/frontend` pe npm, `gen:types`, dependențe viz | gata; conținutul demonstrativ al template-ului și comutatorul de temă sunt încă acolo (task 1.10) |
| 0.8 Schelete minime (`/api/health`, worker, scripturi) + `.claude/agents/*.md` | gata; scripturile sunt între timp implementate (1A și runda 2) |
| 0.9 🚩 Poarta: stack-ul pornește nativ, push, raport Faza 0 | gata (mie 15:22): `api`, `worker` și `web` pornesc nativ |

**Grupul 1A (lansat mie 15:50, fără chei API; acceptat mie 16:17 după verificare — toate cele 189 de teste de backend trec):**

| Agent | Ce a livrat | Stare |
|---|---|---|
| collector | 1.1: interfață, runner, `collect.py`, pre-filtru, `sources.yaml`; Softpedia cu probă live (51 de postări reale în `data/voc.db`); YouTube doar cod și teste | acceptat, `af0b69b` |
| analyst | 1.5: prompt v1, `extract.py`, `analyze.py` cu `--estimate`, export de eșantion gold; teste cu client fals, niciun apel live | acceptat, `359ae7c` |
| api-builder | 1.9: filtre comune, `/overview` cu `totals`, `/matrix`, `/market`, `/mentions`, `openapi.json` | acceptat, `3b85b3b` |
| ui-builder | 1.10 + 1.11: navigație, filtre globale în URL, doar tema întunecată, conținutul demonstrativ șters, client de API; ecranele Overview și Matrice pe API-ul real | acceptat, `84014fe` + `251328a` |

Capturi de ecran pe baza reală (51 de mențiuni, 0 analizate): `docs/screenshots/1a-overview.png`, `docs/screenshots/1a-matrice.png`.

**Runda 2 (sesiunea din cloud, Linux, fără chei; lansată mie 16:50, acceptată mie 17:31, reviewul final la 17:40 — toate cele 374 de teste de backend trec, nativ și în imaginea Docker; `typecheck`, `lint` și `build` de frontend trec):**

| Agent | Ce a livrat | Stare |
|---|---|---|
| collector (A) | 1.3: clientul Apify comun (`maxItems` obligatoriu, `personalData=false`, plafon de taxare pe rulare, cost în `collection_runs`, oprire la `APIFY_BUDGET_USD`), colectorii Reddit și Trustpilot; cheia `paused` în `sources.yaml`. Doar cod și teste cu client fals | acceptat, `98bc614` |
| collector (B) | `snapshot.py --export / --import` (fără `raw_json`, fără `author_hash`, fără sursele oprite); worker-ul care execută `collect_requests` și pornește `analysis.extract.run_pending(batch_size=20, concurrency=5)` | acceptat, `8e75df2` |
| analyst | 1.8: `gold_eval.py` — `--import-labels`, `--models`, `--estimate`, `--report`; teste cu client fals, niciun apel live | acceptat, `cef3b9f` |
| api-builder | `/market` întoarce și `segments_meta` (data, unitatea și sursa segmentelor) | acceptat, `34dd0a8` |
| ui-builder | citate la click pe celulă în Matrice, cardul cu datele de piață în Overview (sursă și dată), eticheta „Toate județele” | acceptat, `9bc5375` + `c29b3e0` |
| orchestrator | cheile nu mai pot ajunge în loguri sau în coloanele de eroare (`a50f72a`); `API_INTERNAL_URL` pentru paginile randate pe server în container (`c29b3e0`, `9c9e7cd`); `PMH_ANTHROPIC_API_KEY` și `CLAUDE_API_BASE_URL` (`6355fce`); bugete validate (`bd00b7b`); sursele oprite nu intră în eșantionul gold (`4424662`); reparațiile din reviewul final (`48f1711`, `0a14c9f`, `4c37a1a`, `a4a2df1`) | comis |

Fiecare livrare a trecut prin `reviewer` (una sau două runde de reparații) și prin verificarea orchestratorului înainte de commit; retușurile orchestratorului au avut propriul `reviewer`. Verificările s-au făcut pe baze temporare din afara repo-ului, cu rânduri marcate `[TEST]`; în `data/` nu s-a scris nimic.

**Sesiunea de pe PC-ul de acasă (mie 18:05 →), Windows 11 + Docker Desktop 29.8 (motor Linux prin WSL 2), clona pe `D:\HACK 2026\port-me-happy`, ramura `claude/eloquent-archimedes-icm3yd`:**

| Verificare (Pasul 0) | Rezultat |
|---|---|
| `docker compose build` pe clona curată, fără proxy, Dockerfile-uri nemodificate | trece; `npm ci` și `pip install` merg direct |
| `docker compose up -d` | `api`, `worker`, `web` pornesc; `/api/health` = 200 (`mentions: 0`); worker-ul face heartbeat și tick la 10 s; cele 9 pagini de pe :3000 răspund 200, randate pe server cu date din API prin `API_INTERNAL_URL` (cererile vin din containerul `web`), fără „API-ul nu răspunde” |
| `docker compose run --rm worker pytest` | 373 din 374 trec; singurul eșec era al schimbării din aceeași sesiune (paginile Trustpilot confirmate, testul cerea `verified: false` peste tot) și e reparat |
| SQLite WAL pe volumul montat de pe discul Windows | probă cu un proces care scrie și două care citesc read-only, 40 s, pe o bază temporară din afara repo-ului (`D:\pmh-tmp`): 5.850 de scrieri, ~240 de citiri, zero `database is locked`, zero erori de I/O. `api` + `worker` pornite deodată pe `data/voc.db`: fără erori; rutele răspund în 16–90 ms pe baza goală |
| Sfârșituri de linie, căi cu spațiu | fără probleme (`.gitattributes` ține LF; calea cu spațiu merge în compose) |

Adăugat în sesiune: serviciul `dev` din `docker-compose.yml` (profilul `dev`, nu pornește la `up`): aceeași imagine, cu `backend/` montat peste cod, ca testele să vadă schimbările necomise — `docker compose run --rm dev pytest`. Pe acest PC nu există Python 3.12 nativ; backend-ul se testează doar în Docker. Frontend-ul are `npm ci` făcut nativ (Node 24).

**Împărțirea muncii (decizia lui Andrei, mie 18:20):** un al doilea agent local lucrează pe Lane 3, în clona `port-me-happy-lane3`, pe ramura `claude/lane3-screens`: rutele `POST /collect/{source}`, `GET /collect/requests/{id}`, `/retention`, `/migrations`, `/geo`, `/alerts`, `/quality`, `POST /ask`, butonul „Refresh live” și ecranele din Faza 2 și 3. `backend/openapi.json` și `frontend/types/api.ts` sunt doar ale lui: sesiunea aceasta nu rulează `export_openapi.py` și `gen:types`. Sesiunea aceasta păstrează Docker, cheile, colectarea, analiza, snapshot-ul și, fără chei, colectarea orară din worker, `analysis/anomalies.py` (cu backtest, scrie în `alerts`) și `analysis/ask.py`. Fiecare are cel mult 2 subagenți activi. El nu editează `docs/`: ce raportează se trece aici, în PRD §9 și în RISKS. **Integrare la fiecare punct de control:** `git fetch origin claude/lane3-screens && git merge --no-edit origin/claude/lane3-screens`, apoi suita de backend și `npm run typecheck && npm run lint` pe rezultat, înainte de push.

Contractul public al `analysis/ask.py` e comis (`9db6b59`): `ask(question) -> AskResponse`, cu `AskInvalidQuestion`, `AskRejected`, `AskUnavailable(reason)`. Paginile Trustpilot au fost deschise: `orange.ro`, `digi.ro` și `vodafone.ro` există și sunt `verified: true`; `yoxo.ro` dă 404 și rămâne `false` (`6c46b4f`, R-50).

**Livrat și unit (mie 19:10):**

| Cine | Ce | Stare |
|---|---|---|
| collector | colectarea programată din worker (`worker/schedule.py`): opțională pe sursă, YouTube din oră în oră cu 2 interogări prin rotație, plafon de cotă, fără analiză automată (R-53), un singur lacăt cu coada „Refresh live”; heartbeat fără traceback în `DEMO_MODE` fără snapshot | acceptat, `e6a9165`; nerulat live (fără cheie) |
| agentul de Lane 3 (ramura `claude/lane3-screens`, `3e755a9`) | rutele `POST /collect/{source}`, `GET /collect/requests/{id}`, `GET /collect/sources`, `/retention`, `/migrations`, `/geo`, `/alerts`, `/quality`, `POST /ask`; ecranele Rămân / Pleacă, Migrare, Geografie, Alerte, Explorer, Calitatea datelor, Întreabă datele; butonul „Refresh live”; repararea erorilor 500 la cereri simultane | unit în `afc9cc1`; verificat de el în browser pe rânduri `[TEST]`; pe rezultat: suita de backend în Docker, `typecheck` și `lint` |
| analyst | `analysis/ask.py` (text-to-SQL): validator static + autorizator SQLite + conexiune read-only cu limită de timp, `ask_cache`, plafon `CHAT_BUDGET_USD`; 221 de teste | acceptat, `d5ce0f1`; verificat live; reviewul de siguranță e în curs |

**Pasul 1, cu chei (mie 19:12 → 20:00). Totul de mai jos e rulat live pe PC-ul de acasă:**

| Ce | Rezultat |
|---|---|
| Chei | `.env` completat de Andrei; `check_env.py` arată toate grupurile prezente. Prima cheie YouTube era invalidă (rularea s-a încheiat „ok” cu 0 rezultate: R-51) și a fost înlocuită |
| YouTube | probă de 50 (110 unități de cotă), rulare de 500, apoi rularea mare: 5.738 de comentarii, 2.319 unități. În bază: 6.152 de comentarii, **566 trec de pre-filtru**. Nicio cheie în loguri. Reparat pe parcurs: interogările care aduceau Orange Maroc, numele de utilizator de la începutul răspunsurilor |
| Reddit (Apify) | trei probe ≤ 50, apoi o rulare cu limita 800 care a dat 202 rezultate; 55 trec de pre-filtru. Maparea a fost refăcută pe forma reală a rezultatelor (`61ed7ea`). Cost: 0,26 $ |
| Trustpilot (Apify) | probă de 50, apoi tot ce există: 87 de recenzii în română pe cele trei pagini confirmate, 85 trec de pre-filtru. Cost: 0,12 $. Sursa e epuizată |
| Softpedia | reluată la decizia lui Andrei, dar **blocată de Cloudflare de pe acest PC** (403 la toate paginile de forum, două probe). 0 mențiuni; R-44 |
| Analiza (Claude, Sonnet 5.5) | 706 mențiuni în 45 de apeluri, zero eșecuri, 1,85 $ (~2,6 $ la 1.000; plafon 70 $). **459 relevante**, 593 de opinii: Digi 261, Orange 192, Vodafone 114, YOXO 16. 28 de mențiuni au județ, 16 au migrare declarată. R-25 închis |
| `ask()` | cele patru întrebări de demo, puse după analiză: 5–8 s fiecare, 0,09 $ în total, răspunsurile sunt în `ask_cache` |
| Snapshot | `data/snapshots/voc_20261209T175829Z.db`: 6.441 de mențiuni, 706 analize, 593 de opinii, 4 răspunsuri de chat. Citit înainte de commit: `raw_json` și `author_hash` goale pe toate rândurile, nicio valoare cu formă de cheie, niciun text care începe cu `@` |
| Gold | `data/gold/gold_sample.csv` (150 de mențiuni: YouTube, Reddit, Trustpilot) + legenda; așteaptă etichetarea echipei |
| Apify, total | 0,38 $ din plafonul de 10 $ |

**Seara, mie 20:00 → 20:50:**

| Ce | Rezultat |
|---|---|
| Stack complet pe date reale | `api`, `worker`, `web` pornite pe codul unit; toate rutele și paginile răspund 200; prima colectare programată live din worker; test offline cu `DEMO_MODE=true` pe snapshot-ul comis: trece |
| Gold set | etichetat de echipă (150 de mențiuni, etichetator „CL”), importat, comis. Evaluare pe promptul v1: niciun model nu trece pragurile; driver 28,2% la Sonnet și 47,6% la Haiku, din cauza definiției PUSH / PULL (R-61). Cost 0,43 $ |
| Google Maps | colector livrat de agentul „Lane 1b” și unit; actorul inițial e limitat pe contul gratuit (R-63), se folosește actorul oficial; rularea pe toate județele e în curs |
| Anomalii | `analysis/anomalies.py` + `scripts/anomalies.py` livrate de agentul „Lane 2b” și unite (60 de teste). Backtest pe snapshot-ul real: 9 alerte cu fereastră de 7 zile, 4 dacă se cer cel puțin două fire de discuție; niciuna pe județ. Worker-ul rulează detecția din oră în oră (`worker/alerts.py`). Alertele nu sunt încă scrise în baza principală: se scriu după re-analiza cu promptul v2 |
| Review text-to-SQL | confidențialitatea ține; două probleme de disponibilitate și câteva mai mici (R-62); reparațiile sunt în lucru |
| A doua trecere de colectare | YouTube cu interogări noi (majoritatea au adus clipuri fără legătură și au fost scoase) și trei rulări Reddit. În bază: 1.813 mențiuni analizate, 581 relevante, 710 opinii, înainte de Google Maps și de ultimele două rulări Reddit |
| Cheltuit | Claude: ~4,5 $ analiză + 0,43 $ evaluare + 0,09 $ chat, din plafonul de 70 $; Apify: ~1,5 $ din 10 $, înainte de Google Maps |

**Mie 20:50 → 21:20:**

| Ce | Rezultat |
|---|---|
| Google Maps | rularea pe toate cele 42 de județe s-a încheiat: 594 de recenzii citite, 564 noi, 451 de candidați, ~0,68 $ |
| Promptul v2 | livrat de agent, unit. Trece toate pragurile din PRD §7 pe ambele modele, în două rulări (R-61); `EXTRACT_MODEL` rămâne Sonnet |
| Re-analiza cu v2 | 1.433 de mențiuni, 0 eșuate, 3,88 $. În bază: 15.150 de mențiuni brute, 2.431 analizate, **1.184 relevante**, 1.512 opinii, 523 de mențiuni cu județ, 43 de migrări; drivere: 736 PUSH, 252 STAY, 120 PULL, 37 BARRIER, 367 NONE |
| Alerte | 6 alerte săptămânale reale, cu rezumat, scrise în bază |
| Reparațiile text-to-SQL | livrate de agent, verificate, comise (R-62) |
| Lane 3 | comparația între județe e unită (`GET /api/geo/compare`, contract în ARHITECTURE §10) |
| Brand24 | exportul e importat în baza principală: 48 de mențiuni, 26 relevante |
| Snapshot | `voc_20261209T191339Z.db` comis, cu cele patru întrebări de demo re-puse și raportul gold v1 + v2 |
| Cheltuit | Claude: 7,78 $ analiză + ~0,87 $ evaluare + ~0,2 $ chat și rezumate, din 70 $; Apify: ~1,9 $ din 10 $ |

**Mie 21:20 → 23:35:**

| Ce | Rezultat |
|---|---|
| Căutare semantică (RAG) | index vectorial local în `mention_embeddings` (2.073 de vectori), căutare legată în chat, model încărcat la pornirea API-ului; ARHITECTURE §9.1, R-64 |
| Facebook + Instagram | colectori livrați de „Lane 1c” și uniți; rularea mare: 824 + 338 de comentarii, 1,38 $; 443 + 152 relevante |
| Google Maps, a doua trecere | aprobată de Andrei până la 6.000 de recenzii; a adus 382 noi, 1,03 $ |
| Lane 3 | ecranele adaptate la v2 sunt unite; stack-ul e reconstruit și verificat (rute și pagini 200, „Refresh live” cap-coadă, test offline) |
| În bază | 16.698 de mențiuni brute, 3.533 analizate cu v2, **2.073 relevante din 7 surse** (Google Maps 765, Facebook 443, YouTube 393, Reddit 209, Instagram 152, Trustpilot 85, Brand24 26), 2.587 de opinii, 858 de mențiuni cu județ, 66 de migrări, 22 de alerte săptămânale cu rezumat |
| Snapshot | `voc_20261209T213015Z.db` (22,9 MB, cu vectori), verificat și comis |
| Cheltuit | Claude: 10,70 $ analiză + 0,84 $ evaluare + 0,41 $ chat și rezumate, din 70 $; Apify: 4,33 $ în baza principală + probele agentului „Lane 1c” (cel mult 1 $), din 10 $ |

Toți agenții porniți azi au livrat și sunt uniți; la 23:35 nu mai lucrează niciunul. Tabelul de mai jos e starea de la 21:20.

**Agenți în lucru (mie 21:20), fiecare în clona și pe ramura lui:**

| Agent | Clonă · ramură | Ce face |
|---|---|---|
| collector „Lane 1c” (sesiunea lui Andrei) | `port-me-happy-lane1c` · `claude/lane1-meta` | colectorii Facebook și Instagram prin Apify |
| analyst | `port-me-happy-lane2d` · `claude/lane2-rag` | căutarea semantică e livrată și unită (mie 21:45); acum o leagă în `ask()` |
| Lane 3 (sesiunea lui Andrei) | `port-me-happy-lane3` · `claude/lane3-screens` | snapshot-ul nou, textele „Rămân / Pleacă” după v2, ecranul Alerte pe alertele reale |

Livrate și unite: „Lane 1b” (`claude/lane1-gmaps`), „Lane 2b” (`claude/lane2-anomalies`), promptul v2 (`claude/lane2-prompt-v2`), reparațiile text-to-SQL și comparația între județe de pe `claude/lane3-screens`. Softpedia: agentul s-a oprit la blocajul Cloudflare (R-44).

**Făcut mie 19:57, la cererea agentului de Lane 3 (se repetă înaintea fiecărui snapshot nou):** după prima analiză, cele patru întrebări de demo se pun o dată prin `ask()` („Care sunt principalele motive pentru care clienții Vodafone trec la Digi?”, „Care operator are cel mai bun sentiment la calitatea rețelei mobile?”, „În ce județe sunt cele mai multe opinii negative despre Orange?”, „Cum a evoluat, pe săptămâni, numărul de mențiuni despre fiecare operator?”), apoi se exportă și se comite snapshot-ul, ca răspunsurile să fie în `ask_cache` la demo.

**Istoric, mie 18:10:** `.env` nu exista în clona de pe PC-ul de acasă; a fost creat din `.env.example`, cu toate cheile goale, iar Andrei le-a completat în editor la 19:12.

**Pasul 2 din sesiunea din cloud (cu chei) nu a pornit:** mediul din cloud în care a rulat sesiunea („Default”) nu are nicio variabilă de mediu, deci nicio cheie (`check_env.py` le arată lipsă pe toate patru), iar rețeaua lui nu permite `api.apify.com` (R-47). Nefăcute: proba live YouTube și colectarea de ≥ 300 de mențiuni (1.4), prima analiză live pe 5 mențiuni și costul pe primele 300 (1.6), probele Apify ≤ 50 de rezultate, primul snapshot comis.

**Suita completă pe ramura unită (mie 23:41): 953 de teste trec.** **Joi 00:10:** testul offline (`DEMO_MODE=true`, fără chei) trece pe snapshot-ul final `voc_20261209T213015Z.db`: toate rutele 200, 22 de alerte, cele patru întrebări din `ask_cache`. Ramura `claude/demo-videos` (proiectul Remotion al clipurilor și prezentarea HTML din `presentation/`) e unită; clipurile `.mp4` nu sunt în git (sunt ignorate, ~57 MB, iar pe ecranele filmate apar citate cu nume de persoane: RISKS §6). Cererile deschise ale sesiunii video: nume de persoane și citate vulgare în textele afișate, „9 mentions” în engleză într-un răspuns salvat.

**Urmează, în ordinea aceasta (joi):** reconstruirea stack-ului și testul offline pe snapshot-ul de la 23:30 → tabelul cu cifrele pentru prezentare, luate din snapshot → `main` ținut la zi cu ramura de lucru (adus la zi joi 00:30, la cererea lui Andrei, prin fast-forward; orice commit nou pe ramură se urcă și pe `main`) → prezentarea în HTML și repetițiile (Andrei) → îngheț la 15:00.

**Verificat mie 21:20–21:30:** „Refresh live” cap-coadă prin API (YouTube, 95 s) și testul offline cu `DEMO_MODE=true` pe snapshot-ul nou (toate rutele 200, 6 alerte, cele patru întrebări din `ask_cache`). Cât se înregistrează aplicația pentru clipurile de prezentare, stack-ul nu se reconstruiește și baza principală nu se rescrie.

**Ce nu e făcut:** ținta de 5.000 de mențiuni relevante (suntem la 2.073) · Softpedia de pe acest PC (blocată) · scenariul de demo și prezentarea (le face Andrei) · frontend-ul nu are teste automate.

**Softpedia e reluată, dar blocată de pe acest PC:** Andrei a decis reluarea (mie 19:30, R-43); sursa e `enabled: true`, fără `paused`. `robots.txt` permite `/forum/…` și `/topic/…` pentru `*`, dar Cloudflare răspunde 403 la toate paginile de forum de pe PC-ul de acasă (R-44); protecția nu se ocolește. Dacă se colectează de pe laptop, postările intră în snapshot și în eșantionul gold. Adresa personală de e-mail a fost scoasă din User-Agent (R-45).

**Stare pe mașina de lucru (laptop):** `.env` există, cu `AUTHOR_HASH_SALT` generat; `scripts/check_env.py` arată lipsă doar `YOUTUBE_API_KEY`, `ANTHROPIC_API_KEY`, `APIFY_TOKEN`. Baza locală are cele 51 de postări Softpedia de probă; `snapshot.py --export` pe ea va spune că nu are nimic de exportat (toate sunt dintr-o sursă oprită). Cât rulează mai mulți agenți în paralel, ei nu editează `docs/`: cererile și bugurile vin în raport.

**Stare în cloud:** container Linux fără `.env`; setările vin din variabilele mediului. Baza pornește goală și dispare odată cu sesiunea. Mie 17:45, cu aprobarea lui Andrei, a fost creat mediul personal **`port-me-happy`**, legat de acest repo: rețeaua permite `api.apify.com` (verificat: YouTube, Apify și API-ul Claude răspund), are setate modelele și cele opt prețuri din `.env.example` și un script de pornire care face `.venv`, instalează `backend/requirements.txt` și rulează `npm ci` (scriptul a fost rulat de mână pe o clonă curată; într-o sesiune nouă nu a fost încă văzut rulând). **Lipsesc din el doar secretele**, pe care le adaugă Andrei ca variabile de mediu: `YOUTUBE_API_KEY`, `AUTHOR_HASH_SALT`, `APIFY_TOKEN` și cheia Claude (`PMH_ANTHROPIC_API_KEY` sau `ANTHROPIC_API_KEY`, R-46). Variabilele ajung doar în sesiunile pornite după aceea, deci Pasul 2 se face într-o sesiune nouă, pornită pe mediul `port-me-happy`.

**Aștept de la Andrei:** o a doua persoană care reverifică 30–40 de rânduri din gold set (R-61) · dacă rulăm Softpedia de pe laptop (R-44) · un export Brand24 complet (cel primit are 51 de articole de presă) · dacă cele 11 clipuri `.mp4` ale prezentării intră în git (pe ecranele filmate apar citate cu nume de persoane).

## 2. Cum continui pe altă mașină (PC acasă / cloud)
1. `git clone https://github.com/Andr31uq/port-me-happy` (repo **privat**) sau `git pull`.
2. `.env` **nu circulă prin git**: se creează local din `.env.example`. În cloud, cheile se dau ca secrete de mediu.
3. `data/voc.db` **nu circulă prin git** (conține `raw_json`). Între mașini circulă doar `data/snapshots/` (fără `raw_json`); pe mașina nouă se importă snapshot-ul sau se recolectează.
4. Template-ul de frontend e deja despachetat în `/frontend`; arhiva `dashboard-3-v1.zip` nu e în repo.
5. Laptopul de la eveniment **nu are Docker/WSL** și are C: plin → acolo rulăm nativ (venv pe D:). `docker compose up --build` se verifică pe PC-ul de acasă (task 3.6; prompt de pornire în §2.1).
6. Rulările lungi (colectarea mare, analiza pe tot volumul) **nu se fac pe laptop peste noapte**: PC acasă sau cloud.

### 2.1 Prompt de pornire — PC-ul de acasă (Docker + WSL)
Pași pentru Andrei, înainte să lipească prompt-ul într-o sesiune Claude Code deschisă în rădăcina repo-ului:
1. Runda 2 din cloud e doar pe ramura `claude/eloquent-archimedes-icm3yd`: `git fetch origin`, `git checkout claude/eloquent-archimedes-icm3yd`, `git pull`. (`main` rămâne la `282023e` până o unești; ramura pornește din el, deci `git merge --ff-only` merge.)
2. `.env` se creează din `.env.example` (`cp .env.example .env`) și se completează în editor, nu în chat: `YOUTUBE_API_KEY`, `AUTHOR_HASH_SALT` (un șir lung aleator), cheia Claude, `APIFY_TOKEN`. Modelele, prețurile și bugetele din `.env.example` rămân cum sunt.
3. Docker pornit; de preferat clona în sistemul de fișiere WSL, nu pe discul Windows (SQLite WAL pe volume montate, R-28).

Prompt (adaptat din mesajul de predare al sesiunii din cloud, pentru mediul cu Docker):

````text
Ești orchestratorul (Lane 0) al proiectului „Port Me Happy!” (deadline joi 10.12.2026, 17:00; code freeze 15:00). Continui din repo o muncă începută pe laptop și continuată într-o sesiune din cloud. Acum lucrezi pe PC-ul de acasă al lui Andrei, care are Docker și WSL: aici se verifică Docker pe bune și se pot face rulările lungi.

Citește, în ordine: `CLAUDE.md` → `docs/ORCHESTRATOR.md` în întregime → `docs/ARHITECTURE-ESSENTIALS.md` → `docs/PRD.md` §9 → `docs/RISKS.md`. Regulile de acolo rămân toate în vigoare.

MEDIUL ACESTA
- Ramura: `claude/eloquent-archimedes-icm3yd` (are runda 2 din cloud; `main` nu o are încă). Verifică cu `git log --oneline -3` că ești pe ea. Faci push pe ramura asta; pe `main` doar dacă Andrei a unit-o deja.
- Docker e calea principală: comenzile din CLAUDE.md „Comenzi” cu `docker compose`, din rădăcina repo-ului. Dacă clona e pe discul Windows (nu în sistemul de fișiere WSL), urmărește SQLite WAL pe volumul montat (`database is locked`, erori de I/O): notează în RISKS R-28 și spune-mi dacă trebuie mutată clona în WSL.
- `.env` există local, completat de mine. Nu-l citi, nu-l afișa, nu loga valori de chei. Verifici doar cu `docker compose run --rm worker python scripts/check_env.py` (afișează nume, nu valori; cod de ieșire 1 = lipsește ceva, nu e o eroare a ta). Dacă lipsește o cheie, treci în raport ce a rămas nefăcut; nu cere chei în chat.
- Baza pornește goală: `data/voc.db` nu circulă prin git, iar `data/snapshots/` nu are încă niciun snapshot. Nu genera date de probă (rânduri sintetice doar în baze temporare din afara repo-ului, pentru teste). Datele colectate ajung în repo doar prin snapshot (`snapshot.py --export`: fără `raw_json`, fără `author_hash`, fără sursele oprite).
- `.claude/agents/` se încarcă acum: lansează agenții cu numele lor (`collector`, `analyst`, `api-builder`, `ui-builder`, `viz-builder`, `reviewer`), fiecare cu brief complet. Maximum 4 simultan, niciodată doi pe același folder, fără worktree-uri (ORCHESTRATOR §3). Verifici fiecare livrare înainte de commit, cu `reviewer` la cele importante.

PASUL 0 — Docker (ce a rămas din R-28)
1. `docker compose up --build` pe clona curată, fără proxy și fără Dockerfile-uri modificate: `/api/health` răspunde, worker-ul face heartbeat, dashboard-ul de pe :3000 nu arată „API-ul nu răspunde” (randarea pe server folosește `API_INTERNAL_URL`).
2. `docker compose run --rm worker pytest`: toate trec (374 în cloud).
3. SQLite WAL pe volumul `./data:/app/data`, cu api și worker pornite deodată.
4. Ce nu merge pe Windows/WSL (sfârșituri de linie, căi etc.) se repară; Dockerfile-urile și `docker-compose.yml` sunt ale tale. Notezi în RISKS §4, bifezi în PRD §9 și în R-28.

PASUL 1 — cu chei, în ordinea asta, doar pentru cheile care există
a) `YOUTUBE_API_KEY` + `AUTHOR_HASH_SALT`: probă live ≤ 50 de comentarii; apoi prima colectare reală ≥ 300 de mențiuni: `docker compose run --rm worker python scripts/collect.py --source youtube --limit 500` (task 1.4). Verifică în log că nu apare nicio cheie. Apoi `snapshot.py --export`, citești snapshot-ul (fără `raw_json`, fără `author_hash`, fără Softpedia) și îl comiți.
b) Cheia Claude (`ANTHROPIC_API_KEY` sau `PMH_ANTHROPIC_API_KEY`): prima analiză live pe 5 mențiuni, `analyze.py --pending --limit 5 --concurrency 1`. Verifici: schema acceptată, `stop_reason`, tokenii reali pe mențiune, cache (`cache_creation_input_tokens` > 0 la primul apel, citire din cache la următorul), față de estimare. Apoi primele 300 și costul la 1.000 de mențiuni, extrapolat la volumul țintă (task 1.6). Te oprești înainte de analiza pe tot volumul: îmi arăți costul estimat față de `ANALYSIS_BUDGET_USD` și aștepți decizia mea.
c) `APIFY_TOKEN`: doar probe ≤ 50 de rezultate, întâi Reddit, apoi Trustpilot. Sursele sunt `enabled: false`: pentru probă folosește `collect.py --source <sursa> --limit 50` dacă CLI-ul o permite; altfel pornești sursa temporar în `sources.yaml` și o pui la loc. Compari costul real cu estimarea, citești un rezultat brut ca să vezi că nu are câmpuri personale și salvezi un rezultat real ca fixture de test (exportat din DB-ul real, nu generat). De pe PC ai internet fără restricții: confirmă paginile Trustpilot ale operatorilor (orange.ro, yoxo.ro, digi.ro, vodafone.ro) pe trustpilot.com și pune `verified: true` doar la cele confirmate. Rulările Apify mai mari: oprire și întrebare peste 2.000 de rezultate sau 3 $ per rulare; plafon total 10 $ (ORCHESTRATOR §4).
Dacă o cheie lipsește, nu te bloca: treci în raport ce a rămas nefăcut și mergi mai departe.

PASUL 2 — fără chei, în paralel cu pasul 1 cât ai agenți liberi
Din ORCHESTRATOR §1 „Urmează (fără chei)”: rutele `POST /collect/{source}` și `GET /collect/requests/{id}` (worker-ul le execută deja), ruta `/quality` peste `analysis.gold_eval.accuracy_report`, ecranele din Faza 2 (Rămân/Pleacă, Migrare cu Sankey, Geografie cu hartă, Alerte, Explorer) după PRD §6, colectarea orară în worker. Ecranele merg doar pe date reale din DB; fără date, afișează stări goale, nu cifre inventate. După orice schimbare de rută: `export_openapi.py`, apoi `npm run gen:types`.

INTERDICȚII ÎN VIGOARE
- Softpedia rămâne oprită (R-43): nu rula `collect.py --source softpedia` și nici `collect.py --all` până nu decid eu.
- Nu porni worker-ul cu cheia Claude setată și cu cereri în coadă înainte de decizia pe volum (R-53: „Refresh live” analizează tot ce e în așteptare).
- Colectarea mare (2.5) și analiza completă, inclusiv rulările de peste noapte din §9, doar după ce aprob costul.
- Nu comite `.env`, `data/voc.db`, `data/imports/`.

LA FIECARE PAS MARE: actualizezi `docs/ORCHESTRATOR.md` §1 (inclusiv ce ai verificat în Docker), bifezi în PRD §9, treci bugurile în RISKS §4 și riscurile și deciziile în §3 și §5, faci push. Îmi scrii în română; codul, comentariile și commit-urile sunt în engleză, cu prefixul lane-ului (`[collect]`, `[analysis]`, `[api]`, `[ui]`, `[infra]`). Ora pentru RISKS o iei la fusul Europe/Bucharest. La final: raport scurt cu ce e gata, ce nu e, ce riscuri au apărut, ce urmează.
````

## 3. Reguli de orchestrare
1. Faza 0 o face orchestratorul, secvențial. Lane-urile pornesc în paralel doar după ce stack-ul pornește curat (**nativ**; Docker e pe o pistă separată).
2. Fiecare subagent primește un brief complet: task, folderele permise, secțiunile din ARHITECTURE.md de citit, Definition of Done, ce raportează (fișiere modificate, teste rulate cu rezultat, probleme, cereri).
3. Subagenții nu pornesc alți subagenți (nu primesc unealta `Agent`).
4. Maximum 4 subagenți activi simultan, niciodată doi pe același folder, fără worktree-uri.
5. Orchestratorul verifică fiecare livrare înainte de acceptare (rulează testele, pornește serviciul, `reviewer` la task-urile importante). Abia apoi: commit cu prefixul lane-ului, bifă în PRD §9, bugurile în RISKS.md §4.
6. Contractul (`backend/db/schema.sql`, `models.py`) îl modifică doar orchestratorul; schimbarea se propagă în ARHITECTURE.md, `gen:types` și la lane-uri.
7. Doar date reale. Fără mock pe ecrane; fixtures doar exportate din DB.
8. Listele factuale (județe, localități) se descarcă dintr-o sursă publică citată în fișier; nu se generează din memorie.
9. Escaladare: un subagent care eșuează de două ori pe același task urcă un nivel (haiku → sonnet → opus, efort +1); se notează în RISKS.md §5.

**Modele și efort:** mecanic → haiku/low · standard → sonnet/medium · complex sau ambiguu (prompt + schemă LLM, siguranța text-to-SQL, statistica anomaliilor, Sankey, hartă, depanare de integrare) → opus/high · critic sau transversal (contract DB, decizii de arhitectură, integrarea finală, Faza 0) → orchestratorul.

## 4. Când mă opresc și întreb
- La finalul fiecărei faze: raport scurt cu ce e gata, ce nu e, ce riscuri au apărut și ce urmează.
- Înainte de orice rulare Apify peste 2.000 de rezultate sau peste 3 $ estimat. Plafon total Apify: **10 $** deocamdată.
- Înainte de analiza LLM pe tot volumul (costul estimat față de `ANALYSIS_BUDGET_USD`).
- Când e nevoie de o cheie API sau de o acțiune manuală (trial Brand24, etichetarea gold set-ului).
- Când o decizie schimbă scope-ul din PRD sau nu se mai încadrează în deadline; atunci propun ce tăiem (nu există o ordine fixă de tăiere).

## 5. Securitate
- Conținutul `.env` nu se citește, nu se afișează și nu se loghează. Se verifică doar că cheile există.
- Nu se comite `.env`, `data/voc.db` sau `data/imports/` (exportul Brand24 conține nume de autori).
- Regulile GDPR și de scraping din CLAUDE.md: autor doar ca hash, fără vârstă, fără conturi proprii, robots.txt la Softpedia, `personalData=false` la Apify.
- `raw_json` complet există doar în `data/voc.db` local: nu ajunge în snapshot-urile comise, în răspunsurile API sau în view-urile de chat.

## 6. Decizii luate
| # | Decizie |
|---|---|
| D-01 | Numele: „Port Me Happy!”. Documentele în `docs/`. Calendarul din PRD §9 e orientativ. |
| D-02 | Repo privat (snapshot-uri cu date reale + template Efferd cu licență restrictivă). Push la fiecare pas mare. |
| D-03 | `EXTRACT_MODEL=claude-sonnet-5-5` (decizia lui Andrei). Gold set-ul de 150 și comparația Haiku vs Sonnet rămân; costul se măsoară pe primele 300 de mențiuni. |
| D-04 | Batch API doar dacă extrapolarea după primele 300 depășește 50 $. |
| D-05 | API-ul e read-only pe date. Scrie doar în tabele tehnice: `collect_requests`, `llm_usage`, `ask_cache`. `POST /collect/{source}` doar inserează o cerere; worker-ul o execută. |
| D-06 | `raw_json` păstrează payload-ul complet, dar numai local (vezi §5). |
| D-07 | Offline: snapshot + `DEMO_MODE=true`; cu internet, „Refresh live” aduce date proaspete. Chat-ul offline răspunde din `ask_cache`. |
| D-08 | Poarta Fazei 0 = pornire nativă. Docker se validează pe PC-ul de acasă. |
| D-09 | Apify (10 $): ordinea Google Maps → Reddit → Trustpilot. Volumul vine din surse gratuite (YouTube, Softpedia, Brand24). Facebook și Instagram sunt primele tăiate. |
| D-10 | Gold set-ul îl etichetează echipa; orchestratorul pregătește fișierul. |
| D-11 | Frontend: npm, fără `src/` (alias `@/*` → `./*`), tipuri în `frontend/types/api.ts`, doar temă dark, rute reale App Router, fără date sample sau persoane fictive, fonturi și GeoJSON locale. |
| D-12 | Uneltele se instalează pe D: (`D:\pmh-tools`), cu `TEMP` și cache-urile pip/npm tot pe D:. |
| D-13 | Începem local; continuarea pe PC-ul de acasă sau în cloud se face prin repo și prin acest fișier. |

**Prețuri verificate (pagina Anthropic, 09.12.2026), $/MTok:** Sonnet 5.5 — input 2, output 10, cache write 5 min 2,50, cache hit 0,10. Haiku 5.5 — input 0,10, output 0,50, cache write 5 min 0,125, cache hit 0,01. Batch API: −50 %.
**Estimare (de măsurat):** 10–15k mențiuni pe Sonnet ≈ 20–45 $ din bugetul de 70 $.

## 7. Echipa de agenți
Toți primesc `Read, Edit, Write, Glob, Grep, PowerShell, Bash`, fără `Agent`. Excepții: `collector` are și `WebFetch` (documentația actorilor Apify, robots.txt); `analyst` are și `Skill` + `WebFetch` (skill-ul `claude-api`, R-25); `ui-builder` și `viz-builder` au și `Skill` (`dataviz`); `config-builder` nu are shell; `reviewer` nu are `Edit` / `Write`. Definițiile sunt în `.claude/agents/`; particularitățile mașinii (căi, `env.ps1`) se dau în brief, nu în definiție.

| Agent | Lane | Model / efort | Scrie în | Limite |
|---|---|---|---|---|
| `collector` | 1 | sonnet / medium | `backend/collectors/`, `backend/worker/`, `backend/config/sources.yaml`, `backend/scripts/collect.py`, `backend/scripts/snapshot.py` | doar rulări de probă ≤ 50 de rezultate; rulările mari le pornește orchestratorul |
| `analyst` | 2 | opus / high | `backend/analysis/`, `backend/scripts/analyze.py`, `backend/scripts/gold_eval.py` | teste live ≤ 40 de mențiuni; SDK-ul oficial `anthropic` |
| `api-builder` | 3 | sonnet / medium | `backend/api/` | conexiune read-only; fără `raw_json` / `author_hash` în răspunsuri |
| `ui-builder` | 3 | sonnet / medium | `frontend/` fără folderele de viz | nu instalează dependențe |
| `viz-builder` | 3 | opus / high | `frontend/components/viz/`, `frontend/app/migrare/`, `frontend/app/geografie/` | — |
| `config-builder` | 0 | haiku / low | `backend/config/` fără `sources.yaml` | doar transcriere și conversie, fără shell |
| `reviewer` | QA | sonnet / high | nimic (fără Edit/Write) | raportează `fișier:linie`, nu repară; opus la 3 review-uri critice: extracție + buget, siguranța text-to-SQL, GDPR pe snapshot |

**Instrucțiuni comune:** ordinea de citire din CLAUDE.md + secțiunile numite din ARHITECTURE.md · scriu doar în folderele lor, niciodată în `backend/db/` · nevoile din alt lane merg în RISKS.md §6 · nu citesc `.env` · nu fac commit · nu pornesc subagenți · doar date reale · două eșecuri pe o sursă → RISKS.md §5 și mai departe · livrează cel puțin un test · raportează fișierele, testele, problemele și cererile.

## 8. Plan de execuție
**Faza 0 — orchestrator, secvențial** (vezi §1).

**Faza 1 — primele date cap-coadă**
| Task | Cine |
|---|---|
| 1.1 Interfața `Collector`, runner, `collect.py`, pre-filtru (regex brand + limbă) | collector |
| 1.2 Colector YouTube | collector |
| 1.3 Client Apify + Reddit + Trustpilot | collector |
| 1.4 🚩 Prima colectare reală, ≥ 300 de mențiuni | orchestrator |
| 1.5 Prompt v1, schema Pydantic, `extract.py`, `analyze.py`, eșantionare gold | analyst |
| 1.6 Analiza primelor 300: cost per 1.000 + extrapolare | orchestrator |
| 1.7 Fișierul de etichetare gold → echipa etichetează → import | orchestrator + echipa |
| 1.8 `gold_eval.py` Haiku vs Sonnet | analyst |
| 1.9 Filtre API + `/overview`, `/matrix`, `/market`, `/mentions` | api-builder |
| 1.10 Adaptarea template-ului (navigație, filtre globale, română) | ui-builder |
| 1.11 Ecranele Overview și Matrice | ui-builder |
| 1.12 Review, raport, push | reviewer + orchestrator |

Grupuri: **1A** = collector, analyst, api-builder, ui-builder în paralel · **1B** după 1.4 · **1C** evaluare + review.

**Faza 2 — volum și ecranele de decizie**
2.1 Google Maps · 2.2 Softpedia · 2.3 Facebook + Instagram (doar dacă plafonul permite) · 2.4 dedup + `snapshot.py` export/import fără `raw_json` · 2.5 colectarea mare (orchestrator; ⛔ întreb peste 2.000 de rezultate sau 3 $ per rulare) · 2.6 prompt v2, înghețat · 2.7 ⛔ analiza pe tot volumul, după ce arăt costul · 2.8 `anomalies.py` (fereastră configurabilă, σ minim 1) + backtest + rezumat LLM · 2.9 API `/retention`, `/migrations`, `/geo`, `/alerts`, `/quality` · 2.10 ecranele Explorer, Rămân/Pleacă, Alerte · 2.11 Sankey + hartă (viz-builder) · 2.12 review, raport, push.

**Faza 3 — chat, calitate, robustețe**
3.1 `ask.py` (un singur SELECT pe view-uri, validare, `LIMIT 500`, conexiune RO, `ask_cache`, plafon de cost; pytest cu interogări ostile) · 3.2 `POST /ask`, `POST /collect/{source}`, starea cererii · 3.3 ecranele Calitatea datelor și Întreabă datele + „Refresh live” · 3.4 import Brand24 (CSV/XLSX, emoji), scheduler orar, coada `collect_requests`, `DEMO_MODE` · 3.5 stări goale + fiecare bug din RISKS.md §4 verificat · 3.6 Docker validat pe o clonă curată (PC acasă).

**Faza 4 — demo**
4.1 joi 12:00 ultima colectare + analiză · 4.2 joi 13:00 snapshot final + test offline cu `DEMO_MODE=1` și rețeaua oprită (+ review GDPR) · 4.3 doar buguri; 15:00 code freeze, tag, push · 4.4 fișa de cifre pentru slide-uri, din snapshot.

## 9. Calendar orientativ
| Interval | Ce |
|---|---|
| mie 15:00–16:45 | Faza 0 |
| mie 16:45–18:15 | grupul 1A → 🚩 300 de mențiuni reale |
| mie 18:15–20:30 | analiza celor 300, etichetarea gold, Overview + Matrice, raport Faza 1 |
| mie 20:30–24:00 | Faza 2 (construcție); costul analizei complete arătat lui Andrei |
| peste noapte | colectare + analiză nesupravegheate — **pe PC-ul de acasă sau în cloud** |
| joi 08:00–12:00 | Faza 3 |
| joi 12:00–17:00 | Faza 4 (snapshot 13:00, code freeze 15:00, demo 17:00) |
