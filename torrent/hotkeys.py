"""Global hotkeys for Stage 1 (before the mod's in-game keybinds exist).

macOS asks once for Input Monitoring for the terminal you run this from
(System Settings > Privacy & Security > Input Monitoring). Without it, use the
overlay's buttons instead; everything else works.

    hold Right Option     talk (push-to-talk); pressing it while Torrent speaks stops him first
    Ctrl+Option+H         hands-free on/off
    Ctrl+Option+M         mute Torrent / unmute
    Ctrl+Option+S         summon / dismiss (dev flag until the mod reports riding)
"""

from __future__ import annotations

import asyncio
from typing import Any


def start_hotkeys(controller: Any, loop: asyncio.AbstractEventLoop) -> Any | None:
    try:
        from pynput import keyboard
    except Exception as error:  # not installed, or no display
        print(f"[hotkeys] off ({error}). Use the overlay buttons.")
        return None

    def fire(action: str) -> None:
        asyncio.run_coroutine_threadsafe(controller.control(action), loop)

    held = {"ptt": False}

    def on_press(key: Any) -> None:
        if key == keyboard.Key.alt_r and not held["ptt"]:
            held["ptt"] = True
            fire("ptt_down")

    def on_release(key: Any) -> None:
        if key == keyboard.Key.alt_r and held["ptt"]:
            held["ptt"] = False
            fire("ptt_up")

    hotkeys = keyboard.GlobalHotKeys(
        {
            "<ctrl>+<alt>+h": lambda: fire("hands_free"),
            "<ctrl>+<alt>+m": lambda: fire("mute"),
            "<ctrl>+<alt>+s": lambda: fire("summon"),
        }
    )
    listener = keyboard.Listener(on_press=on_press, on_release=on_release)
    hotkeys.start()
    listener.start()
    return (hotkeys, listener)
