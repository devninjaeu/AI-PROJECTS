"""Measure retrieval quality and check for permission leaks against a question set."""

import json
from pathlib import Path

from .store import Mode, SearchStore

MODES: tuple[Mode, ...] = ("keyword", "vector", "hybrid")
TOP = 10


def evaluate(store: SearchStore, questions_file: Path) -> dict[str, dict[str, float]]:
    questions = [json.loads(line) for line in questions_file.read_text(encoding="utf-8").splitlines() if line]
    report = {}
    for mode in MODES:
        ranks = []
        for q in questions:
            paths = [p.path for p in store.search(q["question"], q["groups"], limit=TOP, mode=mode)]
            unique = list(dict.fromkeys(paths))
            ranks.append(unique.index(q["expected"]) + 1 if q["expected"] in unique else None)
        report[mode] = {
            "hit@1": sum(r == 1 for r in ranks) / len(ranks),
            "hit@3": sum(r is not None and r <= 3 for r in ranks) / len(ranks),
            "MRR": sum(1 / r for r in ranks if r) / len(ranks),
        }
    return report


def count_leaks(store: SearchStore, questions_file: Path) -> tuple[int, int]:
    """Ask for each restricted document as someone outside its groups. Returns (leaks, attempts)."""
    leaks = attempts = 0
    for line in questions_file.read_text(encoding="utf-8").splitlines():
        q = json.loads(line)
        if not q["restricted"]:
            continue
        for mode in MODES:
            attempts += 1
            found = store.search(q["question"], ["all-staff"], limit=TOP, mode=mode)
            leaks += any(p.path == q["expected"] for p in found)
    return leaks, attempts
