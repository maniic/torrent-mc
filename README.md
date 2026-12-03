# Torrent: a voice companion for Minecraft, built on EESI

Torrent is your horse, and you can talk to him. Ride back into a world after a week away, hold **V**, and ask
*"where did we leave off?"*. He answers out loud from what the game actually recorded: your advancements, where you
last were, how far you've ridden together, and plans you told him about (always labelled as plans, never as done).
Ask what to do next and you get one hint, without spoilers. Talk over him and he stops. Switch to Arabic and he follows.

https://github.com/user-attachments/assets/1773facb-d087-414f-93a9-2c1dd8ceeed8

*Real EESI sessions with a scripted rider voice (1:35, sound on): a recap from the save file, a plan remembered across
sessions, a spoiler refused, a welcome-back recap three days later, an interruption, and a question in Arabic.
Also at [`docs/torrent-demo.mp4`](docs/torrent-demo.mp4).*

Voice runs on [EESI](https://eesi.ai)'s Nur model through the [EESI Python SDK](https://github.com/eesi-ai/eesi-sdk-python).
This is an early prototype for testing, not a finished mod.

## What you need

- **A Mac** (Apple Silicon or Intel). The Python side should also run on Windows and Linux with the manual steps below, but only macOS has been tested.
- **Minecraft Java Edition 26.2** with **Fabric Loader 0.19.3 or newer** and **Fabric API** (the Modrinth App or the Fabric installer both work).
- **Python 3.10 or newer** (from [python.org](https://www.python.org/downloads/) or Homebrew).
- **An EESI API key** from the EESI console (platform.eesi.ai > API keys). Everyone uses their own key.
- **Headphones** are recommended, and needed for hands-free mode.

## Setup (about 5 minutes)

### 1. Get the code

```bash
git clone https://github.com/maniic/torrent-mc.git
cd torrent-mc
```

### 2. Install and add your key

Double-click **`setup.command`** in Finder (or run `./setup.command`). It creates a Python environment, installs everything,
runs the offline tests, and creates a `.env` file. Put your key in `.env`:

```
EESI_API_KEY=sk-eesi-...
```

Then run `setup.command` again. It should say **"EESI key works"**. `.env` is git-ignored: never commit it.

> If macOS blocks the file ("cannot be opened"), right-click it > Open, or run `chmod +x *.command` in Terminal.

### 3. Install the mod

1. In the Modrinth App (or your launcher), use a **Fabric 26.2** profile that has **Fabric API**.
2. Copy **`dist/torrentlink-0.1.0.jar`** into that profile's `mods` folder
   (Modrinth App: the profile's ⋯ menu > Open folder > `mods`).
3. Launch the game once to check it loads. If you see "Incompatible mods found", update Fabric Loader to 0.19.3 or newer.

To build the jar yourself instead: `cd mod && ./gradlew build` (needs Java 25). The jar appears in `mod/build/libs/`.

### 4. Make a world and name your horse

1. Create a world (Creative is fine for a test).
2. Find or spawn a horse, tame it, and name it **Torrent** with a name tag (rename the tag in an anvil).
3. Press **Esc** once so the game saves.

### 5. Start Torrent

Double-click **`play.command`**. It picks your most recently played world, and opens a debug overlay in your browser
(`http://127.0.0.1:8765`). Leave that Terminal window open while you play: closing it stops Torrent.

The first time, macOS asks to let **Terminal** use the **microphone**. Click Allow.

## Playing

| Key (in game) | What it does |
|---|---|
| hold **V** | Talk to Torrent. Pressing V while he's talking stops him. |
| **K** | Hands-free on/off: talk without holding a key (use headphones) |
| **J** | Mute Torrent / unmute |

- He only talks while you're **riding him or within 12 blocks** of him, and he goes quiet in combat.
- If the mod can't reach Torrent, you'll see "Torrent is unavailable" above your hotbar: start `play.command`.

**Coming back after a while:** if you've been away 15 minutes or more (change it with `--return-after <minutes>`),
Torrent greets you with a short recap of where you left off and any plan you told him, without you asking.

**Things to try**
- *"Where did we leave off?"*
- *"What should I do next?"* Then *"give me a clearer hint"* or *"just a nudge"*.
- *"I'm going to build a base by the river."* Quit, come back later, and ask about it.
- Talk over him in the middle of a sentence.
- Ask something in Arabic, then switch back to English.

**The overlay** shows what he heard and said, how fast each reply was, the facts he's allowed to use (and where each came from),
your recorded plans, and the spoiler topics he's holding back.

## Options

Put any of these in a file named `.play-flags` in the project folder (one line), or run `python -m torrent play "<world>" <flags>`:

| Flag | Effect |
|---|---|
| `--hands-free --headphones` | Start with the mic open, and turn off the speaker echo guard for the most natural interruptions |
| `--safe` | Spoiler-safe mode: every reply is written as text, checked against locked topics, then spoken. Slower. |
| `--languages en` | English only (default is English and Arabic, following the player) |
| `--turn-taking app` | More reliable tools, about 0.2 s slower replies |

To pick a specific world, write its folder path into a file named `.world`.

## Privacy

- Your voice goes to EESI while the mic is open (hold V, or hands-free mode).
- Torrent's memory and your plans stay on your computer in `~/.torrent-mc/`. Logs keep message lengths, not words, unless you pass `--log-content`.
- To forget a world: `python -m torrent memory "<world>" --erase` (with the environment activated: `source .venv/bin/activate`).

## Troubleshooting

| Problem | Fix |
|---|---|
| "CERTIFICATE_VERIFY_FAILED" | Use `play.command` (it sets this up), or run "Install Certificates.command" in your Python folder in Applications. |
| He goes quiet and the overlay says "connection lost" | Your internet dropped. Torrent starts a new session by himself once the network is back (no second greeting); his memory of the world carries over. |
| No sound, or he can't hear you after plugging in headphones | Connect headphones before starting `play.command`. Changing audio devices mid-session isn't handled yet. |
| "Torrent not summoned" in the overlay | Ride your horse named Torrent, or stand within 12 blocks of him. |
| Hotkeys outside the game don't work | Grant Terminal **Input Monitoring** in System Settings > Privacy & Security. The in-game keys don't need this. |

## Manual setup (Windows, Linux, or without the .command files)

```bash
python3 -m venv .venv && source .venv/bin/activate     # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
cp .env.example .env                                    # then put your key in .env
export EESI_API_KEY=sk-eesi-...                         # Windows PowerShell: $env:EESI_API_KEY="sk-eesi-..."
python -m torrent worlds                                # list worlds it can find
python -m torrent play "<world name or folder path>"
```

If it can't find your worlds, set `TORRENT_SAVES` to the folder that contains your world folders.

## How it works

```
Minecraft save files ─┐                     ┌─ progress block (verified facts, plans, one hint) ─┐
  (read only)         ├─> controller ──────>│                                                    ├─> EESI Nur session ─> your headphones
TorrentLink mod, 2/s ─┘   who's talking,    └─ live block (position, biome, combat), 3 s expiry ─┘          │
  (position, riding,      push-to-talk,                                                                     └─> overlay + local log
   combat, keys)          spoiler locks
```

- **Save files** (`torrent/save_files.py`): world, last position, advancements and stats. Supports both the 1.21 layout and the 26.x layout (`players/`).
- **The mod** (`mod/`): sends what the game can observe twice a second to `127.0.0.1:8765`, plus the V/K/J keys. It never changes the world or your save.
- **Spoilers** (`torrent/knowledge.py`): fortresses, strongholds, the dragon, ancient debris, End cities and diamond depth each unlock only with the advancement that proves you found them. Locked topics are never sent to EESI.
- **Memory**: per world and player, so two worlds never share memories.

## Recording the demo

The demo video is made from real EESI sessions, with no microphone, game or person needed:

```bash
python demo/record_demo.py                                   # two scripted sessions -> demo/out/
python demo/render/render.py demo/out docs/torrent-demo.mp4  # needs ffmpeg + Playwright (Chromium)
```

A scripted rider (EESI text to speech) talks to Torrent in real time in a test world. The recorder keeps both voices
and every event; the renderer draws the conversation like Torrent's overlay and shortens long silences.

## For developers

```bash
pytest -q                           # offline tests, no key needed
python -m torrent fixtures ./fixtures   # two test worlds: with and without history
python evals/run_evals.py           # 6 scripted conversations against live EESI + latency report
```

## Known limitations

- After an internet drop, anything said in the conversation that was cut off may not be remembered: the SDK learns at the end of a session, and that step needs the network.
- Changing audio devices mid-session can break audio.
- `--safe` uses an internal SDK call for word-for-word speech, and turns Torrent's tools off.
- `torrent/sdk_patches.py` works around an EESI SDK 0.4 bug where memory extraction could crash and nothing was learned.
- Like any language model, Torrent can occasionally phrase things loosely. Verified progress, plans and spoiler locks are kept apart in what he's given, and `--safe` checks every reply before it's spoken.
