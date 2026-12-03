"""Per-save store for what the player SAID: intentions and preferences, each with its source.

Kept separate from EESI's conversation memory on purpose (proposal sections 4
and 9): a claim like "I already found the village" guides conversation but is
never treated as verified progress, and the player can review, correct or
clear it. Conversation memory itself lives in the SDK's local SQLite file.
"""

from __future__ import annotations

import json
import re
import time
from pathlib import Path

from .contracts import Fact

DATA_DIR = Path("~/.torrent-mc").expanduser()


def _slug(save_id: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", save_id)[:120]


class SaveStore:
    def __init__(self, save_id: str, root: Path = DATA_DIR) -> None:
        self.save_id = save_id
        self.path = Path(root) / "saves" / f"{_slug(save_id)}.json"
        self.data = {"intentions": [], "preferences": {}, "sessions": 0}
        if self.path.exists():
            self.data.update(json.loads(self.path.read_text()))

    def _write(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(self.data, indent=2))

    # Intentions ---------------------------------------------------------
    def intentions(self) -> list[Fact]:
        return [
            Fact(i["text"], "player_said", evidence=f"intention {i['id']}", at=i["at"])
            for i in self.data["intentions"]
            if not i.get("cleared")
        ]

    def add_intention(self, text: str) -> int:
        new_id = 1 + max((i["id"] for i in self.data["intentions"]), default=0)
        self.data["intentions"].append({"id": new_id, "text": text.strip(), "at": time.time()})
        self._write()
        return new_id

    def clear_intention(self, match: str) -> list[str]:
        """Clear intentions whose text contains *match* (or all, for 'all'). Kept as history."""
        cleared = []
        for item in self.data["intentions"]:
            if item.get("cleared"):
                continue
            if match.lower() == "all" or match.lower() in item["text"].lower():
                item["cleared"] = time.time()
                cleared.append(item["text"])
        self._write()
        return cleared

    # Preferences --------------------------------------------------------
    @property
    def preferences(self) -> dict[str, str]:
        return dict(self.data["preferences"])

    def set_preference(self, key: str, value: str) -> None:
        self.data["preferences"][key] = value
        self._write()

    # Sessions -----------------------------------------------------------
    @property
    def has_history(self) -> bool:
        return self.data.get("sessions", 0) > 0

    def count_session(self) -> None:
        self.data["sessions"] = self.data.get("sessions", 0) + 1
        self.touch()

    def touch(self) -> None:
        """Remember when Torrent last talked with this rider in this world."""
        self.data["last_seen"] = time.time()
        self._write()

    def away_seconds(self) -> float | None:
        last = self.data.get("last_seen")
        return None if last is None else max(0.0, time.time() - last)

    def erase(self) -> None:
        if self.path.exists():
            self.path.unlink()
        self.data = {"intentions": [], "preferences": {}, "sessions": 0}
