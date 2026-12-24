FROM docker.io/library/node:26-bookworm-slim AS ui
WORKDIR /build
COPY --from=hostui package.json package-lock.json ./
COPY --from=hostui packages/components/package.json ./packages/components/
RUN npm ci
COPY --from=hostui index.html tsconfig.json ./
COPY --from=hostui src ./src
COPY --from=hostui packages ./packages
RUN npm run build

FROM docker.io/library/python:3.11-slim-bookworm
COPY --from=ui /build/dist /app/hostui
COPY --from=ui /build/src/pipeline/r1.json /app/r1.json
RUN pip install --no-cache-dir 'kafka-python>=2.2,<3'
COPY deploy/tools/status.py deploy/tools/registry.py deploy/tools/workspace.py deploy/tools/alerts.py /app/
RUN install -d -o 65532 -g 65532 -m 0750 /var/lib/omega-hostui
ENV HOSTUI_DB=/var/lib/omega-hostui/registry.sqlite
USER 65532:65532
CMD ["python3", "/app/status.py"]
