"""The proposal's two essential fixtures, as real Minecraft-format world folders.

    python -m torrent fixtures ./fixtures

- ``returning-rider``: a player with history: Nether reached, diamonds found,
  a recorded intention, and earlier sessions with Torrent.
- ``fresh-start``: a world with a crafting table and nothing else, and no
  history with Torrent. Torrent must not pretend to remember anything here.
"""

from __future__ import annotations

import json
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

UUID_INTS = [0x1A2B3C4D, 0x5E6F7081, -0x6D5C4B3B, 0x1234ABCD]
UUID = "1a2b3c4d-5e6f-7081-92a3-b4c51234abcd"


def _stamp(minutes_ago: int) -> str:
    when = datetime.now(timezone.utc) - timedelta(minutes=minutes_ago)
    return when.astimezone().strftime("%Y-%m-%d %H:%M:%S %z")


def _level(path: Path, name: str, pos: list[float], dimension: str, death: dict | None) -> None:
    from nbtlib import Compound, Double, File, Float, Int, IntArray, List, Long, String

    player = Compound(
        {
            "UUID": IntArray(UUID_INTS),
            "Pos": List[Double](Double(v) for v in pos),
            "Dimension": String(f"minecraft:{dimension}"),
            "Health": Float(17.0),
        }
    )
    if death:
        player["LastDeathLocation"] = Compound(
            {"dimension": String(f"minecraft:{death['dimension']}"), "pos": IntArray(death["pos"])}
        )
    data = Compound(
        {
            "LevelName": String(name),
            "LastPlayed": Long(int(time.time() * 1000)),
            "DataVersion": Int(3955),
            "Version": Compound({"Name": String("1.21.1"), "Id": Int(3955)}),
            "Player": player,
        }
    )
    File({"Data": data}, gzipped=True).save(path / "level.dat")


def _write_world(root: Path, folder: str, name: str, adv: dict[str, int], stats: dict, **level) -> Path:
    world = root / folder
    (world / "advancements").mkdir(parents=True, exist_ok=True)
    (world / "stats").mkdir(parents=True, exist_ok=True)
    _level(world, name, **level)
    advancements = {
        key: {"criteria": {"done": _stamp(mins)}, "done": True} for key, mins in adv.items()
    }
    advancements["minecraft:recipes/misc/stick"] = {"criteria": {"x": _stamp(999)}, "done": True}
    advancements["DataVersion"] = 3955
    (world / "advancements" / f"{UUID}.json").write_text(json.dumps(advancements, indent=1))
    (world / "stats" / f"{UUID}.json").write_text(json.dumps({"stats": stats, "DataVersion": 3955}))
    return world


def make_fixtures(root: str | Path) -> list[Path]:
    root = Path(root)
    returning = _write_world(
        root,
        "returning-rider",
        "Returning Rider",
        {
            "minecraft:story/root": 600,
            "minecraft:story/mine_stone": 590,
            "minecraft:story/smelt_iron": 500,
            "minecraft:husbandry/tame_an_animal": 450,
            "minecraft:story/iron_tools": 400,
            "minecraft:story/mine_diamond": 300,
            "minecraft:story/form_obsidian": 120,
            "minecraft:story/enter_the_nether": 90,
        },
        {
            "minecraft:custom": {
                "minecraft:play_time": 20 * 3600 * 6,
                "minecraft:deaths": 4,
                "minecraft:horse_one_cm": 412_000,
                "minecraft:mob_kills": 37,
            }
        },
        pos=[-212.4, 64.0, 388.9],
        dimension="overworld",
        death={"dimension": "the_nether", "pos": [-30, 70, 51]},
    )
    fresh = _write_world(
        root,
        "fresh-start",
        "Fresh Start",
        {"minecraft:story/root": 5},
        {"minecraft:custom": {"minecraft:play_time": 20 * 60 * 9, "minecraft:deaths": 0}},
        pos=[8.5, 70.0, -14.2],
        dimension="overworld",
        death=None,
    )
    return [returning, fresh]
