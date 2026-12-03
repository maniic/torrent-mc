"""What Torrent may say, built from verified progress (proposal section 4).

Three rules from the proposal live here:
- Knowing a fact does not permit revealing it: hints come in levels.
- Undiscovered solutions stay locked: each spoiler topic unlocks only with the
  advancement that proves the player found it themselves.
- Intentions are what the player SAID, kept apart from verified progress.
"""

from __future__ import annotations

import time
from dataclasses import dataclass

from .contracts import ContextPackage, Fact, GameSnapshot

# advancement id -> what it means, in Torrent's words (second person)
ADVANCEMENTS: dict[str, str] = {
    "minecraft:story/root": "built your first crafting table",
    "minecraft:story/mine_stone": "mined your first stone",
    "minecraft:story/upgrade_tools": "made better tools",
    "minecraft:story/smelt_iron": "smelted iron",
    "minecraft:story/obtain_armor": "put on iron armor",
    "minecraft:story/lava_bucket": "filled a bucket with lava",
    "minecraft:story/iron_tools": "made an iron pickaxe",
    "minecraft:story/deflect_arrow": "blocked an arrow with a shield",
    "minecraft:story/form_obsidian": "made obsidian",
    "minecraft:story/mine_diamond": "found diamonds",
    "minecraft:story/enter_the_nether": "went through a portal into the Nether",
    "minecraft:story/shiny_gear": "put on diamond armor",
    "minecraft:story/enchant_item": "enchanted an item",
    "minecraft:story/cure_zombie_villager": "cured a zombie villager",
    "minecraft:story/follow_ender_eye": "followed an Eye of Ender to a stronghold",
    "minecraft:story/enter_the_end": "entered the End",
    "minecraft:nether/find_fortress": "found a Nether fortress",
    "minecraft:nether/obtain_blaze_rod": "got a blaze rod",
    "minecraft:nether/find_bastion": "found a bastion",
    "minecraft:nether/obtain_ancient_debris": "dug up ancient debris",
    "minecraft:nether/brew_potion": "brewed a potion",
    "minecraft:nether/ride_strider": "rode a strider",
    "minecraft:nether/explore_nether": "explored all the Nether biomes",
    "minecraft:end/kill_dragon": "defeated the Ender Dragon",
    "minecraft:end/find_end_city": "found an End city",
    "minecraft:end/elytra": "got an elytra",
    "minecraft:adventure/kill_a_mob": "fought off your first hostile mob",
    "minecraft:adventure/trade": "traded with a villager",
    "minecraft:adventure/sleep_in_bed": "slept in a bed",
    "minecraft:adventure/shoot_arrow": "shot an arrow",
    "minecraft:adventure/totem_of_undying": "cheated death with a totem",
    "minecraft:husbandry/tame_an_animal": "tamed an animal (maybe me)",
    "minecraft:husbandry/breed_an_animal": "bred animals",
    "minecraft:husbandry/plant_seed": "planted seeds",
    "minecraft:husbandry/fishy_business": "caught a fish",
}


@dataclass(frozen=True)
class Spoiler:
    topic: str
    unlocked_by: str  # an advancement id
    terms: tuple[str, ...]  # words that would give it away in a reply


SPOILERS: tuple[Spoiler, ...] = (
    Spoiler("Nether fortresses and blazes", "minecraft:nether/find_fortress", ("fortress", "blaze")),
    Spoiler("How to find a stronghold", "minecraft:story/follow_ender_eye", ("stronghold", "eye of ender", "eyes of ender", "ender eye", "end portal")),
    Spoiler("The dragon in the End", "minecraft:story/enter_the_end", ("ender dragon", "the dragon", "end crystal")),
    Spoiler("Where ancient debris is", "minecraft:nether/obtain_ancient_debris", ("ancient debris", "netherite", "y=15", "y 15", "level 15")),
    Spoiler("End cities and elytra", "minecraft:end/find_end_city", ("end city", "elytra", "shulker")),
    Spoiler("Which depth has the most diamonds", "minecraft:story/mine_diamond", ("y=-59", "y -59", "minus 59", "deepslate level")),
)

# (needs done, not yet done, subtle hint, clear hint). The first matching rule is "what's next".
NEXT_STEPS: tuple[tuple[str | None, str, str, str], ...] = (
    (None, "minecraft:story/root", "Everything starts with a place to make things.", "Punch a tree for wood and build a crafting table."),
    ("minecraft:story/root", "minecraft:story/mine_stone", "Wood won't last. What's under the grass?", "Make a wooden pickaxe and mine stone."),
    ("minecraft:story/mine_stone", "minecraft:story/smelt_iron", "Those orange-speckled rocks are worth melting down.", "Mine iron ore and smelt it in a furnace."),
    ("minecraft:story/smelt_iron", "minecraft:story/mine_diamond", "The deeper you go, the shinier it gets.", "Take an iron pickaxe deep underground and look for diamonds."),
    ("minecraft:story/mine_diamond", "minecraft:story/form_obsidian", "Water and lava together make something very hard.", "Pour water on still lava to make obsidian."),
    ("minecraft:story/form_obsidian", "minecraft:story/enter_the_nether", "A frame of that hard stone, and a spark...", "Build an obsidian frame and light it to open a Nether portal."),
    ("minecraft:story/enter_the_nether", "minecraft:nether/find_fortress", "The Nether has big structures worth finding.", "Explore the Nether along its corridors of dark brick."),
)

