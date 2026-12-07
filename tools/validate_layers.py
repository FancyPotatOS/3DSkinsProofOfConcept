"""Render independent hollow skin layers and partial-UV overlays on the GPU.

The optional record at (57,16) is (baseMask*4, outerMask*4,212,255).
Tests exercise actual fragment output/depth, including an opaque normal outer
layer on a body part while another part uses voxel operations. The UV adapter
below changes only test mesh attributes in memory; production code is untouched.
"""
from __future__ import annotations

import inspect
import json
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

import validate_shaders as gpu


PARTS = ("head", "body", "right_arm", "right_leg", "left_arm", "left_leg")
BASE = (40, 220, 70, 255)
OUTER = (220, 35, 170, 255)


def rectangles(origin, size):
    u, v = origin
    w, h, d = size
    return ((u+d,v+d,u+d+w,v+d+h), (u+2*d+w,v+d,u+2*d+2*w,v+d+h),
            (u,v+d,u+d,v+d+h), (u+d+w,v+d,u+2*d+w,v+d+h),
            (u+d,v,u+d+w,v+d), (u+d+w,v,u+d+2*w,v+d))


def fixture(slim=False):
    image = Image.new("RGBA", (64,64))
    for base, outer, size in (((0,0),(32,0),(8,8,8)),
                              ((16,16),(16,32),(8,12,4)),
                              ((40,16),(40,32),(3 if slim else 4,12,4)),
                              ((0,16),(0,32),(4,12,4)),
                              ((32,48),(48,48),(3 if slim else 4,12,4)),
                              ((16,48),(0,48),(4,12,4))):
        for rect in rectangles(base,size):
            image.paste(BASE, rect)
        for rect in rectangles(outer,size):
            image.paste(OUTER, rect)
    return image


def configure(image, *, slim=False, base_mask=0, outer_mask=0, voxel_mask=0,
              extension=True, legacy=False):
    image = image.copy()
    union = base_mask | outer_mask
    flags = (16 if slim else 0) | (1 if union else 0) | (2 if voxel_mask else 0)
    if not legacy:
        flags |= 32
    image.putpixel((1,0), (52,68,flags*4,255))
    image.putpixel((56,16), (union*4,voxel_mask*4,208,255))
    image.putpixel((57,16), (base_mask*4,outer_mask*4,212,255) if extension else (0,0,0,0))
    return image


def renderer_with_uv_shape(shape):
    """Give outer quads a one-texel, line, or point UV, like custom layer meshes."""
    if shape == "full":
        return gpu.render_head
    source = inspect.getsource(gpu.render_head)
    needle = "            u1, v1, u2, v2 = net_rect(face_index, outer_origin if layer else texture_origin)"
    assert source.count(needle) == 1, "The test mesh adapter must match one UV assignment."
    offsets = {"pixel": (1.,2.,2.,3.), "line": (1.5,2.1,1.5,2.9),
               "point": (1.5,2.5,1.5,2.5)}[shape]
    replacement = needle + f'''
            if layer == 1:
                # Every physical face samples one pixel of the outer front.
                # This deliberately is not a complete canonical player UV face.
                su, sv = outer_origin[0]+d, outer_origin[1]+d
                u1, v1, u2, v2 = su+{offsets[0]}, sv+{offsets[1]}, su+{offsets[2]}, sv+{offsets[3]}
'''
    namespace = dict(gpu.__dict__)
    exec(compile(source.replace(needle,replacement), f"<layer-test-{shape}>", "exec"), namespace)
    return namespace["render_head"]


def difference(actual, reference):
    a, b = actual.info["depth_array"], reference.info["depth_array"]
    covered_a, covered_b = a<1, b<1
    both = covered_a & covered_b
    depth_error = float(np.max(np.abs(a[both]-b[both]))) if np.any(both) else 0.
    coverage_error = int(np.count_nonzero(covered_a != covered_b))
    color_error = int(np.count_nonzero(np.any(np.asarray(actual) != np.asarray(reference),axis=2)))
    return {"coverage_difference_pixels":coverage_error, "maximum_shared_depth_error":depth_error,
            "rgba_difference_pixels":color_error,
            "passed":bool(np.any(covered_a) and coverage_error<=8 and depth_error<2e-5 and color_error<=24)}


