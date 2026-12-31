#!/usr/bin/env bash
# Start a throw-away OBS under Xvfb, load the scripts named in RIG_SCRIPTS
# (colon separated, relative to /work), run the check and print what OBS logged.
# RIG_SCRIPT_SETTINGS may hold a JSON object {"script.py": {settings}}.
#
#   entrypoint.sh <check.py> [args...]      run a live check against OBS
#   entrypoint.sh --shell <command...>      run a command without OBS (unit tests)
set -u

if [ "${1:-}" = "--shell" ]; then
    shift
    exec "$@"
fi
if [ $# -lt 1 ]; then
    echo "usage: entrypoint.sh <check.py> [args...]" >&2
    exit 2
fi

CFG="$HOME/.config/obs-studio"
export OBS_RIG_DIR="${OBS_RIG_DIR:-/tmp/obs-rig}"
export OBS_LOG_DIR="$CFG/logs"
rm -rf "$CFG" "$OBS_RIG_DIR"
mkdir -p "$CFG/basic/scenes" "$CFG/basic/profiles/Rig" "$CFG/plugin_config/obs-websocket" "$OBS_RIG_DIR"

for ini in global.ini user.ini; do
    cat > "$CFG/$ini" <<EOF
[General]
FirstRun=true
ConfirmOnExit=false
EnableAutoUpdates=false
Language=${RIG_LOCALE:-en-US}

[Basic]
Profile=Rig
ProfileDir=Rig
SceneCollection=Rig
SceneCollectionFile=Rig

[BasicWindow]
SysTrayEnabled=false
EOF
done

cat > "$CFG/basic/profiles/Rig/basic.ini" <<EOF
[General]
Name=Rig

[Video]
BaseCX=640
BaseCY=360
OutputCX=640
OutputCY=360
FPSType=0
FPSCommon=30

[Output]
Mode=Simple
EOF

cat > "$CFG/plugin_config/obs-websocket/config.json" <<EOF
{"alerts_enabled":false,"auth_required":false,"first_load":false,"server_enabled":true,"server_password":"","server_port":4455}
EOF

# Scene collection: one empty scene, the helper script and the scripts under test.
python3 - "$CFG/basic/scenes/Rig.json" <<'EOF'
import json, os, sys
under_test = [i for i in os.environ.get("RIG_SCRIPTS", "").split(":") if i]
given = json.loads(os.environ.get("RIG_SCRIPT_SETTINGS") or "{}")
scripts, settings = ["/rig/rig_helper.lua"], {}
if any(i.endswith(".py") for i in under_test):
    scripts.append("/rig/rig_py_helper.py")
for item in under_test:
    path = item if os.path.isabs(item) else os.path.join("/work", item)
    scripts.append(path)
    settings[path] = given.get(item, {})
missing = [s for s in scripts if not os.path.exists(s)]
if missing:
    sys.exit("script not found: " + ", ".join(missing))
data = {
    "name": "Rig",
    "current_scene": "Scene",
    "current_program_scene": "Scene",
    "scene_order": [{"name": "Scene"}],
    "sources": [{
        "id": "scene", "versioned_id": "scene", "name": "Scene",
        "settings": {"id_counter": 0, "items": []},
    }],
    "modules": {"scripts-tool": [{"path": s, "settings": settings.get(s, {})} for s in scripts]},
}
with open(sys.argv[1], "w", encoding="utf-8") as fh:
    json.dump(data, fh)
EOF
[ $? -eq 0 ] || exit 2

export DISPLAY=:99 LIBGL_ALWAYS_SOFTWARE=1 QT_QPA_PLATFORM=xcb
export XDG_RUNTIME_DIR=/tmp/xdg-runtime
mkdir -p "$XDG_RUNTIME_DIR" && chmod 700 "$XDG_RUNTIME_DIR"
Xvfb :99 -screen 0 1280x800x24 -nolisten tcp >/tmp/xvfb.log 2>&1 &
XVFB_PID=$!
sleep 1

obs --collection Rig --profile Rig --disable-shutdown-check --disable-updater \
    --disable-missing-files-check >/tmp/obs-stdout.log 2>&1 &
OBS_PID=$!

ready=0
for _ in $(seq 1 120); do
    if ! kill -0 "$OBS_PID" 2>/dev/null; then break; fi
    if python3 -c "import socket,sys; s=socket.socket(); s.settimeout(0.5); sys.exit(0 if s.connect_ex(('127.0.0.1',4455))==0 else 1)"; then
        ready=1; break
    fi
    sleep 0.5
done

status=3
if [ "$ready" = 1 ]; then
    python3 "$@"
    status=$?
else
    echo "RIG: OBS did not open the websocket port" >&2
    tail -n 40 /tmp/obs-stdout.log >&2
fi

if ! kill -0 "$OBS_PID" 2>/dev/null; then
    echo "RIG: OBS is not running any more (crash?). Last output:" >&2
    tail -n 25 /tmp/obs-stdout.log >&2
    [ "$status" = 0 ] && status=4
fi

echo "---- OBS log (script, shader and error lines) ----"
LOG=$(ls -t "$CFG"/logs/*.txt 2>/dev/null | head -n 1)
if [ -n "$LOG" ]; then
    grep -iE "\[(lua|python)|script|shader|effect|error|warning|device_|gs_|obs studio|renderer|Loaded scenes" "$LOG" \
        | grep -vE "pulse|alsa|pipewire|v4l2|vaapi|nvenc|decklink|browser|vst|dbus|portal|xcb_|qt\.|Failed to load 'en-US'" \
        | head -n "${RIG_LOG_LINES:-60}"
else
    echo "(no log file)"
fi

kill "$OBS_PID" 2>/dev/null
for _ in $(seq 1 20); do kill -0 "$OBS_PID" 2>/dev/null || break; sleep 0.25; done
kill -9 "$OBS_PID" 2>/dev/null
kill "$XVFB_PID" 2>/dev/null
exit "$status"
