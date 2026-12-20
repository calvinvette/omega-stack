FROM docker.io/library/maven:3.9-eclipse-temurin-17 AS deps
WORKDIR /build
COPY deploy/opensharing/pom.xml ./
RUN mvn --batch-mode --no-transfer-progress org.apache.maven.plugins:maven-dependency-plugin:3.9.0:copy-dependencies \
    -DincludeScope=runtime -DoutputDirectory=/opt/opensharing/lib

FROM docker.io/library/python:3.11-slim-bookworm
RUN apt-get update && apt-get install -y --no-install-recommends openjdk-17-jre-headless \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd --gid 1000 opensharing \
    && useradd --uid 1000 --gid 1000 --create-home --home-dir /var/lib/opensharing --shell /usr/sbin/nologin opensharing
COPY --from=deps /opt/opensharing/lib /opt/opensharing/lib
COPY deploy/opensharing/start.py /opt/opensharing/start.py
USER 1000:1000
EXPOSE 8090
ENTRYPOINT ["python3", "/opt/opensharing/start.py"]
