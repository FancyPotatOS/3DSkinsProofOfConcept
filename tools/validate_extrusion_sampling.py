"""GPU regression for material ownership on raised voxel side walls.

This deliberately reinstates the old hit-position UV rule as a negative
control. Production UVs must stay inside the owning hit-cell texel. Diagnostic
red means a side wall selected a neighboring skin texel, green means its own.
Depth output is compared independently so a color fix cannot hide z-fighting.
"""
from __future__ import annotations

import json
from pathlib import Path
import re

import numpy as np
from PIL import Image, ImageDraw

import validate_shaders as gpu
from make_test_skins import skin_boxes, layer_pixels, stamp


def fixture(slim=False):
    image = Image.new('RGBA', (64,64))
    boxes = skin_boxes(slim)
    for x,y in layer_pixels(boxes,'base'):
        # Adjacent source texels have sharply different colors like vine/stem.
        image.putpixel((x,y), (24,180,212,255) if (x+y)%2 else (148,28,116,255))
    image.putpixel((1,0),(52,68,(2 | (16 if slim else 0))*4,255))
    for arm in ('right_arm','left_arm'):
        for u in (1,2):
            for v in (4,5):
                stamp(image,boxes,arm,'front',(u,v),'extrude',1+(u+v)%2)
    return image


def diagnostic(source, stable):
    # The stable case uses the production material rule unchanged. Only the
    # negative control reinstates the old hit-position sampling expression.
    pattern = r'vec2 pixel = clamp\(skinSurfacePixel\([^;]+;'
    replacement = ('vec2 pixel = clamp(skinSurfacePixel(hit,size,sampleFace),'
                   'vec2(0.001),vec2(rect.zw)-0.001);')
    matches = re.findall(pattern,source)
    assert len(matches)==1, f'Expected one voxel material-coordinate expression, got {len(matches)}'
    if not stable:
        source = re.sub(pattern,replacement,source)
    source = source.replace('bool skinUsesProxy = false;',
                            'bool skinUsesProxy = false;\n'
                            'bool skinDiagnosticSide = false;\n'
                            'vec2 skinExpectedUV = vec2(0.0);')
    needle = 'skinUV = (vec2(rect.xy)+pixel)/64.0;'
    assert source.count(needle)==1
    source = source.replace(needle,needle+'''
        vec2 diagnosticOwner = clamp(skinSurfacePixel(vec3(cell)+vec3(0.5),size,sampleFace),
                                     vec2(0.001),vec2(rect.zw)-0.001);
        skinExpectedUV = (vec2(rect.xy)+diagnosticOwner)/64.0;
        skinDiagnosticSide = sampleFace != skinNormalFace(normal);
''')
    needle='    evaluateVESE();'
    assert source.count(needle)==1
    source=source.replace(needle,'''
    if (!skinDiagnosticSide) discard;
    ivec2 actual = ivec2(floor(skinUV*64.0));
    ivec2 expected = ivec2(floor(skinExpectedUV*64.0));
    fragColor = any(notEqual(actual,expected)) ? vec4(1,0,0,1) : vec4(0,1,0,1);
    return;
''')
    return source


def main():
    output=gpu.ROOT/'tests/output/extrusion-sampling'
    output.mkdir(parents=True,exist_ok=True)
    original_preprocess=gpu.preprocess
    context=gpu.Context(256,256)
    cases=[]
    frames=[]
    try:
        for slim in (False,True):
            skin=fixture(slim)
            for arm in ('right_arm','left_arm'):
                part=arm+('_slim' if slim else '')
                for index,jitter in enumerate((-1.e-4,-1.e-5,0.,1.e-5,1.e-4)):
                    rendered=[]
                    for stable in (False,True):
                        def wrapped(path,defines=None,stack=()):
                            source=original_preprocess(path,defines,stack)
                            if Path(path).name=='entity.fsh':
                                source=diagnostic(source,stable)
                            return source
                        gpu.preprocess=wrapped
                        name=f'{"slim" if slim else "wide"}-{arm}-{index}-{ "stable" if stable else "old"}.png'
                        image=gpu.render_head(context,skin,output/name,part=part,
                                              mirror=arm.startswith('left_'),
                                              view=(.9+jitter,.65,1.3-jitter),model_scale=.9375)
                        rendered.append(image)
                        gpu.preprocess=original_preprocess
                    old,new=rendered
                    old_a,new_a=np.array(old),np.array(new)
                    wrong_old=int(np.count_nonzero((old_a[:,:,0]>200)&(old_a[:,:,1]<10)))
                    wrong_new=int(np.count_nonzero((new_a[:,:,0]>200)&(new_a[:,:,1]<10)))
                    side_pixels=int(np.count_nonzero(old.info['depth_array']<1))
                    same_depth=bool(np.array_equal(old.info['depth_array'],new.info['depth_array']))
                    cases.append({'slim':slim,'arm':arm,'camera_jitter':jitter,
                                  'side_wall_pixels':side_pixels,'old_wrong_texels':wrong_old,
                                  'stable_wrong_texels':wrong_new,'depth_identical':same_depth})
                    if index==2:
                        frames.extend((old,new))
    finally:
        gpu.preprocess=original_preprocess
        context.close()
    report={'renderer':context.renderer,'cases':cases,
            'old_wrong_texels':sum(c['old_wrong_texels'] for c in cases),
            'stable_wrong_texels':sum(c['stable_wrong_texels'] for c in cases),
            'all_depth_identical':all(c['depth_identical'] for c in cases)}
    report['passed']=bool(report['old_wrong_texels']>100 and report['stable_wrong_texels']==0
                          and report['all_depth_identical'] and all(c['side_wall_pixels']>20 for c in cases))
    (output/'validation.json').write_text(json.dumps(report,indent=2)+'\n')
    contact=Image.new('RGB',(context.width*2,(context.height+24)*4),'#10171e')
    draw=ImageDraw.Draw(contact)
    for index,image in enumerate(frames):
        x=(index%2)*context.width
        y=(index//2)*(context.height+24)
        contact.paste(image.convert('RGB'),(x,y))
        draw.text((x+6,y+context.height+4),'old: red = wrong texel' if index%2==0 else 'stable: correct green',fill='white')
    contact.save(output/'ownership-comparison.png')
    print(json.dumps({k:v for k,v in report.items() if k!='cases'},indent=2))
    if not report['passed']:
        raise SystemExit(1)


if __name__=='__main__':
    main()
