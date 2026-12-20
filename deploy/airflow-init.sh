#!/usr/bin/env bash
set -euo pipefail

airflow db migrate

if ! airflow users list --output json | python3 -c '
import json
import os
import sys

users = json.load(sys.stdin)
expected = os.environ["AIRFLOW_ADMIN_USERNAME"]
raise SystemExit(0 if any(user.get("username") == expected for user in users) else 1)
'; then
  airflow users create \
    --username "$AIRFLOW_ADMIN_USERNAME" \
    --password "$AIRFLOW_ADMIN_PASSWORD" \
    --firstname Platform \
    --lastname Admin \
    --role Admin \
    --email "$AIRFLOW_ADMIN_EMAIL"
fi
