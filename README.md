# ⚽ Football Banality Index — Data Warehouse & ETL Pipeline

**INSA Lyon — 5IF Data Engineering Project (Group 1)**

An end-to-end automated Data Engineering pipeline that ingests football match data (**API-Football**) and press-conference/interview transcripts (**YouTube Data API v3 + YouTube Transcript API**) into **MongoDB**, loads them into **PostgreSQL** following a **Medallion Architecture** (`bronze` → `silver` → `gold`), transforms and tests them with **dbt**, orchestrates everything via **Apache Airflow**, and exposes the insights through an interactive **Streamlit** dashboard.

---

## 1. Architecture Overview

```text
API-Football (REST) ──┐
                      ├──► MongoDB (Raw Landing: raw_football_fixtures, raw_youtube)
YouTube Data API v3 ──┘                     │
                                            ▼  (Airflow PythonOperator — Idempotent UPSERT)
                               PostgreSQL [bronze]
                               (football_fixtures, youtube_videos)
                                            │
                                            ▼  (Airflow DQ Checks + dbt seed / dbt run)
                               PostgreSQL [silver]
                               (stg_fixtures, stg_videos, int_cliche_matches, cliche_lexicon)
                                            │
                                            ▼  (dbt run + dbt test — Star Schema)
                               PostgreSQL [gold]
                               (fact_declaration, dim_person, dim_club, dim_game,
                                dim_competition, dim_media, dim_date, dim_cliche,
                                association_declaration_cliche)
                                            │
                                            ▼
                               Analytics & Visualization
                         (sql/analytical_queries.sql & Streamlit app.py)
```

---

## 2. Project Structure

```text
.
├── dags/
│   └── banality_pipeline_dag.py      # Main Airflow DAG (parameterized & idempotent)
├── dbt_project/
│   ├── dbt_project.yml               # dbt configuration (silver views, gold tables)
│   ├── profiles.yml                  # Postgres connection via environment variables
│   ├── macros/                       # Custom schema naming
│   ├── seeds/cliche_lexicon.csv      # Curated FR/EN football cliché lexicon (20 expressions)
│   └── models/
│       ├── sources.yaml
│       ├── silver/                   # Cleaning, deduplication & cliché matching
│       └── gold/                     # Star schema (fact + 7 dims + bridge + 33 dbt tests)
├── ingest/
│   ├── mongo_to_postgres.py          # MongoDB -> Postgres Bronze loader + DQ checks
│   └── youtube/                      # API-Football & YouTube ingestion modules
├── sql/
│   └── analytical_queries.sql        # Business queries answering Project 1 questions
├── docs/images/                      # Screenshots (Airflow, dbt, Streamlit)
├── app.py                            # Interactive Streamlit analytics dashboard
├── Dockerfile                        # Custom Airflow image (dbt-postgres, pymongo, etc.)
├── docker-compose.yaml                # Airflow, Postgres (Airflow + DW), MongoDB
└── .env                              # Local configuration (create locally; do not commit)
```

---

## 3. Setup & How to Run

