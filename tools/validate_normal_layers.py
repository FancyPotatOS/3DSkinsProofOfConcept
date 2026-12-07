"""Compare unmodified body/layer meshes with native rasterization on the GPU.

Use --skin PATH for the affected skin. The PNG is read-only. Synthetic outer
pixel boxes reproduce SkinLayers3D's repeated-vertex corner trimming and
one-texel UVs, without changing the installed mod or the shared render harness.
"""
from __future__ import annotations

import argparse
import hashlib
import inspect
import json
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

import validate_shaders as gpu


def outer_rectangles(part):
    origins = {"body":(16,32),"right_arm":(40,32),"right_leg":(0,32),
               "left_arm":(48,48),"left_leg":(0,48)}
    u,v = origins[part]
    w,h,d = (8,12,4) if part == "body" else (4,12,4)
    return ((u+d,v+d,u+d+w,v+d+h),(u+2*d+w,v+d,u+2*d+2*w,v+d+h),
            (u,v+d,u+d,v+d+h),(u+d+w,v+d,u+2*d+w,v+d+h),
            (u+d,v,u+d+w,v+d),(u+d+w,v,u+d+2*w,v+d))


def opaque_outer_pixel(skin,part):
    for x0,y0,x1,y1 in outer_rectangles(part):
        for y in range(y0,y1):
            for x in range(x0,x1):
                if skin.getpixel((x,y))[3] == 255:
                    return x,y
    raise ValueError(f"The test skin has no opaque outer pixel for {part}.")


def mesh_adapter(*, pixel=None, uv_rect=None, trim_corner=None, cycle=0, pixel_geometry=False):
    """Return an in-memory variant of the existing mesh builder, not a shader."""
    if pixel is None and uv_rect is None and trim_corner is None and not cycle and not pixel_geometry:
        return gpu.render_head
    source = inspect.getsource(gpu.render_head)
    uv_assignment = "            u1, v1, u2, v2 = net_rect(face_index, outer_origin if layer else texture_origin)"
    assert source.count(uv_assignment)==1
    if pixel is not None or uv_rect is not None:
        rect=uv_rect if uv_rect is not None else (pixel[0],pixel[1],pixel[0]+1,pixel[1]+1)
        source = source.replace(uv_assignment,uv_assignment+f'''
            if layer == 1:
                u1,v1,u2,v2 = {rect[0]},{rect[1]},{rect[2]},{rect[3]}
''')
    if pixel_geometry:
        needle="        radii = np.array(dimensions, dtype=np.float32) / 32 + dilation"
        assert source.count(needle)==1
        source = source.replace(needle,needle+'''
        if layer == 1:
            radii = np.array((1,1,1),dtype=np.float32)/32
''')
    needle="            indices += [start, start+1, start+2, start, start+2, start+3]"
    assert source.count(needle)==1
    if trim_corner is not None or cycle:
        replacement="""
            if layer == 1:
                original_rows = vertices[start:start+4]
"""
        if trim_corner is not None:
            # SkinLayers CustomizableCube.removeCornerVertex shifts remaining
            # vertices forward, then writes vertex[3]=vertex[2]. Polygon UVs
            # are subsequently remapped to the original four one-texel corners.
            replacement += f"""
                kept = [row for index,row in enumerate(original_rows) if index!={int(trim_corner)}]
                physical_rows = kept+[kept[-1]]
                remapped = []
                for index,row in enumerate(physical_rows):
                    row = list(row)
                    row[2] = original_rows[index][2]
                    remapped.append(tuple(row))
                vertices[start:start+4] = remapped
"""
        elif cycle:
            replacement += f"""
                vertices[start:start+4] = original_rows[{int(cycle)}:]+original_rows[:{int(cycle)}]
"""
        source = source.replace(needle,replacement+"\n"+needle)
    namespace = dict(gpu.__dict__)
    exec(compile(source,"<normal-layer-test-mesh>","exec"),namespace)
    return namespace["render_head"]


def compare(actual,native):
    a,b = actual.info["depth_array"],native.info["depth_array"]
    covered_a,covered_b = a<1,b<1
    both = covered_a & covered_b
    rgba_a,rgba_b = np.asarray(actual),np.asarray(native)
    depth_changed = int(np.count_nonzero(a!=b))
    coverage = int(np.count_nonzero(covered_a != covered_b))
    significant = int(np.count_nonzero((np.abs(a-b)>2.e-5)&both))
    colors = int(np.count_nonzero(np.any(rgba_a!=rgba_b,axis=2)))
    maximum = float(np.max(np.abs(a[both]-b[both]))) if np.any(both) else 0.
    return {"native_covered_pixels":int(np.count_nonzero(covered_b)),
            "coverage_difference_pixels":coverage,
            "changed_depth_pixels":depth_changed,
            "significant_depth_difference_pixels":significant,
            "maximum_shared_depth_error":maximum,
            "rgba_difference_pixels":colors,
            "exact_native":bool(np.array_equal(a,b) and np.array_equal(rgba_a,rgba_b)),
            "passed":bool(np.any(covered_b) and coverage<=8 and significant<=8 and colors<=24)}


