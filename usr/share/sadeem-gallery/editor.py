#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Image processing, adjustments, filters, transforms, Cairo vector markup
(with PangoCairo Arabic/English text), blur/pixelation, undo/redo history,
and save/clipboard utilities for Sadeem Gallery.
"""

import copy
import io
import math
import os
import stat
import tempfile

import cairo
import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
gi.require_version("PangoCairo", "1.0")
from gi.repository import Gdk, GLib, Pango, PangoCairo
from PIL import Image, ImageEnhance, ImageFilter, ImageOps


def default_adjustments():
    return {
        "brightness": 1.0,
        "contrast": 1.0,
        "saturation": 1.0,
        "sharpness": 1.0,
        "warmth": 0.0,
        "filter": "original",
        "filter_intensity": 1.0,
    }


def pil_to_gdk_texture(img):
    """Convert PIL Image to GTK4 Gdk.MemoryTexture directly in memory."""
    rgba = img if img.mode == "RGBA" else img.convert("RGBA")
    data = GLib.Bytes.new(rgba.tobytes())
    return Gdk.MemoryTexture.new(
        rgba.width, rgba.height, Gdk.MemoryFormat.R8G8B8A8, data, rgba.width * 4
    )


def pil_to_cairo_surface(img):
    """Convert PIL Image to a Cairo ARGB32 ImageSurface (premultiplied BGRA on LE)."""
    rgba = img if img.mode == "RGBA" else img.convert("RGBA")
    pre = rgba.convert("RGBa")
    r, g, b, a = pre.split()
    bgra = bytearray(Image.merge("RGBA", (b, g, r, a)).tobytes())
    surf = cairo.ImageSurface.create_for_data(
        bgra, cairo.FORMAT_ARGB32, rgba.width, rgba.height, rgba.width * 4
    )
    return surf


def cairo_surface_to_pil(surf):
    """Convert a Cairo ARGB32 ImageSurface back to a PIL RGBA Image."""
    surf.flush()
    w = surf.get_width()
    h = surf.get_height()
    raw = bytes(surf.get_data())
    return Image.frombuffer("RGBA", (w, h), raw, "raw", "BGRa", 0, 1).convert("RGBA")


def _apply_warmth(rgb_img, warmth):
    """Shift red/blue channel LUT smoothly based on warmth (-50 .. +50)."""
    if abs(warmth) < 0.5:
        return rgb_img
    shift = warmth * 0.9
    r_lut = [max(0, min(255, int(i + shift))) for i in range(256)]
    g_lut = [max(0, min(255, int(i + shift * 0.15))) for i in range(256)]
    b_lut = [max(0, min(255, int(i - shift))) for i in range(256)]
    r, g, b = rgb_img.split()
    return Image.merge("RGB", (r.point(r_lut), g.point(g_lut), b.point(b_lut)))


def apply_adjustments_and_filter(pil_img, adj):
    """Apply preset filter + brightness/contrast/saturation/sharpness/warmth to a PIL RGBA image."""
    if pil_img is None:
        return None
    if not adj:
        return pil_img.copy()

    flt = adj.get("filter", "original")
    flt_intensity = max(0.0, min(1.0, float(adj.get("filter_intensity", 1.0))))
    brightness = float(adj.get("brightness", 1.0))
    contrast = float(adj.get("contrast", 1.0))
    saturation = float(adj.get("saturation", 1.0))
    sharpness = float(adj.get("sharpness", 1.0))
    warmth = float(adj.get("warmth", 0.0))

    if (
        (flt == "original" or flt_intensity < 0.005)
        and abs(brightness - 1.0) < 0.01
        and abs(contrast - 1.0) < 0.01
        and abs(saturation - 1.0) < 0.01
        and abs(sharpness - 1.0) < 0.01
        and abs(warmth) < 0.5
    ):
        return pil_img.copy()

    rgba = pil_img if pil_img.mode == "RGBA" else pil_img.convert("RGBA")
    alpha = rgba.split()[3]
    rgb = rgba.convert("RGB")

    # 1. Preset Filter (with intensity blend)
    if flt != "original" and flt_intensity >= 0.005:
        base_rgb = rgb if flt_intensity < 0.995 else None
        if flt == "auto":
            rgb = ImageOps.autocontrast(rgb, cutoff=1)
            rgb = ImageEnhance.Color(rgb).enhance(1.12)
            rgb = ImageEnhance.Sharpness(rgb).enhance(1.10)
        elif flt == "vivid":
            rgb = ImageEnhance.Contrast(rgb).enhance(1.16)
            rgb = ImageEnhance.Color(rgb).enhance(1.38)
            rgb = ImageEnhance.Sharpness(rgb).enhance(1.15)
        elif flt == "bw":
            rgb = ImageOps.grayscale(rgb).convert("RGB")
            rgb = ImageEnhance.Contrast(rgb).enhance(1.12)
        elif flt == "warm":
            rgb = _apply_warmth(rgb, 24.0)
            rgb = ImageEnhance.Contrast(rgb).enhance(1.06)
            rgb = ImageEnhance.Color(rgb).enhance(1.08)
        elif flt == "cool":
            rgb = _apply_warmth(rgb, -24.0)
            rgb = ImageEnhance.Contrast(rgb).enhance(1.06)
            rgb = ImageEnhance.Color(rgb).enhance(1.05)
        if base_rgb is not None:
            rgb = Image.blend(base_rgb, rgb, flt_intensity)

    # 2. Live Manual Sliders
    if abs(brightness - 1.0) >= 0.01:
        rgb = ImageEnhance.Brightness(rgb).enhance(brightness)
    if abs(contrast - 1.0) >= 0.01:
        rgb = ImageEnhance.Contrast(rgb).enhance(contrast)
    if abs(saturation - 1.0) >= 0.01:
        rgb = ImageEnhance.Color(rgb).enhance(saturation)
    if abs(sharpness - 1.0) >= 0.01:
        rgb = ImageEnhance.Sharpness(rgb).enhance(sharpness)
    if abs(warmth) >= 0.5:
        rgb = _apply_warmth(rgb, warmth)

    out = rgb.convert("RGBA")
    out.putalpha(alpha)
    exif_bytes = pil_img.info.get("exif")
    if exif_bytes:
        out.info["exif"] = exif_bytes
    icc_bytes = pil_img.info.get("icc_profile")
    if icc_bytes:
        out.info["icc_profile"] = icc_bytes
    return out


def rotate_90(pil_img, clockwise=True):
    if clockwise:
        return pil_img.transpose(Image.Transpose.ROTATE_270)
    return pil_img.transpose(Image.Transpose.ROTATE_90)


def flip_image(pil_img, horizontal=True):
    if horizontal:
        return pil_img.transpose(Image.Transpose.FLIP_LEFT_RIGHT)
    return pil_img.transpose(Image.Transpose.FLIP_TOP_BOTTOM)


def _straighten_geometry(w, h, angle_deg):
    """Compute inner clean crop box (wr, hr, left, top) inside rotated bounds."""
    rad = math.radians(abs(angle_deg))
    sin_a = abs(math.sin(rad))
    cos_a = abs(math.cos(rad))
    w_long, h_short = (w, h) if w >= h else (h, w)
    if h_short <= 2.0 * sin_a * cos_a * w_long or abs(cos_a - sin_a) < 1e-6:
        x = 0.5 * h_short
        wr, hr = (x / sin_a, x / cos_a) if w >= h else (x / cos_a, x / sin_a)
    else:
        cos_2a = cos_a * cos_a - sin_a * sin_a
        wr = (w * cos_a - h * sin_a) / cos_2a
        hr = (h * cos_a - w * sin_a) / cos_2a
    return wr, hr


def straighten_image(pil_img, angle_deg):
    """Rotate by fine angle (-45..+45 deg) with bicubic interpolation and clean inner crop."""
    if abs(angle_deg) < 0.05:
        return pil_img.copy()
    w, h = pil_img.size
    rotated = pil_img.rotate(-angle_deg, resample=Image.Resampling.BICUBIC, expand=True)
    # Compute largest axis-aligned rectangle inside rotated image so there are no black corners
    wr, hr = _straighten_geometry(w, h, angle_deg)
    wr = max(16, min(int(round(wr)), rotated.width))
    hr = max(16, min(int(round(hr)), rotated.height))
    cx, cy = rotated.width / 2.0, rotated.height / 2.0
    left = max(0, int(round(cx - wr / 2.0)))
    top = max(0, int(round(cy - hr / 2.0)))
    return rotated.crop((left, top, min(rotated.width, left + wr), min(rotated.height, top + hr)))


def _map_strokes(strokes, point_fn, width_scale=1.0):
    """Return a deep-copied list of strokes with all image coordinates transformed by point_fn."""
    out = []
    for st in strokes:
        ns = copy.deepcopy(st)
        if "points" in ns:
            ns["points"] = [list(point_fn(p[0], p[1])) for p in ns["points"]]
        if "x1" in ns and "y1" in ns:
            ns["x1"], ns["y1"] = point_fn(ns["x1"], ns["y1"])
        if "x2" in ns and "y2" in ns:
            ns["x2"], ns["y2"] = point_fn(ns["x2"], ns["y2"])
        if width_scale != 1.0:
            if "width" in ns:
                ns["width"] = max(1.0, float(ns["width"]) * width_scale)
            if "font_size" in ns and ns["font_size"] is not None:
                ns["font_size"] = max(8, int(round(float(ns["font_size"]) * width_scale)))
        out.append(ns)
    return out


def transform_strokes_rotate_90(strokes, img_w, img_h, clockwise=True):
    if not strokes:
        return []
    if clockwise:
        return _map_strokes(strokes, lambda x, y: (img_h - y, x))
    return _map_strokes(strokes, lambda x, y: (y, img_w - x))


def transform_strokes_flip(strokes, img_w, img_h, horizontal=True):
    if not strokes:
        return []
    if horizontal:
        return _map_strokes(strokes, lambda x, y: (img_w - x, y))
    return _map_strokes(strokes, lambda x, y: (x, img_h - y))


def transform_strokes_crop(strokes, rect, img_w, img_h):
    if not strokes:
        return []
    x0 = max(0, min(img_w - 1, int(round(rect[0]))))
    y0 = max(0, min(img_h - 1, int(round(rect[1]))))
    return _map_strokes(strokes, lambda x, y: (x - x0, y - y0))


def transform_strokes_resize(strokes, old_w, old_h, new_w, new_h):
    if not strokes:
        return []
    sx = float(new_w) / max(1, old_w)
    sy = float(new_h) / max(1, old_h)
    return _map_strokes(strokes, lambda x, y: (x * sx, y * sy), width_scale=(sx + sy) / 2.0)


def transform_strokes_straighten(strokes, old_w, old_h, angle_deg, new_w=None, new_h=None):
    if not strokes or abs(angle_deg) < 0.05:
        return copy.deepcopy(strokes)
    rad = math.radians(angle_deg)
    cos_a = math.cos(rad)
    sin_a = math.sin(rad)
    # PIL rotate(expand=True) bounding box dimensions
    abs_cos = abs(cos_a)
    abs_sin = abs(sin_a)
    rot_w = int(math.ceil(old_w * abs_cos + old_h * abs_sin))
    rot_h = int(math.ceil(old_w * abs_sin + old_h * abs_cos))
    wr, hr = _straighten_geometry(old_w, old_h, angle_deg)
    wr = max(16, min(int(round(wr)), rot_w))
    hr = max(16, min(int(round(hr)), rot_h))
    if new_w is not None and new_h is not None:
        # Use exact cropped output size when available to match center offset
        wr, hr = new_w, new_h
    left = max(0, int(round(rot_w / 2.0 - wr / 2.0)))
    top = max(0, int(round(rot_h / 2.0 - hr / 2.0)))
    cx0, cy0 = old_w / 2.0, old_h / 2.0
    cx1, cy1 = rot_w / 2.0, rot_h / 2.0

    def _pt(x, y):
        dx, dy = x - cx0, y - cy0
        rx = dx * cos_a - dy * sin_a + cx1 - left
        ry = dx * sin_a + dy * cos_a + cy1 - top
        return (rx, ry)

    return _map_strokes(strokes, _pt)


def crop_image(pil_img, rect):
    """Crop PIL image using (x, y, w, h) in image pixel coordinates."""
    x, y, w, h = rect
    x0 = max(0, min(pil_img.width - 1, int(round(x))))
    y0 = max(0, min(pil_img.height - 1, int(round(y))))
    x1 = max(x0 + 1, min(pil_img.width, int(round(x + w))))
    y1 = max(y0 + 1, min(pil_img.height, int(round(y + h))))
    return pil_img.crop((x0, y0, x1, y1))


def resize_image(pil_img, new_w, new_h):
    nw = max(1, min(16384, int(new_w)))
    nh = max(1, min(16384, int(new_h)))
    return pil_img.resize((nw, nh), Image.Resampling.LANCZOS)


def hex_to_rgba(hex_color, alpha=1.0):
    h = hex_color.lstrip("#")
    if len(h) == 6:
        r = int(h[0:2], 16) / 255.0
        g = int(h[2:4], 16) / 255.0
        b = int(h[4:6], 16) / 255.0
        return (r, g, b, alpha)
    return (0.48, 0.11, 0.20, alpha)


def apply_blur_stroke_to_pil(pil_img, stroke):
    """Pixelate + softly blur a rectangular region on PIL image to obscure sensitive content."""
    x0 = int(round(min(stroke["x1"], stroke["x2"])))
    y0 = int(round(min(stroke["y1"], stroke["y2"])))
    x1 = int(round(max(stroke["x1"], stroke["x2"])))
    y1 = int(round(max(stroke["y1"], stroke["y2"])))

    x0 = max(0, min(pil_img.width - 1, x0))
    y0 = max(0, min(pil_img.height - 1, y0))
    x1 = max(x0 + 1, min(pil_img.width, x1))
    y1 = max(y0 + 1, min(pil_img.height, y1))
    rw = x1 - x0
    rh = y1 - y0
    if rw < 2 or rh < 2:
        return pil_img

    block = max(8, int(stroke.get("width", 14) * 1.4))
    region = pil_img.crop((x0, y0, x1, y1))
    small_w = max(1, rw // block)
    small_h = max(1, rh // block)
    pixelated = region.resize((small_w, small_h), Image.Resampling.BILINEAR).resize(
        (rw, rh), Image.Resampling.NEAREST
    )
    pixelated = pixelated.filter(ImageFilter.GaussianBlur(radius=1.2))
    out = pil_img.copy()
    out.paste(pixelated, (x0, y0))
    return out


def draw_stroke_on_cairo(ctx, stroke, scale_factor=1.0):
    """
    Draw a single vector markup stroke in image-coordinate space onto a Cairo context.
    Handles freehand, highlighter, arrow, rect, ellipse, text (PangoCairo Arabic+English),
    and blur preview frame.
    """
    tool = stroke.get("tool")
    color_hex = stroke.get("color", "#7a1c33")
    width = max(1.0, float(stroke.get("width", 6.0)))

    ctx.save()
    ctx.set_line_cap(cairo.LINE_CAP_ROUND)
    ctx.set_line_join(cairo.LINE_JOIN_ROUND)

    if tool == "freehand":
        pts = stroke.get("points", [])
        if len(pts) >= 2:
            ctx.set_source_rgba(*hex_to_rgba(color_hex, 1.0))
            ctx.set_line_width(width)
            ctx.move_to(pts[0][0], pts[0][1])
            for x, y in pts[1:]:
                ctx.line_to(x, y)
            ctx.stroke()
        elif len(pts) == 1:
            ctx.set_source_rgba(*hex_to_rgba(color_hex, 1.0))
            ctx.arc(pts[0][0], pts[0][1], width / 2.0, 0, math.tau)
            ctx.fill()

    elif tool == "highlighter":
        pts = stroke.get("points", [])
        hl_w = max(12.0, width * 2.8)
        if len(pts) >= 2:
            ctx.set_source_rgba(*hex_to_rgba(color_hex, 0.38))
            ctx.set_line_width(hl_w)
            ctx.move_to(pts[0][0], pts[0][1])
            for x, y in pts[1:]:
                ctx.line_to(x, y)
            ctx.stroke()
        elif len(pts) == 1:
            ctx.set_source_rgba(*hex_to_rgba(color_hex, 0.38))
            ctx.arc(pts[0][0], pts[0][1], hl_w / 2.0, 0, math.tau)
            ctx.fill()

    elif tool == "arrow":
        x1, y1 = stroke.get("x1", 0.0), stroke.get("y1", 0.0)
        x2, y2 = stroke.get("x2", 0.0), stroke.get("y2", 0.0)
        dx, dy = x2 - x1, y2 - y1
        length = math.hypot(dx, dy)
        if length >= 2.0:
            ctx.set_source_rgba(*hex_to_rgba(color_hex, 1.0))
            ctx.set_line_width(width)
            angle = math.atan2(dy, dx)
            head_len = max(16.0, width * 3.4)
            head_ang = math.radians(28)
            # Shorten shaft slightly so it meets arrowhead base cleanly
            shaft_x2 = x2 - math.cos(angle) * (head_len * 0.65)
            shaft_y2 = y2 - math.sin(angle) * (head_len * 0.65)
            ctx.move_to(x1, y1)
            ctx.line_to(shaft_x2, shaft_y2)
            ctx.stroke()

            p1x = x2 - head_len * math.cos(angle - head_ang)
            p1y = y2 - head_len * math.sin(angle - head_ang)
            p2x = x2 - head_len * math.cos(angle + head_ang)
            p2y = y2 - head_len * math.sin(angle + head_ang)
            ctx.move_to(x2, y2)
            ctx.line_to(p1x, p1y)
            ctx.line_to(p2x, p2y)
            ctx.close_path()
            ctx.fill()

    elif tool == "rect":
        x1, y1 = stroke.get("x1", 0.0), stroke.get("y1", 0.0)
        x2, y2 = stroke.get("x2", 0.0), stroke.get("y2", 0.0)
        rx, ry = min(x1, x2), min(y1, y2)
        rw, rh = abs(x2 - x1), abs(y2 - y1)
        if rw >= 1.0 and rh >= 1.0:
            ctx.set_source_rgba(*hex_to_rgba(color_hex, 1.0))
            ctx.set_line_width(width)
            ctx.rectangle(rx, ry, rw, rh)
            ctx.stroke()

    elif tool == "ellipse":
        x1, y1 = stroke.get("x1", 0.0), stroke.get("y1", 0.0)
        x2, y2 = stroke.get("x2", 0.0), stroke.get("y2", 0.0)
        cx, cy = (x1 + x2) / 2.0, (y1 + y2) / 2.0
        rx, ry = abs(x2 - x1) / 2.0, abs(y2 - y1) / 2.0
        if rx >= 1.0 and ry >= 1.0:
            ctx.set_source_rgba(*hex_to_rgba(color_hex, 1.0))
            ctx.set_line_width(width)
            ctx.save()
            ctx.translate(cx, cy)
            ctx.scale(rx, ry)
            ctx.arc(0.0, 0.0, 1.0, 0.0, math.tau)
            ctx.restore()
            ctx.stroke()

    elif tool == "text":
        txt = stroke.get("text", "")
        if txt:
            x, y = stroke.get("x1", 0.0), stroke.get("y1", 0.0)
            font_px = int(stroke.get("font_size") or max(18, int(round(width * 3.8))))
            layout = PangoCairo.create_layout(ctx)
            desc = Pango.FontDescription.from_string(f"Sans Bold {font_px}px")
            layout.set_font_description(desc)
            layout.set_text(txt, -1)
            ink, logical = layout.get_pixel_extents()
            tw = max(1, logical.width)
            th = max(1, logical.height)
            pad = max(6, int(font_px * 0.22))
            # Subtle dark pill backdrop for crisp legibility on any photo
            ctx.set_source_rgba(0.06, 0.08, 0.12, 0.58)
            ctx.rectangle(x - pad, y - pad, tw + pad * 2, th + pad * 2)
            ctx.fill()

            ctx.move_to(x, y)
            ctx.set_source_rgba(*hex_to_rgba(color_hex, 1.0))
            PangoCairo.show_layout(ctx, layout)

    elif tool == "blur_preview":
        x1, y1 = stroke.get("x1", 0.0), stroke.get("y1", 0.0)
        x2, y2 = stroke.get("x2", 0.0), stroke.get("y2", 0.0)
        rx, ry = min(x1, x2), min(y1, y2)
        rw, rh = abs(x2 - x1), abs(y2 - y1)
        if rw >= 1.0 and rh >= 1.0:
            ctx.set_source_rgba(0.06, 0.30, 0.36, 0.30)
            ctx.rectangle(rx, ry, rw, rh)
            ctx.fill_preserve()
            ctx.set_source_rgba(0.60, 0.96, 0.89, 0.95)
            ctx.set_line_width(max(2.0, 2.0 / max(scale_factor, 0.1)))
            ctx.set_dash([8.0 / max(scale_factor, 0.1), 5.0 / max(scale_factor, 0.1)])
            ctx.stroke()

    ctx.restore()


def composite_full_image(base_img, adjustments, strokes, straighten_angle=0.0):
    """Render full-resolution edited PIL RGBA image combining adjustments, blur, Cairo markup, and rotation."""
    if base_img is None:
        return None
    exif_bytes = base_img.info.get("exif")
    icc_bytes = base_img.info.get("icc_profile")
    img = apply_adjustments_and_filter(base_img, adjustments)

    # Apply blur/pixelate regions directly onto pixels first
    vector_strokes = []
    for st in strokes:
        if st.get("tool") == "blur":
            img = apply_blur_stroke_to_pil(img, st)
        else:
            vector_strokes.append(st)

    # Render Cairo vector markup (freehand, highlighter, arrows, shapes, Arabic/English text)
    if vector_strokes:
        surf = pil_to_cairo_surface(img)
        ctx = cairo.Context(surf)
        for st in vector_strokes:
            draw_stroke_on_cairo(ctx, st, scale_factor=1.0)
        img = cairo_surface_to_pil(surf)

    if abs(straighten_angle) >= 0.05:
        img = straighten_image(img, straighten_angle)

    if img is not None:
        if exif_bytes:
            img.info["exif"] = exif_bytes
        if icc_bytes:
            img.info["icc_profile"] = icc_bytes
    return img


class EditorHistory:
    """Undo/Redo history stack storing full editor states."""

    def __init__(self, max_steps=25):
        self.max_steps = max_steps
        self._undo = []
        self._redo = []

    def clear(self):
        self._undo.clear()
        self._redo.clear()

    def push(self, base_img, strokes, adjustments, straighten_angle=0.0):
        # Share the immutable base_img reference instead of duplicating full pixel buffers
        # on draw/adjustment steps; destructive ops assign a new PIL.Image instance.
        snap = (
            base_img,
            copy.deepcopy(strokes),
            copy.deepcopy(adjustments),
            float(straighten_angle),
        )
        self._undo.append(snap)
        if len(self._undo) > self.max_steps:
            self._undo.pop(0)
        self._redo.clear()

    def can_undo(self):
        return len(self._undo) > 0

    def can_redo(self):
        return len(self._redo) > 0

    def undo(self, cur_img, cur_strokes, cur_adj, cur_straighten=0.0):
        if not self._undo:
            return None
        self._redo.append((
            cur_img,
            copy.deepcopy(cur_strokes),
            copy.deepcopy(cur_adj),
            float(cur_straighten),
        ))
        return self._undo.pop()

    def redo(self, cur_img, cur_strokes, cur_adj, cur_straighten=0.0):
        if not self._redo:
            return None
        self._undo.append((
            cur_img,
            copy.deepcopy(cur_strokes),
            copy.deepcopy(cur_adj),
            float(cur_straighten),
        ))
        return self._redo.pop()


DIRECT_SAVE_EXTS = {
    ".png": "PNG",
    ".jpg": "JPEG",
    ".jpeg": "JPEG",
    ".webp": "WEBP",
    ".bmp": "BMP",
    ".tif": "TIFF",
    ".tiff": "TIFF",
    ".gif": "GIF",
}

NON_DIRECT_SAVE_EXTS = {
    ".svg", ".heif", ".heic", ".avif", ".jxl", ".ico",
    ".cr2", ".cr3", ".nef", ".arw", ".dng",
    ".raf", ".orf", ".rw2", ".raw", ".pef", ".srw",
}

EXIF_SUPPORTED_FORMATS = {"JPEG", "WEBP", "TIFF"}

FMT_DEFAULT_EXT = {
    "PNG": ".png",
    "JPEG": ".jpg",
    "WEBP": ".webp",
    "BMP": ".bmp",
    "TIFF": ".tiff",
    "GIF": ".gif",
}


def sanitize_image_filename(raw_name, fallback_name="image_edited.png", ext=".png"):
    """Strip path separators and '..' traversal tokens, and enforce container ext."""
    clean_ext = ext if str(ext).startswith(".") else f".{ext}"
    clean_ext = clean_ext.lower()

    def _clean(text):
        s = str(text or "").replace("\x00", "").strip().replace("\\", "/")
        parts = [p for p in s.split("/") if p and p not in (".", "..")]
        cand = parts[-1] if parts else ""
        while ".." in cand:
            cand = cand.replace("..", "")
        return cand.strip(" .")

    name = _clean(raw_name)
    if not name:
        name = _clean(fallback_name) or f"image_edited{clean_ext}"

    cur_ext = os.path.splitext(name)[1].lower()
    jpeg_alias = (clean_ext in (".jpg", ".jpeg") and cur_ext in (".jpg", ".jpeg"))
    tif_alias = (clean_ext in (".tif", ".tiff") and cur_ext in (".tif", ".tiff"))
    if cur_ext != clean_ext and not jpeg_alias and not tif_alias:
        stem = os.path.splitext(name)[0].strip(" .")
        if not stem:
            fb = _clean(fallback_name) or "image_edited"
            stem = os.path.splitext(fb)[0].strip(" .") or "image_edited"
        name = f"{stem}{clean_ext}"
    return name


def _is_animated_image_file(path):
    """Return True if path is a multi-frame animated GIF/WebP image."""
    if not path or not os.path.isfile(path):
        return False
    ext = os.path.splitext(path)[1].lower()
    if ext not in (".gif", ".webp"):
        return False
    try:
        with Image.open(path) as im:
            return bool(getattr(im, "is_animated", False) and getattr(im, "n_frames", 1) > 1)
    except Exception:
        return False


def can_overwrite_in_place(path, is_animated=False):
    """Return True only when path can be safely overwritten in its original container format."""
    if not path:
        return False
    ext = os.path.splitext(path)[1].lower()
    if ext in NON_DIRECT_SAVE_EXTS or ext not in DIRECT_SAVE_EXTS:
        return False
    if ext in (".gif", ".webp") and (is_animated or _is_animated_image_file(path)):
        return False
    return True


def _unique_png_copy_path(orig_path):
    """Return a non-destructive .png destination path alongside orig_path."""
    stem, _ = os.path.splitext(orig_path)
    cand = f"{stem}.png"
    if not os.path.exists(cand):
        return cand
    idx = 1
    while True:
        suffix = "_edited" if idx == 1 else f"_edited_{idx}"
        cand = f"{stem}{suffix}.png"
        if not os.path.exists(cand):
            return cand
        idx += 1


def sanitize_exif_for_save(raw_exif, size=None):
    """Preserve safe camera EXIF metadata while stripping embedded IFD1 preview thumbnails
    and resetting Orientation/dimensions so blurred or cropped images never leak the original."""
    if not raw_exif:
        return None
    try:
        exif = Image.Exif()
        exif.load(raw_exif)
        clean = Image.Exif()
        for tag, val in exif.items():
            # Strip Orientation (reset below) and any IFD0 thumbnail/sub-IFD pointer tags
            if tag in (0x0112, 0x0201, 0x0202, 0x8769, 0x8825, 0xA005):
                continue
            clean[tag] = val
        # Pixels are already exif-transposed before editing/saving
        clean[0x0112] = 1
        try:
            exif_ifd = exif.get_ifd(0x8769)
            if exif_ifd:
                sub = dict(exif_ifd)
                # Remove MakerNote (0x927C) which some cameras use to embed full preview JPEGs
                sub.pop(0x927C, None)
                if size and len(size) == 2:
                    if 0xA002 in sub:
                        sub[0xA002] = int(size[0])
                    if 0xA003 in sub:
                        sub[0xA003] = int(size[1])
                if sub:
                    clean[0x8769] = sub
        except Exception:
            pass
        try:
            gps_ifd = exif.get_ifd(0x8825)
            if gps_ifd:
                clean[0x8825] = dict(gps_ifd)
        except Exception:
            pass
        return clean.tobytes()
    except Exception:
        # Never fall back to raw unparsed EXIF bytes because they may embed an unredacted thumbnail
        return None


def save_pil_image(pil_img, dest_path, fmt=None, quality=92, exif_bytes=None):
    """Save PIL Image atomically in PNG/JPEG/WebP/TIFF/BMP/GIF, preserving EXIF and preventing format corruption."""
    target_path = dest_path
    ext = os.path.splitext(target_path)[1].lower()

    if fmt:
        fmt = fmt.upper()
        if fmt == "JPG":
            fmt = "JPEG"
        # Never write PNG/raster bytes under an incompatible container extension
        if ext in NON_DIRECT_SAVE_EXTS or (ext == ".gif" and fmt != "GIF"):
            target_path = _unique_png_copy_path(target_path)
            fmt = "PNG"
        else:
            expected_ext = FMT_DEFAULT_EXT.get(fmt)
            if not expected_ext:
                fmt = "PNG"
                expected_ext = ".png"
            if DIRECT_SAVE_EXTS.get(ext) != fmt:
                target_path = f"{os.path.splitext(target_path)[0]}{expected_ext}"
    else:
        if not can_overwrite_in_place(target_path):
            target_path = _unique_png_copy_path(target_path)
            fmt = "PNG"
        else:
            fmt = DIRECT_SAVE_EXTS[ext]

    dest_dir = os.path.dirname(os.path.abspath(target_path))
    os.makedirs(dest_dir, exist_ok=True)

    raw_exif = exif_bytes if exif_bytes is not None else pil_img.info.get("exif")
    safe_exif = sanitize_exif_for_save(raw_exif, size=pil_img.size)
    icc_profile = pil_img.info.get("icc_profile")
    save_kwargs = {}
    if safe_exif and fmt in EXIF_SUPPORTED_FORMATS:
        save_kwargs["exif"] = safe_exif
    if icc_profile and fmt in ("JPEG", "PNG", "WEBP", "TIFF"):
        save_kwargs["icc_profile"] = icc_profile

    tmp_path = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="wb",
            dir=dest_dir,
            prefix=".sadeem-save-",
            suffix=f".{fmt.lower()}",
            delete=False,
        ) as tf:
            tmp_path = tf.name

        if fmt == "JPEG":
            bg = Image.new("RGB", pil_img.size, (255, 255, 255))
            if pil_img.mode == "RGBA":
                bg.paste(pil_img, mask=pil_img.split()[3])
            else:
                bg.paste(pil_img.convert("RGB"))
            bg.save(tmp_path, format="JPEG", quality=quality, optimize=True, **save_kwargs)
        elif fmt == "WEBP":
            pil_img.save(tmp_path, format="WEBP", quality=quality, method=4, **save_kwargs)
        elif fmt == "PNG":
            png_kw = {"icc_profile": icc_profile} if icc_profile else {}
            pil_img.save(tmp_path, format="PNG", optimize=True, **png_kw)
        else:
            pil_img.save(tmp_path, format=fmt, **save_kwargs)

        try:
            if os.path.exists(target_path):
                os.chmod(tmp_path, stat.S_IMODE(os.stat(target_path).st_mode))
            else:
                os.chmod(tmp_path, 0o644)
        except OSError:
            pass

        os.replace(tmp_path, target_path)
        tmp_path = None
        return target_path
    finally:
        if tmp_path and os.path.exists(tmp_path):
            try:
                os.unlink(tmp_path)
            except OSError:
                pass


def copy_pil_to_clipboard(pil_img, display=None):
    """Copy a PIL Image as PNG bytes into the GTK4 system clipboard."""
    if display is None:
        display = Gdk.Display.get_default()
    if not display:
        raise RuntimeError("No display available")
    buf = io.BytesIO()
    pil_img.save(buf, format="PNG")
    png_bytes = GLib.Bytes.new(buf.getvalue())
    provider = Gdk.ContentProvider.new_for_bytes("image/png", png_bytes)
    clipboard = display.get_clipboard()
    clipboard.set_content(provider)