### Prerequisites
- Docker & Docker Compose
- Python 3.10+ (for running the Streamlit dashboard locally)
- API keys for [API-Football](https://www.api-football.com/) and [YouTube Data API v3](https://console.cloud.google.com/)

### 1. Configure Environment Variables
Create a local `.env` file in the project root. It is ignored by Git; do not commit credentials.

Configure the required API and database settings:

```dotenv
API_FOOTBALL_KEY=<your-api-football-key>
YOUTUBE_API_KEY=<your-youtube-api-key>
MONGO_URI=<your-mongodb-uri>
DW_HOST=postgres_dw
DW_PORT=5432
DW_DB=football_dw
DW_USER=<your-dw-user>
DW_PASSWORD=<your-dw-password>
```

For the locally run Streamlit dashboard, optionally set `STREAMLIT_DW_HOST=localhost` and
`STREAMLIT_DW_PORT=5433`; the Compose service exposes the warehouse on port `5433`.

### 2. Start the Data Pipeline Stack
```bash
docker compose up -d --build
```

### 3. Trigger the Airflow DAG
1. Open the Airflow UI at `http://localhost:8080` (default credentials: `admin` / `admin`).
2. Unpause `football_banality_pipeline`.
3. Click **Trigger DAG w/ config** with your parameters (example):
   ```json
   {
     "league_id": 61,
     "season": 2024,
     "youtube_limit": 5
   }
   ```

### 4. Run Analytical SQL Queries
```bash
docker compose exec -T postgres_dw sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB"' < sql/analytical_queries.sql
```

### 5. Launch the Streamlit Analytics Dashboard
```bash
pip install streamlit psycopg2-binary pandas python-dotenv
streamlit run app.py
```
Then open `http://localhost:8501` in your browser.

---

## 4. Pipeline & Dashboard Visuals

Screenshots are not included yet. Add them under `docs/images/` and embed them here when available:

- Airflow DAG: `docs/images/airflow_dag.png`
- dbt lineage and test run: `docs/images/dbt_lineage.png`
- Streamlit dashboard: `docs/images/streamlit_dashboard.png`

---

## 5. Modeling Notes

- **Idempotency:** Ingestion uses MongoDB upserts and cache-first checks; PostgreSQL Bronze uses `ON CONFLICT DO UPDATE`. The dbt `fact_declaration` model is rebuilt as a table (not incrementally materialized) and uses deterministic keys.
- **Speaker Dimension (`dim_person`):** The current model assigns declarations to the **Unknown Member sentinel (`id = -1`, `Unknown Unidentified Speaker`)** rather than fabricating speaker identities. Speaker attribution is not implemented yet; an AI diarization/NER agent is planned.
- **Cliché Detection (`dim_cliche`):** Powered by a curated FR/EN `dbt seed` (`cliche_lexicon.csv`) matched deterministically in SQL against interview transcripts.

---

## 6. Analytical Query Results (Ligue 1 — 2024 Sample)

### Global KPIs (Streamlit dashboard)
- **Declarations analyzed:** 12
- **Average Banality Index:** `0.0011`
- **Average words per interview:** 2,998
- **Total cliché occurrences detected:** 20

### Q1 — Speaker Banality Ratio (`SQL threshold = 0.01`)

**Interpretation note:** All 12 declarations currently reference the unknown-speaker sentinel, so this result does not compare identified speakers. The coaches-only query returns no rows. The Streamlit dashboard uses a separate default threshold of `0.001`.

| id | firstname | name | nb_declarations | nb_banal_declarations | ratio |
|---:|---|---|---:|---:|---:|
| -1 | Unknown | Unidentified Speaker | 12 | 0 | 0.0000 |

### Q2 — Top 5 Most Used Cliché Expressions
| id | expression | occurrences |
|---:|---|---:|
| 10 | collectif | 10 |
| 11 | état d'esprit | 5 |
| 9 | le plus important | 2 |
| 3 | les trois points | 1 |
| 7 | continuer à travailler | 1 |

### Q3 — Banality Index by Match Result, Interview Timing & Stakes

These are descriptive results for this 12-declaration sample, not evidence that match context causes a change in banality. In particular, there is only one post-match declaration and one observed stake category.

**By Match Result:**
| result | avg_banality_index | nb_declarations |
|---|---:|---:|
| AWAY_WIN | 0.0013 | 5 |
| DRAW | 0.0013 | 4 |
| HOME_WIN | 0.0006 | 3 |

**By Interview Timing (`type`):**
| type | avg_banality_index | nb_declarations |
|---|---:|---:|
| pre | 0.0012 | 11 |
| post | 0.0005 | 1 |

**By Match Stakes:**
| stakes | avg_banality_index | nb_declarations |
|---|---:|---:|
| Regular | 0.0011 | 12 |

### Q4 — Clubs with the Highest Banality in This Sample
| id | club_name | nb_declarations | avg_banality_index | median_banality |
|---:|---|---:|---:|---:|
| 77 | Angers | 7 | 0.0014 | 0.0015 |
| 106 | Stade Brestois 29 | 1 | 0.0012 | 0.0012 |
| 95 | Strasbourg | 2 | 0.0009 | 0.00085 |
| 84 | Nice | 1 | 0.0005 | 0.0005 |
| 94 | Rennes | 1 | 0.0003 | 0.0003 |

### Q5 — Media Channels with the Lowest Banality in This Sample

The channel counts are small, so treat this ranking as descriptive rather than representative.

| name | nb_declarations | avg_banality_index | median_banality |
|---|---:|---:|---:|
| OGC Nice | 1 | 0.0005 | 0.0005 |
| Stade Rennais F.C. - Officiel | 2 | 0.0007 | 0.0007 |
| Angers SCO | 8 | 0.0013 | 0.00105 |
| La médiathèque OMan Vidéo | 1 | 0.0012 | 0.0012 |

**By Media Type:** `YouTube` — 12 declarations, avg `0.0011`, median `0.00085`.

---

## 7. Team (Group 1 — INSA Lyon)
- **Nathan LEBRE** — Product Owner & Developer
- **Anh Khoa BUI** — Tech Lead & Developer
- **Dame DIENG** — Deliverable Quality Manager & Developer