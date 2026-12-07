"""Interactive, dependency-light geometry preview for the desktop skin editor.

The preview builds the same voxel solid as the pack, then draws only
its exposed faces. It never decodes or re-encodes the skin through a canvas:
the model owns the original RGBA bytes, including RGB under transparent alpha.
"""
from __future__ import annotations

from dataclasses import dataclass
import inspect
import math
import tkinter as tk
from typing import Callable

from PIL import Image, ImageDraw, ImageTk

try:
    from .model import (ADJACENT_EXTRUDE_OPTIONS, ADJACENT_PIXEL_OPTIONS, PARTS, FACES, FACE_NORMALS, VOXEL_MODES,
                        face_rect, outside_faces, part_size, voxel_face_pixel)
except ImportError:
    from model import (ADJACENT_EXTRUDE_OPTIONS, ADJACENT_PIXEL_OPTIONS, PARTS, FACES, FACE_NORMALS, VOXEL_MODES,
                       face_rect, outside_faces, part_size, voxel_face_pixel)


BACKGROUND = (13, 22, 32)
ACCENT = (111, 225, 205)
OPPOSITE_FACES = dict(zip(FACES, ("back", "front", "left", "right", "bottom", "top")))
Vec3 = tuple[float, float, float]


def dot(a, b):
    return sum(x*y for x, y in zip(a, b))


def sub(a, b):
    return tuple(x-y for x, y in zip(a, b))


def cross(a, b):
    return (a[1]*b[2]-a[2]*b[1], a[2]*b[0]-a[0]*b[2],
            a[0]*b[1]-a[1]*b[0])


def normalized(vector):
    length = math.sqrt(dot(vector, vector))
    return tuple(component/length for component in vector)


def face_point(size, face, u, v):
    """Inverse of the pack's surface-pixel mapping, in right/down/inward axes."""
    w, h, d = size
    if face == "front":
        return (u, v, 0.0)
    if face == "back":
        return (w-u, v, float(d))
    if face == "right":
        return (0.0, v, d-u)
    if face == "left":
        return (float(w), v, u)
    if face == "top":
        return (u, 0.0, d-v)
    return (u, float(h), v)


def part_center(part, slim=False):
    if part == "head":
        return (0.0, 28.0, 0.0)
    if part == "body":
        return (0.0, 18.0, 0.0)
    if part == "right_arm":
        return (-5.5 if slim else -6.0, 18.0, 0.0)
    if part == "left_arm":
        return (5.5 if slim else 6.0, 18.0, 0.0)
    return (-2.0 if part == "right_leg" else 2.0, 6.0, 0.0)


def world_point(point, part, slim=False, inflation=0.0):
    size = part_size(part, slim)
    center = part_center(part, slim)
    x, y, z = point
    w, h, d = size
    return (center[0] + (x-w/2)*(w+inflation*2)/w,
            center[1] + (h/2-y)*(h+inflation*2)/h,
            center[2] + (d/2-z)*(d+inflation*2)/d)


def world_normal(face):
    n = FACE_NORMALS[face]
    return (n[0], -n[1], -n[2])


@dataclass(frozen=True)
class PreviewFace:
    vertices: tuple[Vec3, ...]
    normal: Vec3
    light_normal: Vec3
    rgba: tuple[int, int, int, int]
    part: str
    face: str
    outer: bool = False
    source_outer: bool | None = None


def _material(doc, part, face, u, v, *, outer=False):
    x0, y0, x1, y1 = face_rect(part, face, doc.slim, outer=outer)
    x = x0 + max(0, min(x1-x0-1, int(math.floor(u))))
    y = y0 + max(0, min(y1-y0-1, int(math.floor(v))))
    return tuple(doc.rgba.getpixel((x, y)))


def _quad_points(size, face, u, v):
    return tuple(face_point(size, face, u+du, v+dv)
                 for du, dv in ((0, 0), (1, 0), (1, 1), (0, 1)))


