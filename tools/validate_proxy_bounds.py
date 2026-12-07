"""Compare bounded proxies against a semantic-updated fullscreen reference.

Tests perspective/orthographic cameras, near/far and oblique views, wide/slim
mirrored limbs. The reference assets must be retained before optimization.
Its material ownership and geometric normal rules are updated in memory to
match production; this is explicitly not an untouched historical golden.
"""
from __future__ import annotations
import json
from pathlib import Path

import numpy as np
from PIL import Image

import validate_shaders as gpu

VIEWS = {
    'near': (.45, .32, .68),
    'ordinary': (.9, .65, 1.3),
    'far': (5.4, 3.9, 7.8),
    'back': (-.9, .65, -1.3),
    'edge': (1.3, .01, .03),
    'above': (.01, 1.3, .01),
}


def render(context, assets, skin, destination, **kwargs):
    gpu.ASSETS = assets
    gpu.SHADERS = assets/'minecraft/shaders'
    original_preprocess = gpu.preprocess
    if assets.name == 'pre-optimization-assets':
        # Apply intentional semantic fixes to the retained full-screen code in
        # memory. This test isolates bounds changes using the same intended
        # material and normal rules, rather than preserving historical bugs.
        # Full-screen raster bounds and intersection algorithms remain retained.
        old = 'vec2 pixel = clamp(skinSurfacePixel(hit,size,sampleFace),vec2(0.001),vec2(rect.zw)-0.001);'
        new = '''vec2 owner = floor(skinSurfacePixel(vec3(cell)+vec3(0.5),size,sampleFace));
        owner = clamp(owner,vec2(0.0),vec2(rect.zw)-1.0);
        vec2 pixel = clamp(skinSurfacePixel(hit,size,sampleFace),owner+vec2(0.001),owner+vec2(0.999));'''
        def reference_preprocess(path, *args, **options):
            source = original_preprocess(path,*args,**options)
            if Path(path).name == 'entity.fsh':
                if source.count(old) != 1:
                    raise AssertionError('Fullscreen reference material rule changed; review explicitly')
                source = source.replace(old,new)
                old_normal = 'vec3 N = normalize(skinOriginalNormal);'
                geometric_normal = '''vec3 N = normalize(cross(pX,pY));
        if (dot(N,skinOriginalNormal)<0.0) N=-N;'''
                if source.count(old_normal) != 1:
                    raise AssertionError('Fullscreen reference normal rule changed; review explicitly')
                source = source.replace(old_normal,geometric_normal)
            return source
        gpu.preprocess = reference_preprocess
    try:
        return gpu.render_head(context, skin, destination, **kwargs)
    finally:
        gpu.preprocess = original_preprocess


def main():
    root = gpu.ROOT
    output = root/'tests/output/proxy-bounds'
    output.mkdir(parents=True, exist_ok=True)
    baseline = root/'backups/pre-optimization-assets'
    optimized = root/'assets'
    report = []
    context = gpu.Context()
    try:
        for slim in (False, True):
            skin = Image.open(root/('test-skins/slim/WarpedStem-custom.png'
                                   if slim else 'test-skins/WarpedStem-custom.png')).convert('RGBA')
            for part in ('head','body','right_arm','left_arm','right_leg','left_leg'):
                model_part = part+'_slim' if slim and part.endswith('_arm') else part
                for view_name, view in VIEWS.items():
                    for orthographic in (False,True):
                        kwargs = dict(part=model_part, view=view, mirror=part.startswith('left_'),
                                      model_scale=.9375, orthographic=orthographic)
                        a = render(context, baseline, skin, output/'reference.png', **kwargs)
                        b = render(context, optimized, skin, output/'optimized.png', **kwargs)
                        da, db = a.info['depth_array'], b.info['depth_array']
                        ma, mb = da<1, db<1
                        both = ma & mb
                        coverage_error = int(np.count_nonzero(ma != mb))
                        depth_error = float(np.max(np.abs(da[both]-db[both]))) if np.any(both) else 0
                        rgba_error = int(np.count_nonzero(np.any(np.array(a)!=np.array(b),axis=2)))
                        # Tiny edge changes can follow derivative roundoff;
                        # missing bounds or wrong rays cause much larger errors.
                        passed = coverage_error <= 8 and depth_error < 2e-5 and rgba_error <= 32
                        row = {'slim':slim,'part':part,'view':view_name,
                               'projection':'orthographic' if orthographic else 'perspective',
                               'coverage_difference_pixels':coverage_error,
                               'max_depth_error':depth_error,'rgba_difference_pixels':rgba_error,
                               'passed':passed}
                        report.append(row)
                        if not passed:
                            suffix=f'{"slim" if slim else "wide"}-{part}-{view_name}-{row["projection"]}'
                            a.save(output/f'{suffix}-reference.png')
                            b.save(output/f'{suffix}-optimized.png')
    finally:
        context.close()
        gpu.ASSETS = optimized
        gpu.SHADERS = optimized/'minecraft/shaders'
    result={'renderer':context.renderer,
            'reference_semantic_fixes':['owner-texel material clamp applied in memory',
                                        'full-precision geometric normal applied in memory'],
            'tested':len(report),
            'passed':sum(row['passed'] for row in report),
            'failures':[row for row in report if not row['passed']], 'cases':report}
    (output/'validation.json').write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps({key:value for key,value in result.items() if key!='cases'},indent=2))
    if result['failures']:
        raise SystemExit(1)


if __name__=='__main__':
    main()
