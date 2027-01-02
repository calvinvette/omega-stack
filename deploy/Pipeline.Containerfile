FROM docker.io/library/python:3.11.18-slim-bookworm@sha256:239247b4474bd06f64928957080b8b3f0e6b889288c1d1c9cbe77ad489628254
RUN pip install --no-cache-dir 'pyspark-client==4.2.0' 'psycopg[binary]==3.3.11'
COPY deploy/tools/status.py deploy/tools/registry.py deploy/tools/workspace.py deploy/tools/identity.py deploy/tools/alerts.py /app/
COPY deploy/tools/ask.py deploy/tools/ask_policy.py deploy/tools/ask_agent.py /app/
RUN chmod 0444 /app/*.py
USER 65532:65532
CMD ["python3", "/app/status.py"]
