FROM docker.io/library/python:3.11-slim-bookworm
RUN pip install --no-cache-dir 'pyspark-client==4.2.0' 'psycopg[binary]>=3.2,<4'
COPY deploy/tools/status.py deploy/tools/registry.py deploy/tools/workspace.py deploy/tools/alerts.py /app/
USER 65532:65532
CMD ["python3", "/app/status.py"]
