#!/bin/bash
# Build TorrentLink; on failure, dump the real 26.2 class signatures the code needs so the names can be fixed.
cd "$(dirname "$0")"
export JAVA_HOME=$(/usr/libexec/java_home -v 25 2>/dev/null || /usr/libexec/java_home)
echo "== JAVA_HOME $JAVA_HOME"
./gradlew build --no-daemon -q 2>&1 | grep -v "^Note:" | head -120
if ls build/libs/torrentlink-*.jar >/dev/null 2>&1 && [ ! -f build/libs/.failed ]; then echo "== BUILD OK"; ls -la build/libs; exit 0; fi
