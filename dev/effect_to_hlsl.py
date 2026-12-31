"""Compile the effect embedded in an OBS Lua script with the Direct3D compiler.

libobs turns its .effect dialect into plain HLSL before handing it to Direct3D 11.
This does the same translation and runs fxc (Windows SDK) on the result, so the
shader can be checked for Direct3D without starting OBS:

    python dev/effect_to_hlsl.py script.lua          # effect inside  name = [[ ... ]]
    python dev/effect_to_hlsl.py shader.effect

The entry points are read from the technique block. Exit code 0 means the vertex
and the pixel shader compiled as vs_4_0 / ps_4_0.
"""
import glob
import os
import re
import subprocess
import sys
import tempfile


def find_fxc() -> str:
    candidates = sorted(glob.glob(r"C:\Program Files (x86)\Windows Kits\10\bin\*\x64\fxc.exe"))
    if not candidates:
        raise SystemExit("fxc.exe not found (Windows SDK required)")
    return candidates[-1]


def extract_from_lua(lua_src: str) -> str:
    for match in re.finditer(r"=\s*\[\[(.*?)\]\]", lua_src, re.S):
        if "technique" in match.group(1) and "ViewProj" in match.group(1):
            return match.group(1)
    raise SystemExit("no embedded effect (a [[ ... ]] block with a technique) found")


def entry_points(effect: str) -> tuple[str, str]:
    vs = re.search(r"vertex_shader\s*=\s*(\w+)\s*\(", effect)
    ps = re.search(r"pixel_shader\s*=\s*(\w+)\s*\(", effect)
    if not vs or not ps:
        raise SystemExit("technique block without vertex_shader / pixel_shader")
    return vs.group(1), ps.group(1)


def translate(effect: str) -> str:
    src = effect
    # samplers: OBS declares sampler_state blocks; plain HLSL wants SamplerState
    src = re.sub(r"sampler_state\s+(\w+)\s*\{[^}]*\}\s*;?", r"SamplerState \1;", src)
    src = re.sub(r"\btexture2d\b", "Texture2D", src)
    src = re.sub(r"\btexture3d\b", "Texture3D", src)
    # semantics used by libobs
    src = re.sub(r":\s*TARGET\b", ": SV_Target", src)
    src = re.sub(r":\s*POSITION\b", ": SV_Position", src)
    # drop technique blocks
    src = re.sub(r"technique\s+\w+\s*\{.*?\}\s*\}", "", src, flags=re.S)
    return src


def compile_stage(fxc: str, hlsl_path: str, profile: str, entry: str) -> bool:
    proc = subprocess.run(
        [fxc, "/nologo", "/T", profile, "/E", entry, "/Fo", os.devnull, hlsl_path],
        capture_output=True, text=True,
    )
    ok = proc.returncode == 0
    print(f"[{profile} {entry}] {'OK' if ok else 'FAILED'}")
    for stream in (proc.stdout, proc.stderr):
        text = "\n".join(ln for ln in stream.splitlines() if "compilation object save succeeded" not in ln).strip()
        if text:
            print(text)
    return ok


def main() -> int:
    if len(sys.argv) != 2:
        print(__doc__)
        return 2
    path = sys.argv[1]
    with open(path, encoding="utf-8") as fh:
        text = fh.read()
    effect = extract_from_lua(text) if path.lower().endswith(".lua") else text
    vs_entry, ps_entry = entry_points(effect)
    fxc = find_fxc()
    with tempfile.NamedTemporaryFile("w", suffix=".hlsl", delete=False, encoding="utf-8") as tmp:
        tmp.write(translate(effect))
        hlsl_path = tmp.name
    try:
        ok_vs = compile_stage(fxc, hlsl_path, "vs_4_0", vs_entry)
        ok_ps = compile_stage(fxc, hlsl_path, "ps_4_0", ps_entry)
    finally:
        os.unlink(hlsl_path)
    return 0 if (ok_vs and ok_ps) else 1


if __name__ == "__main__":
    sys.exit(main())
