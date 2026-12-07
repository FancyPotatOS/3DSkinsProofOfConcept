"""Build a local 3D Skins adapter for a supplied Complementary Reimagined ZIP."""

from __future__ import annotations

import argparse
from copy import copy
import hashlib
import json
from pathlib import Path
import tempfile
from zipfile import ZIP_DEFLATED, BadZipFile, ZipFile, ZipInfo

if __package__:
    from .outer_fit import outer_fit_glsl, read_outer_padding
else:
    from outer_fit import outer_fit_glsl, read_outer_padding


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_SOURCE = ROOT.parent.parent / "shaderpacks/ComplementaryReimagined_r5.9.3.zip"
DEFAULT_OUTPUT = ROOT / "dist/3D-Skins-Iris-Reimagined-r5.9.3.zip"
FITTED_OUTPUT = ROOT / "dist/3D-Skins-Iris-Reimagined-r5.9.3-Layer-Fit.zip"
PREFIX = "shaders/lib/3dskins"
INCLUDE = '#include "/lib/3dskins/adapter.glsl"'
PROGRAMS = ("gbuffers_entities", "gbuffers_hand")
ENTRY_POINTS = (
    "gbuffers_entities", "gbuffers_entities_glowing", "gbuffers_entities_translucent", "gbuffers_hand"
)
WORLDS = ("world-1", "world0", "world1")


def replace_once(text: str, before: str, after: str, path: str) -> str:
    if text.count(before) != 1:
        raise ValueError(f"Unexpected {path} source layout near {before.splitlines()[0]}")
    return text.replace(before, after, 1)


def patch_program(text: str, path: str) -> str:
    fragment, marker, vertex = text.partition("#ifdef VERTEX_SHADER\n")
    if not marker:
        raise ValueError(f"Missing vertex section in {path}")
    up = "vec3(0.0, 1.0, 0.0)" if path.endswith("gbuffers_hand.glsl") else "upVec"

    fragment = replace_once(fragment, "in vec2 texCoord;", "in vec2 skinIrisSourceUV;\nvec2 texCoord;", path)
    fragment = replace_once(
        fragment,
        "void main() {\n    vec4 color = texture2D(tex, texCoord);",
        f"""{INCLUDE}

void main() {{
    texCoord = skinIrisSourceUV;
    if (!skinIrisFragment()) discard;
    vec4 color = skinIrisColor();
    texCoord = skinUV;
    bool skinIrisRemapped = skinUsesProxy || any(notEqual(texCoord, skinIrisSourceUV));
    if (skinIrisRemapped && color.a <= 0.001) discard;
    if (skinUsesProxy) {{
        NdotU = dot(skinIrisNormal, {up});
        NdotUmax0 = max(NdotU, 0.0);
    }}""",
        path,
    )
    fragment = replace_once(
        fragment, "vec3 viewPos = ScreenToView(screenPos);",
        "vec3 viewPos = skinUsesProxy ? skinHitView : ScreenToView(screenPos);", path,
    )
    fragment = replace_once(
        fragment, "vec3 normalM = normal,",
        "vec3 normalM = skinUsesProxy ? skinIrisNormal : normal,", path,
    )
    fragment = replace_once(
        fragment, "if (!noGeneratedNormals) GenerateNormals(normalM, colorP);",
        "if (!noGeneratedNormals && !skinIrisRemapped && !skinVeseApplied) GenerateNormals(normalM, colorP);", path,
    )
    fragment = replace_once(
        fragment, "                GetCustomMaterials(",
        "                if (!skinIrisRemapped && !skinVeseApplied) GetCustomMaterials(", path,
    )
    if path.endswith("gbuffers_entities.glsl"):
        fragment = replace_once(
            fragment, "normalM = gl_FrontFacing ? normalM : -normalM;",
            "if (!skinUsesProxy && !gl_FrontFacing) normalM = -normalM;", path,
        )
    fragment = replace_once(
        fragment, "        DoLighting(", "        emission = max(emission, skinVeseGlow);\n        DoLighting(", path,
    )

    vertex = replace_once(vertex, "out vec2 texCoord;", "out vec2 skinIrisSourceUV;\n#define texCoord skinIrisSourceUV", path)
    vertex = replace_once(vertex, "void main() {", f"{INCLUDE}\n\nvoid main() {{", path)
    vertex = replace_once(
        vertex, "\n}\n\n#endif", "\n    skinIrisVertex(texCoord, normal);\n}\n\n#endif", path,
    )
    return fragment + marker + vertex


