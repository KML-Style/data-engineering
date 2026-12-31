from datetime import datetime, timedelta
from airflow import DAG
from airflow.operators.bash import BashOperator
from airflow.operators.python import PythonOperator
from airflow.utils.trigger_rule import TriggerRule

from ingest.api_football.fetch_api_football import fetch_fixtures_to_mongo
from ingest.youtube.fetch_youtube import main as run_youtube_ingest
from ingest.mongo_to_postgres import export_mongo_to_postgres, run_bronze_quality_checks
from ai_backend.services.cliche_extractor import run_ai_cliche_extraction

default_args = {
    "owner": "group_1_insa",
    "retries": 1,
    "retry_delay": timedelta(minutes=2),
}

with DAG(
    dag_id="football_banality_pipeline",
    default_args=default_args,
    start_date=datetime(2026, 11, 1),
    schedule="@weekly",
    catchup=False,
    params={
        "league_id": 61,
        "season": 2024,
        "youtube_limit": 5,
    },
    tags=["insa", "data-engineering", "medallion"],
) as dag:

    t_api_football = PythonOperator(
        task_id="ingest_api_football_to_mongo",
        python_callable=fetch_fixtures_to_mongo,
        op_kwargs={
            "league_id": "{{ params.league_id }}",
            "season": "{{ params.season }}",
            "batch_date": "{{ ds }}",
        },
    )

    t_youtube = PythonOperator(
        task_id="ingest_youtube_to_mongo",
        python_callable=lambda league_id, season, limit: run_youtube_ingest([
            "--league", str(league_id),
            "--season", str(season),
            "--limit", str(limit),
            "--per-match", "2",
        ]),
        op_kwargs={
            "league_id": "{{ params.league_id }}",
            "season": "{{ params.season }}",
            "limit": "{{ params.youtube_limit }}",
        },
    )

    t_mongo_to_pg = PythonOperator(
        task_id="load_mongo_to_postgres_bronze",
        python_callable=export_mongo_to_postgres,
        op_kwargs={"batch_date": "{{ ds }}"},
    )

    t_dq_bronze = PythonOperator(
        task_id="bronze_data_quality_checks",
        python_callable=run_bronze_quality_checks,
    )

    t_dbt_run = BashOperator(
        task_id="dbt_run_silver_gold",
        bash_command="cd /opt/airflow/dbt_project && dbt run --profiles-dir .",
    )

    t_dbt_seed = BashOperator(
        task_id="dbt_seed_reference_data",
        bash_command="cd /opt/airflow/dbt_project && dbt seed --profiles-dir .",
        trigger_rule=TriggerRule.ALL_DONE,
    )

    t_ai_cliche_extraction = PythonOperator(
        task_id="extract_cliches_with_ai",
        python_callable=run_ai_cliche_extraction,
    )

    t_dbt_test = BashOperator(
        task_id="dbt_test_models",
        bash_command="cd /opt/airflow/dbt_project && dbt test --profiles-dir .",
    )

    (
        t_api_football
        >> t_youtube
        >> t_mongo_to_pg
        >> t_dq_bronze
        >> t_ai_cliche_extraction
        >> t_dbt_seed
        >> t_dbt_run
        >> t_dbt_test
    )