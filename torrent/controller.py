"""The interaction controller (proposal section 7): game state in, permitted context out,
turn and availability rules, push-to-talk, spoiler-safe speech, and the event log.

One local process. EESI runs the conversation; this decides what Torrent may
see and when he may speak, and the game stays the authority on what happened.
"""

from __future__ import annotations

import asyncio
import json
import time
import uuid
from pathlib import Path
from typing import Any

from eesi import NurClient
from eesi import _protocol as wire  # force_message: verbatim lines (no public wrapper in SDK 0.4)

from .character import make_torrent
from .contracts import GameSnapshot, LogEntry
from .knowledge import build_context, check_reply, freshness_note, return_cue
from .save_files import read_snapshot, save_mtime
from .store import DATA_DIR, SaveStore

LIVE_TTL_S = 3.0  # proposal section 9: withhold dynamic observations older than ~2 s
SAFE_FALLBACK = "That one's yours to find, rider. Want a smaller nudge instead?"


class TorrentController:
    def __init__(
        self,
        world: Path,
        *,
        languages: list[str],
        voice: str,
        safe_mode: bool,
        hands_free: bool,
        summoned: bool,
        echo: str,
        log_content: bool,
        port: int,
        turn_taking: str = "natural",
        return_after_s: float = 15 * 60,
    ) -> None:
        self.turn_taking = turn_taking
        self.return_after_s = return_after_s
        self.world = world
        self.languages = languages
        self.voice = voice
        self.safe_mode = safe_mode
        self.hands_free = hands_free
        self.dev_summoned = summoned  # Stage 1 stand-in until the mod reports riding/nearby
        self.silenced = False
        self.ptt_held = False
        self.echo = echo
        self.log_content = log_content
        self.port = port

        self.seq = 0
        self.snapshot: GameSnapshot = read_snapshot(world, self.seq)
        self.live: dict[str, Any] = {}
        self.live_at = 0.0
        self.store = SaveStore(self.snapshot.save_id)
        self.has_history = self.store.has_history
        self.session: Any = None
        self.audio: Any = None
        self.turn = 0
        self.restarts = 0
        self.session_id = uuid.uuid4().hex[:12]
        self.subscribers: list[asyncio.Queue] = []
        self.history: list[tuple[str, str]] = []
        self._last_progress: str | None = None
        log_dir = DATA_DIR / "logs"
        log_dir.mkdir(parents=True, exist_ok=True)
        self.log_path = log_dir / f"{time.strftime('%Y%m%d-%H%M%S')}-{self.world.name}.jsonl"

    # ── logging and the overlay feed ──────────────────────────────────

    def emit(self, kind: str, **data: Any) -> None:
        entry = LogEntry(kind, self.session_id, self.turn, data=data)
        line = json.dumps(entry.__dict__, default=str)
        for q in list(self.subscribers):
            q.put_nowait(line)
        stored = dict(entry.__dict__)
        if not self.log_content:
            stored["data"] = {k: (f"<{len(v)} chars>" if isinstance(v, str) and k in {"text", "draft"} else v) for k, v in data.items()}
        with self.log_path.open("a") as f:
            f.write(json.dumps(stored, default=str) + "\n")

    # ── availability (proposal section 4: Silence and Initiative) ─────

    def summoned(self) -> bool:
        fresh = time.time() - self.live_at < LIVE_TTL_S
        if fresh and (self.live.get("riding_torrent") or self.live.get("torrent_nearby")) is not None:
            return bool(self.live.get("riding_torrent") or self.live.get("torrent_nearby"))
        return self.dev_summoned

    def blocked_reason(self) -> str | None:
        if self.silenced:
            return "muted by player"
        if not self.summoned():
            return "Torrent not summoned"
        fresh = time.time() - self.live_at < LIVE_TTL_S
        if fresh and self.live.get("in_combat"):
            return "combat"
        return None

    def mic_open(self) -> bool:
        if self.blocked_reason():
            return False
        return self.hands_free or self.ptt_held

    async def apply_availability(self) -> None:
        reason = self.blocked_reason()
        if self.audio is not None:
            self.audio.set_muted(not self.mic_open())
        if reason and self.session and not self.session.ended:
            await self.session.interrupt()
        self.emit(
            "availability",
            open=self.mic_open(),
            blocked=reason,
            mode="hands-free" if self.hands_free else "push-to-talk",
            summoned=self.summoned(),
        )

    # ── controls (hotkeys, the mod's keybinds and the overlay buttons all land here) ──

    async def control(self, action: str) -> None:
        if action == "ptt_down":
            self.ptt_held = True
            if self.session and not self.session.ended:
                await self.session.interrupt()  # pressing talk stops Torrent first (proposal §6)
        elif action == "ptt_up":
            await asyncio.sleep(0.35)  # keep the end of the last word
            self.ptt_held = False
        elif action == "hands_free":
            self.hands_free = not self.hands_free
        elif action == "mute":
            self.silenced = not self.silenced
        elif action == "summon":
            self.dev_summoned = not self.dev_summoned
        elif action.startswith("hint:"):
            self.store.set_preference("hint_level", action.split(":", 1)[1])
            await self.push_progress(force=True)
        self.emit("control", action=action)
        await self.apply_availability()

    # ── state in ──────────────────────────────────────────────────────

    def context_package(self):
        return build_context(
            self.snapshot,
            self.store.intentions(),
            self.store.preferences,
            has_history=self.has_history,
            hint_level=self.store.preferences.get("hint_level", "subtle"),
        )

    async def push_progress(self, force: bool = False) -> None:
        pkg = self.context_package()
        block = pkg.progress_block()
        block["state_freshness"] = freshness_note(self.snapshot)
        text = json.dumps(block, sort_keys=True)
        if text == self._last_progress and not force:
            return
        self._last_progress = text
        if self.session and not self.session.ended:
            await self.session.context.update(block, block="progress")
        self.emit(
            "context",
            sequence=self.snapshot.sequence,
            adapter=self.snapshot.adapter,
            facts=[{"text": f.text, "source": f.source, "evidence": f.evidence} for f in pkg.allowed_facts],
            intentions=[f.text for f in pkg.intentions],
            withheld=pkg.withheld,
            hint_level=pkg.hint_level,
            freshness=block["state_freshness"],
        )

    async def watch_saves(self) -> None:
        last = save_mtime(self.world)
        while True:
            await asyncio.sleep(2)
            now = save_mtime(self.world)
            if now != last:
                last = now
                self.seq += 1
                try:
                    self.snapshot = read_snapshot(self.world, self.seq)
                except Exception as error:  # caught mid-write: try again next tick
                    self.emit("adapter_error", error=repr(error))
                    continue
                await self.push_progress()

    async def on_live_state(self, state: dict[str, Any]) -> None:
        """Stage 2: the Fabric mod posts this about every half second."""
        if state.get("save_id") and state["save_id"] != self.snapshot.save_id:
            self.emit("save_mismatch", mod=state["save_id"], controller=self.snapshot.save_id)
            return  # never mix memories across saves (proposal section 11)
        was = (self.summoned(), self.blocked_reason())
        self.live, self.live_at = state, time.time()
        live_block = {
            k: state.get(k)
            for k in ("dimension", "biome", "x", "y", "z", "health", "food", "time_of_day", "weather",
                      "riding_torrent", "torrent_nearby", "in_combat", "looking_at", "held_item")
            if state.get(k) is not None
        }
        if self.session and not self.session.ended:
            await self.session.context.update(live_block, block="live", ttl=LIVE_TTL_S)
        if (self.summoned(), self.blocked_reason()) != was:
            await self.apply_availability()
        self.emit("live", **live_block)

    # ── spoiler-safe speech ───────────────────────────────────────────

    async def safe_reply(self, nur: NurClient, character: Any, heard: str) -> None:
        """Draft as text, check it against locked topics, then speak only what passed."""
        if self.blocked_reason():
            return
        started = time.monotonic()
        pkg = self.context_package()
        system = (
            character.instructions_text()
            + "\n\nWhat you know right now (JSON):\n"
            + json.dumps({"progress": pkg.progress_block(), "live": self.live if time.time() - self.live_at < LIVE_TTL_S else None})
            + "\n\nReply with only the words Torrent says out loud."
        )
        messages = [{"role": "system", "content": system}]
        for who, text in self.history[-12:]:
            messages.append({"role": "user" if who == "player" else "assistant", "content": text})
        draft = (await nur.chat(messages, json_output=False, temperature=0.6, max_tokens=160)).strip()
        hits = check_reply(draft, pkg.forbidden_terms)
        attempts = 1
        if hits:
            messages[0]["content"] += "\nDo not mention: " + ", ".join(pkg.withheld) + ". Nudge without naming them."
            draft = (await nur.chat(messages, json_output=False, temperature=0.4, max_tokens=160)).strip()
            hits, attempts = check_reply(draft, pkg.forbidden_terms), 2
        line = SAFE_FALLBACK if hits or not draft else draft
        self.emit("safe_check", draft=draft, blocked_terms=hits, attempts=attempts,
                  spoken=line == draft, check_ms=round((time.monotonic() - started) * 1000))
        self.history.append(("torrent", line))
        await self.session._send(wire.force_message(line))  # verbatim, interruptible

    # ── the session ───────────────────────────────────────────────────

    async def run(self) -> None:
        """Keep Torrent available: if the connection is lost (Wi-Fi drop, laptop sleep), wait for
        the network and start a new session. Memory is per save, so he picks up where he was."""
        async with NurClient() as nur:
            attempt = 0
            while True:
                reason = await self._one_session(nur)
                self.session = None
                if reason not in ("connection_lost", "error", "timeout", "idle_timeout"):
                    return
                attempt += 1
                self.restarts = attempt
                self.emit("restarting", reason=reason, attempt=attempt)
                print(f"[torrent] session ended ({reason}); reconnecting when the network is back...", flush=True)
                await self._wait_for_network()
                self.session_id = uuid.uuid4().hex[:12]

    async def _wait_for_network(self) -> None:
        import socket

        loop = asyncio.get_running_loop()
        while True:
            try:
                await loop.getaddrinfo("api.eesi.ai", 443)
                return
            except (socket.gaierror, OSError):
                await asyncio.sleep(3)

    async def _one_session(self, nur: NurClient) -> str:
        # A fresh audio device each session picks up the current default (e.g. AirPods connected mid-game).
        self.audio = nur.audio.local(echo=self.echo)  # type: ignore[arg-type]
        torrent = make_torrent(
            nur,
            store=self.store,
            languages=self.languages,
            voice=self.voice,
            memory_dir=DATA_DIR / "memory",
            safe_mode=self.safe_mode,
            turn_taking=self.turn_taking,
        )
        trace = DATA_DIR / "traces" / f"{self.session_id}.jsonl"
        trace.parent.mkdir(parents=True, exist_ok=True)
        ended: dict[str, str] = {"reason": "closed"}
        away = self.store.away_seconds()
        welcome_back = (
            not self.restarts
            and self.store.has_history
            and away is not None
            and away >= self.return_after_s
        )
        session = torrent.connect(
            self.snapshot.save_id,  # memories are per save + player (proposal section 5)
            player_name="rider",
            audio=self.audio,
            trace=str(trace),
            # No second "hello" after a network drop; a returning rider gets a welcome-back recap instead.
            greeting=False if (self.restarts or welcome_back) else None,
        )
        try:
            async with session:
                self.session = session
                self.store.count_session()
                self.has_history = True
                session.on("session.ended", lambda e: ended.update(reason=str(getattr(e, "reason", "") or "closed")))
                await self.apply_availability()
                await self.push_progress(force=True)
                self._wire_events(nur, torrent, session)
                if welcome_back and away is not None:
                    self.emit("welcome_back", away_s=round(away))
                    pkg = self.context_package()
                    await session.cue(return_cue(away, pkg.recap, [f.text for f in pkg.intentions]))
                watcher = asyncio.create_task(self.watch_saves())
                try:
                    await session.run()
                finally:
                    watcher.cancel()
                    self.store.touch()
        except Exception as error:  # could not connect at all (e.g. no network yet)
            self.emit("error", detail=repr(error))
            return "connection_lost"
        finally:
            try:
                self.audio.close()
            except Exception:
                pass
        return ended["reason"]

    def _wire_events(self, nur: NurClient, torrent: Any, session: Any) -> None:
        @session.on("transcript.final")
        def heard(event: Any) -> None:
            self.turn += 1
            self.history.append(("player", event.text))
            self.emit("heard", text=event.text)
            if self.safe_mode:
                asyncio.ensure_future(self.safe_reply(nur, torrent, event.text))

        @session.on("response.completed")
        def said(event: Any) -> None:
            if event.text and not self.safe_mode:
                self.history.append(("torrent", event.text))
            self.emit("said", text=event.text, latency_s=event.latency)

        @session.on("speech.interrupted")
        def cut(_event: Any) -> None:
            self.emit("interrupted")  # memory treats it as interrupted, not as heard in full

        @session.on("tool.completed")
        def tool_done(event: Any) -> None:
            self.emit("tool", name=event.name, output=str(event.output))

        @session.on("tool.failed")
        def tool_failed(event: Any) -> None:
            self.emit("tool_failed", name=event.name, error=str(getattr(event, "error", "")))

        @session.on("memory.retrieved")
        def recalled(event: Any) -> None:
            self.emit("memory", records=[getattr(r, "text", str(r)) for r in event.records])

        for kind in ("reconnecting", "reconnected", "error"):
            session.on(kind, lambda event, k=kind: self.emit(k, detail=str(getattr(event, "reason", "") or getattr(event, "message", ""))))
