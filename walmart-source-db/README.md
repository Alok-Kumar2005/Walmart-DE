# Walmart Source DB (Postgres) + Natural-Language Search

Replacement for the "Agentic DB" in the Airflow + dbt Walmart project.
Postgres is the source DB; a Groq-powered chatbot adds the "ask in plain English" search.

## Structure
```
walmart-source-db/
├── docker-compose.yml        # Postgres container
├── .env.example              # copy to .env, add GROQ_API_KEY
├── requirements.txt
├── config.py                 # shared settings (reads .env)
├── walmart_dataset/          # put the instructor's CSV files here
├── scripts/
│   └── load_data.py          # CSV -> Postgres tables
└── search/
    ├── nl_to_sql.py          # LangChain + Groq text-to-SQL engine
    ├── cli.py                # terminal chatbot
    └── app.py                # Streamlit chatbot
```

## Setup
```bash
cp .env.example .env            # then edit .env and paste your GROQ_API_KEY
python -m venv .venv && source .venv/bin/activate    # Windows: .venv\Scripts\activate
pip install -r requirements.txt

# copy the CSVs from the instructor's repo (walmart_dataset/) into ./walmart_dataset/
docker compose up -d
python scripts/load_data.py            # add --dayfirst if dates are DD-MM-YYYY
```

Check data:
```bash
docker exec -it walmart_source_db psql -U walmart_user -d walmart_db -c "\dt source.*"
```

## Natural-language search
```bash
python search/cli.py            # terminal
streamlit run search/app.py     # browser UI
```
Example questions: "Top 5 stores by total sales", "Average weekly sales during holidays".

Safety: the generated SQL must be a single SELECT, runs in a read-only session with a 15 s timeout,
and results are capped at 200 rows.

## Airflow connection
```bash
airflow connections add walmart_source_pg \
  --conn-type postgres --conn-host host.docker.internal --conn-port 5433 \
  --conn-login walmart_user --conn-password walmart_pass --conn-schema walmart_db
```
Use host `source_postgres` + port `5432` instead if Airflow shares this compose network.
Incremental loads: filter on the `updated_at` column that `load_data.py` adds to each table.
