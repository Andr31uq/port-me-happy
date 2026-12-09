-- CONTRACT — Port Me Happy!
-- Owned by the orchestrator (Lane 0). Do not edit without a matching change in
-- docs/ARHITECTURE.md §5 and backend/db/models.py.
-- The script is idempotent: db.init_db() runs it on every start.

CREATE TABLE IF NOT EXISTS raw_mentions (
  id TEXT PRIMARY KEY,               -- sha1(source:external_id)
  source TEXT NOT NULL,              -- youtube|reddit|trustpilot|google_maps|facebook|instagram|brand24|softpedia
  external_id TEXT NOT NULL,
  url TEXT, parent_url TEXT, parent_title TEXT,
  text TEXT NOT NULL,
  text_norm_hash TEXT,               -- sha1 of the normalized text (dedup across sources)
  lang TEXT,
  author_hash TEXT,                  -- sha256(source+author_id+SALT); the raw author id is never stored in a column
  rating REAL, likes INTEGER, replies INTEGER,
  place_county TEXT,                 -- Google Maps only: county code of the store
  place_city TEXT,
  brand_hint TEXT,                   -- brand of the page / store / query where the mention was found
  query TEXT,
  created_at TEXT NOT NULL,          -- ISO 8601, UTC
  collected_at TEXT NOT NULL,        -- ISO 8601, UTC
  created_at_estimated INTEGER DEFAULT 0,   -- 1 = date was missing or relative; excluded from trends and anomalies
  is_candidate INTEGER DEFAULT 0,    -- 1 = passed the pre-filter and goes to the LLM
  analysis_status TEXT DEFAULT 'pending',   -- pending|done|failed|skipped
  skip_reason TEXT,                  -- too_short|not_romanian|no_brand|duplicate (only when skipped)
  duplicate_of TEXT,                 -- id of the first mention with the same text_norm_hash
  raw_json TEXT                      -- full source payload; LOCAL ONLY (never in snapshots, API responses or views)
);

CREATE TABLE IF NOT EXISTS analyses (
  mention_id TEXT PRIMARY KEY REFERENCES raw_mentions(id),
  model TEXT, prompt_version TEXT,
  is_relevant INTEGER, language TEXT,
  emotion TEXT,                      -- anger|frustration|disappointment|confusion|neutral|satisfaction|joy
  urgency INTEGER,                   -- 1..5
  churn_intent TEXT,                 -- none|considering|decided|done
  migration_from TEXT, migration_to TEXT,
  migration_status TEXT,             -- none|considering|declared
  segment TEXT,                      -- b2c|b2b|prepay|unknown (only when stated explicitly)
  life_stage TEXT,                   -- student|parent|retiree|unknown (only when stated explicitly)
  location_mentioned TEXT,           -- locality exactly as written in the text
  county TEXT,                       -- normalized county code (from place_county or location_mentioned)
  sarcasm INTEGER,
  summary TEXT, confidence REAL,
  input_tokens INTEGER, output_tokens INTEGER,
  analyzed_at TEXT
);

CREATE TABLE IF NOT EXISTS opinions (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  mention_id TEXT REFERENCES raw_mentions(id),
  brand TEXT NOT NULL,               -- orange|yoxo|digi|vodafone|telekom|other
  service TEXT,                      -- mobile|5g|fixed_internet|fiber|tv|roaming|esim|app|store|general
  category TEXT NOT NULL,            -- one of the 15 keys in config/taxonomy.yaml
  sentiment REAL NOT NULL,           -- -1..1
  driver TEXT NOT NULL,              -- PUSH|PULL|STAY|BARRIER|NONE
  evidence TEXT                      -- exact fragment of the mention text
);

CREATE TABLE IF NOT EXISTS alerts (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  brand TEXT, category TEXT, county TEXT,
  window_start TEXT, window_end TEXT,
  neg_count INTEGER, baseline_mean REAL, baseline_std REAL, z REAL,
  summary TEXT, mention_ids TEXT,    -- mention_ids: JSON array
  created_at TEXT
);

CREATE TABLE IF NOT EXISTS collection_runs (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  source TEXT, started_at TEXT, finished_at TEXT,
  items_new INTEGER, items_total INTEGER,
  est_cost_usd REAL, status TEXT,    -- running|done|failed
  error TEXT
);

