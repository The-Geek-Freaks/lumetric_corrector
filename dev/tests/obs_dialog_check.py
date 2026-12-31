"""Dialog behaviour of Lumetric Corrector inside a real OBS Studio.

obs_live_check.py covers rendering; this check drives the properties the way the
Filters dialog does (rig_helper.lua builds them, picks list entries and presses
buttons), because that is where OBS calls back into the script.

    docker build -t obs-rig dev/rig
    docker run --rm -e RIG_SCRIPTS=lumetric_corrector.lua -v "$PWD":/work obs-rig dev/tests/obs_dialog_check.py
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "rig"))
from obsrig import Checks, Rig, close  # noqa: E402

KIND = "lumetric_corrector_filter"
SCENE, SRC, FLT = "Lumetric Dialog Test (temp)", "Lumetric Dialog Color", "Lumetric Dialog Filter"
BASE = (204, 102, 51)


def near(value, want) -> bool:
    return value is not None and abs(value - want) < 1e-9


def main() -> int:
    t = Checks()
    rig = Rig()
    print(rig.version())
    t.check("filter kind registered", KIND in rig.filter_kinds())

    rig.scene(SCENE)
    try:
        rig.color_source(SCENE, SRC, BASE)
        rig.add_filter(SRC, FLT, KIND, {})

        rig.helper("props", SRC, FLT)
        s = rig.settings(SRC, FLT)
        t.check("opening the dialog applies no preset", "contrast" not in s and "preset_applied" not in s, sorted(s))

        rig.helper("pick", SRC, FLT, "preset_select", "s", "teal_orange")
        s = rig.settings(SRC, FLT)
        t.check("preset applied on selection", near(s.get("contrast"), 0.2) and near(s.get("sh_r"), 0.25), (s.get("contrast"), s.get("sh_r")))
        graded = rig.screenshot(SRC).getpixel((32, 18))
        t.check("preset is rendered", not close(graded, BASE, 3), graded)

        rig.set(SRC, FLT, contrast=0.55)
        rig.helper("props", SRC, FLT)
        rig.helper("props", SRC, FLT)
        t.check("reopening the dialog keeps changed sliders", near(rig.settings(SRC, FLT).get("contrast"), 0.55),
                rig.settings(SRC, FLT).get("contrast"))

        rig.helper("click", SRC, FLT, "apply_preset_button")
        t.check("'apply preset again' restores the preset", near(rig.settings(SRC, FLT).get("contrast"), 0.2),
                rig.settings(SRC, FLT).get("contrast"))

        rig.helper("pick", SRC, FLT, "preset_select", "s", "bw")
        s = rig.settings(SRC, FLT)
        t.check("next preset replaces the look", near(s.get("saturation"), -1.0) and near(s.get("sh_r"), 0.0), (s.get("saturation"), s.get("sh_r")))
        grey = rig.screenshot(SRC).getpixel((32, 18))
        t.check("black and white preset is rendered", abs(grey[0] - grey[1]) <= 2 and abs(grey[1] - grey[2]) <= 2, grey)

        rig.helper("click", SRC, FLT, "reset_button")
        s = rig.settings(SRC, FLT)
        t.check("reset restores defaults", near(s.get("saturation"), 0.0) and s.get("preset_select") == "", (s.get("saturation"), s.get("preset_select")))
        rig.helper("props", SRC, FLT)
        t.check("reset image is the source again", close(rig.screenshot(SRC).getpixel((32, 18)), BASE, 2))

        # a scene saved by 3.0.0: preset selected, slider changed afterwards, no "preset_applied"
        rig.remove_filter(SRC, FLT)
        rig.add_filter(SRC, FLT, KIND, {"preset_select": "teal_orange", "contrast": 0.55})
        rig.helper("props", SRC, FLT)
        t.check("a scene saved by 3.0.0 keeps its changed sliders", near(rig.settings(SRC, FLT).get("contrast"), 0.55),
                rig.settings(SRC, FLT).get("contrast"))
    finally:
        rig.cleanup()

    log = rig.log_text()
    if log is not None:
        bad = [ln for ln in log.splitlines() if "[Lumetric]" in ln and ("error" in ln.lower() or "warn" in ln.lower())]
        bad += [ln for ln in log.splitlines() if "device_draw" in ln or "Error compiling shader" in ln]
        t.check("no Lumetric errors in the OBS log", not bad, bad[:3])
    return t.summary()


if __name__ == "__main__":
    sys.exit(main())
