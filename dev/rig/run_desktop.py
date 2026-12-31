"""Run a live check against OBS Studio on Windows (Direct3D 11) or macOS.

    python dev/rig/run_desktop.py --obs C:\\path\\to\\obs-portable --scripts script.lua dev/tests/obs_live_check.py
    python dev/rig/run_desktop.py --obs /Volumes/OBS/OBS.app --overwrite-config --scripts script.lua dev/tests/obs_live_check.py

Windows: the OBS folder must be a portable copy (the zip from the OBS releases,
unpacked, with an empty file `portable_mode.txt` in it). Its `config` folder is
rebuilt on every run; an installed OBS and its settings are never touched.

macOS: OBS has no portable mode there, so the run replaces the OBS settings of
the current user. It refuses to do that unless the settings folder was made by
an earlier run or `--overwrite-config` is given. Meant for CI machines.

The websocket uses port 4460, so a running OBS on the default port is left alone.
"""
import argparse
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
LOG_WORDS = ("[lua", "[python", "script", "shader", "effect", "error", "warning", "device_", "obs studio", "loaded scenes",
             "d3d11", "opengl", "metal", "adapter")


def write(path: str, text: str) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)


def port_open(port: int) -> bool:
    with socket.socket() as s:
        s.settimeout(0.5)
        return s.connect_ex(("127.0.0.1", port)) == 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--obs", required=True, help="Windows: folder of the portable OBS copy; macOS: path of OBS.app")
    ap.add_argument("--scripts", default="", help="scripts to load, separated by ';'")
    ap.add_argument("--script-settings", default=os.environ.get("RIG_SCRIPT_SETTINGS") or "{}",
                    help='JSON object {"script.py": {settings}}; default: environment variable RIG_SCRIPT_SETTINGS')
    ap.add_argument("--port", type=int, default=4460)
    ap.add_argument("--locale", default="en-US")
    ap.add_argument("--overwrite-config", action="store_true", help="macOS: replace the OBS settings of this user")
    ap.add_argument("check", nargs=argparse.REMAINDER)
    args = ap.parse_args()
    if not args.check:
        ap.error("no check script given")

    obs_root = os.path.abspath(args.obs)
    mac = sys.platform == "darwin"
    if mac:
        exe = os.path.join(obs_root, "Contents", "MacOS", "OBS")
        cfg = os.path.expanduser("~/Library/Application Support/obs-studio")
        marker = os.path.join(cfg, ".made-by-obs-rig")
        if not os.path.isfile(exe):
            sys.exit("not an OBS.app: " + obs_root)
        if os.path.isdir(cfg) and not os.path.exists(marker) and not args.overwrite_config:
            sys.exit("refusing to replace existing OBS settings (" + cfg + "); pass --overwrite-config on a CI machine")
    else:
        exe = os.path.join(obs_root, "bin", "64bit", "obs64.exe")
        cfg = os.path.join(obs_root, "config", "obs-studio")
        marker = None
        if not os.path.isfile(exe) or not os.path.isfile(os.path.join(obs_root, "portable_mode.txt")):
            sys.exit("not a portable OBS copy (obs64.exe or portable_mode.txt missing): " + obs_root)
    if port_open(args.port):
        sys.exit(f"port {args.port} is in use")
    shutil.rmtree(cfg, ignore_errors=True)
    if marker:
        write(marker, "settings folder made by dev/rig/run_desktop.py\n")
    rig_dir = tempfile.mkdtemp(prefix="obs-rig-")

    under_test = [s for s in args.scripts.split(";") if s]
    given = json.loads(args.script_settings)
    scripts = [(os.path.join(HERE, "rig_helper.lua"), {})]
    if any(s.endswith(".py") for s in under_test):
        scripts.append((os.path.join(HERE, "rig_py_helper.py"), {}))
    scripts += [(os.path.abspath(s), given.get(s, {})) for s in under_test]
    missing = [p for p, _ in scripts if not os.path.isfile(p)]
    if missing:
        sys.exit("script not found: " + ", ".join(missing))

    ini = (f"[General]\nFirstRun=true\nConfirmOnExit=false\nEnableAutoUpdates=false\nLanguage={args.locale}\n"
           "MacOSPermissionsDialogLastShown=99\n\n"
           "[Basic]\nProfile=Rig\nProfileDir=Rig\nSceneCollection=Rig\nSceneCollectionFile=Rig\n\n"
           "[BasicWindow]\nSysTrayEnabled=false\n\n"
           f"[Python]\nPath64bit={sys.base_prefix.replace(os.sep, '/')}\n")
    write(os.path.join(cfg, "global.ini"), ini)
    write(os.path.join(cfg, "user.ini"), ini)
    write(os.path.join(cfg, "basic", "profiles", "Rig", "basic.ini"),
          "[General]\nName=Rig\n\n[Video]\nBaseCX=640\nBaseCY=360\nOutputCX=640\nOutputCY=360\nFPSType=0\nFPSCommon=30\n\n[Output]\nMode=Simple\n")
    write(os.path.join(cfg, "plugin_config", "obs-websocket", "config.json"), json.dumps({
        "alerts_enabled": False, "auth_required": False, "first_load": False,
        "server_enabled": True, "server_password": "", "server_port": args.port}))
    write(os.path.join(cfg, "basic", "scenes", "Rig.json"), json.dumps({
        "name": "Rig", "current_scene": "Scene", "current_program_scene": "Scene", "scene_order": [{"name": "Scene"}],
        "sources": [{"id": "scene", "versioned_id": "scene", "name": "Scene", "settings": {"id_counter": 0, "items": []}}],
        "modules": {"scripts-tool": [{"path": p.replace(os.sep, "/"), "settings": s} for p, s in scripts]}}))

    env = dict(os.environ, OBS_RIG_DIR=rig_dir, OBS_LOG_DIR=os.path.join(cfg, "logs"),
               OBS_RIG_PORT=str(args.port), PYTHONDONTWRITEBYTECODE="1")
    obs = subprocess.Popen([exe, *([] if mac else ["--portable"]), "--collection", "Rig", "--profile", "Rig",
                            "--disable-shutdown-check", "--disable-updater", "--disable-missing-files-check"],
                           cwd=os.path.dirname(exe), env=env)
    status = 3
    try:
        deadline = time.time() + 90
        while time.time() < deadline and obs.poll() is None and not port_open(args.port):
            time.sleep(0.5)
        if obs.poll() is None and port_open(args.port):
            status = subprocess.call([sys.executable, "-B", *args.check], env=env)
        else:
            print("RIG: OBS did not open the websocket port", file=sys.stderr)
        if obs.poll() is not None:
            print(f"RIG: OBS is not running any more (exit code {obs.returncode})", file=sys.stderr)
            status = status or 4
    finally:
        print("---- OBS log (script, shader and error lines) ----")
        log_dir = os.path.join(cfg, "logs")
        logs = sorted((os.path.join(log_dir, n) for n in os.listdir(log_dir)), key=os.path.getmtime) if os.path.isdir(log_dir) else []
        if logs:
            with open(logs[-1], encoding="utf-8", errors="replace") as fh:
                lines = [ln.rstrip() for ln in fh if any(w in ln.lower() for w in LOG_WORDS)]
            print("\n".join(lines[:80]))
        else:
            print("(no log file)")
        if obs.poll() is None:
            if mac:
                obs.kill()
            else:
                subprocess.call(["taskkill", "/PID", str(obs.pid), "/T", "/F"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        shutil.rmtree(rig_dir, ignore_errors=True)
    return status


if __name__ == "__main__":
    sys.exit(main())
