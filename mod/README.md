# TorrentLink: the Stage 2 Fabric mod (Minecraft 26.2)

Client-side, read-only. Twice a second it tells the Torrent controller (127.0.0.1:8765) what the game can observe,
and turns three keys into Torrent's controls. Based on FabricMC's fabric-example-mod, branch 26.2 (Mojang names, Java 25).

Build: `./build-and-report.sh` (or `./gradlew build`). The jar lands in `build/libs/`; put it in your Modrinth profile's
`mods` folder next to Fabric API.

| Key | What it does |
|---|---|
| hold **V** | talk to Torrent (he stops talking the moment you press it) |
| **K** | hands-free on/off |
| **J** | mute Torrent / unmute |

Name a horse **Torrent** with a name tag. He counts as summoned while you ride him or he is within 12 blocks,
and stays quiet while you are in combat (a hostile mob targeting you, or damage in the last 5 seconds).

`POST /mod/state` sends: save_id (world folder:player uuid), dimension, biome, x, y, z, health, food, time_of_day,
weather, riding_torrent, torrent_nearby, in_combat, screen_open, paused, held_item, looking_at.
If save_id doesn't match the world the controller reads, live state is ignored, so memories never mix across saves.
