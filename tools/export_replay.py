"""Check the public edition and replay the already-scored evaluation on pinned inputs."""
import argparse
import shutil
from pathlib import Path

from package_export import GROUPS

from v1_acquire import main as acquire_working
from v1_prepare import digest, inventory
from v2_inspect import csv_rows
from v2_release import read
from v2_test import PUBLIC, main_test
from v2_test_source import FROZEN, PINS, PLAN, acquire

# Original checkpoints captured before access (plan) and before scoring (source pins).
PLAN_SHA = "3335b5e968b57f9e080e7e5fc6594ab05824a6da641fb3e73eb7a407e25c9f05"
SOURCE_SHA = "57c6d33f5da8aced60fddfb5bb7a68414fd415f118cad68d68bef5808a05b83e"
FREEZE = "3aaa90334c5200ca632374a52c6b29da32aca270"
EDITION = "claims-release-lab-public-2"
ARCHIVE_SHA = "2dac38caa675332a9390a8df5cd840082277d88acd866d453dba8e48540f72e6"
# Exact replacements, including the separately sealed post-score inspection script.
DERIVATIVES = {
    "experiments/v2/frozen/J4.txt": "f8040e958aaa9a51ed302ea6c95804684f170d6b6be6a88fa3b26f4d18b74437",
    "tests/test_v2.py": "29a168d15141946480a285e9294c4a03e4418efae0051e18b48a6918b2331851",
    "tools/v2_inspect.py": "1f44385bdb12a625c857677c918bc5ad252bbff7147bac62994b9012e2ca9b5b",
    "tools/v2_test_archive.py": "0a877c6f08d62d41cbb2c6d4683051afd8f2c202d5c9d14d2acc833e6473df60"
}


def frozen_inputs():
    if not __debug__:
        raise RuntimeError("Enable Python assertions for the reference checks")
    seal = read(FROZEN / "checkpoint.json")
    if (digest(PLAN), seal["plan_sha256"], seal["commit"], digest(PINS)) != (
            PLAN_SHA, PLAN_SHA, FREEZE, SOURCE_SHA):
        raise ValueError("The packaged freeze or the original source-version pins differ")
    archive_path = PUBLIC / "archive.json"
    if digest(archive_path) != ARCHIVE_SHA:
        raise ValueError("Original archive receipt differs")
    archive = read(archive_path)
    plan = read(PLAN)
    manifest = read(Path("PUBLIC_MANIFEST.json"))
    paths = {(Path(folder) / name).as_posix() for folder, names in GROUPS.items()
             for name in names.split()} - {"PUBLIC_MANIFEST.json"}
    if manifest["edition"] != EDITION or set(manifest["sha256"]) != paths:
        raise ValueError("Wrong edition or incomplete inventory")
    if set(manifest["derivatives"]) != set(DERIVATIVES):
        raise ValueError("Public replacements differ from the reviewed list")
    post = "tools/v2_test_archive.py"
    historical = {**plan["sha256"], post: archive["post_score_audit_sha256"],
                  **archive["original_public_artifacts"]}
    for name, original in historical.items():
        expected = original
        if name in DERIVATIVES:
            entry = manifest["derivatives"][name]
            expected = DERIVATIVES[name]
            scope = "post_score_audit" if name == post else "frozen_plan"
            if (entry["scope"], entry["original"], entry["public"]) != (scope, original, expected):
                raise ValueError(f"Invalid historical mapping: {name}")
        if manifest["sha256"][name] != expected:
            raise ValueError(f"Historical or replacement fingerprint differs: {name}")
    for name, expected in manifest["sha256"].items():
        if digest(name) != expected:
            raise ValueError(f"Public file differs: {name}")
    print(EDITION, "verified. Historical plan: 20 unchanged, 3 public derivatives.")
    print("Post-score audit: public derivative. Eight original result files intact.")
    return plan


def cache_inputs(directory):
    for item in inventory() + read(PINS):
        target = Path(item["local_path"])
        source = directory / target
        if not source.is_file():
            source = directory / item["file"]
        if digest(source) != item["sha256"]:
            raise ValueError(f"Cached source differs: {item['file']}")
        if target.exists():
            if digest(target) != item["sha256"]:
                raise ValueError(f"Existing source differs: {target}")
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)
    print("15 pinned DBC versions verified.")


def replay(plan):
    previous = set(PUBLIC.glob("replay-*"))
    print("Public replay on scored inputs. freeze_commit identifies the historical plan.")
    main_test(plan, FREEZE, replay=True)
    result, = set(PUBLIC.glob("replay-*")) - previous
    original = csv_rows(PUBLIC / "original/releases.csv")
    releases = csv_rows(result / "releases.csv")
    counts = ("workload", "delivered_rows", "qualified_tokens", "added", "removed",
              "entered", "exited", "retained", "unresolved")
    for new, old in zip(releases, original, strict=True):
        assert all(new[key] == old[key] for key in counts), new["workload"]
    if len(releases) != 6 or not read(result / "score.json")["exact_parity"]:
        raise ValueError("Incomplete replay or reference mismatch")
    print("Six new deliveries matched independent SQL and archived aggregate counts.")
    print("Local evidence under private/v2test/", result.name, sep="")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    options = parser.add_mutually_exclusive_group(required=True)
    options.add_argument("--cached", type=Path, help="Directory of DBC files or original project root")
    options.add_argument("--refetch", action="store_true", help="Acquire the 15 pinned files from DATASUS")
    options.add_argument("--replay", action="store_true", help="Run separately labeled reproduction")
    args = parser.parse_args()
    frozen = frozen_inputs()
    if args.cached is not None:
        cache_inputs(args.cached)
    elif args.refetch:
        acquire_working()
        acquire(frozen)
    else:
        replay(frozen)
