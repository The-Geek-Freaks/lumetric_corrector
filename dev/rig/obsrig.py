"""Helpers for live checks against a running OBS Studio (obs-websocket 5).

A check creates its own temporary scene, renders sources through the real OBS
graphics pipeline and compares screenshots. `Rig.helper()` talks to
rig_helper.lua for the things the websocket cannot do (building properties,
firing modified callbacks, pressing buttons).
"""
import base64
import io
import os
import subprocess
import time

import obsws_python as obsws
from PIL import Image

RIG_DIR = os.environ.get("OBS_RIG_DIR", "/tmp/obs-rig")
RIG_PORT = int(os.environ.get("OBS_RIG_PORT", "4455"))


class Checks:
    def __init__(self) -> None:
        self.results: list[tuple[str, bool, str]] = []

    def check(self, name: str, ok: bool, detail: object = "") -> bool:
        ok = bool(ok)
        self.results.append((name, ok, str(detail)))
        print(("PASS " if ok else "FAIL ") + name + (f"  [{detail}]" if detail != "" else ""), flush=True)
        return ok

    def summary(self) -> int:
        failed = [r for r in self.results if not r[1]]
        print(f"\n{len(self.results) - len(failed)} passed, {len(failed)} failed", flush=True)
        return 1 if failed else 0


def close(a, b, tol: int = 3) -> bool:
    """True if two RGB(A) pixels differ by at most `tol` per colour channel."""
    return all(abs(int(p) - int(q)) <= tol for p, q in zip(a[:3], b[:3]))


def obs_color(r: int, g: int, b: int, a: int = 255) -> int:
    """OBS colour property value (0xAABBGGRR)."""
    return (a << 24) | (b << 16) | (g << 8) | r


