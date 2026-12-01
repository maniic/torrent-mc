"""The small contracts between the game and the speech system (proposal section 8).

Recorded (save-file) and live (mod) adapters both produce a GameSnapshot, so
everything downstream, including the scripted tests, survives a change of adapter.
"""

from __future__ import annotations

import time
from dataclasses import asdict, dataclass, field
from typing import Any, Literal

Source = Literal["save_file", "live_mod", "player_said", "authored"]


@dataclass
class Fact:
    """One thing Torrent may use, with where it came from."""

    text: str
    source: Source
    evidence: str = ""  # e.g. "advancement minecraft:story/enter_the_nether"
    at: float | None = None  # when it was observed or said (epoch seconds)


@dataclass
class GameSnapshot:
    """What an adapter could observe. ``None`` means unknown, which is not the same as false."""

    adapter: Literal["save_file", "live_mod", "fixture"]
    save_id: str  # world folder + player uuid: memories never cross saves
    world_name: str
    player_uuid: str | None
    observed_at: float  # when the underlying data was written, not when we read it
    sequence: int = 0
    game_version: str | None = None
    # Position and condition (unknown until an adapter fills them in)
    dimension: str | None = None
    position: tuple[float, float, float] | None = None
    biome: str | None = None
    health: float | None = None
    # Progress the game itself recorded
    advancements_done: dict[str, float] = field(default_factory=dict)  # id -> completed at
    stats: dict[str, int] = field(default_factory=dict)  # flattened "custom:play_time" -> value
    last_death: dict[str, Any] | None = None
    # Availability flags (live adapter only; save files cannot know them)
    riding_torrent: bool | None = None
    torrent_nearby: bool | None = None
    in_combat: bool | None = None
    screen_open: bool | None = None
    paused: bool | None = None
    validity: dict[str, str] = field(default_factory=dict)  # field -> "ok" | "missing" | "stale"

    @property
    def age_seconds(self) -> float:
        return max(0.0, time.time() - self.observed_at)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class ContextPackage:
    """What the controller decided Torrent may see for the next replies."""

    snapshot_sequence: int
    save_id: str
    allowed_facts: list[Fact]
    recap: list[str]  # ordered, most recent first
    intentions: list[Fact]  # things the player SAID they meant to do: not verified progress
    preferences: dict[str, str]
    hint_level: Literal["recap", "subtle", "clear"]
    withheld: list[str]  # spoiler topics locked for this save (shown in the overlay, never sent)
    forbidden_terms: list[str]  # used by spoiler-safe mode to check a reply before it is spoken
    has_history: bool

    def progress_block(self) -> dict[str, Any]:
        """The context block sent to EESI: plain values, labelled by source."""
        return {
            "save": self.save_id,
            "verified_progress": [f.text for f in self.allowed_facts],
            "recent_first_recap": self.recap,
            "player_said_they_intended": [f.text for f in self.intentions],
            "hint_level": self.hint_level,
            "has_previous_sessions_with_torrent": self.has_history,
            "rules": (
                "Verified progress comes from the game. Intentions are only what the player said. "
                "Never present an intention as done. If something is not listed, you do not know it."
            ),
        }


@dataclass
class LogEntry:
    """One line of the interaction log (proposal section 10)."""

    kind: str
    session_id: str | None = None
    turn: int | None = None
    at: float = field(default_factory=time.time)
    data: dict[str, Any] = field(default_factory=dict)
