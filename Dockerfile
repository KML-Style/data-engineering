FROM apache/airflow:2.9.3-python3.11

USER airflow
RUN pip install --no-cache-dir \
    dbt-core==1.8.8 \
    dbt-postgres==1.8.2 \
    pymongo==4.8.0 \
    psycopg2-binary==2.9.9 \
    requests==2.32.3 \
    python-dotenv==1.0.1 \
    "openai>=1.0,<2.0" \
    pydantic \
    "youtube-transcript-api>=1.0,<2.0"