class Rig:
    def __init__(self, host: str = "127.0.0.1", port: int = RIG_PORT, password: str = "") -> None:
        last: Exception | None = None
        for _ in range(40):
            try:
                self.cl = obsws.ReqClient(host=host, port=port, password=password, timeout=20)
                break
            except Exception as exc:  # noqa: BLE001 - OBS may still be starting
                last = exc
                time.sleep(0.5)
        else:
            raise RuntimeError(f"cannot connect to obs-websocket: {last}")
        self._seq = 0
        self._scenes: list[str] = []
        self._inputs: list[str] = []

    # -- facts ---------------------------------------------------------------
    def version(self) -> str:
        v = self.cl.get_version()
        return f"OBS {v.obs_version} on {v.platform_description}, obs-websocket {v.obs_web_socket_version}"

    def filter_kinds(self) -> list[str]:
        return list(self.cl.get_source_filter_kind_list().source_filter_kinds)

    # -- scene set-up ----------------------------------------------------------
    def scene(self, name: str) -> str:
        names = [s["sceneName"] for s in self.cl.get_scene_list().scenes]
        if name in names:
            self.cl.remove_scene(name)
            time.sleep(0.3)
        self.cl.create_scene(name)
        self.cl.set_current_program_scene(name)
        self._scenes.append(name)
        return name

    def color_source(self, scene: str, name: str, rgb, width: int = 320, height: int = 180) -> str:
        settings = {"color": obs_color(*rgb), "width": width, "height": height}
        self.cl.create_input(scene, name, "color_source_v3", settings, True)
        self._inputs.append(name)
        time.sleep(0.5)
        return name

    def image_source(self, scene: str, name: str, path: str) -> str:
        self.cl.create_input(scene, name, "image_source", {"file": path, "unload": False}, True)
        self._inputs.append(name)
        time.sleep(0.8)
        return name

    def add_filter(self, source: str, name: str, kind: str, settings: dict | None = None) -> None:
        self.cl.create_source_filter(source, name, kind, settings or {})
        time.sleep(0.8)

    def remove_filter(self, source: str, name: str) -> None:
        self.cl.remove_source_filter(source, name)
        time.sleep(0.3)

    def set(self, source: str, flt: str, wait: float = 0.35, **settings) -> None:
        """Overlay filter settings (like moving a slider) and let frames render."""
        self.cl.set_source_filter_settings(source, flt, settings, True)
        time.sleep(wait)

    def replace(self, source: str, flt: str, settings: dict, wait: float = 0.35) -> None:
        """Replace all filter settings (everything not named falls back to its default)."""
        self.cl.set_source_filter_settings(source, flt, settings, False)
        time.sleep(wait)

    def settings(self, source: str, flt: str) -> dict:
        return dict(self.cl.get_source_filter(source, flt).filter_settings)

    def enabled(self, source: str, flt: str, on: bool) -> None:
        self.cl.set_source_filter_enabled(source, flt, on)
        time.sleep(0.3)

    # -- pixels -----------------------------------------------------------------
    def screenshot(self, source: str, width: int = 64, height: int = 36) -> Image.Image:
        resp = self.cl.get_source_screenshot(source, "png", width, height, -1)
        data = resp.image_data.split(",", 1)[1]
        return Image.open(io.BytesIO(base64.b64decode(data))).convert("RGBA")

    # -- things only code inside OBS can do -------------------------------------
    def helper(self, verb: str, source: str, flt: str = "", *args, timeout: float = 10.0) -> str:
        self._seq += 1
        ident = f"c{self._seq}"
        cmd = os.path.join(RIG_DIR, "cmd.txt")
        resp = os.path.join(RIG_DIR, "resp.txt")
        if os.path.exists(resp):
            os.remove(resp)
        with open(cmd + ".tmp", "w", encoding="utf-8", newline="\n") as fh:
            fh.write("\t".join([ident, verb, source, flt, *[str(a) for a in args]]) + "\n")
        os.replace(cmd + ".tmp", cmd)
        deadline = time.time() + timeout
        while time.time() < deadline:
            if os.path.exists(resp):
                with open(resp, encoding="utf-8") as fh:
                    line = fh.readline().rstrip("\n")
                parts = line.split("\t", 2)
                if parts[0] == ident:
                    os.remove(resp)
                    if len(parts) < 3 or parts[1] != "ok":
                        raise RuntimeError(f"helper {verb} failed: {parts[2] if len(parts) > 2 else line}")
                    time.sleep(0.35)
                    return parts[2]
            time.sleep(0.05)
        raise TimeoutError(f"helper {verb}: no answer (is rig_helper.lua loaded?)")

    def py_eval(self, module: str, expression: str, timeout: float = 10.0) -> str:
        """Evaluate an expression inside a Python script loaded in OBS (via
        rig_py_helper.py) and return the repr of its value."""
        self._seq += 1
        ident = f"p{self._seq}"
        cmd = os.path.join(RIG_DIR, "pycmd.txt")
        resp = os.path.join(RIG_DIR, "pyresp.txt")
        if os.path.exists(resp):
            os.remove(resp)
        with open(cmd + ".tmp", "w", encoding="utf-8", newline="\n") as fh:
            fh.write("\t".join([ident, module, expression]) + "\n")
        os.replace(cmd + ".tmp", cmd)
        deadline = time.time() + timeout
        while time.time() < deadline:
            if os.path.exists(resp):
                with open(resp, encoding="utf-8") as fh:
                    parts = fh.readline().rstrip("\n").split("\t", 2)
                if parts[0] == ident:
                    os.remove(resp)
                    if len(parts) < 3 or parts[1] != "ok":
                        raise RuntimeError(f"{module}: {expression} failed: {parts[-1]}")
                    return parts[2]
            time.sleep(0.05)
        raise TimeoutError(f"{module}: {expression}: no answer (is rig_py_helper.py loaded?)")

    @staticmethod
    def window_titles() -> list[str]:
        """Titles of all windows on screen (used to see projector windows)."""
        if os.name == "nt":
            import ctypes
            from ctypes import wintypes

            titles = []
            user32 = ctypes.windll.user32
            enum_proc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

            def callback(hwnd, _lparam):
                if user32.IsWindowVisible(hwnd):
                    buf = ctypes.create_unicode_buffer(512)
                    user32.GetWindowTextW(hwnd, buf, 512)
                    if buf.value:
                        titles.append(buf.value)
                return True

            user32.EnumWindows(enum_proc(callback), 0)
            return titles
        out = subprocess.run(["xwininfo", "-root", "-tree"], capture_output=True, text=True, timeout=10).stdout
        titles = []
        for line in out.splitlines():
            start = line.find('"')
            end = line.rfind('":')
            if start != -1 and end > start:
                titles.append(line[start + 1:end])
        return titles

    def log_text(self) -> str | None:
        """Text of the newest OBS log, or None if OBS_LOG_DIR is not set."""
        folder = os.environ.get("OBS_LOG_DIR")
        if not folder or not os.path.isdir(folder):
            return None
        logs = sorted((os.path.join(folder, n) for n in os.listdir(folder)), key=os.path.getmtime)
        if not logs:
            return None
        with open(logs[-1], encoding="utf-8", errors="replace") as fh:
            return fh.read()

    # -- tidy up ----------------------------------------------------------------
    def cleanup(self) -> None:
        for name in self._inputs:
            try:
                self.cl.remove_input(name)
            except Exception as exc:  # noqa: BLE001
                print("cleanup: remove_input failed:", exc)
        for name in self._scenes:
            try:
                self.cl.remove_scene(name)
            except Exception as exc:  # noqa: BLE001
                print("cleanup: remove_scene failed:", exc)
        self._inputs, self._scenes = [], []
        time.sleep(0.3)
