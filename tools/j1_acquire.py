"""Acquire the fixed J1 working sample from the saved official FTP listing."""
import hashlib
import json
import re
import subprocess
from datetime import datetime, timezone
from pathlib import Path


BASE = "ftp://ftp.datasus.gov.br/dissemin/publicos/SIASUS/200801_/Dados/"
EVIDENCE = Path("private/j1")
MANIFEST = Path("data/manifest.json")


def utc():
    return datetime.now(timezone.utc).isoformat()


def inventory():
    listing = (EVIDENCE / "directory.txt").read_text()
    entries = []
    for year, months in [(2023, range(1, 13)), (2024, range(1, 7))]:
        for month in months:
            period = f"{year}-{month:02}"
            role = (("initial" if month <= 6 else "development" if month <= 9 else "pilot")
                    if year == 2023 else ("V2 reserved" if month <= 3 else "V3 reserved"))
            pattern = rf"^([^\r\n]+?)\s+(\d+) (AMES{year % 100:02}{month:02}[A-Za-z]*\.dbc)\s*$"
            matches = re.findall(pattern, listing, re.MULTILINE | re.IGNORECASE)
            if len(matches) != 1:
                raise ValueError(f"Expected one observed listing per period: {period}, found {len(matches)}")
            stamp, size, name = matches[0]
            entries.append(dict(period=period, proposed_role=role, file=name, url=BASE+name,
                                listed_bytes=int(size), listing_timestamp_verbatim=stamp,
                                status="listed_unacquired"))
    return entries


def save(manifest):
    temp = MANIFEST.with_suffix(".tmp")
    temp.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf8")
    temp.replace(MANIFEST)


def main():
    listing = EVIDENCE / "directory.txt"
    if MANIFEST.exists():
        manifest = json.loads(MANIFEST.read_text(encoding="utf8"))
        if manifest["directory_sha256"] != hashlib.sha256(listing.read_bytes()).hexdigest():
            raise ValueError("Saved directory version changed")
    else:
        manifest = dict(source="DATASUS SIA-AM", state="ES", split_status="proposed",
                        directory_url=BASE, directory_sha256=hashlib.sha256(listing.read_bytes()).hexdigest(),
                        directory_received_utc=datetime.fromtimestamp(listing.stat().st_mtime, timezone.utc).isoformat(),
                        partitions=inventory())
        save(manifest)
    for item in manifest["partitions"]:
        if not "2023-01" <= item["period"] <= "2023-07":
            continue
        dest = Path("data/raw") / item["file"]
        if item["status"] == "acquired":
            if hashlib.sha256(dest.read_bytes()).hexdigest() != item["sha256"]:
                raise ValueError(f"Stored bytes changed for {dest}")
            continue
        if dest.exists():
            raise FileExistsError(dest)
        partial = dest.with_suffix(".tmp")
        attempts = item.setdefault("attempts", [])
        while len(attempts) < 2:
            attempt = dict(started_utc=utc())
            attempts.append(attempt)
            save(manifest)
            result = subprocess.run(["curl.exe", "--silent", "--show-error", "--fail", "--connect-timeout",
                                     "15", "--max-time", "120", "--output", str(partial), item["url"]],
                                    capture_output=True, text=True)
            attempt.update(ended_utc=utc(), exit_code=result.returncode, error=result.stderr.strip())
            if result.returncode == 0 and partial.stat().st_size == item["listed_bytes"]:
                item.update(status="acquired", bytes=partial.stat().st_size,
                            sha256=hashlib.sha256(partial.read_bytes()).hexdigest(),
                            acquired_utc=attempt["ended_utc"], local_path=dest.as_posix())
                partial.rename(dest)
                save(manifest)
                print(item["file"], item["bytes"], flush=True)
                break
            save(manifest)
        if item["status"] != "acquired":
            raise RuntimeError(f"Acquisition failed: {item['file']}. See manifest.")


if __name__ == "__main__":
    main()
