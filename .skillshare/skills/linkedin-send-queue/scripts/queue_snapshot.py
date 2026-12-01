"""List and record a linkedinify queue snapshot without a running instance.

Does not modify the snapshot. Outcomes go to a sibling ``*.results.json``.

  python queue_snapshot.py list --snapshot queue-snapshot.json
  python queue_snapshot.py apply --snapshot queue-snapshot.json --sent 1,2 --already 3 --email 4
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path


def results_path(snapshot: Path, explicit: str | None) -> Path:
    if explicit:
        return Path(explicit)
    name = snapshot.name
    if name.endswith(".json"):
        return snapshot.with_name(name[: -len(".json")] + ".results.json")
    return snapshot.with_name(name + ".results.json")


def load(path: Path) -> dict:
    if not path.is_file():
        return {}
    return json.loads(path.read_text())


def outcomes(doc: dict) -> dict[str, list[int]]:
    raw = (doc.get("queue") or {}).get("outcomes") or {}
    out = {"sent": [], "already": [], "email": [], "accepted": []}
    for key in out:
        out[key] = [int(x) for x in raw.get(key) or []]
    return out


def queued_rows(snapshot: dict, done: set[int]) -> list[dict]:
    rows = []
    for row in (snapshot.get("queue") or {}).get("queued") or []:
        lead_id = int(row["id"])
        if lead_id in done:
            continue
        rows.append(row)
    return rows


def done_ids(doc: dict) -> set[int]:
    ids: set[int] = set()
    for values in outcomes(doc).values():
        ids.update(values)
    return ids


def cmd_list(snapshot_path: Path, results: Path) -> None:
    snap = load(snapshot_path)
    if snap.get("format") != "linkedinify-snapshot/v1" or snap.get("kind") not in {"queue", "full"}:
        raise SystemExit(f"not a queue snapshot: {snapshot_path}")
    finished = done_ids(load(results))
    print("id\ttier\tscore\tusername\tname")
    for row in queued_rows(snap, finished):
        print(
            f"{row.get('id')}\t{row.get('tier') or ''}\t{row.get('score', '')}\t"
            f"{row.get('username') or ''}\t{row.get('name') or ''}"
        )
    meta = snap.get("meta") or {}
    if meta:
        print(
            f"# sent_week={meta.get('sent_week', '')} weekly_cap={meta.get('weekly_cap', '')}",
            file=__import__("sys").stderr,
        )


def cmd_apply(snapshot_path: Path, results: Path, sent: list[int], already: list[int], email: list[int]) -> None:
    doc = load(results)
    if not doc:
        doc = {
            "format": "linkedinify-snapshot/v1",
            "kind": "results",
            "snapshot": str(snapshot_path),
            "queue": {"outcomes": {"sent": [], "already": [], "email": [], "accepted": []}},
        }
    current = outcomes(doc)
    for key, extra in (("sent", sent), ("already", already), ("email", email)):
        for lead_id in extra:
            if lead_id not in current[key]:
                current[key].append(lead_id)
    doc.setdefault("queue", {})["outcomes"] = current
    doc["format"] = "linkedinify-snapshot/v1"
    doc["kind"] = "results"
    results.write_text(json.dumps(doc, indent=2) + "\n")
    print(
        f"sent={len(current['sent'])} already={len(current['already'])} email={len(current['email'])} file={results}"
    )


def ids(raw: str) -> list[int]:
    return [int(part) for part in raw.split(",") if part.strip()]


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--snapshot", required=True)
    parser.add_argument("--results", default="")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list")
    apply_p = sub.add_parser("apply")
    apply_p.add_argument("--sent", default="")
    apply_p.add_argument("--already", default="")
    apply_p.add_argument("--email", default="")
    args = parser.parse_args()
    snapshot = Path(args.snapshot)
    if not snapshot.is_file():
        raise SystemExit(f"snapshot not found: {snapshot}")
    results = results_path(snapshot, args.results or None)
    if args.cmd == "list":
        cmd_list(snapshot, results)
    else:
        cmd_apply(snapshot, results, ids(args.sent), ids(args.already), ids(args.email))


if __name__ == "__main__":
    main()
