"""Complete the approved 2023 ES inventory. Keep J1 receipts and the J1 manifest intact."""
import hashlib
import json
import subprocess
from pathlib import Path

from j1_acquire import BASE, utc

ORIGINAL = Path("data/manifest.json")
PINNED = Path("data/v1_manifest.json")
ROOT = Path("private/v1")


def save(path, value):
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(value, indent=2) + "\n", encoding="utf8")
    temp.replace(path)


def main():
    original = json.loads(ORIGINAL.read_text())
    receipt_path = ROOT / "download_receipts.json"
    dest = ROOT / "raw"
    dest.mkdir(parents=True, exist_ok=True)
    receipts = json.loads(receipt_path.read_text()) if receipt_path.exists() else {}
    pinned = json.loads(PINNED.read_text()) if PINNED.exists() else {}
    pins = {p["file"]: p for p in pinned.get("partitions", [])}
    entries = [p for p in original["partitions"] if p["period"].startswith("2023-")]
    assert [p["period"] for p in entries] == [f"2023-{m:02}" for m in range(1, 13)]
    for p in entries:
        name = p["file"]
        assert name == "AMES" + p["period"][2:].replace("-", "") + ".dbc" and p["url"] == BASE + name
        path = Path(p.get("local_path", dest / name))
        pin = pins.get(name, {})
        expected = pin.get("sha256", p.get("sha256"))
        if path.exists():
            receipt = receipts.get(name, [{}])[-1]
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            if digest != (expected or receipt.get("sha256")):
                raise ValueError(f"Existing version mismatch: {path}")
            received = p.get("acquired_utc") or pin.get("acquired_utc") or receipt["ended_utc"]
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            part = path.with_suffix(".tmp")
            attempts = receipts.setdefault(name, [])
            for _ in range(2):
                attempt = {"started_utc": utc()}
                attempts.append(attempt)
                save(receipt_path, receipts)
                r = subprocess.run(["curl.exe", "--silent", "--show-error", "--fail", "--connect-timeout",
                                    "15", "--max-time", "120", "--output", str(part), p["url"]],
                                   capture_output=True, text=True)
                received = utc()
                attempt.update(ended_utc=received, exit_code=r.returncode, error=r.stderr.strip())
                if not r.returncode and part.stat().st_size == p["listed_bytes"]:
                    digest = hashlib.sha256(part.read_bytes()).hexdigest()
                    attempt["sha256"] = digest
                    save(receipt_path, receipts)
                    if expected and digest != expected:
                        raise ValueError(f"Upstream version changed: {name}")
                    part.rename(path)
                    break
                save(receipt_path, receipts)
            else:
                raise RuntimeError(f"Download limit reached for {name}. See {receipt_path}")
        p.update(status="acquired", bytes=path.stat().st_size, sha256=digest,
                 acquired_utc=received, local_path=path.as_posix())
        print(name, p["bytes"], flush=True)
    if not pinned:
        save(PINNED, {"source": "SIA-AM", "state": "ES", "approved_inventory_commit": "6c64635",
                      "partitions": entries})


if __name__ == "__main__":
    main()
