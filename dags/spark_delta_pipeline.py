from __future__ import annotations

from datetime import datetime

from airflow import DAG
from airflow.providers.apache.spark.operators.spark_pipelines import SparkPipelinesOperator


with DAG(
    dag_id="omega_spark_delta",
    description="Run the Spark Declarative Pipeline backed by Delta Lake on RustFS.",
    start_date=datetime(2026, 1, 1),
    schedule=None,
    catchup=False,
    tags=["spark", "delta", "rustfs", "unity-catalog"],
) as dag:
    run_pipeline = SparkPipelinesOperator(
        task_id="run_delta_pipeline",
        pipeline_spec="/opt/airflow/spark-pipelines/spark-pipeline.yml",
        pipeline_command="run",
        conn_id="spark_default",
    )
