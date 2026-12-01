"""Small guards around eesi-sdk 0.4 behaviour seen in live runs. Each one is worth reporting to EESI.

1. Memory extraction crashes with "'int' object is not iterable" when nur-v1 answers
   "memories" or "forget" with a number instead of a list (eesi/memory/extraction.py
   iterates ``data.get("memories") or []``). Then nothing is learned from the session,
   which breaks the returning-player story. We coerce those fields to lists first.
"""

from __future__ import annotations

import json
import re

_applied = False


def apply() -> None:
    global _applied
    if _applied:
        return
    from eesi.memory import extraction

    original = extraction.parse_result

    def parse_result(text: str, ids: dict[str, str]):
        match = re.search(r"\{.*\}", text or "", re.DOTALL)
        if match:
            try:
                data = json.loads(match.group(0))
                if isinstance(data, dict):
                    for key in ("memories", "forget"):
                        if key in data and not isinstance(data[key], list):
                            data[key] = []
                    text = json.dumps(data)
            except ValueError:
                pass
        return original(text, ids)

    extraction.parse_result = parse_result
    _applied = True