def render_case(context,assets,skin,output,case):
    gpu.ASSETS,gpu.SHADERS = assets,assets/"minecraft/shaders"
    if case.get('uv_rect'):
        # Fill only a test copy of the reserved expression data. The source
        # skin need not have a particular Fresh Moves eye variant painted.
        skin=skin.copy()
        rect=case['uv_rect']
        skin.paste((112,176,160,255),(min(rect[0],rect[2]),min(rect[1],rect[3]),
                                      max(rect[0],rect[2]),max(rect[1],rect[3])))
    native_skin = skin.copy()
    native_skin.putpixel((1,0),(52,68,0,255))
    renderer = mesh_adapter(pixel=case.get("pixel"),uv_rect=case.get('uv_rect'),trim_corner=case.get("trim_corner"),
                            cycle=case.get("cycle",0),pixel_geometry=case.get("pixel_geometry",False))
    kwargs = {"part":case["part"],"view":case["view"],
              "mirror":case.get('mirror',case["part"].startswith("left_")),"normal_quantize":True,
              "model_scale":.9375}
    if case.get("only_outer"):
        kwargs["only_outer"] = True
    actual = renderer(context,skin,output/"actual.png",**kwargs)
    native = renderer(context,native_skin,output/"native.png",**kwargs)
    return {**case,**compare(actual,native)},actual,native


def cases_for(skin):
    cases=[]
    for part in ("body","right_arm","left_arm","right_leg","left_leg"):
        for view in ((.9,.65,1.3),(-.9,.65,-1.3),(0,0,1.3)):
            cases.append({"kind":"normal-canonical-mesh","part":part,"view":view})
    for part in ("right_leg","left_leg"):
        pixel = opaque_outer_pixel(skin,part)
        for trim in range(4):
            for view in ((.28,.19,.43),(-.28,.19,-.43)):
                cases.append({"kind":"skinlayers-trimmed-pixel","part":part,"view":view,
                              "pixel":pixel,"trim_corner":trim,"only_outer":True,
                              "pixel_geometry":True})
        for cycle in (1,2,3):
            cases.append({"kind":"cyclic-quad-order","part":part,"view":(.9,.65,1.3),
                          "cycle":cycle,"only_outer":True})
    for rect in ((24,6,25,8),(31,6,32,8)):
        for mirror in (False,True):
            for view in ((.28,.19,.43),(-.28,.19,-.43)):
                cases.append({'kind':'fresh-moves-expression','part':'head','view':view,'uv_rect':rect,
                              'only_outer':True,'pixel_geometry':True,'mirror':mirror})
    return cases


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--skin",type=Path,required=True)
    parser.add_argument("--assets",type=Path,default=Path("assets"))
    parser.add_argument("--baseline",type=Path,default=Path("backups/pre-normal-layers-assets"))
    parser.add_argument("--phase",choices=("before","after"),default="after")
    parser.add_argument("--output",type=Path,default=Path("tests/output/normal-layers"))
    args=parser.parse_args()
    source_bytes=args.skin.read_bytes()
    source_hash=hashlib.sha256(source_bytes).hexdigest()
    with Image.open(args.skin) as image:
        if image.size!=(64,64):
            parser.error("A 64x64 skin is required.")
        skin=image.convert("RGBA")
    output=(gpu.ROOT/args.output).resolve()
    output.mkdir(parents=True,exist_ok=True)
    assets=(gpu.ROOT/args.assets).resolve()
    baseline=(gpu.ROOT/args.baseline).resolve()
    cases=cases_for(skin)
    context=gpu.Context(256,256)
    results=[]
    negatives=[]
    previews=[]
    try:
        if args.phase=="after" and baseline.exists():
            for case in [c for c in cases if c["kind"]=="skinlayers-trimmed-pixel"][:4]:
                row,a,b=render_case(context,baseline,skin,output,case)
                negatives.append(row)
                if len(previews)<2:
                    previews.extend((("Old marked geometry",a),("Native reference",b)))
        for case in cases:
            row,a,b=render_case(context,assets,skin,output,case)
            results.append(row)
            if not row["passed"]:
                name=f'{case["kind"]}-{case["part"]}-{case.get("trim_corner",case.get("cycle",0))}-{len(results)}'
                a.save(output/f"{name}-actual.png")
                b.save(output/f"{name}-native.png")
            if case["kind"]=="skinlayers-trimmed-pixel" and case["part"]=="left_leg" and case["trim_corner"]==0:
                previews.extend((("Current marked geometry",a),("Native reference",b)))
    finally:
        context.close()
        gpu.ASSETS,gpu.SHADERS=gpu.ROOT/"assets",gpu.ROOT/"assets/minecraft/shaders"
    assert args.skin.read_bytes()==source_bytes,"The external input skin changed during validation."
    report={"skin":str(args.skin.resolve()),"skin_sha256":source_hash,
            "input_unchanged":True,"renderer":context.renderer,
            "tested":len(results),"passed":sum(row["passed"] for row in results),
            "failures":[row for row in results if not row["passed"]],
            "exact_native_cases":sum(row["exact_native"] for row in results),
            "negative_control_reproduced":any(not row["passed"] for row in negatives),
            "negative_control":negatives,"cases":results}
    (output/f"{args.phase}.json").write_text(json.dumps(report,indent=2)+"\n")
    if previews:
        sheet=Image.new("RGB",(context.width*2,(context.height+24)*((len(previews)+1)//2)),"#10171e")
        draw=ImageDraw.Draw(sheet)
        for i,(label,image) in enumerate(previews):
            x,y=i%2*context.width,i//2*(context.height+24)
            sheet.paste(image.convert("RGB"),(x,y))
            draw.text((x+7,y+context.height+5),label,fill="white")
        sheet.save(output/f"{args.phase}-comparison.png")
    summary={key:value for key,value in report.items()
             if key not in ("cases","negative_control","failures")}
    summary["failed"]=len(report["failures"])
    summary["by_kind"]={kind:{"tested":sum(row["kind"]==kind for row in results),
        "passed":sum(row["kind"]==kind and row["passed"] for row in results)}
        for kind in dict.fromkeys(row["kind"] for row in results)}
    print(json.dumps(summary,indent=2))
    if args.phase=="after":
        return bool(report["failures"]) or (baseline.exists() and not report["negative_control_reproduced"])
    return False


if __name__=="__main__":
    raise SystemExit(main())
