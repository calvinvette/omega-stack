FROM ghcr.io/astral-sh/uv:0.11 AS uv
FROM docker.io/pgvector/pgvector:pg17-bookworm
COPY --from=uv /uv /usr/local/bin/uv
ENV UV_PYTHON_INSTALL_DIR=/opt/python PATH="/opt/venv/bin:$PATH" PYTHONDONTWRITEBYTECODE=1
COPY deploy/tools/requirements.txt /opt/omega/
RUN uv venv --python 3.12 /opt/venv \
 && uv pip install --no-cache --python /opt/venv/bin/python -r /opt/omega/requirements.txt
WORKDIR /opt/omega
COPY deploy/tools/*.py deploy/tools/agent-init.sql ./
USER 65532:65532
ENTRYPOINT ["python", "branch.py"]
