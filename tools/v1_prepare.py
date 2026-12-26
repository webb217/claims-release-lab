"""Build a byte-reconciled private Parquet partition for each pinned 2023 DBC."""
import csv
import hashlib
import json
import os
import tempfile
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from time import perf_counter

import duckdb
from dbfread import DBF

from j1_qualify import read_file, token_status


MANIFEST = Path("data/v1_manifest.json")
CACHE = Path("private/v1/canonical")


def digest(path):
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def inventory():
    items = json.loads(MANIFEST.read_text(encoding="utf8"))["partitions"]
    if [p["period"] for p in items] != [f"2023-{m:02}" for m in range(1, 13)]:
        raise ValueError("Expected the twelve approved 2023 ES processing files")
    return items


def check_saved(path, receipt):
    if digest(path) != receipt["parquet_sha256"]:
        raise ValueError(f"Canonical partition hash mismatch: {path}")


def prepare(item):
    dest = CACHE / item["sha256"]
    if dest.exists():
        if digest(item["local_path"]) != item["sha256"]:
            raise ValueError(f"Source partition hash mismatch: {item['file']}")
        rec = json.loads((dest / "receipt.json").read_text())
        check_saved(dest / "rows.parquet", rec)
        return rec
    CACHE.mkdir(parents=True, exist_ok=True)
    started = perf_counter()
    legacy = Path("private/j1") / (Path(item["file"]).stem + ".dbf")
    with tempfile.TemporaryDirectory(dir=CACHE) as work:
        folder = Path(work)
        path, decoded, schema, n, header, width, crc = read_file(
            item, legacy.parent if legacy.exists() else folder)
        decoded_seconds = perf_counter() - started
        fields = list(schema)
        slices = [slice(f["offset"], f["offset"] + f["width"]) for f in schema.values()]
        ti = fields.index("AP_CNSPCN")
        counts = Counter()
        stage = folder / "input.csv"
        encode_start = perf_counter()
        with stage.open("w", encoding="utf8", newline="") as f:
            out = csv.writer(f)
            out.writerow(["source_row", "raw_hex", "active", "token_status", *fields])
            for i in range(n):
                offset = header + i*width
                row = decoded[offset:offset+width]
                if row[:1] not in (b" ", b"*"):
                    raise ValueError(f"Invalid DBF flag at {item['file']} row {i+1}")
                tok = row[slices[ti]]
                status = token_status(tok)
                counts[status] += 1
                values = [row[s].decode("latin1") for s in slices]
                values[ti] = tok.hex()
                out.writerow([i+1, row.hex(), row[:1] == b" ", status, *values])
        temp = folder / "partition"
        temp.mkdir()
        parquet = temp / "rows.parquet"
        with duckdb.connect() as db:
            db.execute("SET threads=1")
            db.execute("""COPY (SELECT ?::VARCHAR AS file_sha256, source_row::BIGINT AS source_row,
                from_hex(raw_hex) AS raw_record, active::BOOLEAN AS active, token_status,
                * EXCLUDE(source_row, raw_hex, active, token_status) REPLACE(from_hex(AP_CNSPCN) AS AP_CNSPCN)
                FROM read_csv(?, header=true, all_varchar=true, delim=',', quote='"', escape='"'))
                TO ? (FORMAT parquet, COMPRESSION zstd)""", [item["sha256"], str(stage), str(parquet)])
            encode_seconds = perf_counter() - encode_start
            verify_start = perf_counter()
            # Independent DBF reader versus every saved column, physical flag and original row bytes.
            table = DBF(str(path), raw=True, recfactory=None)
            if table.field_names != fields:
                raise ValueError("Independent parser disagrees on field names/order")
            readers = {True: iter(table), False: iter(table.deleted)}
            q = db.execute("SELECT * FROM read_parquet(?) ORDER BY source_row", [str(parquet)])
            checked = 0
            while batch := q.fetchmany(1024):
                for sha, pos, raw, active, status, *values in batch:
                    checked += 1
                    expected_flag = decoded[header+(pos-1)*width]
                    native = [v for _, v in next(readers[expected_flag == 32])]
                    values[ti] = bytes(values[ti])
                    saved = [v.encode("latin1") if isinstance(v, str) else v for v in values]
                    token = native[ti]
                    # The byte histogram provides a separate check on the J1 screening rule.
                    kinds = set(token)
                    expected_status = ("blank_or_null" if kinds <= {0, 32} else
                                       "uniform_placeholder_candidate" if len(kinds) == 1 else "usable")
                    if (pos != checked or sha != item["sha256"] or active != (expected_flag == 32)
                            or status != expected_status or saved != native
                            or raw != bytes([expected_flag]) + b"".join(native)):
                        raise ValueError(f"Raw reconciliation failed: {item['file']} row {pos}")
            if checked != n or any(next(reader, None) is not None for reader in readers.values()):
                raise ValueError("Raw and saved physical counts differ")
        rec = {"file": item["file"], "file_sha256": item["sha256"], "rows": n,
               "fields": fields, "token_status": dict(counts), "dbf_crc32": f"{crc:08x}",
               "dbf_cache_hit": legacy.exists(), "decode_and_integrity_s": decoded_seconds,
               "canonical_write_s": encode_seconds, "raw_reconciliation_s": perf_counter()-verify_start,
               "parquet_bytes": parquet.stat().st_size, "parquet_sha256": digest(parquet)}
        (temp / "receipt.json").write_text(json.dumps(rec, indent=2), encoding="utf8")
        temp.rename(dest)
        return rec


if __name__ == "__main__":
    start = perf_counter()
    # Prepare independently pinned partitions. Shared DBF cache entries are read-only here.
    with ProcessPoolExecutor(max_workers=min(3, os.cpu_count() or 1)) as workers:
        for rec in workers.map(prepare, inventory()):
            print(rec["file"], rec["rows"], "physical rows reconciled", flush=True)
    print(f"Preparation elapsed: {perf_counter()-start:.3f} s")
