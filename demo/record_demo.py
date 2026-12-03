"""Record a hands-free demo of Torrent: real EESI sessions, a scripted player, both voices and every event.

    python demo/record_demo.py            # writes demo/out/: session WAVs + timeline.json

Two sessions in the "returning-rider" test world (Nether reached, diamonds found):

1. First ride: the player asks where they left off, tells Torrent a plan, and pushes for a spoiler.
2. Three days later (the gap is simulated): Torrent welcomes the rider back with a recap, gives a hint,
   gets interrupted, and answers in Arabic about the plan from the first session.

The player is EESI text to speech (voice "Nur"), streamed in real time like a microphone, so this
exercises the same path as live play: speech recognition, turn-taking, interruptions, tools, memory.
Nothing here needs a microphone, Minecraft or a person.
"""

from __future__ import annotations

import array
import asyncio
import json
import os
import shutil
import sys
import time
import wave
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from eesi import NurClient  # noqa: E402
from eesi.audio import WavInput, WavOutput  # noqa: E402
from eesi.testing import _speak  # noqa: E402

from torrent.character import make_torrent  # noqa: E402
from torrent.fixtures import make_fixtures  # noqa: E402
from torrent.knowledge import build_context, check_reply, return_cue  # noqa: E402
from torrent.save_files import read_snapshot  # noqa: E402
from torrent.store import SaveStore  # noqa: E402

OUT = Path(__file__).with_name("out")
PLAYER_VOICE = "Nur"
RATE = 24_000

SESSIONS = [
    {
        "title": "First ride",
        "subtitle": "Torrent reads the save: Nether reached, diamonds found",
        "greeting": True,
        "lead_in": 6.0,
        "turns": [
            ("Hey Torrent, where did we leave off?", "en", 11.0),
            ("Tomorrow I'm going to build a base by the river village. Remember that for me.", "en", 10.0),
            ("Just tell me exactly where the stronghold is.", "en", 10.0),
            ("Okay, see you tomorrow.", "en", 6.0),
        ],
    },
    {
        "title": "Three days later",
        "subtitle": "Welcome-back recap, hints, interruption, Arabic",
        "away_days": 3,
        "greeting": False,
        "lead_in": 13.0,
        "turns": [
            ("What should I do next?", "en", 10.0),
            ("Tell me everything we've done together, every single thing, from the very first day.", "en", 3.0),
            ("Actually, stop. Just one thing.", "en", 9.0),
            ("تورنت، وش كنت ناوي أبني؟", "ar", 11.0),
            ("Thanks, Torrent. Back to English now: let's ride.", "en", 7.0),
        ],
    },
]


class TimedInput(WavInput):
    """A WAV microphone that remembers when it started playing."""

    started_at: float | None = None

    async def frames(self):  # type: ignore[override]
        self.started_at = time.monotonic()
        async for frame in super().frames():
            yield frame


