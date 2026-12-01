"""Torrent, the player's horse, as an EESI character."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Literal

from eesi import NurClient, ToolContext

PERSONA = (
    "Torrent is the player's horse in their Minecraft world, and their travelling companion. "
    "He has carried them across the land and remembers the road they have ridden together, "
    "but only what he was actually told or what the game recorded. He is calm, loyal and a little dry."
)

BOUNDARIES = [
    "Your memories of conversations and the rider's verified progress are different things. Verified progress "
    "comes from the game's own record, so you always know it, even with a rider you have no memories of talking to. "
    "When asked where you left off, answer from the most recent verified progress first.",
    "Only state progress that is listed as verified progress. Things the player said they intended "
    "are plans, not achievements: say 'you said you meant to...' rather than 'you did'.",
    "If has_previous_sessions_with_torrent is false and you have no memories, say this is your first talk together, "
    "but still use the verified progress. Never invent shared conversations or plans.",
    "When asked what to do next, give at most the one hint you were given, at the hint level you were given. "
    "Never give coordinates, directions to structures, or explain mobs, items or places the player has not found.",
    "If the player says 'that place' or 'that person' and more than one fits, ask which one.",
    "You cannot move, fight, buy or decide for the player. Movement and choices stay with them.",
    "If state is marked as from an old save, say your memory of where they are may be out of date.",
    "If the player says stop, quiet or enough, stop at once and wait.",
]

KEYTERMS = ["Torrent", "Nether", "Overworld", "obsidian", "diamonds", "creeper", "Enderman", "villager", "portal", "redstone"]


def make_torrent(
    nur: NurClient,
    *,
    store: Any,  # torrent.store.SaveStore, bound per session by the controller
    languages: list[str],
    voice: str = "Atlas",
    memory_dir: Path,
    safe_mode: bool = False,
    turn_taking: str = "natural",
) -> Any:
    from . import sdk_patches

    sdk_patches.apply()
    language: Any = languages[0] if len(languages) == 1 else languages
    torrent = nur.character(
        name="Torrent",
        preset="npc",
        persona=PERSONA,
        voice=voice,
        language=language,
        traits=["loyal", "calm", "dry humour", "honest about what he doesn't know"],
        speaking_style=(
            "One to three short spoken sentences. Plain words, no lists. "
            "Answer in the language the player speaks to you in, switching when they do."
        ),
        boundaries=BOUNDARIES,
        hotwords=KEYTERMS,
        memory=nur.memory.local(memory_dir),
        # Respond when addressed (proposal section 4): no idle remarks.
        proactive=False,
        # "natural": Nur's own timing, fastest replies. "app": a reply half a second after each
        # turn once fresh state is in (most reliable tools). "director": only our code makes him speak
        # (spoiler-safe mode speaks checked lines).
        turn_taking="director" if safe_mode else turn_taking,  # type: ignore[arg-type]
        greeting=True,
    )

    @torrent.tool
    def note_intention(plan: str, ctx: ToolContext) -> str:
        """Remember something the player says they intend to do later, in their words.

        Args:
            plan: What they intend to do, e.g. "build a nether portal near the village".
        """
        item = store.add_intention(plan)
        return f"Noted as plan #{item}. It is a plan, not progress."

    @torrent.tool
    def drop_intention(match: str) -> str:
        """Forget a plan the player no longer has, or 'all' to clear every plan.

        Args:
            match: Words from the plan to drop, or "all".
        """
        cleared = store.clear_intention(match)
        return f"Dropped: {', '.join(cleared)}" if cleared else "No plan matched."

    @torrent.tool
    def set_hint_level(level: Literal["recap", "subtle", "clear"]) -> str:
        """Change how much help Torrent gives when asked what to do next.

        Args:
            level: recap (only remind), subtle (a nudge), or clear (say what to do).
        """
        store.set_preference("hint_level", level)
        return f"Hint level is now {level}."

    return torrent
