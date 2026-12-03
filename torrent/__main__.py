"""Torrent for Minecraft: a voice companion built on EESI.

    python -m torrent worlds                          list the worlds on this Mac
    python -m torrent snapshot "My World"             what Torrent would be told, without talking
    python -m torrent play "My World"                 talk to Torrent (push-to-talk: hold Right Option)
    python -m torrent play "My World" --hands-free    full duplex (use headphones)
    python -m torrent play "My World" --safe          spoiler-safe: every line is checked before it is spoken
    python -m torrent fixtures ./fixtures             write the two test worlds (with and without history)
    python -m torrent memory "My World" --show|--erase
    python -m torrent card torrent.card.json          export Torrent as a portable NPC card (persona, voice, tools by name)
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import webbrowser
from pathlib import Path


def _cmd_worlds(_args: argparse.Namespace) -> None:
    from .save_files import find_worlds

    worlds = find_worlds()
    if not worlds:
        print("No worlds found. Set TORRENT_SAVES to your saves folder, or pass a world folder path.")
    for w in worlds:
        print(f"{w.name:30} {w}")


def _cmd_snapshot(args: argparse.Namespace) -> None:
    from .knowledge import build_context, freshness_note
    from .save_files import read_snapshot, resolve_world
    from .store import SaveStore

    snap = read_snapshot(resolve_world(args.world))
    store = SaveStore(snap.save_id)
    pkg = build_context(snap, store.intentions(), store.preferences, has_history=store.has_history,
                        hint_level=store.preferences.get("hint_level", "subtle"))
    out = pkg.progress_block()
    out["state_freshness"] = freshness_note(snap)
    out["withheld_topics_never_sent"] = pkg.withheld
    out["validity"] = snap.validity
    print(json.dumps(out, indent=2, ensure_ascii=False))


def _cmd_fixtures(args: argparse.Namespace) -> None:
    from .fixtures import make_fixtures

    for w in make_fixtures(args.folder):
        print(w)


def _cmd_memory(args: argparse.Namespace) -> None:
    from .save_files import read_snapshot, resolve_world
    from .store import SaveStore

    snap = read_snapshot(resolve_world(args.world))
    store = SaveStore(snap.save_id)
    if args.erase:
        store.erase()

        async def erase_sdk() -> None:
            from eesi import NurClient
            from .store import DATA_DIR

            async with NurClient() as nur:
                from .character import make_torrent

                torrent = make_torrent(nur, store=store, languages=["en"], memory_dir=DATA_DIR / "memory")
                await torrent.memory.for_player(snap.save_id).erase()

        asyncio.run(erase_sdk())
        print(f"Erased Torrent's plans, preferences and conversation memory for {snap.save_id}.")
    else:
        print(json.dumps(store.data, indent=2, ensure_ascii=False))


def _cmd_card(args: argparse.Namespace) -> None:
    async def export() -> None:
        from eesi import NurClient

        from .character import make_torrent
        from .store import DATA_DIR, SaveStore

        async with NurClient() as nur:
            torrent = make_torrent(nur, store=SaveStore("card:export"), languages=["en", "ar"], memory_dir=DATA_DIR / "memory")
            torrent.save(args.path)

    asyncio.run(export())
    print(f"Wrote {args.path}. Load it anywhere with nur.load_character(path, tools=[...]).")


async def _play(args: argparse.Namespace) -> None:
    from .controller import TorrentController
    from .hotkeys import start_hotkeys
    from .save_files import resolve_world
    from .server import serve

    controller = TorrentController(
        resolve_world(args.world),
        languages=[l.strip() for l in args.languages.split(",") if l.strip()],
        voice=args.voice,
        safe_mode=args.safe,
        hands_free=args.hands_free,
        summoned=not args.start_away,
        echo="off" if args.headphones else "auto",
        log_content=args.log_content,
        port=args.port,
        turn_taking=args.turn_taking,
        return_after_s=args.return_after * 60,
    )
    runner = await serve(controller, args.port)
    url = f"http://127.0.0.1:{args.port}/"
    print(f"Torrent is listening for {controller.snapshot.save_id}. Overlay: {url}")
    print("Hold Right Option to talk. Ctrl+Option+H hands-free, +M mute, +S summon. Ctrl+C to quit.")
    if not args.no_overlay:
        webbrowser.open(url)
    start_hotkeys(controller, asyncio.get_running_loop())
    try:
        await controller.run()
    finally:
        await runner.cleanup()


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="torrent", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("worlds").set_defaults(fn=_cmd_worlds)

    p = sub.add_parser("snapshot")
    p.add_argument("world")
    p.set_defaults(fn=_cmd_snapshot)

    p = sub.add_parser("fixtures")
    p.add_argument("folder")
    p.set_defaults(fn=_cmd_fixtures)

    p = sub.add_parser("memory")
    p.add_argument("world")
    p.add_argument("--erase", action="store_true")
    p.add_argument("--show", action="store_true")
    p.set_defaults(fn=_cmd_memory)

    p = sub.add_parser("card")
    p.add_argument("path", nargs="?", default="torrent.card.json")
    p.set_defaults(fn=_cmd_card)

    p = sub.add_parser("play")
    p.add_argument("world")
    p.add_argument("--languages", default="en,ar", help="comma-separated; Torrent follows the player between them")
    p.add_argument("--voice", default="Atlas")
    p.add_argument("--hands-free", action="store_true", help="start with the mic open (use headphones)")
    p.add_argument("--headphones", action="store_true", help="turn off the speaker echo guard for the most natural barge-in")
    p.add_argument("--safe", action="store_true", help="spoiler-safe: draft as text, check, then speak")
    p.add_argument("--start-away", action="store_true", help="Torrent starts unsummoned (Ctrl+Option+S)")
    p.add_argument("--log-content", action="store_true", help="keep words in the log file (off by default)")
    p.add_argument("--port", type=int, default=8765)
    p.add_argument("--return-after", type=float, default=15, help="minutes away before Torrent offers a welcome-back recap")
    p.add_argument("--turn-taking", choices=["natural", "app"], default="natural", help="natural is faster; app makes tools most reliable")
    p.add_argument("--no-overlay", action="store_true")
    p.set_defaults(fn=lambda a: asyncio.run(_play(a)))

    args = parser.parse_args(argv)
    if args.command == "play" and not os.environ.get("EESI_API_KEY"):
        sys.exit("Set EESI_API_KEY first (console: platform.eesi.ai > API keys).")
    try:
        args.fn(args)
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