def main():
    output = gpu.ROOT/"tests/output/layers"
    output.mkdir(parents=True, exist_ok=True)
    context = gpu.Context()
    cases = []
    previews = []
    try:
        # Each mask channel must affect its own layer only. Reference uses the
        # long-established global hollow mode, with just that component drawn.
        for slim in (False,True):
            source = fixture(slim)
            for part in PARTS:
                render_part = part+"_slim" if slim and part.endswith("_arm") else part
                bit = 1 << PARTS.index(part)
                for outer in (False,True):
                    flags = dict(outer=False) if not outer else dict(only_outer=True)
                    kwargs = {"part":render_part,"mirror":part.startswith("left_"), **flags}
                    selected = configure(source,slim=slim,base_mask=0 if outer else bit,
                                         outer_mask=bit if outer else 0)
                    reference = configure(source,slim=slim,base_mask=63,outer_mask=63,
                                          extension=False,legacy=True)
                    actual = gpu.render_head(context,selected,output/"selected.png",**kwargs)
                    expected = gpu.render_head(context,reference,output/"reference.png",**kwargs)
                    row = {"kind":"selected-layer-hollow","part":part,"slim":slim,
                           "layer":"outer" if outer else "base", **difference(actual,expected)}
                    cases.append(row)
                    # The unselected component must retain its normal surface.
                    other_kwargs = {"part":render_part,"mirror":part.startswith("left_"),
                                    **(dict(outer=False) if outer else dict(only_outer=True))}
                    normal = configure(source,slim=slim)
                    other = gpu.render_head(context,selected,output/"other-layer.png",**other_kwargs)
                    normal = gpu.render_head(context,normal,output/"normal.png",**other_kwargs)
                    cases.append({"kind":"other-layer-normal","part":part,"slim":slim,
                                  "layer":"base" if outer else "outer", **difference(other,normal)})

        source = fixture()
        # With no optional record, the old per-part selector still hollows both
        # layers exactly as before; invalid optional records also fall back.
        explicit_both = configure(source,base_mask=2,outer_mask=2)
        for extension in ("missing","invalid-alpha","invalid-signature"):
            image = configure(source,base_mask=2,outer_mask=2,extension=False)
            if extension == "invalid-alpha":
                image.putpixel((57,16),(0,8,212,0))
            elif extension == "invalid-signature":
                image.putpixel((57,16),(0,8,211,255))
            for view in ((0,0,1.3),(.9,.65,1.3),(-.9,.65,-1.3)):
                actual = gpu.render_head(context,image,output/"legacy-both.png",part="body",view=view)
                reference = gpu.render_head(context,explicit_both,output/"explicit-both.png",part="body",view=view)
                cases.append({"kind":"legacy-both-fallback","extension":extension,"view":view,
                              **difference(actual,reference)})

        # A voxel flag on the head must not erase an ordinary torso's jacket.
        with_other_voxel = configure(source,voxel_mask=1)
        for rect in rectangles((32,0),(8,8,8)):
            with_other_voxel.paste((0,0,0,0),rect)
        normal = configure(source)
        actual = gpu.render_head(context,with_other_voxel,output/"normal-jacket-other-voxel.png",part="body")
        reference = gpu.render_head(context,normal,output/"normal-jacket.png",part="body")
        row = {"kind":"normal-jacket-survives-other-voxel",**difference(actual,reference)}
        center = np.asarray(actual)[context.height//2,context.width//2,:3]
        row["center_rgb"] = center.tolist()
        row["passed"] &= bool(center[0]>150 and center[1]<100)
        cases.append(row)
        previews.append(("Normal jacket; head voxel",actual))

        # A hollow jacket around an opaque base makes a colored silhouette ring
        # while the opaque center retains the base color and native base depth.
        ring_skin = configure(source,outer_mask=2)
        base_only = configure(source)
        ring = gpu.render_head(context,ring_skin,output/"hollow-jacket-outline.png",part="body",view=(0,0,1.3))
        base = gpu.render_head(context,base_only,output/"base-only.png",part="body",view=(0,0,1.3),outer=False)
        rgba = np.asarray(ring)
        red = (rgba[:,:,0]>150)&(rgba[:,:,1]<100)
        base_coverage = base.info["depth_array"]<1
        center = rgba[context.height//2,context.width//2,:3]
        ring_count = int(np.count_nonzero(red & ~base_coverage))
        overlap = int(np.count_nonzero(red & base_coverage))
        cases.append({"kind":"hollow-outer-outline-around-normal-base", "center_rgb":center.tolist(),
                      "ring_pixels_outside_base":ring_count,"outer_pixels_over_opaque_base":overlap,
                      "passed":bool(center[1]>150 and center[0]<100 and ring_count>50 and overlap<=4)})
        previews.append(("Normal base; hollow jacket",ring))

        # Skin Layers 3D uses one source pixel per voxel polygon, rather than
        # complete player-face UV rectangles. Line/point UVs are extra robustness
        # cases; rendering must follow the real geometry instead of UV area.
        for shape in ("pixel","line","point"):
            render = renderer_with_uv_shape(shape)
            for hollow in (False,True):
                chosen = configure(source,outer_mask=2 if hollow else 0,
                                   voxel_mask=0 if hollow else 1)
                reference = configure(source,base_mask=63 if hollow else 0,
                                      outer_mask=63 if hollow else 0,extension=False,legacy=True)
                # The reference has the same partial UVs and outer geometry;
                # legacy hollow selects both layers, but only outer is drawn.
                actual = render(context,chosen,output/f"{shape}-{hollow}-actual.png",part="body",only_outer=True)
                expected = render(context,reference,output/f"{shape}-{hollow}-reference.png",part="body",only_outer=True)
                cases.append({"kind":"partial-overlay-uv","uv_shape":shape,"hollow":hollow,
                              **difference(actual,expected)})
                previews.append((f"{shape.title()} UV; {'hollow' if hollow else 'normal'}",actual))
    finally:
        context.close()

    report = {"renderer":context.renderer,"tested":len(cases),
              "passed":sum(bool(case["passed"]) for case in cases),
              "failures":[case for case in cases if not case["passed"]],"cases":cases}
    (output/"validation.json").write_text(json.dumps(report,indent=2)+"\n")
    sheet = Image.new("RGB",(context.width*4,(context.height+26)*2),"#10171e")
    draw = ImageDraw.Draw(sheet)
    for index,(label,image) in enumerate(previews):
        x,y = index%4*context.width,index//4*(context.height+26)
        sheet.paste(image.convert("RGB"),(x,y))
        draw.text((x+7,y+context.height+5),label,fill="white")
    sheet.save(output/"layer-previews.png")
    print(json.dumps({key:value for key,value in report.items() if key!="cases"},indent=2))
    return bool(report["failures"])


if __name__ == "__main__":
    raise SystemExit(main())
