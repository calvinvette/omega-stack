"""Read-only Delta Sharing v1 snapshot provider for one explicit public table."""
import hashlib
import hmac
import json
import os
import re
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

import pyarrow as pa
from deltalake import DeltaTable

from lake import REPO, ROOT, TABLE, api, options, s3

SHARE={"name":"omega"}
SCHEMA={"name":"default","share":"omega"}
NAME={"name":"locations","schema":"default","share":"omega"}
BASE="/delta-sharing/shares"
S=BASE+"/omega"
T=S+"/schemas/default/tables"
LOCATION=T+"/locations"
LISTS={BASE:{"items":[SHARE]}, S:SHARE,S+"/schemas":{"items":[SCHEMA]},
       S+"/all-tables":{"items":[NAME]}, T:{"items":[NAME]}}
TTL=300


def snapshot():
    head=api(ROOT+"/branches/main")["commit_id"]
    # Resolve all log actions and signed URLs at one immutable commit.
    table=DeltaTable(f"s3://{REPO}/{head}/{TABLE}",storage_options=options())
    if table.protocol().min_reader_version!=1 or table.metadata().partition_columns:
        raise ValueError("only flat, reader-version-1 snapshots are supported")
    return head,table


def file_action(row,head,signer):
    name=row["path"]
    if not re.fullmatch(r"[A-Za-z0-9_-][A-Za-z0-9_.-]*\.parquet",name):
        raise ValueError("refusing a file outside the shared table")
    key=f"{head}/{TABLE}/{name}"
    url=signer.generate_presigned_url("get_object",Params={"Bucket":REPO,"Key":key},ExpiresIn=TTL)
    return {"file":{"url":url,"id":hashlib.sha256(key.encode()).hexdigest(),
                    "size":row["size_bytes"],"partitionValues":{},
                    "expirationTimestamp":int(time.time()+TTL)*1000}}


def actions(table,head,query):
    meta=table.metadata()
    yield {"protocol":{"minReaderVersion":1}}
    yield {"metaData":{"id":meta.id,"name":NAME["name"],"format":{"provider":"parquet"},
                       "schemaString":table.schema().to_json(),"partitionColumns":[],"configuration":{}}}
    if query:
        endpoint=os.getenv("SHARING_FILE_ENDPOINT") or "http://127.0.0.1:"+os.environ["LAKEFS_PORT"]
        signer=s3(endpoint)
        for row in pa.table(table.get_add_actions()).select(["path","size_bytes"]).to_pylist():
            yield file_action(row,head,signer)


class Handler(BaseHTTPRequestHandler):
    def respond(self,code,data,version=None,ndjson=False):
        if ndjson:
            body=b"".join(json.dumps(item).encode()+b"\n" for item in data)
        else:
            body=json.dumps(data).encode()
        self.send_response(code)
        self.send_header("Content-Type","application/x-ndjson" if ndjson else "application/json")
        self.send_header("Content-Length",str(len(body)))
        self.send_header("Cache-Control","no-store")
        if version is not None:
            self.send_header("Delta-Table-Version",str(version))
        if code==401:
            self.send_header("WWW-Authenticate","Bearer")
        self.end_headers()
        if self.command!="HEAD":
            self.wfile.write(body)

    def error(self,code,kind):
        self.respond(code,{"errorCode":kind,"message":kind})

    def serve(self):
        path=urlsplit(self.path).path.rstrip("/")
        if path=="/health":
            return self.respond(200,{"ok":True})
        if not hmac.compare_digest(self.headers.get("Authorization","").encode(),self.server.auth):
            return self.error(401,"UNAUTHENTICATED")
        if self.command=="GET" and path in LISTS:
            return self.respond(200,LISTS[path])
        query=self.command=="POST" and path==LOCATION+"/query"
        version=(self.command=="HEAD" and path==LOCATION) or (self.command=="GET" and path==LOCATION+"/version")
        if not (query or version or (self.command=="GET" and path==LOCATION+"/metadata")):
            return self.error(404,"RESOURCE_DOES_NOT_EXIST")
        args={}
        if query:
            try:
                size=int(self.headers.get("Content-Length","0"))
                if not 0<=size<=1048576:
                    raise ValueError
                args=json.loads(self.rfile.read(size) or b"{}")
                if not isinstance(args,dict) or any(args.get(k) is not None for k in ("timestamp","startingVersion","endingVersion","pageToken")):
                    raise ValueError
            except ValueError:
                return self.error(400,"INVALID_PARAMETER_VALUE")
        try:
            head,table=snapshot()
            current=table.version()
            if args.get("version") not in (None,current):
                return self.error(400,"INVALID_PARAMETER_VALUE")
            if version:
                return self.respond(200,{"version":current},current)
            self.respond(200,actions(table,head,query),current,True)
        except Exception as exc:
            print("Snapshot unavailable",type(exc).__name__,flush=True)
            self.error(503,"TEMPORARILY_UNAVAILABLE")

    do_GET=do_HEAD=do_POST=serve


if __name__=="__main__":
    token=os.environ["SHARING_TOKEN"]
    if len(token)<24 or token.startswith("changeme"):
        raise SystemExit("Set a strong SHARING_TOKEN")
    server=ThreadingHTTPServer(("0.0.0.0",8085),Handler)
    server.auth=("Bearer "+token).encode()
    server.serve_forever()
