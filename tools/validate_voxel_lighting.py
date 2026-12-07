"""Check that selecting a different voxel proxy preserves existing lighting."""
from __future__ import annotations

import inspect
import json
from pathlib import Path
import struct

import numpy as np
from PIL import Image

import validate_shaders as gpu
from validate_projection_motion import rotation


def lighting_renderer():
    source = inspect.getsource(gpu.render_head)
    needle = "    ubo('Projection', 1, projection.T.tobytes())"
    assert source.count(needle) == 1
    source = source.replace(needle, needle + "\n    ubo('Lighting', 4, struct.pack('8f', .267, .535, -.801, 0, -.408, .408, -.816, 0))")
    namespace = dict(gpu.__dict__)
    exec(compile(source, '<voxel-lighting-mesh>', 'exec'), namespace)
    return namespace['render_head']


def main():
    root = gpu.ROOT
    output = root/'tests/output/voxel-lighting'
    output.mkdir(parents=True, exist_ok=True)
    current, baseline = root/'assets', root/'backups/pre-normal-layers-assets'
    render = lighting_renderer()
    parts = ('head', 'body', 'right_arm', 'right_leg', 'left_arm', 'left_leg')
    context = gpu.Context()
    cases = []
    negative = 0
    original_preprocess = gpu.preprocess

    def draw(assets, skin, part, defines, pose):
        gpu.ASSETS, gpu.SHADERS = assets, assets/'minecraft/shaders'
        return render(context, skin, output/'last.png', part=part,
                      shader_root=gpu.SHADERS, defines=defines, outer=False,
                      mirror=part.startswith('left_'), bone_transform=pose,
                      normal_quantize=True)

    try:
        for slim in (False, True):
            for index, part in enumerate(parts):
                skin = Image.new('RGBA', (64,64), (160,128,96,255))
                skin.putpixel((1,0), (52,68,(34 | (16 if slim else 0))*4,255))
                skin.putpixel((56,16), (0, (1 << index)*4, 208,255))
                model = part+'_slim' if slim and part.endswith('_arm') else part
                for per_face in (False, True):
                    defines = {'EMISSIVE':'1','NO_OVERLAY':'1','ALPHA_CUTOUT':'.1'}
                    if per_face:
                        defines['PER_FACE_LIGHTING'] = '1'
                    for animated in (False, True):
                        pose = rotation('y', .43) @ rotation('x', -.17) if animated else None
                        old = draw(baseline,skin,model,defines,pose)
                        new = draw(current,skin,model,defines,pose)
                        a,b = np.asarray(old), np.asarray(new)
                        da,db = old.info['depth_array'], new.info['depth_array']
                        shared = (da<1) & (db<1)
                        changed = int(np.count_nonzero(np.any(a!=b,axis=2)))
                        bad_lighting = int(np.count_nonzero(shared & (np.max(np.abs(a.astype(int)-b.astype(int)),axis=2)>2)))
                        row = {'slim':slim,'part':part,'per_face':per_face,'animated':animated,
                               'changed_rgba_pixels':changed,'lighting_error_pixels':bad_lighting,
                               # Opposite proxy frames can choose different
                               # incident faces at a few exact cube-edge ties.
                               'passed':bool(np.any(shared) and changed<=24 and bad_lighting<=8)}
                        cases.append(row)
                        if not row['passed']:
                            old.save(output/f'{len(cases)}-old.png')
                            new.save(output/f'{len(cases)}-new.png')
                        if not slim and part=='head' and not per_face and not animated:
                            def uncorrected(path,*args,**kwargs):
                                source = original_preprocess(path,*args,**kwargs)
                                if Path(path).name=='entity.fsh':
                                    rule = 'skinLightCorrection=frontLight/oldLight;'
                                    assert source.count(rule)==1
                                    source=source.replace(rule,'skinLightCorrection=1.0;')
                                return source
                            gpu.preprocess = uncorrected
                            render.__globals__['preprocess'] = uncorrected
                            wrong = draw(current,skin,model,defines,pose)
                            gpu.preprocess = original_preprocess
                            render.__globals__['preprocess'] = original_preprocess
                            negative = int(np.count_nonzero(shared & (np.max(np.abs(np.asarray(wrong).astype(int)-b.astype(int)),axis=2)>2)))
    finally:
        gpu.ASSETS,gpu.SHADERS = current,current/'minecraft/shaders'
        gpu.preprocess = original_preprocess
        context.close()
    result = {'renderer':context.renderer,'tested':len(cases),
              'passed':sum(row['passed'] for row in cases),'failures':[row for row in cases if not row['passed']],
              'negative_control_lighting_error_pixels':negative,'cases':cases}
    (output/'validation.json').write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps({key:value for key,value in result.items() if key!='cases'},indent=2))
    if result['failures'] or negative<100:
        raise SystemExit(1)


if __name__=='__main__':
    main()
