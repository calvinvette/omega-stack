"""Shared lakeFS REST and path-style S3 clients."""
import base64
import json
import os
from urllib.request import Request, urlopen

import boto3
from botocore.config import Config

REPO = "omega"
ROOT = "/repositories/" + REPO
TABLE = "tables/locations"


def api(path, data=None):
    key = os.environ["LAKEFS_ACCESS_KEY"]
    secret = os.environ["LAKEFS_SECRET_KEY"]
    auth = base64.b64encode(f"{key}:{secret}".encode()).decode()
    req = Request(os.environ["LAKEFS_ENDPOINT"] + "/api/v1" + path,
                  data=json.dumps(data).encode() if data is not None else None,
                  headers={"Authorization": "Basic " + auth, "Content-Type": "application/json"})
    with urlopen(req, timeout=60) as resp:
        return resp.read() if data is not None and path == ROOT + "/branches" else json.load(resp)


def s3(endpoint=None):
    return boto3.client("s3", endpoint_url=endpoint or os.environ["LAKEFS_ENDPOINT"],
        aws_access_key_id=os.environ["LAKEFS_ACCESS_KEY"],
        aws_secret_access_key=os.environ["LAKEFS_SECRET_KEY"], region_name="us-east-1",
        config=Config(signature_version="s3v4", s3={"addressing_style":"path"},
            request_checksum_calculation="when_required",response_checksum_validation="when_required"))


def options():
    return {"AWS_ENDPOINT_URL": os.environ["LAKEFS_ENDPOINT"],
            "AWS_REGION":"us-east-1", "AWS_ALLOW_HTTP":"true",
            "AWS_ACCESS_KEY_ID": os.environ["LAKEFS_ACCESS_KEY"],
            "AWS_SECRET_ACCESS_KEY": os.environ["LAKEFS_SECRET_KEY"],
            "AWS_S3_ALLOW_UNSAFE_RENAME": "true"}
