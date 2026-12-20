FROM docker.io/apache/spark:4.2.0-scala2.13-java17-python3-ubuntu

USER root
RUN python3 -m pip install --no-cache-dir "delta-spark==4.4.1"
COPY deploy/spark-defaults.conf /opt/spark/conf/spark-defaults.conf
USER spark
COPY spark_pipelines/ /opt/spark-pipelines/
