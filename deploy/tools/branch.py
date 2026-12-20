"""Pair immutable lakeFS commits with online PostgreSQL logical snapshots."""
import argparse
import hashlib
import json
import os
import re
import subprocess
import tempfile
from pathlib import Path
from urllib.error import HTTPError

from lake import REPO, ROOT, TABLE, api, options, s3


def branch_id(ref):
    if ref == "main":
        return ref
    if not ref or len(ref)>255 or ref.startswith("-") or any(c.isspace() for c in ref):
        raise ValueError("expected a Git branch name")
    slug = re.sub("[^a-z0-9]+", "-", ref.lower()).strip("-")[:32]
    return "git-" + (slug or "ref") + "-" + hashlib.sha256(ref.encode()).hexdigest()[:12]


def database(branch):
    return os.environ["PGDATABASE"] if branch == "main" else branch.replace("-", "_")


def info(branch):
    return {"branch":branch,"database":database(branch),"delta":f"s3a://{REPO}/{branch}/tables/"}


def commit(branch, message, metadata):
    return api(f"{ROOT}/branches/{branch}/commits", {"message":message,"metadata":metadata})["id"]


def init():
    import pyarrow as pa
    from deltalake import write_deltalake, DeltaTable
    namespace = "s3://" + os.environ["RUSTFS_BRANCH_BUCKET"] + "/omega"
    try:
        repo = api(ROOT)
    except HTTPError as err:
        if err.code != 404:
            raise
        repo = api("/repositories", {"name":REPO,"storage_namespace":namespace,"default_branch":"main"})
    if repo["storage_namespace"].rstrip("/") != namespace:
        raise ValueError("lakeFS repository already uses another bucket")
    uri = f"s3://{REPO}/main/{TABLE}"
    if not DeltaTable.is_deltatable(uri,storage_options=options()):
        write_deltalake(uri,pa.table({"city":["Detroit"],"longitude":[-83.0458],"latitude":[42.3314]}),storage_options=options())
    # Only commit the seed on first setup. Never commit later edits on restart.
    head = api(ROOT+"/branches/main")["commit_id"]
    if not DeltaTable.is_deltatable(f"s3://{REPO}/{head}/{TABLE}",storage_options=options()):
        changes=api(ROOT+"/branches/main/diff")
        if changes.get("pagination",{}).get("has_more") or any(not item["path"].startswith(TABLE+"/") for item in changes["results"]):
            raise RuntimeError("refusing to include unrelated changes in seed commit")
        commit("main","Seed shared locations",{})
    return info("main")


def digest(path):
    with path.open("rb") as data:
        return hashlib.file_digest(data,"sha256").hexdigest()


def checkpoint(ref, revision):
    branch = branch_id(ref)
    api(f"{ROOT}/branches/{branch}")
    with tempfile.TemporaryDirectory() as work:
        dest=Path(work)/"database.dump"
        subprocess.run(["pg_dump","--format=custom","--no-owner","--no-privileges","--file",str(dest),"--dbname",database(branch)],check=True)
        checksum=digest(dest)
        s3().upload_file(str(dest),REPO,f"{branch}/postgres/database.dump")
        return {**info(branch),"commit":commit(branch,f"Checkpoint {ref}",{"git_ref":ref,"git_revision":revision,"pg_sha256":checksum})}


def fork(ref, source):
    target=branch_id(ref)
    if target=="main":
        raise ValueError("main is reserved")
    origin=source if re.fullmatch("[0-9a-f]{64}",source) else branch_id(source)
    head = api(ROOT+"/commits/"+origin)
    expected=head["metadata"].get("pg_sha256")
    if not expected:
        raise ValueError("source has no PostgreSQL checkpoint")
    with tempfile.TemporaryDirectory() as work:
        dest=Path(work)/"database.dump"
        s3().download_file(REPO,head["id"]+"/postgres/database.dump",str(dest))
        if digest(dest)!=expected:
            raise ValueError("snapshot checksum mismatch")
        # Never drop an existing database. Compensate only for this invocation's creation.
        db=database(target)
        subprocess.run(["createdb","--template=template0",db],check=True)
        try:
            subprocess.run(["pg_restore","--exit-on-error","--single-transaction","--no-owner","--no-privileges","--dbname",db,str(dest)],check=True)
            api(ROOT+"/branches",{"name":target,"source":head["id"]})
        except Exception:
            subprocess.run(["dropdb",db],check=True)
            raise
    return {**info(target),"commit":head["id"]}


def main():
    p=argparse.ArgumentParser(description=__doc__)
    cmds=p.add_subparsers(dest="action",required=True)
    cmds.add_parser("init")
    for command in ["checkpoint","fork","info"]:
        sub=cmds.add_parser(command)
        sub.add_argument("ref")
        if command=="fork":
            sub.add_argument("--from",dest="source",default="main")
        if command=="checkpoint":
            sub.add_argument("--revision",default="manual")
    args=p.parse_args()
    if args.action=="init":
        result=init()
    elif args.action=="checkpoint":
        result=checkpoint(args.ref,args.revision)
    elif args.action=="fork":
        result=fork(args.ref,args.source)
    else:
        result=info(branch_id(args.ref))
    print(json.dumps(result))


if __name__=="__main__":
    main()
