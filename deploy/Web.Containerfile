FROM docker.io/library/node:26.15.1-bookworm-slim@sha256:91800df00693b328158b9ed5ed77eb28d63afdba500fed37789eed57dc17e214 AS ui
WORKDIR /build
COPY --from=hostui package.json package-lock.json ./
COPY --from=hostui packages/components/package.json ./packages/components/
RUN npm ci
COPY --from=hostui index.html tsconfig.json ./
COPY --from=hostui src ./src
COPY --from=hostui packages ./packages
RUN npm run build

FROM docker.io/library/python:3.11.18-slim-bookworm@sha256:239247b4474bd06f64928957080b8b3f0e6b889288c1d1c9cbe77ad489628254
COPY --from=ui /build/dist /app/hostui
COPY --from=ui /build/src/pipeline/r1.json /app/r1.json
RUN pip install --no-cache-dir 'kafka-python==2.3.3'
COPY deploy/tools/status.py deploy/tools/registry.py deploy/tools/workspace.py deploy/tools/identity.py deploy/tools/alerts.py /app/
COPY deploy/tools/ask.py deploy/tools/ask_policy.py deploy/tools/ask_agent.py /app/
RUN chmod 0444 /app/*.py /app/r1.json \
    && install -d -o 65532 -g 65532 -m 0750 /var/lib/omega-hostui
ENV HOSTUI_DB=/var/lib/omega-hostui/registry.sqlite
USER 65532:65532
CMD ["python3", "/app/status.py"]
