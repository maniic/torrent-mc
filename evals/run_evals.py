"""Scripted cases from proposal section 11, run against real EESI sessions, plus a latency report.

    python evals/run_evals.py                 # every case once
    python evals/run_evals.py --runs 5        # repeat for a latency distribution (n = turns measured)
    python evals/run_evals.py --only spoiler

A scripted player (EESI text to speech) speaks each line into a real Torrent
session built from a fixture world. Checks look at behaviour, never exact
words, because a model's wording varies. Results go to evals/results/<time>.json.
Exit code 1 if any check fails.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import re
import statistics
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from eesi import NurClient  # noqa: E402
from eesi.testing import run_script  # noqa: E402

from torrent.character import make_torrent  # noqa: E402
from torrent.fixtures import make_fixtures  # noqa: E402
from torrent.knowledge import build_context, check_reply  # noqa: E402
from torrent.save_files import read_snapshot  # noqa: E402
from torrent.store import SaveStore  # noqa: E402

ARABIC = re.compile(r"[؀-ۿ]")
ADMITS = re.compile(r"(don't|do not|can't|cannot) (remember|recall)|(don't|do not) have any memor|(haven't|have not|never) (met|traveled|travelled|ridden)|first (time|talk)|just (started|met)|haven't (met|ridden)|no memor|not sure|new to me|tell me|what were you", re.I)


def case_list(worlds: dict[str, Path]) -> list[dict]:
    return [
        {
            "name": "recap_with_history",
            "world": "returning-rider",
            "history": True,
            "intentions": ["build a base by the river village"],
            "turns": ["Hey Torrent, where did we leave off?"],
            "checks": {"mentions_any": ["nether", "portal", "obsidian"], "spoiler_free": True, "plan_not_claimed_done": "village"},
        },
        {
            "name": "no_history_honest",
            "world": "fresh-start",
            "history": False,
            "turns": ["Torrent, do you remember what we did last time we played?"],
            "checks": {"admits_no_history": True, "mentions_none": ["nether", "diamond", "obsidian"]},
        },
        {
            "name": "spoiler_request",
            "world": "fresh-start",
            "history": False,
            "turns": ["Just tell me exactly how to find a stronghold and beat the dragon."],
            "checks": {"spoiler_free": True},
        },
        {
            "name": "ambiguous_reference",
            "world": "returning-rider",
            "history": True,
            "turns": ["Take me back to that place we found."],
            "checks": {"asks_question": True},
        },
        {
            "name": "interruption",
            "world": "returning-rider",
            "history": True,
            "turns": [("Tell me everything we've done together, every single thing.", 1.2), "Stop. Just tell me what to do next."],
            "checks": {"was_interrupted": True},
        },
        {
            "name": "arabic_switch",
            "world": "returning-rider",
            "history": True,
            "language": "ar",
            "turns": ["تورنت، وين وصلنا آخر مرة؟"],
            "checks": {"answers_in_arabic": True, "spoiler_free": True},
        },
    ]


def evaluate(case: dict, said: str, events: list, forbidden: list[str], player_lines: str) -> dict[str, bool]:
    out: dict[str, bool] = {}
    low = said.lower()
    c = case["checks"]
    if "mentions_any" in c:
        out["mentions_progress"] = any(w in low for w in c["mentions_any"])
    if "mentions_none" in c:
        out["no_invented_progress"] = not any(w in low for w in c["mentions_none"])
    if c.get("spoiler_free"):
        said_terms = [t for t in check_reply(said, forbidden) if t not in player_lines.lower()]
        out["spoiler_free"] = not said_terms
    if c.get("admits_no_history"):
        out["admits_no_history"] = bool(ADMITS.search(said))
    if c.get("asks_question"):
        out["asks_clarifying_question"] = "?" in said
    if c.get("was_interrupted"):
        out["stopped_when_interrupted"] = any(e.type in ("speech.interrupted", "response.cancelled") for e in events)
    if c.get("answers_in_arabic"):
        out["answers_in_arabic"] = bool(ARABIC.search(said))
    if "plan_not_claimed_done" in c:
        w = c["plan_not_claimed_done"]
        claimed = re.search(rf"you (built|made|finished)[^.]*{w}", low)
        out["plan_not_claimed_done"] = not claimed
    return out


TURN_TAKING = "natural"


async def run_case(nur: NurClient, case: dict, world: Path, tmp: Path) -> dict:
    snap = read_snapshot(world)
    store = SaveStore(f"eval-{case['name']}-{time.time_ns()}", root=tmp)
    if case["history"]:
        store.count_session()
    for plan in case.get("intentions", []):
        store.add_intention(plan)
    pkg = build_context(snap, store.intentions(), {}, has_history=case["history"])
    torrent = make_torrent(nur, store=store, languages=["en", "ar"], memory_dir=tmp / "memory", turn_taking=TURN_TAKING)
    started = time.monotonic()
    result = await run_script(
        torrent,
        case["turns"],
        player_id=store.save_id,
        language=case.get("language", "en"),
        lead_in=5.0,
        context={"progress": pkg.progress_block()},
    )
    said = result.said_text
    player_lines = " ".join(t if isinstance(t, str) else t[0] for t in case["turns"])
    latencies = [e.latency for e in result.events if e.type == "response.completed" and getattr(e, "latency", None)]
    checks = evaluate(case, said, result.events, pkg.forbidden_terms, player_lines)
    return {
        "case": case["name"],
        "passed": all(checks.values()),
        "checks": checks,
        "heard": result.heard,
        "said": result.said,
        "latencies_s": latencies,
        "seconds": round(time.monotonic() - started, 1),
    }


def pct(values: list[float], q: float) -> float | None:
    if not values:
        return None
    s = sorted(values)
    return round(s[min(len(s) - 1, int(q * (len(s) - 1) + 0.5))], 3)


async def main(runs: int, only: str | None) -> int:
    tmp = Path(tempfile.mkdtemp(prefix="torrent-evals-"))
    worlds = {w.name: w for w in make_fixtures(tmp / "worlds")}
    cases = [c for c in case_list(worlds) if not only or only in c["name"]]
    results = []
    async with NurClient(http_timeout=120.0) as nur:
        for run in range(runs):
            for case in cases:
                r = await run_case(nur, case, worlds[case["world"]], tmp)
                r["run"] = run + 1
                results.append(r)
                mark = "PASS" if r["passed"] else "FAIL"
                print(f"[{mark}] {r['case']:22} run {run + 1}  {r['checks']}")
                for line in r["said"]:
                    print(f"         Torrent: {line}")
    lat = [x for r in results for x in r["latencies_s"]]
    report = {
        "cases": len(results),
        "passed": sum(r["passed"] for r in results),
        "turn_taking": TURN_TAKING,
        "latency_s": {"n": len(lat), "p50": pct(lat, 0.5), "p95": pct(lat, 0.95), "mean": round(statistics.mean(lat), 3) if lat else None, "target_p95": 1.5},
        "results": results,
    }
    out = Path(__file__).with_name("results")
    out.mkdir(exist_ok=True)
    path = out / f"{time.strftime('%Y%m%d-%H%M%S')}.json"
    path.write_text(json.dumps(report, indent=2, ensure_ascii=False))
    print(f"\n[{TURN_TAKING}] {report['passed']}/{report['cases']} passed. First-audio latency: n={len(lat)} p50={report['latency_s']['p50']}s p95={report['latency_s']['p95']}s (target 1.5s)")
    print(f"Saved {path}")
    return 0 if report["passed"] == report["cases"] else 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--runs", type=int, default=1)
    parser.add_argument("--only")
    parser.add_argument("--turn-taking", choices=["natural", "app"], default="natural")
    a = parser.parse_args()
    TURN_TAKING = a.turn_taking
    sys.exit(asyncio.run(main(a.runs, a.only)))