def _normal_faces(doc, part, *, outer=False, hollow=False):
    size = part_size(part, doc.slim)
    inflation = (.5 if part == "head" else .25) if outer else 0.0
    source_outer = doc.layer_artwork_source_is_outer(part, outer=outer)
    source_override = source_outer if source_outer != outer else None
    mixed_overlay = outer and doc.modes[part] in VOXEL_MODES
    for face in FACES:
        if mixed_overlay and doc.is_swapped_face(part, face):
            continue
        rect = face_rect(part, face, doc.slim, outer=outer)
        width, height = rect[2]-rect[0], rect[3]-rect[1]
        outward = world_normal(face)
        visible_normal = tuple(-n for n in outward) if hollow else outward
        for v in range(height):
            for u in range(width):
                if mixed_overlay and doc.operation(part, face, u, v):
                    continue
                rgba = _material(doc, part, face, u+.5, v+.5, outer=source_outer)
                if not rgba[3]:
                    continue
                points = tuple(world_point(p, part, doc.slim, inflation)
                               for p in _quad_points(size, face, u, v))
                yield PreviewFace(points, visible_normal, outward, rgba, part, face, outer, source_override)


def _voxel_faces(doc, part, *, hollow=False, outer=False):
    subdivision = doc.voxel_subdivision(part)
    size = tuple(span*subdivision for span in part_size(part, doc.slim))
    inflation = (.5 if part == "head" else .25) if outer else 0.0
    occupied, cuts = doc.voxel_shape(part, outer=outer)
    for cell in sorted(occupied):
        sides = doc.extrusion_contributors(part, cell, size, subdivision, outside_faces(cell, size), outer=outer)
        for face in FACES:
            normal = FACE_NORMALS[face]
            neighbor = tuple(cell[i]+normal[i] for i in range(3))
            if neighbor in occupied:
                continue
            sample = cell
            material_face = face
            owner_face = face
            if sides and face not in sides:
                opposite = OPPOSITE_FACES[face]
                if opposite in sides:
                    owner_face = material_face = opposite
                else:
                    owner_face = sides[0]
                    edit = doc.operation(part, owner_face, *voxel_face_pixel(cell, size, owner_face, subdivision))
                    option = edit[2] if edit and len(edit) >= 3 else None
                    if option not in ADJACENT_EXTRUDE_OPTIONS:
                        material_face = owner_face
                        if option in ADJACENT_PIXEL_OPTIONS:
                            sample = tuple(coordinate+axis*subdivision for coordinate, axis in zip(cell, normal))
            elif neighbor in cuts:
                cut_face, option = cuts[neighbor]
                owner_face = cut_face
                if option is not None:
                    material_face = cut_face
                    if option == "removed":
                        sample = neighbor
            if doc.is_swapped_face(part, owner_face) != outer:
                continue
            u, v = voxel_face_pixel(sample, size, material_face, subdivision)
            rgba = _material(doc, part, material_face, u, v, outer=outer)
            if not rgba[3]:
                continue
            local_points = tuple(tuple((p[i]+cell[i])/subdivision for i in range(3))
                                 for p in _quad_points((1, 1, 1), face, 0, 0))
            points = tuple(world_point(p, part, doc.slim, inflation) for p in local_points)
            outward = world_normal(face)
            visible_normal = tuple(-n for n in outward) if hollow else outward
            yield PreviewFace(points, visible_normal, outward, rgba, part, material_face, outer)


def build_mesh(document) -> list[PreviewFace]:
    """Build a complete static player with normal, hollow, and voxel parts."""
    faces = []
    for part in PARTS:
        mode = document.modes.get(part, "normal")
        hollow_base, hollow_outer = getattr(document, "hollow_layers", {}).get(part, (True, True))
        if mode in VOXEL_MODES:
            faces.extend(_voxel_faces(document, part, hollow=mode == "hollow_voxel"))
            if any(document.is_swapped_face(part, face) for face in FACES):
                faces.extend(_voxel_faces(document, part, hollow=mode == "hollow_voxel", outer=True))
            if part in document.mixed_overlays:
                faces.extend(_normal_faces(document, part, outer=True))
        else:
            faces.extend(_normal_faces(document, part, hollow=mode == "hollow" and hollow_base))
            faces.extend(_normal_faces(document, part, outer=True,
                                       hollow=mode == "hollow" and hollow_outer))
    return faces


def _contains(point, polygon):
    x, y = point
    inside = False
    previous = polygon[-1]
    for current in polygon:
        x0, y0 = previous
        x1, y1 = current
        if ((y0 > y) != (y1 > y)) and x < (x1-x0)*(y-y0)/(y1-y0)+x0:
            inside = not inside
        previous = current
    return inside


def pick_surface(point, painted_polygons):
    """Return the frontmost painted part/face/layer at a preview coordinate."""
    x, y = point
    for polygon, part, face, outer, bounds in reversed(painted_polygons):
        if bounds[0] <= x <= bounds[2] and bounds[1] <= y <= bounds[3] and _contains(point, polygon):
            return part, face, outer
    return None


