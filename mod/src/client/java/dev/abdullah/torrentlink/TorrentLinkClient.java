package dev.abdullah.torrentlink;

import com.mojang.blaze3d.platform.InputConstants;
import net.fabricmc.api.ClientModInitializer;
import net.fabricmc.fabric.api.client.event.lifecycle.v1.ClientTickEvents;
import net.fabricmc.fabric.api.client.keymapping.v1.KeyMappingHelper;
import net.minecraft.client.KeyMapping;
import net.minecraft.client.Minecraft;
import net.minecraft.client.multiplayer.ClientLevel;
import net.minecraft.client.player.LocalPlayer;
import net.minecraft.network.chat.Component;
import net.minecraft.resources.Identifier;
import net.minecraft.world.entity.Entity;
import net.minecraft.world.entity.animal.equine.AbstractHorse;
import net.minecraft.world.entity.monster.Monster;
import net.minecraft.world.level.storage.LevelResource;
import net.minecraft.world.phys.AABB;
import net.minecraft.world.phys.BlockHitResult;
import net.minecraft.world.phys.HitResult;
import org.lwjgl.glfw.GLFW;

import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.nio.file.Path;
import java.time.Duration;
import java.util.LinkedHashMap;
import java.util.Map;
import java.util.concurrent.atomic.AtomicBoolean;

/**
 * Stage 2, the live adapter: reports what the game can observe to the Torrent
 * controller on 127.0.0.1:8765, and turns three keys into its controls.
 * Read only: it never changes the world, the save or the player.
 *
 * Torrent is any horse, donkey, mule or camel named "Torrent" with a name tag.
 * Minecraft 26.2, Mojang names (26.x is unobfuscated).
 */
public class TorrentLinkClient implements ClientModInitializer {
    private static final String BASE = "http://127.0.0.1:8765";
    private static final HttpClient HTTP = HttpClient.newBuilder().connectTimeout(Duration.ofMillis(300)).build();
    private static final AtomicBoolean reachable = new AtomicBoolean(true);

    private KeyMapping talk, hands, mute;
    private boolean talking = false;
    private int ticks = 0;
    private long lastHurtTick = -1000;
    private boolean warnedOffline = false;

    @Override
    public void onInitializeClient() {
        KeyMapping.Category category = KeyMapping.Category.register(Identifier.fromNamespaceAndPath("torrentlink", "torrent"));
        talk = KeyMappingHelper.registerKeyMapping(new KeyMapping("key.torrentlink.talk", InputConstants.Type.KEYSYM, GLFW.GLFW_KEY_V, category));
        hands = KeyMappingHelper.registerKeyMapping(new KeyMapping("key.torrentlink.hands_free", InputConstants.Type.KEYSYM, GLFW.GLFW_KEY_K, category));
        mute = KeyMappingHelper.registerKeyMapping(new KeyMapping("key.torrentlink.mute", InputConstants.Type.KEYSYM, GLFW.GLFW_KEY_J, category));
        ClientTickEvents.END_CLIENT_TICK.register(this::tick);
    }

    private void tick(Minecraft client) {
        LocalPlayer player = client.player;
        ClientLevel level = client.level;
        if (player == null || level == null) return;

        boolean held = talk.isDown();
        if (held != talking) {
            talking = held;
            post("/mod/input", "{\"action\":\"" + (held ? "ptt_down" : "ptt_up") + "\"}");
        }
        while (hands.consumeClick()) post("/mod/input", "{\"action\":\"hands_free\"}");
        while (mute.consumeClick()) post("/mod/input", "{\"action\":\"mute\"}");

        if (player.hurtTime > 0) lastHurtTick = level.getGameTime();
        if (++ticks % 10 != 0) return; // state twice a second

        Map<String, Object> s = new LinkedHashMap<>();
        s.put("save_id", saveId(client, player));
        s.put("dimension", level.dimension().identifier().getPath());
        level.getBiome(player.blockPosition()).unwrapKey().ifPresent(k -> s.put("biome", k.identifier().getPath()));
        s.put("x", Math.round(player.getX()));
        s.put("y", Math.round(player.getY()));
        s.put("z", Math.round(player.getZ()));
        s.put("health", Math.round(player.getHealth()));
        s.put("food", player.getFoodData().getFoodLevel());
        long day = level.getOverworldClockTime() % 24000;
        s.put("time_of_day", day < 12000 ? "day" : day < 13800 ? "dusk" : day < 22200 ? "night" : "dawn");
        s.put("weather", level.isThundering() ? "thunder" : level.isRaining() ? "rain" : "clear");

        Entity vehicle = player.getVehicle();
        s.put("riding_torrent", vehicle instanceof AbstractHorse h && isTorrent(h));
        AABB around = player.getBoundingBox().inflate(12);
        s.put("torrent_nearby", !level.getEntitiesOfClass(AbstractHorse.class, around, this::isTorrent).isEmpty());
        boolean targeted = !level.getEntitiesOfClass(Monster.class, around, m -> m.getTarget() == player).isEmpty();
        s.put("in_combat", targeted || level.getGameTime() - lastHurtTick < 100);
        s.put("paused", client.isPaused());
        s.put("held_item", player.getMainHandItem().getHoverName().getString());
        HitResult hit = client.hitResult;
        if (hit != null && hit.getType() == HitResult.Type.BLOCK) {
            s.put("looking_at", level.getBlockState(((BlockHitResult) hit).getBlockPos()).getBlock().getName().getString());
        }
        post("/mod/state", json(s));

        if (!reachable.get() && !warnedOffline) {
            player.sendOverlayMessage(Component.literal("Torrent is unavailable (controller not running)"));
            warnedOffline = true;
        } else if (reachable.get()) {
            warnedOffline = false;
        }
    }

    private boolean isTorrent(AbstractHorse horse) {
        Component name = horse.getCustomName();
        return name != null && name.getString().trim().equalsIgnoreCase("torrent");
    }

    /** Same id the save-file adapter builds: world folder name + player uuid. */
    private static String saveId(Minecraft client, LocalPlayer player) {
        String world = "multiplayer";
        if (client.getSingleplayerServer() != null) {
            Path root = client.getSingleplayerServer().getWorldPath(LevelResource.ROOT).toAbsolutePath().normalize();
            world = root.getFileName().toString();
        }
        return world + ":" + player.getStringUUID();
    }

    private static void post(String path, String body) {
        HttpRequest request = HttpRequest.newBuilder(URI.create(BASE + path))
                .timeout(Duration.ofMillis(500))
                .header("Content-Type", "application/json")
                .POST(HttpRequest.BodyPublishers.ofString(body))
                .build();
        HTTP.sendAsync(request, HttpResponse.BodyHandlers.discarding())
                .whenComplete((r, e) -> reachable.set(e == null));
    }

    private static String json(Map<String, Object> map) {
        StringBuilder b = new StringBuilder("{");
        for (Map.Entry<String, Object> e : map.entrySet()) {
            if (b.length() > 1) b.append(',');
            b.append('"').append(e.getKey()).append("\":");
            Object v = e.getValue();
            if (v instanceof String str) {
                b.append('"').append(str.replace("\\", "\\\\").replace("\"", "\\\"")).append('"');
            } else {
                b.append(v);
            }
        }
        return b.append('}').toString();
    }
}