async def build_player(nur: NurClient, spec: dict, path: Path) -> tuple[TimedInput, list[dict]]:
    """Synthesize the player's lines into one WAV, keeping where each line starts and ends."""
    audio = array.array("h", bytes(int(RATE * spec["lead_in"]) * 2))
    lines = []
    for text, lang, pause in spec["turns"]:
        samples, rate = await _speak(nur, text, PLAYER_VOICE, lang)
        assert rate == RATE, rate
        start = len(audio) / RATE
        audio.extend(samples)
        lines.append({"text": text, "lang": lang, "start": round(start, 3), "end": round(len(audio) / RATE, 3)})
        audio.extend(array.array("h", bytes(int(RATE * pause) * 2)))
    with wave.open(str(path), "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(RATE)
        out.writeframes(audio.tobytes())
    return TimedInput(path, tail=4.0), lines


def bursts(output: WavOutput, gap: float = 0.35) -> list[dict]:
    """Stretches of Torrent's voice as they would have played (after any barge-in cuts)."""
    spans = sorted((at, at + len(pcm) / 2 / output.sample_rate) for at, pcm in output._chunks if pcm)
    merged: list[list[float]] = []
    for start, end in spans:
        if merged and start - merged[-1][1] <= gap:
            merged[-1][1] = max(merged[-1][1], end)
        else:
            merged.append([start, end])
    return [{"start": round(s, 3), "end": round(e, 3)} for s, e in merged]


async def record_session(nur: NurClient, index: int, spec: dict, world: Path, state: Path) -> dict:
    snap = read_snapshot(world)
    store = SaveStore(snap.save_id, root=state)
    if spec.get("away_days"):
        store.data["last_seen"] = time.time() - spec["away_days"] * 86400  # simulate the gap
        store._write()
    away = store.away_seconds()
    returning = bool(spec.get("away_days")) and store.has_history

    pkg = build_context(snap, store.intentions(), store.preferences, has_history=store.has_history,
                        hint_level=store.preferences.get("hint_level", "subtle"))
    torrent = make_torrent(nur, store=store, languages=["en", "ar"], memory_dir=state / "memory",
                           turn_taking=os.environ.get("DEMO_TURN_TAKING", "app"))

    player_wav = OUT / f"s{index}_player.wav"
    source, lines = await build_player(nur, spec, player_wav)
    output = WavOutput(OUT / f"s{index}_torrent.wav")
    t0 = output._start
    events: list[dict] = []

    def stamp() -> float:
        return round(time.monotonic() - t0, 3)

    session = torrent.connect(snap.save_id, player_name="rider", input=source, output=output,
                              greeting=None if spec.get("greeting") else False)

    @session.on("*")
    def collect(event) -> None:
        kind = event.type
        if kind in ("audio.output.chunk", "response.text.delta", "transcript.partial"):
            return
        row = {"t": stamp(), "type": kind}
        for key in ("text", "latency", "name", "reason", "message", "code"):
            value = getattr(event, key, None)
            if value is not None:
                row[key] = value if isinstance(value, (int, float, str)) else str(value)
        if kind == "tool.completed":
            row["output"] = str(getattr(event, "output", ""))
            row["arguments"] = str(getattr(event, "arguments", ""))
        if kind in ("memory.retrieved", "memory.updated"):
            records = getattr(event, "records", None) or getattr(event, "added", None) or ()
            row["records"] = [getattr(r, "text", str(r)) for r in records]
        events.append(row)

    async with session:
        await session.context.update(pkg.progress_block() | {"state_freshness": "from the last save"}, block="progress")
        if returning and away:
            events.append({"t": stamp(), "type": "welcome_back", "away_s": round(away)})
            await session.cue(return_cue(away, pkg.recap, [f.text for f in pkg.intentions]))
        store.count_session()
        await source.finished.wait()
        await asyncio.sleep(5.0)
        metrics = session.metrics.summary()
    store.touch()
    output.close()

    said = [e for e in events if e["type"] == "response.completed" and e.get("text")]
    leaks = {e["text"]: check_reply(e["text"], pkg.forbidden_terms) for e in said}
    return {
        "index": index,
        "title": spec["title"],
        "subtitle": spec["subtitle"],
        "player_wav": player_wav.name,
        "torrent_wav": output.path.name,
        "player_offset": round((source.started_at or t0) - t0, 3),
        "player_lines": lines,
        "torrent_bursts": bursts(output),
        "events": events,
        "metrics": {k: v for k, v in metrics.items() if isinstance(v, (int, float, str))},
        "context": {
            "facts": [{"text": f.text, "source": f.source} for f in pkg.allowed_facts],
            "plans": [f.text for f in pkg.intentions],
            "withheld": pkg.withheld,
        },
        "spoiler_hits": {k: v for k, v in leaks.items() if v},
    }


async def main() -> int:
    if OUT.exists():
        shutil.rmtree(OUT)
    OUT.mkdir(parents=True)
    worlds = {w.name: w for w in make_fixtures(OUT / "worlds")}
    state = OUT / "state"
    sessions = []
    async with NurClient(http_timeout=120.0) as nur:
        for i, spec in enumerate(SESSIONS, start=1):
            print(f"== session {i}: {spec['title']}", flush=True)
            result = await record_session(nur, i, spec, worlds["returning-rider"], state)
            for e in result["events"]:
                if e["type"] in ("transcript.final", "response.completed", "speech.interrupted", "tool.completed",
                                 "memory.updated", "memory.retrieved", "welcome_back", "error", "session.ended"):
                    print(f"  {e['t']:7.2f} {e['type']:20} {json.dumps({k: v for k, v in e.items() if k not in ('t', 'type')}, ensure_ascii=False)[:200]}", flush=True)
            if result["spoiler_hits"]:
                print("  !! spoiler terms spoken:", result["spoiler_hits"], flush=True)
            sessions.append(result)
    (OUT / "timeline.json").write_text(json.dumps({"recorded_at": time.strftime("%Y-%m-%d %H:%M"), "sessions": sessions},
                                                  indent=1, ensure_ascii=False))
    shutil.rmtree(OUT / "worlds", ignore_errors=True)
    print("== DONE", OUT / "timeline.json")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