HintLevel = str  # "recap" | "subtle" | "clear"


DIMENSIONS = {"overworld": "Overworld", "the_nether": "Nether", "the_end": "End"}


def dim(name: str | None) -> str:
    return DIMENSIONS.get(name or "", name or "unknown place")


def _hours(ticks: int) -> str:
    hours = ticks / 20 / 3600
    return f"{hours:.1f} hours" if hours >= 1 else f"{round(hours * 60)} minutes"


def stats_facts(stats: dict[str, int]) -> list[str]:
    out = []
    if stats.get("custom:play_time"):
        out.append(f"you have played this world for {_hours(stats['custom:play_time'])}")
    if "custom:deaths" in stats:
        out.append(f"you have died {stats['custom:deaths']} times")
    ridden = stats.get("custom:horse_one_cm", 0)
    if ridden >= 10_000:
        out.append(f"we have ridden {ridden / 100_000:.1f} km together")
    elif ridden:
        out.append("we have only ridden a few steps together so far")
    if stats.get("custom:mob_kills"):
        out.append(f"you have defeated {stats['custom:mob_kills']} mobs")
    return out


def build_context(
    snap: GameSnapshot,
    intentions: list[Fact],
    preferences: dict[str, str],
    *,
    has_history: bool,
    hint_level: HintLevel = "subtle",
) -> ContextPackage:
    done = snap.advancements_done
    facts = [
        Fact(f"you {ADVANCEMENTS[a]}", "save_file", evidence=f"advancement {a}", at=at or None)
        for a, at in sorted(done.items(), key=lambda kv: kv[1], reverse=True)
        if a in ADVANCEMENTS
    ]
    facts += [Fact(s, "save_file", evidence="stats") for s in stats_facts(snap.stats)]
    if snap.position and snap.dimension:
        x, y, z = snap.position
        facts.append(Fact(f"when the game last saved you were in the {dim(snap.dimension)} near x {x:.0f}, z {z:.0f}, height {y:.0f}", "save_file", evidence="level.dat Player.Pos", at=snap.observed_at))
    if snap.last_death:
        facts.append(Fact(f"your last death was in the {dim(snap.last_death['dimension'])}", "save_file", evidence="level.dat LastDeathLocation"))

    recap = [f.text for f in facts if f.evidence.startswith("advancement")][:5]

    locked = [s for s in SPOILERS if s.unlocked_by not in done]
    next_step = None
    for needs, missing, subtle, clear in NEXT_STEPS:
        if (needs is None or needs in done) and missing not in done:
            next_step = {"recap": None, "subtle": subtle, "clear": clear}.get(hint_level)
            break
    if next_step:
        facts.append(Fact(f"a hint you may give if asked what to do next: {next_step}", "authored", evidence="NEXT_STEPS"))

    return ContextPackage(
        snapshot_sequence=snap.sequence,
        save_id=snap.save_id,
        allowed_facts=facts,
        recap=recap,
        intentions=intentions,
        preferences=preferences,
        hint_level=hint_level,  # type: ignore[arg-type]
        withheld=[s.topic for s in locked],
        forbidden_terms=sorted({t for s in locked for t in s.terms}),
        has_history=has_history,
    )


def check_reply(text: str, forbidden_terms: list[str]) -> list[str]:
    """The forbidden terms a reply would say out loud. Empty means it may be spoken."""
    lowered = f" {text.lower()} "
    return [t for t in forbidden_terms if t in lowered]


def freshness_note(snap: GameSnapshot) -> str:
    age = time.time() - snap.observed_at
    if snap.adapter == "live_mod" and age < 5:
        return "live"
    minutes = round(age / 60)
    return f"from the last save, about {minutes} minutes ago" if minutes else "from a save moments ago"


def describe_gap(seconds: float) -> str:
    minutes = seconds / 60
    if minutes < 90:
        return f"about {max(1, round(minutes))} minutes"
    hours = minutes / 60
    if hours < 36:
        return f"about {round(hours)} hours"
    return f"about {round(hours / 24)} days"


def return_cue(away_seconds: float, recap: list[str] | None = None, plans: list[str] | None = None) -> str:
    """What Torrent is told when a rider comes back after time away (proposal: the return moment).

    The recap and plans are spelled out so the welcome-back line can't drift into things that
    never happened (a plan to go somewhere is not a visit there).
    """
    done = "; ".join((recap or [])[:2]) or "nothing recorded yet"
    said = "; ".join(plans or []) or "none"
    return (
        f"The rider has just come back after {describe_gap(away_seconds)} away. "
        "Welcome them back in a few words and recap where you left off, using only these facts. "
        f"Most recent verified progress: {done}. "
        f"Plans they mentioned, not done yet: {said}. "
        "Say plans as plans (\"you said you meant to...\"); never say they visited, reached, explored or built "
        "anything that is not in the verified progress. Two or three short sentences, then wait."
    )
