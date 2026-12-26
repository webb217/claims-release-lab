"""Profile pinned J1 files or render a selected source case locally."""
import argparse
import csv
import hashlib
import json
import re
import struct
import zlib
from collections import Counter, defaultdict
from importlib.metadata import version
from pathlib import Path

from dbfread import DBF
from dbctodbf.dbc_decompress import DBCDecompress

EVIDENCE = Path("private/j1")
WIDTHS = {"AP_CNSPCN": 15, "AP_AUTORIZ": 13, "AP_CMP": 6,
          "AP_MVM": 6, "AP_CODUNI": 7, "AP_PRIPAL": 10}
MONTH = re.compile(rb"[0-9]{4}(?:0[1-9]|1[0-2])")


def read_file(item, decoded_dir=EVIDENCE):
    """Cross-check decoded bytes against the row count, layout and CRC in the DBC."""
    raw = Path(item["local_path"]).read_bytes()
    if hashlib.sha256(raw).hexdigest() != item["sha256"] or len(raw) != item["listed_bytes"]:
        raise ValueError(f"Raw version mismatch: {item['file']}")
    n, header, width = struct.unpack_from("<IHH", raw, 4)
    expected_crc, = struct.unpack_from("<I", raw, header)
    path = decoded_dir / (Path(item["file"]).stem + ".dbf")
    decoded = path.read_bytes() if path.exists() else DBCDecompress().decompress(raw)
    if zlib.crc32(decoded) != expected_crc:
        raise ValueError(f"Whole-DBF CRC mismatch: {path}")
    if decoded[:header-1] != raw[:header-1] or decoded[header-1] != 13:
        raise ValueError(f"Header mismatch: {path}")
    if decoded[header+n*width:] not in (b"", b"\x1a") or len(decoded) < header+n*width:
        raise ValueError(f"Declared row span differs from physical payload: {path}")
    schema = {}
    start = 1  # The first byte of each DBF record is the deletion flag.
    for i in range(32, header-1, 32):
        name = raw[i:i+11].split(b"\0")[0].decode("ascii")
        size = raw[i+16]
        schema[name] = dict(type=chr(raw[i+11]), width=size, decimals=raw[i+17], offset=start)
        start += size
    if start != width or len(schema)*32+33 != header:
        raise ValueError("Field descriptors disagree with declared record/header widths")
    for name, size in WIDTHS.items():
        if (schema[name]["type"], schema[name]["width"]) != ("C", size):
            raise ValueError(f"Unexpected field layout: {name}")
    if not path.exists():
        with path.open("xb") as out:
            out.write(decoded)
    return path, decoded, schema, n, header, width, expected_crc


def token_status(token):
    if not token.strip(b" \0"):
        return "blank_or_null"
    if len(set(token)) == 1:
        return "uniform_placeholder_candidate"
    return "usable"


def case_prefix(item):
    return f"{Path(item['file']).stem}-{item['sha256'][:12]}"


def file_profile(item, index, totals):
    path, decoded, schema, n, header, width, crc = read_file(item)
    table = DBF(str(path), raw=True, recfactory=None)
    if table.field_names != list(schema):
        raise ValueError("Independent field descriptors disagree")
    active, deleted = iter(table), iter(table.deleted)
    status, flags, exact, months, formats, shape = (Counter() for _ in range(6))
    local_tokens = Counter()
    for pos in range(n):
        offset = header + pos*width
        row = decoded[offset:offset+width]
        flag = row[:1]
        if flag not in (b" ", b"*"):
            raise ValueError(f"Unexpected deletion flag: {path}:{pos+1}")
        pairs = next(active if flag == b" " else deleted)
        if b"".join(value for _, value in pairs) != row[1:]:
            raise ValueError(f"Independent byte comparison failed: {path}:{pos+1}")
        fields = dict(pairs)
        flags["active" if flag == b" " else "deleted"] += 1
        exact[row] += 1
        token, cmp, mvm = (fields[k] for k in ("AP_CNSPCN", "AP_CMP", "AP_MVM"))
        token_class = token_status(token)
        status[token_class] += 1
        shape["has_high_bit_byte"] += max(token) > 127
        shape["contains_space"] += b" " in token
        shape["contains_NUL"] += b"\0" in token
        # latin-1 is a reversible byte display for period diagnostics.
        month, processing = (v.decode("latin1") for v in (cmp, mvm))
        months[f"{month}/{processing}"] += 1
        for name in ("AP_CMP", "AP_MVM"):
            formats[name+"_invalid_YYYYMM"] += MONTH.fullmatch(fields[name]) is None
        for name in ("AP_AUTORIZ", "AP_CODUNI", "AP_PRIPAL"):
            formats[name+"_non_digit"] += not fields[name].isdigit()
            formats[name+"_all_zero"] += fields[name] == b"0"*WIDTHS[name]
        formats["AP_MVM_differs_from_file"] += processing != item["period"].replace("-", "")
        totals["auth"][fields["AP_AUTORIZ"]] += 1
        totals["composite"][(fields["AP_AUTORIZ"], cmp, mvm)] += 1
        if token_class == "usable" and flag == b" ":
            local_tokens[token] += 1
            totals["tokens"][token] += 1
            totals["token_files"][token].add(item["file"])
            if MONTH.fullmatch(cmp):
                totals["token_months"][token].add(cmp)
        index.writerow([f"{case_prefix(item)}-{pos+1:06}", pos+1, month, processing, token_class])
    if next(active, None) is not None or next(deleted, None) is not None:
        raise ValueError("Independent reader returned extra rows")
    return dict(file=item["file"], dbc_sha256=item["sha256"], dbf_sha256=hashlib.sha256(decoded).hexdigest(),
                raw_header_rows=n, fixed_width_rows=(len(decoded)-header)//width,
                independently_compared_rows=sum(flags.values()), flags=flags, schema=schema,
                header_bytes=header, row_bytes=width, decoded_bytes=len(decoded),
                whole_dbf_crc32=f"{crc:08x}", token_status=status, token_shape=shape,
                usable_distinct_tokens=len(local_tokens), formats=formats, production_processing=months,
                identical_row_groups=sum(v>1 for v in exact.values()), excess_identical_rows=n-len(exact),
                maximum_identical_row_multiplicity=max(exact.values()))