def normalize_glsl(data: bytes) -> str:
    # Some original ZIP entries use CR-CR-LF. Normalize only patched GLSL.
    return data.decode("utf-8-sig").replace("\r", "")


def patches(archive: ZipFile, outer_padding: tuple[float, ...] | None = None) -> dict[str, bytes]:
    entries = set(archive.namelist())
    if "License.txt" not in entries:
        raise ValueError("The input is missing Complementary's License.txt")
    result = {}
    for program in PROGRAMS:
        path = f"shaders/program/{program}.glsl"
        result[path] = patch_program(normalize_glsl(archive.read(path)), path).encode()
    for world in WORLDS:
        for program in ENTRY_POINTS:
            for extension in ("vsh", "fsh"):
                path = f"shaders/{world}/{program}.{extension}"
                original = normalize_glsl(archive.read(path))
                version = replace_once(
                    original, "#version 130\n",
                    "#version 330 compatibility\n#extension GL_ARB_shader_draw_parameters : enable\n", path,
                )
                result[path] = version.encode()
    result.update(adapter_sources(outer_padding))
    result["3D-Skins-NOTICES.md"] = (ROOT / "THIRD_PARTY_NOTICES.md").read_bytes()
    if any(name.startswith(PREFIX + "/") for name in entries):
        raise ValueError("Build from the original Complementary ZIP, not an adapter ZIP")
    return result


def adapt_geometry(text: str) -> str:
    path = "geometry.glsl"
    first = text.index("#include <skins3d:metadata.glsl>")
    last = text.index("\n\n// Globals read by the integrated VESE evaluator.", first)
    text = text[:first] + text[last + 2:]
    for before, after in (
        ("        localHit = modelHit;", "        localHit = modelHit;\n        skinIrisLocalNormal = normal;"),
        (
            "        skinHitView = p0+u*hit.x+v*hit.y+z*hit.z;",
            "        skinHitView = p0+u*hit.x+v*hit.y+z*hit.z;\n"
            "        skinIrisNormal = u*skinIrisLocalNormal.x+v*skinIrisLocalNormal.y+z*skinIrisLocalNormal.z;",
        ),
        (
            "    } else {\n        if ((partFlags & 3)==1 && part>=0) {",
            "    } else {\n        skinIrisNormal = (partFlags & 3)==1 && part>=0 ? -N : N;\n"
            "        if ((partFlags & 3)==1 && part>=0) {",
        ),
        (
            "    vec4 clip = ProjMat*vec4(skinHitView,1.0);",
            "    vec4 viewHit = vec4(skinHitView,1.0);\n"
            "    vec4 clip = vec4(0.0,0.0,dot(skinIrisDepthRow,viewHit),dot(skinIrisWRow,viewHit));",
        ),
        ("    skinHitPosition = (skinViewInverse*vec4(skinHitView,1.0)).xyz;\n", ""),
    ):
        text = replace_once(text, before, after, path)
    return text