CREATE TABLE IF NOT EXISTS llm_usage (            -- Claude budget
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  model TEXT, purpose TEXT,          -- extract|chat|alert_summary|eval
  input_tokens INTEGER, output_tokens INTEGER,
  cache_read_tokens INTEGER, cache_write_tokens INTEGER,
  est_cost_usd REAL, created_at TEXT
);

CREATE TABLE IF NOT EXISTS gold_labels (
  mention_id TEXT, field TEXT, value TEXT, labeler TEXT,
  PRIMARY KEY (mention_id, field)
);

CREATE TABLE IF NOT EXISTS eval_predictions (     -- per-model predictions on the gold set (gold_eval.py)
  mention_id TEXT, model TEXT, prompt_version TEXT,
  field TEXT, value TEXT,            -- same fields as gold_labels
  created_at TEXT,
  PRIMARY KEY (mention_id, model, prompt_version, field)
);

CREATE TABLE IF NOT EXISTS collect_requests (     -- "Refresh live" queue: the API inserts, the worker executes
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  source TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'queued',   -- queued|running|done|failed
  requested_at TEXT NOT NULL, started_at TEXT, finished_at TEXT,
  items_new INTEGER, items_analyzed INTEGER,
  error TEXT
);

CREATE TABLE IF NOT EXISTS ask_cache (            -- "Întreabă datele" answers, reused offline (DEMO_MODE)
  question_norm TEXT PRIMARY KEY,    -- db.normalize_text(question)
  question TEXT NOT NULL,
  response_json TEXT NOT NULL,       -- {answer, sql, rows, chart, quotes[]}
  model TEXT,
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS mention_embeddings (   -- vector index for the semantic search of "Întreabă datele" (analysis/rag.py)
  mention_id TEXT PRIMARY KEY REFERENCES raw_mentions(id),   -- only relevant mentions of sources that are not paused
  model TEXT NOT NULL,               -- EMBED_MODEL that produced the vector; search reads only the current model
  dim INTEGER NOT NULL,
  vector BLOB NOT NULL,              -- float32 little-endian, L2-normalised (dim * 4 bytes)
  text_hash TEXT NOT NULL,           -- sha1 of the embedded string (+ recipe version): a changed text is re-embedded
  created_at TEXT NOT NULL           -- ISO 8601, UTC
);

CREATE INDEX IF NOT EXISTS idx_raw_created ON raw_mentions(created_at);
CREATE INDEX IF NOT EXISTS idx_raw_status ON raw_mentions(analysis_status, is_candidate);
CREATE INDEX IF NOT EXISTS idx_raw_source ON raw_mentions(source);
CREATE INDEX IF NOT EXISTS idx_raw_text_hash ON raw_mentions(text_norm_hash);
CREATE INDEX IF NOT EXISTS idx_op_brand_cat ON opinions(brand, category);
CREATE INDEX IF NOT EXISTS idx_op_mention ON opinions(mention_id);
CREATE INDEX IF NOT EXISTS idx_an_county ON analyses(county);
CREATE INDEX IF NOT EXISTS idx_an_migration ON analyses(migration_status);

-- Views for "Întreabă datele" (§9): relevant mentions only, without raw_json and author_hash.
DROP VIEW IF EXISTS v_mentions;
CREATE VIEW v_mentions AS
SELECT m.id, m.source, m.url, m.parent_title, m.text, m.rating, m.likes, m.replies,
       m.created_at, m.created_at_estimated,
       a.emotion, a.urgency, a.churn_intent,
       a.migration_from, a.migration_to, a.migration_status,
       a.segment, a.life_stage, a.location_mentioned, a.county,
       a.sarcasm, a.summary, a.confidence
FROM raw_mentions m JOIN analyses a ON a.mention_id = m.id
WHERE a.is_relevant = 1;

DROP VIEW IF EXISTS v_opinions;
CREATE VIEW v_opinions AS
SELECT o.id, o.mention_id, o.brand, o.service, o.category, o.sentiment, o.driver, o.evidence,
       m.source, m.url, m.created_at, a.county
FROM opinions o
JOIN raw_mentions m ON m.id = o.mention_id
JOIN analyses a ON a.mention_id = o.mention_id
WHERE a.is_relevant = 1;
