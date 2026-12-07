"""Compare animated extrusion hits with independent ray/box intersections."""
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
from PIL import Image

import validate_shaders as gpu
from validate_projection_motion import rotation, walking_bob


def fixture():
    skin = Image.new('RGBA', (64, 64), (160, 144, 128, 255))
    skin.paste((0, 0, 0, 0), (32, 0, 64, 16))
    skin.putpixel((1, 0), (52, 68, 136, 255))
    skin.putpixel((56, 16), (0, 4, 208, 255))
    skin.paste((128, 32, 196, 0), (41, 10, 45, 15))
    skin.paste((128, 16, 196, 0), (51, 9, 54, 13))
    # Base, front box, and left-side box in the harness model's axes.
    bounds = [((-4, -4, -4), (4, 4, 4)), ((-3, -3, 4), (1, 2, 6)),
              ((4, -1, -2), (5, 3, 1))]
    return skin, np.array(bounds, dtype=float) / 16


def reference(projection, view, model, bounds, size):
    y, x = np.mgrid[:size, :size]
    ndc = np.stack(((x+.5)*2/size-1, 1-(y+.5)*2/size), axis=-1)
    matrix = projection.astype(float) @ view @ model
    inverse = np.linalg.inv(matrix)

    def point(depth):
        xyzw = np.dstack((ndc, np.full((size, size), depth), np.ones((size, size)))) @ inverse.T
        return xyzw[..., :3] / xyzw[..., 3:]

    start = point(-1)
    direction = point(.1)-start
    hits = np.full((size,size), np.inf)
    inside_exit = np.zeros((size,size))
    intervals = []
    for lo, hi in bounds:
        with np.errstate(divide='ignore'):
            a, b = (lo-start)/direction, (hi-start)/direction
        entry = np.minimum(a,b).max(axis=-1)
        leave = np.maximum(a,b).min(axis=-1)
        valid = (leave > entry) & (entry >= 0)
        hits[valid] = np.minimum(hits[valid], entry[valid])
        inside = (entry < 0) & (leave > 0)
        inside_exit[inside] = np.maximum(inside_exit[inside], leave[inside])
        intervals.append((entry, leave))
    # If the near plane starts inside the solid, merge the connected intervals
    # along that ray before taking the exit. Internal voxel walls stay hidden.
    for _ in intervals:
        for entry, leave in intervals:
            connected = (inside_exit > 0) & (entry <= inside_exit+1e-12) & (leave > inside_exit)
            inside_exit[connected] = leave[connected]
    hits = np.where(inside_exit > 0, inside_exit, hits)
    mask = np.isfinite(hits)
    position = start[mask] + direction[mask]*hits[mask,None]
    clip = position @ matrix[:, :3].T + matrix[:, 3]
    depth = np.ones(hits.shape)
    depth[mask] = np.clip(clip[:,2]/clip[:,3]*.5+.5,0,1)
    return depth


def main():
    skin, bounds = fixture()
    size = 112
    context = gpu.Context(size,size)
    errors = []
    depth_drift = []
    try:
        with TemporaryDirectory() as tmp:
            path = Path(tmp)/'frame.png'
            for phase in np.linspace(0,2,25):
                angle = np.sin(phase*np.pi)*37
                model = rotation('x', angle) @ rotation('y', 19-angle*.8)
                model[:3,3] = (.20*np.sin(phase*np.pi), .09*np.cos(phase*np.pi), 0)
                for view in [(1.1,.35,2.6), (.04,.03,1.13), (-1,.7,1.6),
                             (.04,.03,.46), (.03,.03,.31), (.02,.02,.16)]:
                    image = gpu.render_head(context,skin,path,outer=False,view=view,bone_transform=model,
                                            projection_transform=walking_bob(phase),normal_quantize=True)
                    expected = reference(image.info['projection_matrix'],image.info['modelview_matrix'],model,bounds,size)
                    depth = image.info['depth_array']
                    difference = np.abs(depth-expected)
                    # Grazing edges or a cut coincident with the near plane
                    # can move by a few pixels. Large depth/coverage changes
                    # indicate a missed or incorrect voxel surface.
                    bad = (difference > .001) | ((depth < 1) != (expected < 1))
                    errors.append((float(phase), view, int(np.count_nonzero(bad))))
                    depth_drift.append(int(np.count_nonzero(difference > 3e-5)))
    finally:
        context.close()
    counts = [error for _,_,error in errors]
    print(f'{context.renderer}: {len(errors)} moving views, {sum(counts)} significant differences, '
          f'maximum {max(counts)} in one frame. Smaller depth differences: {sum(depth_drift)-sum(counts)}.')
    if max(counts)>12:
        print([row for row in errors if row[-1]>12][:12])
        raise SystemExit(1)


if __name__=='__main__':
    main()
