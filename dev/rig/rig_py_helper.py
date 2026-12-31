"""Test helper for Python scripts, loaded next to the script under test (never
shipped to users). OBS runs all Python scripts in one interpreter, so this
helper can evaluate an expression inside the script under test from within OBS,
which is how its buttons and settings are exercised without a mouse.

Command line (file pycmd.txt):  <id> TAB <module> TAB <expression>
Answer line (file pyresp.txt):  <id> TAB ok|err TAB repr of the result
"""
import os
import sys

import obspython as obs

DIR = os.environ.get("OBS_RIG_DIR", "/tmp/obs-rig")
CMD, RESP = os.path.join(DIR, "pycmd.txt"), os.path.join(DIR, "pyresp.txt")


def poll():
    if not os.path.exists(CMD):
        return
    try:
        with open(CMD, encoding="utf-8") as fh:
            parts = fh.readline().rstrip("\r\n").split("\t")
        os.remove(CMD)
    except OSError:
        return  # the check is still writing the file (Windows locks it); try again on the next tick
    ident = parts[0] if parts else "?"
    try:
        module = sys.modules[parts[1]]
        result, status = repr(eval(parts[2], vars(module))), "ok"  # noqa: S307 - test rig only
    except Exception as exc:  # noqa: BLE001 - report every failure to the check
        result, status = "%s: %s" % (type(exc).__name__, exc), "err"
    with open(RESP + ".tmp", "w", encoding="utf-8") as fh:
        fh.write("\t".join([ident, status, result.replace("\t", " ").replace("\n", " ")]) + "\n")
    os.replace(RESP + ".tmp", RESP)


def script_description():
    return "OBS script test helper for Python scripts (development only)."


def script_load(settings):
    obs.timer_add(poll, 50)


def script_unload():
    obs.timer_remove(poll)
