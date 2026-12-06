"""Offline: copy the team's lessons (from /api/owner/os/overview -> lessons) into a local mem0 OSS store for analysis.

mem0 OSS runs locally here (not the paid cloud). It is NOT loaded by the web app (512MB): the live team keeps using
src/services/narjis_os/memory.py (database rows). Usage: python evals/mem0_sync.py overview.json "what do we know about outreach?"
"""
import json
import sys


def main(path: str, question: str) -> None:
    from mem0 import Memory  # optional, offline only

    mem = Memory()
    lessons = (json.load(open(path, encoding="utf-8")).get("lessons") or [])
    for item in lessons:
        mem.add(str(item.get("text") or item), user_id="narjis-team")
    for hit in mem.search(question, user_id="narjis-team").get("results", []):
        print("-", hit.get("memory"))


if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit("usage: mem0_sync.py <overview.json> <question>")
    main(sys.argv[1], sys.argv[2])
