FROM docker.io/apache/airflow:2.11.0-python3.11

USER root
RUN apt-get update \
    && apt-get install -y --no-install-recommends openjdk-17-jre-headless \
    && ln -s "$(dirname "$(dirname "$(readlink -f "$(command -v java)")")")" /opt/java \
    && rm -rf /var/lib/apt/lists/*
ENV JAVA_HOME=/opt/java

USER airflow
RUN pip install --no-cache-dir \
    "apache-airflow-providers-apache-spark==6.4.0" \
    "pyspark[pipelines]==4.2.0" \
    "delta-spark==4.4.1"
COPY --chown=airflow:root dags/ /opt/airflow/dags/
COPY --chown=airflow:root spark_pipelines/ /opt/airflow/spark-pipelines/
COPY deploy/airflow-init.sh /opt/airflow/init-airflow.sh
