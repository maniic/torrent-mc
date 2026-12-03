"""Offline tests: no API key, no microphone. `pytest -q`"""

import time
from pathlib import Path

import pytest

from torrent.fixtures import make_fixtures
from torrent.knowledge import build_context, check_reply
from torrent.save_files import read_snapshot
from torrent.store import SaveStore


@pytest.fixture(scope="module")
def worlds(tmp_path_factory):
    return {w.name: w for w in make_fixtures(tmp_path_factory.mktemp("worlds"))}


def test_reads_real_format_save(worlds):
    snap = read_snapshot(worlds["returning-rider"])
    assert snap.world_name == "Returning Rider"
    assert snap.game_version == "1.21.1"
    assert snap.player_uuid and snap.save_id.endswith(snap.player_uuid)
    assert "minecraft:story/enter_the_nether" in snap.advancements_done
    assert not any("recipes" in a for a in snap.advancements_done)
    assert snap.dimension == "overworld" and snap.position
    assert snap.stats["custom:horse_one_cm"] == 412_000
    assert all(v == "ok" for v in snap.validity.values())


def test_save_ids_differ_between_worlds(worlds):
    a = read_snapshot(worlds["returning-rider"]).save_id
    b = read_snapshot(worlds["fresh-start"]).save_id
    assert a != b  # memories never cross saves


def test_recap_is_most_recent_first(worlds):
    pkg = build_context(read_snapshot(worlds["returning-rider"]), [], {}, has_history=True)
    assert pkg.recap[0] == "you went through a portal into the Nether"


def test_spoilers_lock_and_unlock(worlds):
    rider = build_context(read_snapshot(worlds["returning-rider"]), [], {}, has_history=True)
    fresh = build_context(read_snapshot(worlds["fresh-start"]), [], {}, has_history=False)
    assert "Which depth has the most diamonds" in fresh.withheld
    assert "Which depth has the most diamonds" not in rider.withheld  # they found diamonds
    assert "fortress" in rider.forbidden_terms
    assert check_reply("Try the Nether fortress for blaze rods.", rider.forbidden_terms) == ["blaze", "fortress"]
    assert check_reply("The Nether is big. Keep exploring.", rider.forbidden_terms) == []


def test_withheld_topics_never_reach_the_context(worlds):
    pkg = build_context(read_snapshot(worlds["fresh-start"]), [], {}, has_history=False)
    sent = str(pkg.progress_block()).lower()
    for term in pkg.forbidden_terms:
        assert term not in sent


def test_hint_levels(worlds):
    snap = read_snapshot(worlds["fresh-start"])
    recap = build_context(snap, [], {}, has_history=False, hint_level="recap")
    clear = build_context(snap, [], {}, has_history=False, hint_level="clear")
    assert not any("hint you may give" in f.text for f in recap.allowed_facts)
    assert any("Make a wooden pickaxe" in f.text for f in clear.allowed_facts)


def test_intentions_are_kept_apart_from_progress(tmp_path, worlds):
    store = SaveStore("w:1", root=tmp_path)
    store.add_intention("build a base by the village")
    pkg = build_context(read_snapshot(worlds["fresh-start"]), store.intentions(), {}, has_history=False)
    block = pkg.progress_block()
    assert block["player_said_they_intended"] == ["build a base by the village"]
    assert not any("village" in f for f in block["verified_progress"])
    assert store.clear_intention("village") == ["build a base by the village"]
    assert store.intentions() == []


def test_no_history_flag(tmp_path):
    store = SaveStore("w:2", root=tmp_path)
    assert not store.has_history
    store.count_session()
    assert SaveStore("w:2", root=tmp_path).has_history


def test_missing_files_are_unknown_not_false(tmp_path):
    world = tmp_path / "broken"
    world.mkdir()
    (world / "level.dat").write_bytes(b"not nbt")
    snap = read_snapshot(world)
    assert snap.validity["level"].startswith("missing")
    assert snap.position is None and snap.riding_torrent is None


def test_last_seen_and_away(tmp_path):
    store = SaveStore("w:3", root=tmp_path)
    assert store.away_seconds() is None
    store.count_session()
    away = SaveStore("w:3", root=tmp_path).away_seconds()
    assert away is not None and away < 5


def test_return_cue_wording():
    from torrent.knowledge import describe_gap, return_cue

    assert describe_gap(20 * 60) == "about 20 minutes"
    assert describe_gap(5 * 3600) == "about 5 hours"
    assert describe_gap(3 * 86400) == "about 3 days"
    assert "not done yet: build a base" in return_cue(3 * 86400, ["you found diamonds"], ["build a base"])


def test_reconnect_loop_restarts_until_clean_close(tmp_path, monkeypatch, worlds):
    import asyncio

    import torrent.controller as ct

    monkeypatch.setattr(ct, "DATA_DIR", tmp_path)
    monkeypatch.setattr("torrent.store.DATA_DIR", tmp_path)
    monkeypatch.setenv("EESI_API_KEY", "sk-eesi-test")
    c = ct.TorrentController(worlds["fresh-start"], languages=["en"], voice="Atlas", safe_mode=False,
                             hands_free=False, summoned=True, echo="auto", log_content=False, port=0)
    reasons = iter(["connection_lost", "connection_lost", "closed"])
    seen = []

    async def one(_nur):
        seen.append(c.restarts)
        return next(reasons)

    async def no_wait():
        return None

    c._one_session, c._wait_for_network = one, no_wait
    asyncio.run(c.run())
    assert seen == [0, 1, 2]
