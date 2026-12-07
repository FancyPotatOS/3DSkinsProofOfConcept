"""GPU regression for sub-degree poses with Minecraft's packed normals.

26.3 BufferBuilder stores normal components as clamp(x,-1,1)*127 truncated to
signed bytes, while vertex positions retain float precision. Rendering must
follow the positions, not the resulting stair-step normal direction.
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
from PIL import Image

import validate_shaders as gpu
from make_test_skins import skin_boxes, layer_pixels
from validate_projection_motion import rotation


def fixture(slim=False, hollow=False):
    skin = Image.new('RGBA',(64,64))
    for point in layer_pixels(skin_boxes(slim),'base'):
        skin.putpixel(point,(56,180,160,255))
    skin.putpixel((1,0),(52,68,((1 if hollow else 2) | (16 if slim else 0))*4,255))
    return skin


def render(context, assets, skin, output, **kwargs):
    gpu.ASSETS, gpu.SHADERS = assets, assets/'minecraft/shaders'
    return gpu.render_head(context,skin,output,outer=False,model_scale=.9375,**kwargs)


def comparison(packed, floating, native=None):
    a,b=packed.info['depth_array'],floating.info['depth_array']
    same=bool(np.array_equal(a,b))
    covered=(a<1)&(b<1)
    result={'packed_equals_float_depth':same,
            'packed_float_coverage_difference':int(np.count_nonzero((a<1)!=(b<1))),
            'packed_float_max_depth_error':float(np.max(np.abs(a[covered]-b[covered]))) if np.any(covered) else 1.,
            'packed_float_changed_pixels':int(np.count_nonzero(a!=b)),
            'center_depth':float(a[a.shape[0]//2,a.shape[1]//2]),
            'float_center_depth':float(b[b.shape[0]//2,b.shape[1]//2])}
    if native is not None:
        c=native.info['depth_array']
        common=(a<1)&(c<1)
        result.update(native_coverage_difference=int(np.count_nonzero((a<1)!=(c<1))),
                      native_max_depth_error=float(np.max(np.abs(a[common]-c[common]))) if np.any(common) else 1.,
                      native_significant_depth_difference=int(np.count_nonzero((np.abs(a-c)>2.e-5)&common)),
                      native_center_depth=float(c[c.shape[0]//2,c.shape[1]//2]))
    return result


def pose(angle):
    # Rotations about two axes make normalized-byte thresholds apparent while
    # retaining smooth, full-float positions at every input pose.
    return rotation('x',angle) @ rotation('z',angle*.37) @ rotation('y',-16.)


def main():
    root=gpu.ROOT
    output=root/'tests/output/idle-motion'
    output.mkdir(parents=True,exist_ok=True)
    current=root/'assets'
    baseline=root/'backups/pre-idle-assets'
    views={'third-person':(.9,.65,1.3),'first-person':(.38,.16,.70)}
    cases=[]
    negative=[]
    traces=[]
    context=gpu.Context(192,192)
    try:
        for slim in (False,True):
            skin=fixture(slim)
            plain=skin.copy()
            plain.putpixel((1,0),(52,68,0,255))
            for arm in ('right_arm','left_arm'):
                part=arm+('_slim' if slim else '')
                for view_name,view in views.items():
                    trace=[]
                    for angle in np.linspace(-1.6,1.6,17):
                        kwargs=dict(part=part,mirror=arm.startswith('left_'),
                                    bone_transform=pose(float(angle)),view=view)
                        a=render(context,current,skin,output/'packed.png',normal_quantize=True,**kwargs)
                        b=render(context,current,skin,output/'float.png',normal_quantize=False,**kwargs)
                        c=render(context,current,plain,output/'native.png',normal_quantize=True,**kwargs)
                        row={'slim':slim,'part':arm,'view':view_name,'angle':float(angle),
                             **comparison(a,b,c)}
                        row['passed']=bool(row['packed_equals_float_depth']
                                           and row['native_coverage_difference']<=12
                                           and row['native_significant_depth_difference']<=12)
                        cases.append(row)
                        trace.append(row)
                        if not row['passed']:
                            stem=f'{"slim" if slim else "wide"}-{arm}-{view_name}-{angle:.2f}'
                            a.save(output/f'{stem}-packed.png')
                            b.save(output/f'{stem}-float.png')
                            c.save(output/f'{stem}-native.png')
                    actual=np.array([r['center_depth'] for r in trace])
                    native=np.array([r['native_center_depth'] for r in trace])
                    traces.append({'slim':slim,'part':arm,'view':view_name,
                                   'maximum_center_step_error_against_native':float(np.max(np.abs(np.diff(actual)-np.diff(native)))),
                                   'angles':[r['angle'] for r in trace],
                                   'packed_center_depth':actual.tolist(),'native_center_depth':native.tolist()})
        # Hollow-plane intersections/facing must use continuous geometry too.
        hollow=fixture(hollow=True)
        for angle in np.linspace(-1.6,1.6,9):
            kwargs=dict(part='body',bone_transform=pose(float(angle)))
            a=render(context,current,hollow,output/'hollow-packed.png',normal_quantize=True,**kwargs)
            b=render(context,current,hollow,output/'hollow-float.png',normal_quantize=False,**kwargs)
            row={'part':'body','effect':'hollow','angle':float(angle),**comparison(a,b)}
            row['passed']=row['packed_equals_float_depth']
            cases.append(row)
        # The unchanged old renderer must reproduce the quantization defect.
        if baseline.exists():
            skin=fixture()
            for view_name,view in views.items():
                for angle in (.2,.4,.6,1.):
                    kwargs=dict(part='right_arm',bone_transform=pose(angle),view=view)
                    a=render(context,baseline,skin,output/'old-packed.png',normal_quantize=True,**kwargs)
                    b=render(context,baseline,skin,output/'old-float.png',normal_quantize=False,**kwargs)
                    negative.append({'view':view_name,'angle':angle,**comparison(a,b)})
    finally:
        context.close()
        gpu.ASSETS,gpu.SHADERS=current,current/'minecraft/shaders'
    report={'renderer':context.renderer,'tested':len(cases),
            'passed':sum(row['passed'] for row in cases),
            'failures':[row for row in cases if not row['passed']],
            'negative_control_reproduced':bool(negative) and all(not row['packed_equals_float_depth'] for row in negative),
            'negative_control':negative,'traces':traces,'cases':cases}
    (output/'validation.json').write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps({k:v for k,v in report.items() if k not in ('cases','negative_control','traces')},indent=2))
    if report['failures'] or not report['negative_control_reproduced']:
        raise SystemExit(1)


if __name__=='__main__':
    main()