def profile(items):
    totals = dict(auth=Counter(), composite=Counter(), tokens=Counter(),
                  token_files=defaultdict(set), token_months=defaultdict(set))
    index = EVIDENCE / "case_index.csv"
    temp = index.with_suffix(".tmp")
    with temp.open("w", encoding="utf8", newline="") as out:
        writer = csv.writer(out)
        writer.writerow(["case_id", "one_based_row", "AP_CMP", "AP_MVM", "token_status"])
        files = [file_profile(item, writer, totals) for item in items]
    tokens = totals["tokens"]
    summary = dict(files=len(files), rows=sum(f["raw_header_rows"] for f in files),
                   distinct_usable_tokens=len(tokens), usable_rows=sum(tokens.values()),
                   tokens_repeated_rows=sum(v>1 for v in tokens.values()),
                   tokens_multiple_files=sum(len(v)>1 for v in totals["token_files"].values()),
                   tokens_multiple_production_months=sum(len(v)>1 for v in totals["token_months"].values()),
                   distinct_production_months_per_token=Counter(map(len, totals["token_months"].values())))
    for name in ("auth", "composite"):
        counts = totals[name]
        summary[name] = dict(distinct=len(counts), repeated_groups=sum(v>1 for v in counts.values()),
                             excess_rows=sum(counts.values())-len(counts), max_multiplicity=max(counts.values()))
    report = dict(decoder=version("dbc-to-dbf"), dbf_reader=version("dbfread"), summary=summary, files=files)
    temp.replace(index)
    (EVIDENCE / "profile.json").write_text(json.dumps(report, indent=2)+"\n", encoding="utf8")
    print(json.dumps(summary, indent=2))


def show_case(items, case_id):
    # Fixed file version + one-based physical position, independent of token equality.
    match = re.fullmatch(r"(AMES\d{4}-[a-f0-9]{12})-(\d{6})", case_id)
    if not match:
        raise ValueError("Use a complete case ID from case_index.csv")
    selected = next((item for item in items if case_prefix(item) == match[1]), None)
    if selected is None:
        raise ValueError("Unknown file version")
    _, decoded, schema, n, h, w, _ = read_file(selected)
    pos = int(match[2])
    if not 1 <= pos <= n:
        raise ValueError("Row outside file")
    off = h+(pos-1)*w+schema["AP_CNSPCN"]["offset"]
    token = decoded[off:off+15]
    # Excluded tokens cannot establish a relationship to other records.
    evidence = []
    for item in items:
        _, decoded, schema, n, h, w, _ = read_file(item)
        off = schema["AP_CNSPCN"]["offset"]
        for i in range(n):
            start = h+i*w
            if decoded[start+off:start+off+15] != token:
                continue
            if token_status(token) != "usable" and (item != selected or i+1 != pos):
                continue
            row = decoded[start:start+w]
            fields = {}
            for name, meta in schema.items():
                a = meta["offset"]
                value = row[a:a+meta["width"]]
                fields[name] = {"hex": value.hex()} if name == "AP_CNSPCN" else value.decode("latin1")
            evidence.append(dict(file=item["file"], sha256=item["sha256"], row=i+1,
                                 deletion_flag=row[:1].hex(), fields=fields))
    path = EVIDENCE / f"{case_id}.json"
    path.write_text(json.dumps(dict(selected=case_id, token_status=token_status(token), rows=evidence),
                               indent=2)+"\n", encoding="utf8")
    print(f"{len(evidence)} source rows in {path}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--case")
    args = parser.parse_args()
    manifest = json.loads(Path("data/manifest.json").read_text(encoding="utf8"))
    items = [i for i in manifest["partitions"] if i["status"] == "acquired" and
             "2023-01" <= i["period"] <= "2023-07"]
    if [i["period"] for i in items] != [f"2023-{m:02}" for m in range(1,8)]:
        raise ValueError("J1 requires the seven pinned files in chronological order")
    if args.case:
        show_case(items, args.case)
    else:
        profile(items)
