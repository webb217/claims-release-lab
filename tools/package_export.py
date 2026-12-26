"""Write a deterministic, allowlisted local submission ZIP from the reviewed artifact bytes."""
import hashlib
from pathlib import Path
from zipfile import ZIP_STORED, ZipFile, ZipInfo


# No directory walkers: adding a private file to the workspace cannot expand the package.
GROUPS = {
    ".": ".gitattributes .gitignore README.md PUBLIC_MANIFEST.json DECISIONS.md requirements.txt",
    "docs": "DATA_DICTIONARY.md EVALUATION.md PRODUCT_NOTES.md PRODUCT_NOTES.pdf",
    "reports": "february-b.html",
    "configs": "A.json B.json",
    "data": "manifest.json v1_manifest.json",
    "tests": "test_v1.py test_v2.py",
    "sql": "v1_reference.sql",
    "tools": ("j1_acquire.py j1_qualify.py v1_acquire.py v1_prepare.py v1_release.py "
              "v1_inspect.py v1_measure.py v1_verify.py v2_release.py v2_explain.py v2_pilot.py "
              "v2_inspect.py v2_test.py v2_test_source.py v2_test_archive.py "
              "export_replay.py customer_report.py package_export.py"),
    "experiments/v1/70537cbf3bfb_6475147b6caf": "comparison.json releases.csv partitions.csv",
    "experiments/v2/working": "protocol.md",
    "experiments/v2/working/de7e12a789": ("working_releases.csv trials.csv result.json controls.csv "
                                         "label_inventory.csv audit.json identity.json"),
    "experiments/v2/frozen": "checkpoint.json J4.txt plan.json protocol.md",
    "experiments/v2/results": "archive.json case_inventory.csv source_versions.json",
    "experiments/v2/results/original": ("start.json trials.csv summary.csv score.json releases.csv "
                                       "preparation.json checks.json process_memory.json"),
    "experiments/package": "reproduction.json",
}


def main():
    from export_replay import frozen_inputs
    frozen_inputs()
    output = Path("artifacts/claims-release-lab-public-2.zip")
    output.parent.mkdir(exist_ok=True)
    paths = sorted((Path(folder) / name for folder, names in GROUPS.items() for name in names.split()),
                   key=Path.as_posix)
    members = {p.as_posix(): p.read_bytes() for p in paths}
    manifest = "".join(f"{hashlib.sha256(data).hexdigest()}  {name}\n" for name, data in members.items())
    members["CHECKSUMS.sha256"] = manifest.encode("ascii")
    temp = output.with_suffix(".zip.tmp")
    with ZipFile(temp, "w", compression=ZIP_STORED) as archive:
        for name, data in sorted(members.items()):
            entry = ZipInfo(name, (2026, 12, 25, 0, 0, 0))
            entry.create_system = 3
            entry.external_attr = 0o100644 << 16
            archive.writestr(entry, data)
    with ZipFile(temp) as archive:
        if archive.testzip() or len(archive.infolist()) != len(members):
            raise ValueError("ZIP verification failed")
        for name, data in members.items():
            if archive.read(name) != data:
                raise ValueError(f"Archived content differs: {name}")
    temp.replace(output)
    digest = hashlib.sha256(output.read_bytes()).hexdigest()
    output.with_suffix(".zip.sha256").write_bytes(f"{digest}  {output.name}\n".encode("ascii"))
    print(f"{len(members)} members; SHA-256 {digest}; {output}")


if __name__ == "__main__":
    main()
