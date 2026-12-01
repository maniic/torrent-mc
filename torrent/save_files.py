"""Stage 1, the recorded-state adapter: read a Minecraft Java world's save files.

Read only. Minecraft writes these on autosave (about every 5 minutes), on
pause and on quit, so the snapshot's ``observed_at`` is the files' write time,
and Torrent is told how old it is.

    level.dat                       gzip NBT: world name, version, the player's last position
    advancements/<uuid>.json        what the game itself recorded as achieved, with timestamps
    stats/<uuid>.json               play time, deaths, distance ridden on horseback, ...
"""

from __future__ import annotations

import json
import os
from datetime import datetime
from pathlib import Path
from typing import Any

from .contracts import GameSnapshot

MAC_ROOTS = [
    Path("~/Library/Application Support/minecraft/saves"),
    Path("~/Library/Application Support/ModrinthApp/profiles"),  # <profile>/saves/<world>
]


def find_worlds(extra: list[str] | None = None) -> list[Path]:
    """Every world folder we can see: vanilla launcher, Modrinth profiles, and $TORRENT_SAVES."""
    roots = [Path(p) for p in (extra or [])]
    if os.environ.get("TORRENT_SAVES"):
        roots += [Path(p) for p in os.environ["TORRENT_SAVES"].split(os.pathsep)]
    roots += MAC_ROOTS
    worlds: list[Path] = []
    for root in roots:
        root = root.expanduser()
        if not root.is_dir():
            continue
        for level in list(root.glob("*/level.dat")) + list(root.glob("*/saves/*/level.dat")):
            if level.parent not in worlds:
                worlds.append(level.parent)
    return sorted(worlds, key=lambda w: (w / "level.dat").stat().st_mtime, reverse=True)


def resolve_world(name_or_path: str) -> Path:
    path = Path(name_or_path).expanduser()
    if (path / "level.dat").is_file():
        return path
    matches = [w for w in find_worlds() if w.name == name_or_path]
    if not matches:
        raise FileNotFoundError(
            f"No world named {name_or_path!r}. Try `python -m torrent worlds`, or pass the folder path."
        )
    return matches[0]


def _read_level(world: Path) -> dict[str, Any]:
    import nbtlib  # imported here so the rest of the package works without it

    root = nbtlib.load(world / "level.dat")
    data = root.get("Data", root)
    return _plain(data)


def _plain(tag: Any) -> Any:
    """nbtlib tags to plain Python values."""
    if isinstance(tag, dict):
        return {str(k): _plain(v) for k, v in tag.items()}
    if isinstance(tag, (list, tuple)) or type(tag).__name__.endswith("Array"):
        return [_plain(v) for v in tag]
    if isinstance(tag, str):
        return str(tag)
    if isinstance(tag, float):
        return float(tag)
    if isinstance(tag, int):
        return int(tag)
    return tag


def _uuid_from_ints(ints: list[int]) -> str:
    raw = b"".join(int(i & 0xFFFFFFFF).to_bytes(4, "big") for i in ints)
    h = raw.hex()
    return f"{h[:8]}-{h[8:12]}-{h[12:16]}-{h[16:20]}-{h[20:]}"


def _pick_player_file(folder: Path, uuid: str | None) -> Path | None:
    if not folder.is_dir():
        return None
    if uuid and (folder / f"{uuid}.json").is_file():
        return folder / f"{uuid}.json"
    files = sorted(folder.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True)
    return files[0] if files else None


def _completed_at(entry: dict[str, Any]) -> float:
    stamps = []
    for value in (entry.get("criteria") or {}).values():
        try:
            stamps.append(datetime.strptime(value, "%Y-%m-%d %H:%M:%S %z").timestamp())
        except (TypeError, ValueError):
            continue
    return max(stamps) if stamps else 0.0


def read_snapshot(world: Path, sequence: int = 0) -> GameSnapshot:
    world = Path(world)
    validity: dict[str, str] = {}

    try:
        level = _read_level(world)
        validity["level"] = "ok"
    except Exception as error:  # a world mid-save, or nbtlib missing
        level = {}
        validity["level"] = f"missing: {type(error).__name__}"

    # Up to 1.21: the singleplayer player lives inside level.dat. From 26.x: level.dat has
    # singleplayer_uuid, and player data, advancements and stats live under players/.
    player = level.get("Player") or {}
    raw_uuid = player.get("UUID") or level.get("singleplayer_uuid")
    uuid = _uuid_from_ints(raw_uuid) if isinstance(raw_uuid, list) and len(raw_uuid) == 4 else None
    players_dir = world / "players"
    if not player and uuid and (players_dir / "data" / f"{uuid}.dat").is_file():
        try:
            import nbtlib

            player = _plain(nbtlib.load(players_dir / "data" / f"{uuid}.dat"))
            validity["player"] = "ok (players/data)"
        except Exception as error:
            validity["player"] = f"missing: {type(error).__name__}"
    adv_root = players_dir / "advancements" if (players_dir / "advancements").is_dir() else world / "advancements"
    stats_root = players_dir / "stats" if (players_dir / "stats").is_dir() else world / "stats"

    advancements: dict[str, float] = {}
    adv_file = _pick_player_file(adv_root, uuid)
    if adv_file:
        uuid = uuid or adv_file.stem
        raw = json.loads(adv_file.read_text())
        for key, entry in raw.items():
            if isinstance(entry, dict) and entry.get("done") and "/recipes/" not in key and ":recipes/" not in key:
                advancements[key] = _completed_at(entry)
        validity["advancements"] = "ok"
    else:
        validity["advancements"] = "missing"

    stats: dict[str, int] = {}
    stats_file = _pick_player_file(stats_root, uuid)
    if stats_file:
        raw = json.loads(stats_file.read_text()).get("stats", {})
        for group, values in raw.items():
            for key, value in values.items():
                stats[f"{group.split(':')[-1]}:{key.split(':')[-1]}"] = int(value)
        validity["stats"] = "ok"
    else:
        validity["stats"] = "missing"

    position = None
    if isinstance(player.get("Pos"), list) and len(player["Pos"]) == 3:
        position = tuple(round(float(v), 1) for v in player["Pos"])
    validity["position"] = "ok" if position else "missing"

    death = player.get("LastDeathLocation")
    last_death = None
    if isinstance(death, dict) and death.get("pos"):
        last_death = {"dimension": str(death.get("dimension", "")).split(":")[-1], "pos": list(death["pos"])}

    files = [world / "level.dat"] + [f for f in (adv_file, stats_file) if f]
    observed_at = max(f.stat().st_mtime for f in files if f.exists())

    version = level.get("Version") or {}
    return GameSnapshot(
        adapter="save_file",
        save_id=f"{world.name}:{uuid or 'unknown-player'}",
        world_name=str(level.get("LevelName") or world.name),
        player_uuid=uuid,
        observed_at=observed_at,
        sequence=sequence,
        game_version=version.get("Name") if isinstance(version, dict) else None,
        dimension=str(player.get("Dimension", "")).split(":")[-1] or None,
        position=position,
        health=float(player["Health"]) if "Health" in player else None,
        advancements_done=advancements,
        stats=stats,
        last_death=last_death,
        validity=validity,
    )


def save_mtime(world: Path) -> float:
    paths = [world / "level.dat"]
    for base in (world, world / "players"):
        paths += [*(base / "advancements").glob("*.json"), *(base / "stats").glob("*.json"), *(base / "data").glob("*.dat")]
    return max((p.stat().st_mtime for p in paths if p.exists()), default=0.0)
