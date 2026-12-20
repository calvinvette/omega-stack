FROM docker.io/library/python:3.11-slim-bookworm
COPY deploy/tools/status.py /app/status.py
USER 65532:65532
CMD ["python3", "/app/status.py"]