def adapter_sources(outer_padding: tuple[float, ...] | None = None) -> dict[str, bytes]:
    assets = ROOT / "assets/skins3d/shaders/include"
    vese = ROOT / "assets/vese/shaders/include"
    added = {f"{PREFIX}/{path.name}": path.read_bytes() for path in sorted((ROOT / "iris").glob("*.glsl"))}
    for name in ("adapter", "vese_color"):
        if f"{PREFIX}/{name}.glsl" not in added:
            raise ValueError(f"Missing iris/{name}.glsl")
    for name in ("metadata", "proxy"):
        added[f"{PREFIX}/{name}.glsl"] = (assets / f"{name}.glsl").read_bytes()
    added[f"{PREFIX}/outer-fit.glsl"] = (
        outer_fit_glsl(outer_padding) if outer_padding is not None
        else (assets / "outer-fit.glsl").read_bytes()
    )
    added[f"{PREFIX}/geometry.glsl"] = adapt_geometry(normalize_glsl((assets / "geometry.glsl").read_bytes())).encode()
    for name in ("fluid", "waveforms"):
        added[f"{PREFIX}/vese_{name}.glsl"] = (vese / f"{name}.glsl").read_bytes()
    # Complementary's common functions use the same generic HSV helper names.
    hue = normalize_glsl((vese / "hue.glsl").read_bytes())
    hue = hue.replace("rgb2hsv", "skinVeseRgbToHsv").replace("hsv2rgb", "skinVeseHsvToRgb")
    added[f"{PREFIX}/vese_hue.glsl"] = hue.encode()
    portal = normalize_glsl((vese / "portal.glsl").read_bytes())
    added[f"{PREFIX}/vese_portal.glsl"] = replace_once(
        portal, "#include <minecraft:matrix.glsl>\n", "", "portal.glsl",
    ).encode()
    return added


def write_zip(source: Path, output: Path, player_model: Path | None = None) -> dict:
    source, output = source.resolve(), output.resolve()
    if source == output:
        raise ValueError("The source and output must be different ZIP files")
    if player_model and output == player_model.resolve():
        raise ValueError("The output cannot overwrite the player model ZIP")
    if output.suffix.lower() != ".zip":
        raise ValueError("The output filename must end in .zip")
    padding = read_outer_padding(player_model) if player_model else None
    output.parent.mkdir(parents=True, exist_ok=True)
    temp = None
    try:
        with ZipFile(source) as original:
            names = original.namelist()
            if len(names) != len(set(names)):
                raise ValueError("The input ZIP contains duplicate entries")
            changes = patches(original, padding)
            with tempfile.NamedTemporaryFile(dir=output.parent, suffix=".zip", delete=False) as handle:
                temp = Path(handle.name)
            with ZipFile(temp, "w", ZIP_DEFLATED) as archive:
                archive.comment = original.comment
                for entry in original.infolist():
                    data = changes[entry.filename] if entry.filename in changes else original.read(entry)
                    archive.writestr(copy(entry), data)
                for name in sorted(changes.keys() - set(names)):
                    entry = ZipInfo(name)
                    entry.compress_type = ZIP_DEFLATED
                    archive.writestr(entry, changes[name])
            with ZipFile(temp) as archive:
                corrupt = archive.testzip()
                if corrupt:
                    raise BadZipFile(f"Corrupt generated archive entry: {corrupt}")
                if archive.read("License.txt") != original.read("License.txt"):
                    raise ValueError("Generated archive changed the source license")
        temp.replace(output)
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)
    result = {
        "source": str(source),
        "archive": str(output),
        "sha256": hashlib.sha256(output.read_bytes()).hexdigest(),
        "changes": sorted(changes),
    }
    if padding is not None:
        result["outer_padding"] = padding
    source_options = source.with_name(source.name + ".txt")
    if source_options.is_file():
        output_options = output.with_name(output.name + ".txt")
        with tempfile.NamedTemporaryFile(dir=output.parent, suffix=".txt", delete=False) as handle:
            temp_options = Path(handle.name)
        try:
            temp_options.write_bytes(source_options.read_bytes())
            temp_options.replace(output_options)
        finally:
            temp_options.unlink(missing_ok=True)
        result["options"] = str(output_options)
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=DEFAULT_SOURCE)
    parser.add_argument("--output", type=Path, help="Destination ZIP path")
    parser.add_argument("--player-model", type=Path, help="Read outer-layer padding from an EMF player ZIP")
    args = parser.parse_args()
    try:
        output = args.output or (FITTED_OUTPUT if args.player_model else DEFAULT_OUTPUT)
        result = write_zip(args.source, output, args.player_model)
    except (BadZipFile, OSError, KeyError, ValueError) as error:
        parser.exit(1, f"Could not build 3D Skins Iris: {error}\n")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
