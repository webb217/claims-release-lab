"""Verify the J4 checkpoint and acquire exactly its three V2 test partitions."""
import json
from pathlib import Path
import subprocess

from j1_acquire import BASE, utc
from v1_acquire import save
from v1_prepare import digest


FROZEN = Path("experiments/v2/frozen")
PLAN = FROZEN / "plan.json"
RAW = Path("private/v2test/raw")
PINS = Path("experiments/v2/results/source_versions.json")


def git(*args):
    return subprocess.check_output(["git", *args], text=True).strip()


def verified_plan(commit):
    plan = json.loads(PLAN.read_text(encoding="utf8"))
    frozen = git("log","-1","--diff-filter=A","--format=%H","--",PLAN.as_posix())
    if not frozen or git("rev-parse",commit+"^{commit}") != frozen:
        raise ValueError("Supply the Git checkpoint that first committed the J4 freeze")
    files = list(plan["sha256"])
    subprocess.run(["git","diff","--exit-code","--quiet",frozen,"--",*files,PLAN.as_posix()],check=True)
    for file in files:
        if digest(file) != plan["sha256"][file]:
            raise ValueError(f"Frozen byte identity mismatch: {file}")
    receipt = FROZEN/"checkpoint.json"
    seal = {"commit":frozen,"plan_sha256":digest(PLAN)}
    if receipt.exists():
        current=json.loads(receipt.read_text())
        if any(current[k]!=v for k,v in seal.items()):
            raise ValueError("Checkpoint receipt does not match")
    else:
        with receipt.open("x",encoding="utf8") as f:
            json.dump({**seal,"verified_before_source_access_utc":utc()},f,indent=2)
            f.write("\n")
    return plan,frozen


def acquire(plan):
    entries = plan["test_inventory"]
    if [p["file"] for p in entries] != ["AMES2401.dbc","AMES2402.dbc","AMES2403.dbc"]:
        raise ValueError("Unexpected V2 source inventory")
    RAW.mkdir(parents=True,exist_ok=True)
    PINS.parent.mkdir(parents=True,exist_ok=True)
    log_path=RAW/"transfers.json"
    log=json.loads(log_path.read_text()) if log_path.exists() else []
    previous=json.loads(PINS.read_text()) if PINS.exists() else []
    sealed={p["file"]:p for p in previous}
    rows=[]
    for p in entries:
        name=p["file"]
        path=RAW/name
        if p["url"]!=BASE+name:
            raise ValueError("Unexpected source URL")
        prior=sealed.get(name) or next((a for a in reversed(log) if a["file"]==name and a.get("sha256")),None)
        if path.is_file():
            if not prior or path.stat().st_size!=p["listed_bytes"] or digest(path)!=prior["sha256"]:
                raise ValueError(f"Unverified local archive: {name}")
            timestamp=prior["acquired_utc"]
        else:
            part=RAW/(name+".part")
            start=utc()
            result=subprocess.run(["curl.exe","--silent","--show-error","--fail","--connect-timeout","15",
                "--max-time","120","--output",str(part),p["url"]],capture_output=True,text=True)
            timestamp=utc()
            attempt={"file":name,"started_utc":start,"acquired_utc":timestamp,"exit":result.returncode}
            log.append(attempt)
            if result.returncode or part.stat().st_size!=p["listed_bytes"]:
                attempt["error"]=result.stderr.strip() or "listed byte size mismatch"
                save(log_path,log)
                raise RuntimeError(f"{name}: {attempt['error']}")
            h=digest(part)
            if prior and h!=prior["sha256"]:
                save(log_path,log)
                raise ValueError(f"Upstream bytes differ from archive for {name}")
            attempt["sha256"]=h
            save(log_path,log)
            part.rename(path)
        rows.append({**p,"local_path":path.as_posix(),"bytes":path.stat().st_size,
                     "acquired_utc":sealed.get(name,{}).get("acquired_utc",timestamp),"sha256":digest(path)})
        print(name,rows[-1]["bytes"],rows[-1]["sha256"],flush=True)
    if previous and rows!=previous:
        raise ValueError("Reserved version pins changed")
    if not previous:
        save(PINS,rows)
