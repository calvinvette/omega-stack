FROM docker.io/pgvector/pgvector:pg17-bookworm

RUN apt-get update \
    && apt-get install -y --no-install-recommends postgresql-17-postgis-3 postgresql-17-postgis-3-scripts \
    && rm -rf /var/lib/apt/lists/*
COPY deploy/pgvector.sql /docker-entrypoint-initdb.d/01-pgvector.sql
COPY deploy/postgis.sql /docker-entrypoint-initdb.d/02-postgis.sql
RUN chmod 0444 /docker-entrypoint-initdb.d/01-pgvector.sql /docker-entrypoint-initdb.d/02-postgis.sql
