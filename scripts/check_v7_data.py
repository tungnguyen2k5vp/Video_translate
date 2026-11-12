"""Read-only comparison against the SQLite online backup recorded before V7."""
import json
import argparse
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--backup", type=Path)
    parser.add_argument("--output", type=Path, default=ROOT / "benchmarks/v7/data-preservation.json")
    args = parser.parse_args()
    baseline = json.loads((ROOT / "benchmarks/v7/baseline.json").read_text(encoding="utf-8"))
    backup = args.backup.resolve() if args.backup else Path(baseline["backup"])
    database = ROOT / "data/vietsub-flow.sqlite3"
    report = {"integrity": None, "schema": None, "tables": {}}
    with sqlite3.connect(backup.as_uri() + "?mode=ro", uri=True) as before, sqlite3.connect(database.as_uri() + "?mode=ro", uri=True) as after:
        expected_schema = before.execute("PRAGMA user_version").fetchone()[0]
        report["integrity"] = after.execute("PRAGMA integrity_check").fetchone()[0]
        report["schema"] = after.execute("PRAGMA user_version").fetchone()[0]
        for (name,) in before.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"):
            quoted = '"' + name.replace('"', '""') + '"'
            original = sorted(before.execute(f"SELECT * FROM {quoted}").fetchall(), key=repr)
            current = sorted(after.execute(f"SELECT * FROM {quoted}").fetchall(), key=repr)
            report["tables"][name] = {"before": len(original), "after": len(current), "identical": original == current}
    args.output.write_text(json.dumps(report, indent=2), encoding="utf-8")
    assert report["integrity"] == "ok", "SQLite integrity failed"
    assert report["schema"] == expected_schema, "Unexpected schema change"
    assert all(row["identical"] for row in report["tables"].values()), "User data changed: inspect data-preservation.json"
    print(f"Integrity ok; schema {report['schema']}; all {len(report['tables'])} tables identical to backup.")


if __name__ == "__main__":
    main()