class SkinPreview(tk.Canvas):
    """Rotatable player preview; click a surface to select its part and face."""

    def __init__(self, master, on_select: Callable | None = None, **kwargs):
        kwargs.setdefault("background", "#0d1620")
        kwargs.setdefault("highlightthickness", 0)
        kwargs.setdefault("takefocus", True)
        kwargs.setdefault("cursor", "fleur")
        super().__init__(master, **kwargs)
        self.on_select = on_select
        self._callback_mode = "two"
        if on_select is not None:
            try:
                inspect.signature(on_select).bind("head", "front", outer=False)
                self._callback_mode = "keyword"
            except TypeError:
                try:
                    inspect.signature(on_select).bind("head", "front", False)
                    self._callback_mode = "three"
                except (TypeError, ValueError):
                    pass
            except ValueError:
                self._callback_mode = "three"
        self.document = None
        self.selection = ("head", "front", False)
        self.yaw, self.pitch, self.distance = -.43, .35, 65.0
        self._mesh: list[PreviewFace] = []
        self._mesh_dirty = True
        self._draw_job = None
        self._photo = None
        self._image_item = None
        self._hit_polygons = []
        self._press = self._previous_drag = None
        self._dragged = False
        self.bind("<Configure>", self._schedule)
        self.bind("<ButtonPress-1>", self._press_mouse)
        self.bind("<B1-Motion>", self._drag_mouse)
        self.bind("<ButtonRelease-1>", self._release_mouse)
        self.bind("<MouseWheel>", self._wheel)
        self.bind("<Button-4>", lambda event: self._zoom(-1))
        self.bind("<Button-5>", lambda event: self._zoom(1))
        self.bind("<Home>", lambda event: self.reset_view())
        for key, dyaw, dpitch in (("Left", -.08, 0), ("Right", .08, 0),
                                  ("Up", 0, .05), ("Down", 0, -.05)):
            self.bind(f"<{key}>", lambda event, y=dyaw, p=dpitch: self._rotate(y, p))
        self.bind("<plus>", lambda event: self._zoom(-1))
        self.bind("<minus>", lambda event: self._zoom(1))
        self.bind("<Destroy>", self._destroyed)

    def set_document(self, document):
        self.document = document
        self.refresh()

    def set_selection(self, part, face, outer=False):
        self.selection = (part, face, bool(outer))
        self._schedule()

    def refresh(self):
        self._mesh_dirty = True
        self._schedule()

    def reset_view(self):
        self.yaw, self.pitch, self.distance = -.43, .35, 65.0
        self._schedule()

    def _destroyed(self, event):
        if event.widget is self and self._draw_job is not None:
            try:
                self.after_cancel(self._draw_job)
            except tk.TclError:
                pass
            self._draw_job = None

    def _schedule(self, event=None):
        if self._draw_job is None:
            self._draw_job = self.after_idle(self._render)

    def _press_mouse(self, event):
        self.focus_set()
        self._press = self._previous_drag = (event.x, event.y)
        self._dragged = False

    def _drag_mouse(self, event):
        if self._press is None:
            return
        if math.hypot(event.x-self._press[0], event.y-self._press[1]) > 3:
            self._dragged = True
        if self._dragged:
            x, y = self._previous_drag
            self._rotate((event.x-x)*.009, (event.y-y)*.006)
        self._previous_drag = (event.x, event.y)

    def _release_mouse(self, event):
        if not self._dragged and self.on_select:
            selected = pick_surface((event.x, event.y), self._hit_polygons)
            if selected is not None:
                part, face, outer = selected
                if self._callback_mode == "keyword":
                    self.on_select(part, face, outer=outer)
                elif self._callback_mode == "three":
                    self.on_select(part, face, outer)
                else:
                    self.on_select(part, face)
        self._press = self._previous_drag = None

    def _rotate(self, yaw, pitch):
        self.yaw += yaw
        self.pitch = max(-.65, min(.95, self.pitch+pitch))
        self._schedule()
        return "break"

    def _wheel(self, event):
        return self._zoom(-1 if event.delta > 0 else 1)

    def _zoom(self, direction):
        self.distance = max(38.0, min(150.0, self.distance*(1.09**direction)))
        self._schedule()
        return "break"

    def _camera(self, width, height):
        target = (0.0, 16.0, 0.0)
        cp = math.cos(self.pitch)
        eye = (math.sin(self.yaw)*cp*self.distance,
               target[1]+math.sin(self.pitch)*self.distance,
               math.cos(self.yaw)*cp*self.distance)
        forward = normalized(sub(target, eye))
        right = normalized(cross(forward, (0.0, 1.0, 0.0)))
        up = cross(right, forward)
        focal = height*.5/math.tan(math.radians(35)*.5)

        def project(point):
            relative = sub(point, eye)
            depth = dot(relative, forward)
            if depth <= .1:
                return None
            return (width*.5+focal*dot(relative, right)/depth,
                    height*.5-focal*dot(relative, up)/depth, depth)

        return eye, project

    def _render(self):
        self._draw_job = None
        width, height = self.winfo_width(), self.winfo_height()
        if width < 20 or height < 20:
            return
        if self._mesh_dirty:
            self._mesh = build_mesh(self.document) if self.document is not None else []
            self._mesh_dirty = False
        image = Image.new("RGB", (width, height), BACKGROUND)
        draw = ImageDraw.Draw(image, "RGBA")
        eye, project = self._camera(width, height)
        # The floor is deliberately quiet so skin colors remain easy to judge.
        for line in range(-24, 25, 4):
            for a, b in (((line, -.08, -16), (line, -.08, 16)),
                         ((-24, -.08, line), (24, -.08, line))):
                pa, pb = project(a), project(b)
                if pa and pb:
                    draw.line((pa[:2], pb[:2]), fill=(63, 83, 100, 65), width=1)
        shadow = [project((math.cos(t)*10, -.06, math.sin(t)*4))
                  for t in (i*math.tau/40 for i in range(40))]
        if all(shadow):
            draw.polygon([p[:2] for p in shadow], fill=(0, 0, 0, 70))

        projected_faces = []
        for mesh_face in self._mesh:
            center = tuple(sum(p[axis] for p in mesh_face.vertices)/4 for axis in range(3))
            if dot(mesh_face.normal, sub(eye, center)) <= 0:
                continue
            points = tuple(project(point) for point in mesh_face.vertices)
            if any(point is None for point in points):
                continue
            projected_faces.append((sum(p[2] for p in points)/4, points, mesh_face))
        projected_faces.sort(key=lambda item: item[0], reverse=True)
        self._hit_polygons = []
        for _, points, mesh_face in projected_faces:
            polygon = [point[:2] for point in points]
            xs, ys = zip(*polygon)
            bounds = (min(xs), min(ys), max(xs), max(ys))
            if bounds[2] < 0 or bounds[3] < 0 or bounds[0] > width or bounds[1] > height:
                continue
            nx, ny, nz = mesh_face.light_normal
            shade = 1.0 if ny > .5 else .6 if ny < -.5 else .8 if abs(nx) > .5 else .9
            r, g, b, alpha = mesh_face.rgba
            fill = (int(r*shade), int(g*shade), int(b*shade), alpha)
            # Matching outlines eliminate subpixel cracks between coplanar pixels.
            draw.polygon(polygon, fill=fill, outline=fill)
            source_outer = mesh_face.outer if mesh_face.source_outer is None else mesh_face.source_outer
            self._hit_polygons.append((polygon, mesh_face.part, mesh_face.face, source_outer, bounds))

        if self.document is not None:
            part, face, outer = self.selection
            if (self.document.layer_artwork_source_is_outer(part, outer=outer) != outer
                    and self.document.layer_artwork_source_is_outer(part, outer=not outer) == outer):
                outer = not outer
            size = part_size(part, self.document.slim)
            rect = face_rect(part, face, self.document.slim)
            fw, fh = rect[2]-rect[0], rect[3]-rect[1]
            inflation = (.5 if part == "head" else .25) if outer else 0.0
            outline = [project(world_point(face_point(size, face, u, v), part, self.document.slim, inflation))
                       for u, v in ((0, 0), (fw, 0), (fw, fh), (0, fh), (0, 0))]
            if all(outline):
                draw.line([p[:2] for p in outline], fill=(*ACCENT, 175), width=2)
        else:
            label = "Open a skin to preview its shape"
            text_bounds = draw.textbbox((0, 0), label)
            draw.text(((width-(text_bounds[2]-text_bounds[0]))/2, height/2), label,
                      fill=(154, 178, 195, 255))

        self._photo = ImageTk.PhotoImage(image, master=self)
        if self._image_item is None:
            self._image_item = self.create_image(0, 0, anchor="nw", image=self._photo)
        else:
            self.itemconfigure(self._image_item, image=self._photo)

