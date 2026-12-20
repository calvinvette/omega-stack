#!/bin/sh
# Opt-in managed alternative. No credentials or data are copied to Databricks.
set -eu
ref=${1:-$(git symbolic-ref --short HEAD)}
cd "$(dirname "$0")/../.."
: "${DATABRICKS_CONFIG_PROFILE:?select a profile}" "${LAKEBASE_PROJECT:?set a project ID}" "${LAKEBASE_PARENT:?set a parent branch ID}"
branch=$(.venv/bin/python - "$ref" <<'PY'
import os, re, sys
sys.path.insert(0, 'deploy/tools')
from branch import branch_id
for key in ('LAKEBASE_PROJECT', 'LAKEBASE_PARENT'):
    if not re.fullmatch(r'[a-z][a-z0-9-]{0,62}', os.environ[key]):
        raise SystemExit('Invalid ' + key)
if sys.argv[1] == 'main':
    raise SystemExit('Choose a feature branch')
print(branch_id(sys.argv[1]))
PY
)
parent="projects/$LAKEBASE_PROJECT/branches/$LAKEBASE_PARENT"
exec databricks postgres create-branch "projects/$LAKEBASE_PROJECT" "$branch" \
  --profile "$DATABRICKS_CONFIG_PROFILE" \
  --json "{\"spec\":{\"source_branch\":\"$parent\",\"ttl\":\"604800s\"}}"
