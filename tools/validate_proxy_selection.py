"""Prove safe native/proxy vertex routing for supported player meshes.

Run with ``python tools/validate_proxy_selection.py``; no GPU or files required.
This independently models the installed 26.3 ModelPart.Cube UV layout (including
the reversed second cap) and SkinLayers 1.11.4's one-texel rectangles. Both
mirrored and unmirrored corner orders are checked. SkinLayers removes physical
corners before assigning these same four UVs, so the proof also covers those
trimmed triangles without relying on their positions or animation pose.

The chosen base proxy is the head's left side and every other part's front. Every
Normal primitive remains entirely native. Any additional selected vertices
belong only to that same Voxel part's original caps or consumed outer layer,
which the fragment shader discards before intersection. Arbitrary custom UV
layouts, including point/line UVs, are outside this discrete mesh-format proof.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
import json
from pathlib import Path


PARTS = ("head", "body", "right_arm", "right_leg", "left_arm", "left_leg")
FACES = ("front", "back", "right", "left", "top", "bottom")
PROXY_FACES = ("left", "front", "front", "front", "front", "front")
BASE_ORIGINS = ((0, 0), (16, 16), (40, 16), (0, 16), (32, 48), (16, 48))
OUTER_ORIGINS = ((32, 0), (16, 32), (40, 32), (0, 32), (48, 48), (0, 48))


def rectangles(origin, size):
    u, v = origin
    w, h, d = size
    return ((u+d, v+d, u+d+w, v+d+h),
            (u+2*d+w, v+d, u+2*d+2*w, v+d+h),
            (u, v+d, u+d, v+d+h),
            (u+d+w, v+d, u+2*d+w, v+d+h),
            (u+d, v, u+d+w, v+d),
            (u+d+w, v, u+d+2*w, v+d))


def vertices(rect, *, mirrored=False, reversed_v=False):
    u0, v0, u1, v1 = rect
    if reversed_v:
        v0, v1 = v1, v0
    result = ((u1, v0), (u0, v0), (u0, v1), (u1, v1))
    return result[::-1] if mirrored else result


@dataclass(frozen=True)
class Primitive:
    part: int
    outer: bool
    face: int
    mirrored: bool
    uv: tuple[tuple[int, int], ...]
    pixel: bool = False

    @property
    def keys(self):
        return tuple((corner, *uv) for corner, uv in enumerate(self.uv))

    @property
    def label(self):
        return (PARTS[self.part], "outer" if self.outer else "base",
                FACES[self.face], "mirrored" if self.mirrored else "unmirrored",
                "pixel" if self.pixel else "canonical")


def mesh_primitives(slim=False):
    for part in range(6):
        size = ((8, 8, 8) if part == 0 else (8, 12, 4) if part == 1 else
                (3 if slim and part in (2, 4) else 4, 12, 4))
        for outer, origins in ((False, BASE_ORIGINS), (True, OUTER_ORIGINS)):
            for face, rect in enumerate(rectangles(origins[part], size)):
                for mirrored in (False, True):
                    yield Primitive(part, outer, face, mirrored,
                                    vertices(rect, mirrored=mirrored, reversed_v=face == 5))
                if outer:
                    u0, v0, u1, v1 = rect
                    for v in range(v0, v1):
                        for u in range(u0, u1):
                            for mirrored in (False, True):
                                yield Primitive(part, True, face, mirrored,
                                                vertices((u, v, u+1, v+1), mirrored=mirrored), True)


def proxy_keys(primitives, faces=PROXY_FACES):
    result = {}
    for primitive in primitives:
        if primitive.outer or primitive.pixel or FACES[primitive.face] != faces[primitive.part]:
            continue
        for key in primitive.keys:
            if key in result:
                assert result[key] == primitive.part, (key, result[key], primitive.label)
            result[key] = primitive.part
    return result


def equivalence_component(primitives, seeds):
    """All primitives forced to share a decision by identical input keys."""
    owners = defaultdict(set)
    for index, primitive in enumerate(primitives):
        for key in primitive.keys:
            owners[key].add(index)
    component, pending = set(seeds), list(seeds)
    for index in pending:
        for key in primitives[index].keys:
            for other in owners[key] - component:
                component.add(other)
                pending.append(other)
    return component


def validate(slim):
    primitives = tuple(mesh_primitives(slim))
    lookup = proxy_keys(primitives)
    assert len(lookup) == 48, "Six faces, two V orientations, four independent keys each."
    checked = 0
    for voxel_mask in range(64):
        for primitive in primitives:
            edited = bool(voxel_mask & (1 << primitive.part))
            selected = not primitive.outer and not primitive.pixel and FACES[primitive.face] == PROXY_FACES[primitive.part]
            decisions = tuple(owner if (owner := lookup.get(key, -1)) >= 0 and
                              voxel_mask & (1 << owner) else -1 for key in primitive.keys)
            if selected and edited:
                assert decisions == (primitive.part,) * 4, (slim, voxel_mask, primitive.label, decisions)
            elif not edited:
                assert decisions == (-1,) * 4, (slim, voxel_mask, primitive.label, decisions)
            else:
                # Native or partly expanded original faces of an edited part
                # are discarded in either branch before tracing geometry.
                assert all(owner in (-1, primitive.part) for owner in decisions), (
                    slim, voxel_mask, primitive.label, decisions)
            checked += 1
    # Head-front aliases cross into Normal legs. The chosen face's aliases
    # and every other chosen face's aliases must stay within that edited part.
    discarded_aliases = [primitive for primitive in primitives
                        if (primitive.outer or primitive.pixel or FACES[primitive.face] != PROXY_FACES[primitive.part])
                        and any(key in lookup for key in primitive.keys)]
    assert discarded_aliases and all(lookup[key] == primitive.part
                                    for primitive in discarded_aliases for key in primitive.keys if key in lookup)
    records=json.loads((Path(__file__).resolve().parents[1]/'research/fresh-moves-map.json').read_text())['records']
    expression_keys=[tuple((i,*uv) for i,uv in enumerate(vertices(rect,mirrored=mirror)))
                     for record in records if record['file']==('player_slim.jem' if slim else 'player.jem')
                     for rect in record['uv'].values() for mirror in (False,True)]
    assert all(key not in lookup for primitive in expression_keys for key in primitive), 'Expression UV was selected'
    back_lookup=proxy_keys(primitives,('back',)+('front',)*5)
    assert any(key in back_lookup for primitive in expression_keys for key in primitive), 'Missing head-back regression witness'
    # Regression witness: allowing both V orientations of the old front faces
    # aliases Normal leg-cap vertices through the head front. Some other front
    # aliases hit caps/overlays too, but remain safely within that edited part.
    old_lookup = proxy_keys(primitives, ("front",) * 6)
    old_aliases = [primitive for primitive in primitives
                   if (primitive.outer or primitive.pixel or FACES[primitive.face] != "front") and
                   any(key in old_lookup for key in primitive.keys)]
    assert old_aliases and any(primitive.pixel for primitive in old_aliases)
    witnesses = (
        # A head-front lower corner also belongs to the leg's reversed cap.
        ((2, 8, 16), 0, ("right_leg", "base", "bottom", "unmirrored", "canonical")),
        # Accepting the mirrored torso-front order catches its ordinary cap.
        ((0, 28, 20), 1, ("body", "base", "top", "mirrored", "canonical")),
        # It also catches a real one-texel rectangle on the jacket's top.
        ((0, 28, 32), 1, ("body", "outer", "top", "unmirrored", "pixel")),
    )
    for key, selected_part, other_label in witnesses:
        assert old_lookup[key] == selected_part
        assert any(primitive.label == other_label and key in primitive.keys for primitive in old_aliases), (
            slim, key, other_label)
    return {"slim": slim, "primitives": len(primitives), "metadata_masks": 64,
            "primitive_decisions_checked": checked, "selector_keys": len(lookup),
            "fresh_moves_expression_faces":len(expression_keys),
            "discarded_same_part_alias_primitives": len(discarded_aliases),
            "old_front_alias_primitives": len(old_aliases),
            "passed": True}


def main():
    results = [validate(False), validate(True)]
    print(json.dumps({"passed": True, "proxy_faces": dict(zip(PARTS, PROXY_FACES)),
                      "cases": results}, indent=2))


if __name__ == "__main__":
    main()
