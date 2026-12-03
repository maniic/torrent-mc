"""Turn a recorded demo (demo/out/timeline.json + WAVs) into an MP4 with both voices.

    python demo/render/render.py demo/out demo/torrent-demo.mp4

The video is the conversation as it happened, drawn like Torrent's overlay. Silences longer than
MAX_GAP seconds are shortened to KEEP_GAP (both voices are cut at the same moments); reply times
shown in the video are the measured ones. Needs ffmpeg, numpy and Playwright (Chromium).
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
import wave
from pathlib import Path

import numpy as np

FPS = 15
RATE = 24_000
MAX_GAP, KEEP_GAP = 1.6, 1.0
LEAD, TAIL = 0.6, 2.2
CARD_INTRO, CARD_SCENE, CARD_OUTRO = 4.0, 2.6, 4.5
STAGE = Path(__file__).with_name("stage.html")


def read_wav(path: Path) -> np.ndarray:
    with wave.open(str(path)) as w:
        rate = w.getframerate()
        data = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).astype(np.float32)
        if w.getnchannels() > 1:
            data = data.reshape(-1, w.getnchannels()).mean(axis=1)
    if rate != RATE:
        x = np.arange(len(data)) / rate
        data = np.interp(np.arange(int(len(data) * RATE / rate)) / RATE, x, data).astype(np.float32)
    return data


def short(text: str, limit: int = 105) -> str:
    return text if len(text) <= limit else text[:limit].rsplit(" ", 1)[0] + "\u2026"


def clean(text: str) -> str:
    return re.sub(r"^(Unattributed voice|Speaker \d+):\s*", "", text or "").strip()


def scene_items(s: dict) -> tuple[list[dict], list[tuple[float, float]], list[tuple[float, float]]]:
    """Items (in session time) and the speech spans of each voice."""
    off = s["player_offset"]
    player_spans = [(l["start"] + off, l["end"] + off) for l in s["player_lines"]]
    torrent_spans = [(b["start"], b["end"]) for b in s["torrent_bursts"]]
    items: list[dict] = [{"t": a, "end": b, "kind": "player", "text": l["text"]} for (a, b), l in zip(player_spans, s["player_lines"])]

    events = s["events"]
    interrupts = [e["t"] for e in events if e["type"] == "speech.interrupted"]
    used: set[int] = set()
    last_started = 0.0
    for e in events:
        if e["type"] == "response.started":
            last_started = e["t"]
        elif e["type"] in ("response.completed", "response.cancelled") and clean(e.get("text", "")):
            start = e["t"]
            for i, (bs, be) in enumerate(torrent_spans):
                if i not in used and bs >= last_started - 0.4:
                    used.add(i)
                    start = bs
                    cut = any(bs <= x <= be + 0.6 for x in interrupts)
                    break
            else:
                cut = False
            text = clean(e["text"])
            if e["type"] == "response.cancelled":
                # only part of a cancelled reply was heard: keep about as many words as fit its audio
                cut = True
                heard = next((be - bs for k, (bs, be) in enumerate(torrent_spans) if k in used and bs <= e["t"] <= be + 0.6), 0)
                words = text.split()
                keep = max(3, int(heard * 2.6))
                text = " ".join(words[:keep]) + ("\u2026" if keep < len(words) else "")
            items.append({"t": start, "kind": "torrent", "text": text, "lat": e.get("latency"), "cut": cut})
        elif e["type"] == "tool.completed" and e.get("name") == "note_intention":
            plan = re.search(r"'plan':\s*'([^']+)'", e.get("arguments", ""))
            text = plan.group(1) if plan else "a plan"
            items.append({"t": e["t"], "kind": "tool", "text": f"Tool: note_intention saved a plan, “{text}” (labelled as a plan, not progress)"})
            items.append({"t": e["t"], "kind": "plan", "text": text})
        elif e["type"] == "welcome_back":
            days = round(e["away_s"] / 86400)
            items.append({"t": e["t"], "kind": "tool", "text": f"Rider is back after {days} days: Torrent is cued to offer a recap"})
    last = max([b for _, b in player_spans] + [b for _, b in torrent_spans] + [0])
    for e in events:
        if e["type"] == "memory.updated" and e.get("records"):
            items.append({"t": last + 0.4, "kind": "tool", "text": "Memory saved for next time: " + short(e["records"][0])})
    for e in events:
        if e["type"] == "memory.retrieved" and e.get("records"):
            items.append({"t": e["t"], "kind": "tool", "text": "Recalled from last session: " + short(e["records"][0])})
    items.sort(key=lambda i: i["t"])
    return items, player_spans, torrent_spans


def keep_segments(spans: list[tuple[float, float]], end: float) -> list[tuple[float, float]]:
    """Parts of the session to keep: everything except silences longer than MAX_GAP."""
    spans = sorted(spans)
    merged: list[list[float]] = []
    for a, b in spans:
        if merged and a <= merged[-1][1] + MAX_GAP:
            merged[-1][1] = max(merged[-1][1], b)
        else:
            merged.append([a, b])
    keep = []
    for i, (a, b) in enumerate(merged):
        a = max(0.0, a - (LEAD if i == 0 else KEEP_GAP / 2))
        b = min(end, b + (TAIL if i == len(merged) - 1 else KEEP_GAP / 2))
        keep.append((a, b))
    return keep


def remap(t: float, keep: list[tuple[float, float]]) -> float:
    acc = 0.0
    for a, b in keep:
        if t < a:
            return acc
        if t <= b:
            return acc + t - a
        acc += b - a
    return acc


def build(out_dir: Path) -> tuple[dict, np.ndarray]:
    data = json.loads((out_dir / "timeline.json").read_text())
    tr_file = out_dir / "translations.json"
    translations = json.loads(tr_file.read_text()) if tr_file.exists() else {}
    demo = {"cards": [], "scenes": [], "items": [], "speech": {"player": [], "torrent": []}}
    audio: list[np.ndarray] = []
    t = 0.0

    def silence(seconds: float) -> None:
        nonlocal t
        audio.append(np.zeros(int(seconds * RATE), dtype=np.float32))
        t += seconds

    demo["cards"].append({"start": 0, "end": CARD_INTRO, "title": "Torrent",
                          "sub": "Your Minecraft horse, with a voice and a memory of the road", "tag": "Built on EESI · Nur"})
    silence(CARD_INTRO)
    for s in data["sessions"]:
        demo["cards"].append({"start": t, "end": t + CARD_SCENE, "title": s["title"], "sub": s["subtitle"]})
        silence(CARD_SCENE)
        items, pspans, tspans = scene_items(s)
        player = read_wav(out_dir / s["player_wav"])
        torrent = read_wav(out_dir / s["torrent_wav"])
        off = s["player_offset"]
        length = max(len(torrent) / RATE, off + len(player) / RATE)
        keep = keep_segments(pspans + tspans + [(i["t"], i["t"] + 1.5) for i in items if i["kind"] == "tool"], length)
        # mix the session on its own clock, then keep only the chosen segments
        total = np.zeros(int(length * RATE) + RATE, dtype=np.float32)
        p0 = int(off * RATE)
        total[p0:p0 + len(player)] += player * 0.9
        total[:len(torrent)] += torrent
        parts = [total[int(a * RATE):int(b * RATE)] for a, b in keep]
        session_audio = np.concatenate(parts) if parts else np.zeros(1, dtype=np.float32)
        start = t
        dur = len(session_audio) / RATE
        demo["scenes"].append({"start": start, "end": start + dur, "title": s["title"], "sub": s["subtitle"],
                               "facts": s["context"]["facts"][:7], "plans": s["context"]["plans"], "withheld": s["context"]["withheld"]})
        for i in items:
            i = dict(i)
            i["t"] = round(start + remap(i["t"], keep), 3)
            if i.get("text") in translations:
                i["trans"] = translations[i["text"]]
            demo["items"].append(i)
        demo["speech"]["player"] += [[start + remap(a, keep), start + remap(b, keep)] for a, b in pspans]
        demo["speech"]["torrent"] += [[start + remap(a, keep), start + remap(b, keep)] for a, b in tspans]
        audio.append(session_audio)
        t += dur
    demo["cards"].append({"start": t, "end": t + CARD_OUTRO, "title": "Try Torrent",
                          "sub": "Setup, controls and source: see the README", "tag": "Python · Fabric mod for Minecraft 26.2 · EESI"})
    silence(CARD_OUTRO)
    demo["duration"] = t
    mix = np.concatenate(audio)
    peak = float(np.abs(mix).max() or 1.0)
    mix = (mix / peak * 0.89 * 32767).astype(np.int16)
    return demo, mix


def render(out_dir: Path, target: Path) -> None:
    from playwright.sync_api import sync_playwright

    demo, mix = build(out_dir)
    wav = target.with_suffix(".wav")
    with wave.open(str(wav), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(mix.tobytes())
    (target.parent / "demo-data.json").write_text(json.dumps(demo, ensure_ascii=False, indent=1))
    frames = int(demo["duration"] * FPS)
    ff = subprocess.Popen(
        ["ffmpeg", "-y", "-loglevel", "error", "-f", "image2pipe", "-framerate", str(FPS), "-i", "-",
         "-i", str(wav), "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "26", "-preset", "veryfast",
         "-tune", "stillimage", "-c:a", "aac", "-b:a", "96k", "-shortest", "-movflags", "+faststart", str(target)],
        stdin=subprocess.PIPE,
    )
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport={"width": 1280, "height": 720})
        page.goto(STAGE.resolve().as_uri())
        page.evaluate("d => { window.DEMO = d; }", demo)
        for n in range(frames):
            page.evaluate(f"render({n / FPS:.4f})")
            ff.stdin.write(page.screenshot(type="jpeg", quality=88))
            if n % (FPS * 10) == 0:
                print(f"  frame {n}/{frames}", flush=True)
        browser.close()
    ff.stdin.close()
    ff.wait()
    wav.unlink()
    print("wrote", target)


if __name__ == "__main__":
    render(Path(sys.argv[1]), Path(sys.argv[2]))
