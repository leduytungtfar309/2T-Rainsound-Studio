"""Countdown clock variants & two-icon row renderer for the Intro Scene (9 studio clock styles)."""
import math
from pathlib import Path
from typing import Dict, Tuple
from PIL import Image, ImageDraw, ImageFilter, ImageFont


_SEGMENTS_MAP = {
    "0": ("a", "b", "c", "d", "e", "f"),
    "1": ("b", "c"),
    "2": ("a", "b", "g", "e", "d"),
    "3": ("a", "b", "g", "c", "d"),
    "4": ("f", "g", "b", "c"),
    "5": ("a", "f", "g", "c", "d"),
    "6": ("a", "f", "e", "d", "c", "g"),
    "7": ("a", "b", "c"),
    "8": ("a", "b", "c", "d", "e", "f", "g"),
    "9": ("a", "b", "c", "d", "f", "g"),
    "S": ("a", "f", "g", "c", "d"),
    "E": ("a", "f", "g", "e", "d"),
    "C": ("a", "f", "e", "d"),
}


def _is_default_white(rgba: tuple) -> bool:
    return len(rgba) >= 3 and rgba[0] >= 245 and rgba[1] >= 245 and rgba[2] >= 245


def _draw_7seg_digit(
    draw: ImageDraw.ImageDraw,
    ch: str,
    x0: float,
    y0: float,
    w: float,
    h: float,
    t: float,
    fill: tuple,
    highlight: tuple = None,
    slant: float = 0.0,
):
    segs = _SEGMENTS_MAP.get(ch)
    if not segs:
        return
    half_h = h / 2.0
    gap = max(1.5, t * 0.24)
    half_t = t / 2.0

    def _pt(px: float, py: float):
        # Apply horizontal slant relative to vertical center
        sx = px + (half_h - py) * slant
        return (x0 + sx, y0 + py)

    def _horiz(y_center: float):
        l = t * 0.65 + gap
        r = w - t * 0.65 - gap
        return [
            _pt(l, y_center - half_t),
            _pt(r, y_center - half_t),
            _pt(r + half_t * 0.85, y_center),
            _pt(r, y_center + half_t),
            _pt(l, y_center + half_t),
            _pt(l - half_t * 0.85, y_center),
        ]

    def _vert(x_center: float, top_y: float, bot_y: float):
        ty = top_y + gap
        by = bot_y - gap
        return [
            _pt(x_center, ty - half_t * 0.75),
            _pt(x_center + half_t, ty + half_t * 0.2),
            _pt(x_center + half_t, by - half_t * 0.2),
            _pt(x_center, by + half_t * 0.75),
            _pt(x_center - half_t, by - half_t * 0.2),
            _pt(x_center - half_t, ty + half_t * 0.2),
        ]

    poly_map = {
        "a": _horiz(half_t),
        "g": _horiz(half_h),
        "d": _horiz(h - half_t),
        "f": _vert(half_t, half_t, half_h),
        "b": _vert(w - half_t, half_t, half_h),
        "e": _vert(half_t, half_h, h - half_t),
        "c": _vert(w - half_t, half_h, h - half_t),
    }

    for s in segs:
        poly = poly_map[s]
        draw.polygon(poly, fill=fill)
        if highlight is not None and len(poly) >= 4:
            # Subtle inner specular bevel along top edge
            draw.line([poly[0], poly[1]], fill=highlight, width=max(1, int(t * 0.16)))


def _draw_7seg_number(
    draw: ImageDraw.ImageDraw,
    text: str,
    cx: float,
    cy: float,
    digit_h: float,
    fill: tuple,
    highlight: tuple = None,
    slant: float = 0.0,
):
    digits = [c for c in text if c in _SEGMENTS_MAP]
    if not digits:
        return
    dw = digit_h * 0.56
    t = max(3.0, digit_h * 0.13)
    spacing = digit_h * 0.18
    total_w = len(digits) * dw + (len(digits) - 1) * spacing
    start_x = cx - total_w / 2.0
    start_y = cy - digit_h / 2.0
    for idx, ch in enumerate(digits):
        _draw_7seg_digit(
            draw,
            ch,
            start_x + idx * (dw + spacing),
            start_y,
            dw,
            digit_h,
            t,
            fill=fill,
            highlight=highlight,
            slant=slant,
        )


def _render_cyber_ring_tile(
    diameter: int,
    countdown_value: int,
    countdown_start: int,
    sub_progress: float,
    number_color: tuple,
) -> Image.Image:
    """Variant 1: Neon Cyan 10-Segment Ring + Inner HUD Arcs + Beveled 7-Segment LED."""
    ss = 2
    sz = max(64, diameter * ss)
    tile = Image.new("RGBA", (sz, sz), (0, 0, 0, 0))
    draw = ImageDraw.Draw(tile)
    cx = cy = sz / 2.0

    accent = (24, 248, 255, 255) if _is_default_white(number_color) else (
        number_color[0], number_color[1], number_color[2], 255
    )
    dim_seg = (accent[0], accent[1], accent[2], 42)
    inner_col = (int(accent[0] * 0.72), int(accent[1] * 0.85), int(accent[2] * 0.92), 215)
    bevel_hi = (min(255, accent[0] + 95), min(255, accent[1] + 95), min(255, accent[2] + 95), 210)

    # Outer segmented ring (10 crisp segments)
    pad = sz * 0.055
    outer_w = max(4, int(sz * 0.068))
    outer_box = [pad, pad, sz - pad, sz - pad]
    n_segs = max(4, min(12, max(10, int(countdown_start))))
    active_segs = max(0, min(n_segs, int(round((countdown_value / max(1, countdown_start)) * n_segs))))
    seg_span = 360.0 / n_segs
    gap_deg = 3.2

    for i in range(n_segs):
        a0 = -90.0 + i * seg_span + gap_deg / 2.0
        a1 = -90.0 + (i + 1) * seg_span - gap_deg / 2.0
        col = accent if i < active_segs else dim_seg
        draw.arc(outer_box, start=a0, end=a1, fill=col, width=outer_w)

    # Inner thinner rotating HUD accent arcs (3 curved arcs)
    in_pad = pad + outer_w + sz * 0.022
    in_box = [in_pad, in_pad, sz - in_pad, sz - in_pad]
    in_w = max(2, int(sz * 0.022))
    rot = sub_progress * 36.0
    for base_deg, span in ((-90.0, 58.0), (50.0, 62.0), (168.0, 60.0)):
        draw.arc(in_box, start=base_deg + rot, end=base_deg + rot + span, fill=inner_col, width=in_w)

    # 7-Segment LED digital numeral in center
    num_str = str(max(0, int(countdown_value)))
    digit_h = sz * (0.34 if len(num_str) >= 2 else 0.38)
    _draw_7seg_number(draw, num_str, cx, cy, digit_h, fill=accent, highlight=bevel_hi, slant=0.0)

    return tile.resize((diameter, diameter), Image.Resampling.LANCZOS)


def _render_radar_sweep_tile(
    diameter: int,
    countdown_value: int,
    countdown_start: int,
    sub_progress: float,
    number_color: tuple,
) -> Image.Image:
    """Variant 2: Warm Peach-Gold Sweeping Arc + Glowing Radar Light Beam + Slanted 7-Segment LED."""
    ss = 2
    sz = max(64, diameter * ss)
    tile = Image.new("RGBA", (sz, sz), (0, 0, 0, 0))
    draw = ImageDraw.Draw(tile)
    cx = cy = sz / 2.0

    accent = (245, 174, 124, 255) if _is_default_white(number_color) else (
        number_color[0], number_color[1], number_color[2], 255
    )

    pad = sz * 0.07
    ring_w = max(4, int(sz * 0.064))
    box = [pad, pad, sz - pad, sz - pad]

    # Sweep angle advances clockwise across each second (0..360 deg), starting at -90 deg (12 o'clock)
    frac = max(0.08, min(1.0, 1.0 - sub_progress))
    sweep_end = -90.0 + frac * 360.0

    # Soft glowing radar light wedge trailing behind sweep_end
    cone_deg = 54.0
    steps = 18
    cone_box = [pad + ring_w * 0.35, pad + ring_w * 0.35, sz - pad - ring_w * 0.35, sz - pad - ring_w * 0.35]
    for k in range(steps):
        t0 = k / float(steps)
        t1 = (k + 1) / float(steps)
        a_start = sweep_end - cone_deg * (1.0 - t0)
        a_end = sweep_end - cone_deg * (1.0 - t1) + 0.8
        alpha = int(round((t1 ** 1.8) * 76))
        if alpha > 0:
            draw.pieslice(cone_box, start=a_start, end=a_end, fill=(accent[0], accent[1], accent[2], alpha))

    # Faint remaining track ring + bold glowing progress arc
    draw.arc(box, start=0, end=360, fill=(accent[0], accent[1], accent[2], 28), width=max(2, ring_w // 2))
    draw.arc(box, start=-90.0, end=sweep_end, fill=accent, width=ring_w)

    # Slanted 7-segment digital numeral
    num_str = str(max(0, int(countdown_value)))
    digit_h = sz * (0.34 if len(num_str) >= 2 else 0.40)
    _draw_7seg_number(draw, num_str, cx, cy, digit_h, fill=accent, highlight=None, slant=0.14)

    return tile.resize((diameter, diameter), Image.Resampling.LANCZOS)


def _render_vintage_film_tile(
    diameter: int,
    countdown_value: int,
    countdown_start: int,
    sub_progress: float,
    font: ImageFont.FreeTypeFont,
    number_color: tuple,
) -> Image.Image:
    """Variant 3: Classic Vintage Cinema Film Leader (Circular retro disc, crosshairs, sweeping shadow wipe)."""
    ss = 2
    sz = max(64, diameter * ss)
    tile = Image.new("RGBA", (sz, sz), (0, 0, 0, 0))
    draw = ImageDraw.Draw(tile)
    cx = cy = sz / 2.0

    pad = sz * 0.045
    outer_box = [pad, pad, sz - pad, sz - pad]

    # Vintage olive-sage film base inside circular medallion
    draw.ellipse(outer_box, fill=(176, 182, 154, 232))

    # Sweeping darker radar-shadow sector (vintage cinema countdown wipe)
    sweep_deg = -90.0 + max(0.02, min(0.99, sub_progress)) * 360.0
    draw.pieslice(outer_box, start=-90.0, end=sweep_deg, fill=(138, 144, 118, 225))

    # Subtle vertical vintage film scratches clipped inside circle via alpha_composite
    scratch_layer = Image.new("RGBA", (sz, sz), (0, 0, 0, 0))
    s_draw = ImageDraw.Draw(scratch_layer)
    for frac_x, a in ((0.22, 46), (0.37, 32), (0.68, 42), (0.81, 30)):
        sx = int(sz * frac_x)
        s_draw.line([(sx, 0), (sx, sz)], fill=(248, 248, 232, a), width=max(1, ss))
    mask = Image.new("L", (sz, sz), 0)
    ImageDraw.Draw(mask).ellipse(outer_box, fill=255)
    clipped_scratches = Image.new("RGBA", (sz, sz), (0, 0, 0, 0))
    clipped_scratches.paste(scratch_layer, (0, 0), mask)
    tile = Image.alpha_composite(tile, clipped_scratches)
    draw = ImageDraw.Draw(tile)

    # Classic dark film crosshairs (vertical + horizontal center lines)
    ch_w = max(2, int(sz * 0.012))
    draw.line([(cx, pad), (cx, sz - pad)], fill=(54, 58, 46, 195), width=ch_w)
    draw.line([(pad, cy), (sz - pad, cy)], fill=(54, 58, 46, 195), width=ch_w)

    # Crisp cream-ivory outer & inner cinema leader rings
    ring_col = (248, 246, 226, 250) if _is_default_white(number_color) else (
        number_color[0], number_color[1], number_color[2], 250
    )
    ring_w = max(3, int(sz * 0.026))
    draw.ellipse(outer_box, outline=ring_col, width=ring_w)
    in_pad = sz * 0.14
    draw.ellipse([in_pad, in_pad, sz - in_pad, sz - in_pad], outline=(248, 246, 226, 125), width=max(2, ring_w // 2))

    # Bold centered retro numeral
    num_str = str(max(0, int(countdown_value)))
    try:
        big_font = ImageFont.truetype(font.path, size=max(24, int(sz * 0.44))) if hasattr(font, "path") and font.path else font
    except Exception:
        big_font = font
    bb = draw.textbbox((0, 0), num_str, font=big_font)
    tw, th = bb[2] - bb[0], bb[3] - bb[1]
    draw.text((cx - tw / 2.0 - bb[0], cy - th / 2.0 - bb[1]), num_str, font=big_font, fill=ring_col)

    return tile.resize((diameter, diameter), Image.Resampling.LANCZOS)


def _render_tahoe_glass_tile(
    diameter: int,
    countdown_value: int,
    countdown_start: int,
    sub_progress: float,
    font: ImageFont.FreeTypeFont,
    number_color: tuple,
) -> Image.Image:
    """Variant 4: macOS Tahoe Liquid Glass minimal frosted disc + smooth luminous ring."""
    ss = 2
    sz = max(64, diameter * ss)
    tile = Image.new("RGBA", (sz, sz), (0, 0, 0, 0))
    draw = ImageDraw.Draw(tile)
    cx = cy = sz / 2.0

    accent = (100, 210, 255, 255) if _is_default_white(number_color) else (
        number_color[0], number_color[1], number_color[2], 255
    )
    pad = sz * 0.065
    box = [pad, pad, sz - pad, sz - pad]

    # Frosted dark-glass inner disc + subtle top specular rim
    draw.ellipse(box, fill=(28, 42, 68, 128), outline=(255, 255, 255, 68), width=max(2, int(sz * 0.012)))
    ring_w = max(4, int(sz * 0.042))
    draw.arc(box, start=0, end=360, fill=(255, 255, 255, 36), width=ring_w)

    # Smooth progress arc draining smoothly across each second
    frac = max(0.05, min(1.0, 1.0 - sub_progress))
    draw.arc(box, start=-90.0, end=-90.0 + frac * 360.0, fill=accent, width=ring_w)

    # Crisp centered numeral
    num_str = str(max(0, int(countdown_value)))
    try:
        big_font = ImageFont.truetype(font.path, size=max(24, int(sz * 0.42))) if hasattr(font, "path") and font.path else font
    except Exception:
        big_font = font
    bb = draw.textbbox((0, 0), num_str, font=big_font)
    tw, th = bb[2] - bb[0], bb[3] - bb[1]
    txt_col = (248, 252, 255, 255) if _is_default_white(number_color) else number_color
    draw.text((cx - tw / 2.0 - bb[0], cy - th / 2.0 - bb[1]), num_str, font=big_font, fill=txt_col)

    return tile.resize((diameter, diameter), Image.Resampling.LANCZOS)


def _render_tick_dial_sec_tile(
    diameter: int,
    countdown_value: int,
    countdown_start: int,
    sub_progress: float,
    number_color: tuple,
) -> Image.Image:
    """Variant 5: 60-Tick Radial Digital Dial with crisp 7-segment numeral + 'SEC' subtitle."""
    ss = 2
    sz = max(64, diameter * ss)
    tile = Image.new("RGBA", (sz, sz), (0, 0, 0, 0))
    draw = ImageDraw.Draw(tile)
    cx = cy = sz / 2.0

    active_col = (255, 255, 255, 255) if _is_default_white(number_color) else (
        number_color[0], number_color[1], number_color[2], 255
    )
    dim_col = (145, 152, 164, 130)

    total_ticks = 60
    r_outer = sz * 0.455
    r_inner = sz * 0.355
    tick_w = max(2, int(sz * 0.017))

    # Active ticks proportional to remaining countdown (plus smooth sub-second pulse)
    total_sec = max(1.0, float(max(1, countdown_start)))
    rem_frac = max(0.0, min(1.0, (float(countdown_value) - sub_progress * 0.85) / total_sec))
    active_ticks = max(2, int(round(rem_frac * total_ticks))) if countdown_value > 0 else 0

    for i in range(total_ticks):
        ang = math.radians(-90.0 + i * (360.0 / total_ticks))
        ca, sa = math.cos(ang), math.sin(ang)
        p0 = (cx + r_inner * ca, cy + r_inner * sa)
        p1 = (cx + r_outer * ca, cy + r_outer * sa)
        is_lit = i < active_ticks
        col = active_col if is_lit else dim_col
        draw.line([p0, p1], fill=col, width=tick_w)
        # Rounded caps on each tick bar
        cap_r = tick_w / 2.0
        draw.ellipse([p0[0] - cap_r, p0[1] - cap_r, p0[0] + cap_r, p0[1] + cap_r], fill=col)
        draw.ellipse([p1[0] - cap_r, p1[1] - cap_r, p1[0] + cap_r, p1[1] + cap_r], fill=col)

    # Big centered 7-segment numeral (slightly above center)
    num_str = str(max(0, int(countdown_value)))
    digit_h = sz * (0.28 if len(num_str) == 1 else 0.25)
    _draw_7seg_number(
        draw,
        num_str,
        cx=cx,
        cy=cy - sz * 0.075,
        digit_h=digit_h,
        fill=active_col,
        highlight=(255, 255, 255, 210),
    )

    # Crisp 7-segment 'SEC' label directly below numeral
    _draw_7seg_number(
        draw,
        "SEC",
        cx=cx,
        cy=cy + sz * 0.175,
        digit_h=sz * 0.105,
        fill=(active_col[0], active_col[1], active_col[2], 230),
    )

    return tile.resize((diameter, diameter), Image.Resampling.LANCZOS)


def _render_stopwatch_tile(
    diameter: int,
    countdown_value: int,
    countdown_start: int,
    sub_progress: float,
    font: ImageFont.FreeTypeFont,
    number_color: tuple,
) -> Image.Image:
    """Variant 6: Minimalist Pure-White Stopwatch (knurled top crown, side pusher, 12 ticks, sweeping second hand)."""
    ss = 2
    sz = max(64, diameter * ss)
    tile = Image.new("RGBA", (sz, sz), (0, 0, 0, 0))
    draw = ImageDraw.Draw(tile)

    fg = (255, 255, 255, 255) if _is_default_white(number_color) else (
        number_color[0], number_color[1], number_color[2], 255
    )
    num_col = (196, 202, 212, 238) if _is_default_white(number_color) else (
        int(number_color[0] * 0.8), int(number_color[1] * 0.8), int(number_color[2] * 0.8), 238
    )

    # Shift circle slightly downward to accommodate top crown button cleanly inside square tile
    cx = sz * 0.50
    cy = sz * 0.57
    radius = sz * 0.365
    bezel_w = max(4, int(sz * 0.040))

    # 1. Top crown neck + knurled rectangular crown cap
    neck_w = sz * 0.068
    neck_h = sz * 0.088
    neck_top = cy - radius - neck_h + bezel_w * 0.3
    draw.rectangle([cx - neck_w / 2.0, neck_top, cx + neck_w / 2.0, cy - radius + bezel_w * 0.4], fill=fg)

    cap_w = sz * 0.148
    cap_h = sz * 0.072
    cap_top = neck_top - cap_h + 2
    cap_rect = [cx - cap_w / 2.0, cap_top, cx + cap_w / 2.0, cap_top + cap_h]
    draw.rounded_rectangle(cap_rect, radius=max(2, int(sz * 0.012)), fill=fg)
    # Subtle vertical knurling grooves on crown cap
    for k in range(-3, 4):
        kx = cx + k * (cap_w * 0.11)
        draw.line([(kx, cap_top + cap_h * 0.18), (kx, cap_top + cap_h * 0.82)], fill=(20, 24, 32, 210), width=max(1, int(sz * 0.006)))

    # 2. Upper-right 45-degree side start/lap pusher button
    ang45 = math.radians(-45.0)
    ux, uy = math.cos(ang45), math.sin(ang45)
    px, py = -uy, ux  # perpendicular vector
    stem_in = radius - bezel_w * 0.2
    stem_out = radius + sz * 0.075
    sw = sz * 0.026
    stem_poly = [
        (cx + ux * stem_in - px * sw, cy + uy * stem_in - py * sw),
        (cx + ux * stem_in + px * sw, cy + uy * stem_in + py * sw),
        (cx + ux * stem_out + px * sw, cy + uy * stem_out + py * sw),
        (cx + ux * stem_out - px * sw, cy + uy * stem_out - py * sw),
    ]
    draw.polygon(stem_poly, fill=fg)
    pw = sz * 0.058
    ph = sz * 0.036
    p_base = stem_out - 2
    p_tip = stem_out + ph
    pusher_poly = [
        (cx + ux * p_base - px * pw, cy + uy * p_base - py * pw),
        (cx + ux * p_base + px * pw, cy + uy * p_base + py * pw),
        (cx + ux * p_tip + px * pw, cy + uy * p_tip + py * pw),
        (cx + ux * p_tip - px * pw, cy + uy * p_tip - py * pw),
    ]
    draw.polygon(pusher_poly, fill=fg)

    # 3. Bold outer stopwatch ring bezel
    box = [cx - radius, cy - radius, cx + radius, cy + radius]
    draw.ellipse(box, fill=(0, 0, 0, 175), outline=fg, width=bezel_w)

    # 4. 12 radial inner dial ticks (1..11; 12 o'clock sits behind top hand)
    t_out = radius - bezel_w * 1.15
    t_in = t_out - sz * 0.048
    t_w = max(2, int(sz * 0.011))
    for i in range(12):
        a = math.radians(-90.0 + i * 30.0)
        ca, sa = math.cos(a), math.sin(a)
        draw.line(
            [(cx + t_in * ca, cy + t_in * sa), (cx + t_out * ca, cy + t_out * sa)],
            fill=(fg[0], fg[1], fg[2], 225),
            width=t_w,
        )

    # 5. Centered bold numeral inside stopwatch face
    num_str = str(max(0, int(countdown_value)))
    try:
        big_font = ImageFont.truetype(font.path, size=max(24, int(sz * 0.30))) if hasattr(font, "path") and font.path else font
    except Exception:
        big_font = font
    bb = draw.textbbox((0, 0), num_str, font=big_font)
    tw, th = bb[2] - bb[0], bb[3] - bb[1]
    draw.text((cx - tw / 2.0 - bb[0], cy - th / 2.0 - bb[1]), num_str, font=big_font, fill=num_col)

    # 6. Sweeping second hand rotating smoothly clockwise per second
    hand_deg = -90.0 + sub_progress * 360.0
    ha = math.radians(hand_deg)
    hand_len = radius - bezel_w * 1.05
    draw.line(
        [(cx, cy), (cx + hand_len * math.cos(ha), cy + hand_len * math.sin(ha))],
        fill=fg,
        width=max(2, int(sz * 0.015)),
    )
    dot_r = max(2.5, sz * 0.016)
    draw.ellipse([cx - dot_r, cy - dot_r, cx + dot_r, cy + dot_r], fill=fg)

    return tile.resize((diameter, diameter), Image.Resampling.LANCZOS)


def _render_flip_clock_tile(
    diameter: int,
    countdown_value: int,
    countdown_start: int,
    sub_progress: float,
    font: ImageFont.FreeTypeFont,
    number_color: tuple,
) -> Image.Image:
    """Variant 7: Dual-Card Split-Flap Mechanical Flip Clock ('06', '10', ...) with realistic fold shadow."""
    ss = 2
    out_w = max(96, int(round(diameter * 1.52)))
    out_h = max(64, int(round(diameter * 0.96)))
    w = out_w * ss
    h = out_h * ss
    tile = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(tile)

    num_str = f"{max(0, min(99, int(countdown_value))):02d}"
    gap = int(w * 0.055)
    pad_x = int(w * 0.03)
    pad_y = int(h * 0.04)
    card_w = (w - pad_x * 2 - gap) // 2
    card_h = h - pad_y * 2
    corner_r = max(8, int(card_w * 0.095))
    mid_y = pad_y + card_h // 2

    top_card_col = (224, 228, 234, 250)
    bot_card_col = (146, 152, 162, 250)
    top_txt_col = (255, 255, 255, 255) if _is_default_white(number_color) else (
        number_color[0], number_color[1], number_color[2], 255
    )
    bot_txt_col = (226, 230, 236, 242) if _is_default_white(number_color) else (
        int(number_color[0] * 0.88), int(number_color[1] * 0.88), int(number_color[2] * 0.88), 245
    )

    try:
        big_font = ImageFont.truetype(font.path, size=max(32, int(card_h * 0.72))) if hasattr(font, "path") and font.path else font
    except Exception:
        big_font = font

    for idx, ch in enumerate(num_str):
        cx0 = pad_x + idx * (card_w + gap)
        cy0 = pad_y

        # Render full single card on a local buffer so top/bottom halves share identical crisp rounded corners
        card = Image.new("RGBA", (card_w, card_h), (0, 0, 0, 0))
        c_mask = Image.new("L", (card_w, card_h), 0)
        ImageDraw.Draw(c_mask).rounded_rectangle([0, 0, card_w - 1, card_h - 1], radius=corner_r, fill=255)

        half_h = card_h // 2
        c_draw = ImageDraw.Draw(card)
        c_draw.rectangle([0, 0, card_w, half_h], fill=top_card_col)
        c_draw.rectangle([0, half_h, card_w, card_h], fill=bot_card_col)

        # Draw crisp centered glyph split subtly between bright upper half and shaded lower half
        bb = c_draw.textbbox((0, 0), ch, font=big_font)
        tw, th = bb[2] - bb[0], bb[3] - bb[1]
        tx = (card_w - tw) / 2.0 - bb[0]
        ty = (card_h - th) / 2.0 - bb[1]

        top_glyph = Image.new("RGBA", (card_w, card_h), (0, 0, 0, 0))
        ImageDraw.Draw(top_glyph).text((tx, ty), ch, font=big_font, fill=top_txt_col)
        bot_glyph = Image.new("RGBA", (card_w, card_h), (0, 0, 0, 0))
        ImageDraw.Draw(bot_glyph).text((tx, ty), ch, font=big_font, fill=bot_txt_col)

        # Composite upper & lower glyph halves cleanly across hinge
        card.alpha_composite(top_glyph.crop((0, 0, card_w, half_h)), dest=(0, 0))
        card.alpha_composite(bot_glyph.crop((0, half_h, card_w, card_h)), dest=(0, half_h))

        # Subtle mechanical flip-flap motion on units card at the start of each second
        if idx == 1 and 0.02 < sub_progress < 0.34:
            fold_t = (sub_progress - 0.02) / 0.32  # 0..1
            shadow_alpha = int(85 * math.sin(fold_t * math.pi))
            flap_h = max(4, int(half_h * abs(math.cos(fold_t * math.pi))))
            sh_ov = Image.new("RGBA", (card_w, card_h), (0, 0, 0, 0))
            sh_d = ImageDraw.Draw(sh_ov)
            if fold_t < 0.5:
                sh_d.rectangle([0, half_h - flap_h, card_w, half_h], fill=(20, 24, 34, shadow_alpha))
            else:
                sh_d.rectangle([0, half_h, card_w, half_h + flap_h], fill=(12, 16, 24, shadow_alpha))
            card = Image.alpha_composite(card, sh_ov)

        # Horizontal split-hinge divider line
        c_draw2 = ImageDraw.Draw(card)
        seam_h = max(2, int(card_h * 0.012))
        c_draw2.rectangle([0, half_h - seam_h // 2, card_w, half_h + seam_h // 2], fill=(60, 65, 74, 210))

        # Apply rounded-corner alpha mask and paste onto main tile
        masked = Image.new("RGBA", (card_w, card_h), (0, 0, 0, 0))
        masked.paste(card, (0, 0), c_mask)
        tile.alpha_composite(masked, dest=(cx0, cy0))

    return tile.resize((out_w, out_h), Image.Resampling.LANCZOS)


def _render_glow_ticks_tile(
    diameter: int,
    countdown_value: int,
    countdown_start: int,
    sub_progress: float,
    font: ImageFont.FreeTypeFont,
    number_color: tuple,
) -> Image.Image:
    """Variant 8: 72 Ultra-Fine Radial Ticks + Ethereal Neon-Glowing '00' Zero-Padded Numerals."""
    ss = 2
    sz = max(64, diameter * ss)
    tile = Image.new("RGBA", (sz, sz), (0, 0, 0, 0))
    draw = ImageDraw.Draw(tile)
    cx = cy = sz / 2.0

    fg = (255, 255, 255, 255) if _is_default_white(number_color) else (
        number_color[0], number_color[1], number_color[2], 255
    )

    total_ticks = 72
    r_outer = sz * 0.455
    r_inner = sz * 0.392
    tick_w = max(2, int(sz * 0.011))
    sweep_idx = sub_progress * total_ticks

    for i in range(total_ticks):
        ang = math.radians(-90.0 + i * (360.0 / total_ticks))
        ca, sa = math.cos(ang), math.sin(ang)
        # Soft luminous wave trailing behind sweep_idx
        dist = (sweep_idx - i) % total_ticks
        if dist < 14.0:
            glow_k = 1.0 - (dist / 14.0)
            a_val = int(115 + 140 * (glow_k ** 1.5))
            col = (fg[0], fg[1], fg[2], min(255, a_val))
        else:
            col = (int(fg[0] * 0.55), int(fg[1] * 0.55), int(fg[2] * 0.55), 110)
        draw.line(
            [(cx + r_inner * ca, cy + r_inner * sa), (cx + r_outer * ca, cy + r_outer * sa)],
            fill=col,
            width=tick_w,
        )

    # Zero-padded 2-digit numeral with soft cinematic Gaussian outer glow
    num_str = f"{max(0, min(99, int(countdown_value))):02d}"
    try:
        big_font = ImageFont.truetype(font.path, size=max(28, int(sz * 0.34))) if hasattr(font, "path") and font.path else font
    except Exception:
        big_font = font

    txt_layer = Image.new("RGBA", (sz, sz), (0, 0, 0, 0))
    t_draw = ImageDraw.Draw(txt_layer)
    bb = t_draw.textbbox((0, 0), num_str, font=big_font)
    tw, th = bb[2] - bb[0], bb[3] - bb[1]
    tx = cx - tw / 2.0 - bb[0]
    ty = cy - th / 2.0 - bb[1]
    t_draw.text((tx, ty), num_str, font=big_font, fill=fg)

    # Two-layer soft outer neon halo + razor-sharp core digits
    glow_wide = txt_layer.filter(ImageFilter.GaussianBlur(radius=max(4, int(sz * 0.030))))
    glow_tight = txt_layer.filter(ImageFilter.GaussianBlur(radius=max(2, int(sz * 0.013))))
    tile = Image.alpha_composite(tile, glow_wide)
    tile = Image.alpha_composite(tile, glow_tight)
    tile = Image.alpha_composite(tile, txt_layer)

    return tile.resize((diameter, diameter), Image.Resampling.LANCZOS)


def _render_stopwatch_arc_tile(
    diameter: int,
    countdown_value: int,
    countdown_start: int,
    sub_progress: float,
    font: ImageFont.FreeTypeFont,
    number_color: tuple,
) -> Image.Image:
    """Variant 9: Minimalist Pure-White Stopwatch with Bold Inner Progress Arc & Radial Ticks (max 10s)."""
    ss = 2
    sz = max(64, diameter * ss)
    tile = Image.new("RGBA", (sz, sz), (0, 0, 0, 0))
    draw = ImageDraw.Draw(tile)

    fg = (255, 255, 255, 255) if _is_default_white(number_color) else (
        number_color[0], number_color[1], number_color[2], 255
    )

    cx = sz * 0.50
    cy = sz * 0.565
    radius = sz * 0.365
    bezel_w = max(5, int(sz * 0.042))

    # 1. Top crown stem + wide knurled rectangular crown cap (vertical ridges)
    neck_w = sz * 0.068
    neck_h = sz * 0.092
    neck_top = cy - radius - neck_h + bezel_w * 0.35
    draw.rectangle([cx - neck_w / 2.0, neck_top, cx + neck_w / 2.0, cy - radius + bezel_w * 0.45], fill=fg)

    cap_w = sz * 0.165
    cap_h = sz * 0.074
    cap_top = neck_top - cap_h + 2
    draw.rounded_rectangle(
        [cx - cap_w / 2.0, cap_top, cx + cap_w / 2.0, cap_top + cap_h],
        radius=max(2, int(sz * 0.012)),
        fill=fg,
    )
    for k in range(-4, 5):
        kx = cx + k * (cap_w * 0.095)
        draw.line(
            [(kx, cap_top + cap_h * 0.16), (kx, cap_top + cap_h * 0.84)],
            fill=(10, 12, 18, 220),
            width=max(1, int(sz * 0.006)),
        )

    # 2. Upper-right 45-degree side start/reset pusher button
    ang45 = math.radians(-42.0)
    ux, uy = math.cos(ang45), math.sin(ang45)
    px, py = -uy, ux
    stem_in = radius - bezel_w * 0.25
    stem_out = radius + sz * 0.072
    sw = sz * 0.025
    draw.polygon(
        [
            (cx + ux * stem_in - px * sw, cy + uy * stem_in - py * sw),
            (cx + ux * stem_in + px * sw, cy + uy * stem_in + py * sw),
            (cx + ux * stem_out + px * sw, cy + uy * stem_out + py * sw),
            (cx + ux * stem_out - px * sw, cy + uy * stem_out - py * sw),
        ],
        fill=fg,
    )
    pw = sz * 0.060
    ph = sz * 0.036
    p_base = stem_out - 2
    p_tip = stem_out + ph
    draw.polygon(
        [
            (cx + ux * p_base - px * pw, cy + uy * p_base - py * pw),
            (cx + ux * p_base + px * pw, cy + uy * p_base + py * pw),
            (cx + ux * p_tip + px * pw, cy + uy * p_tip + py * pw),
            (cx + ux * p_tip - px * pw, cy + uy * p_tip - py * pw),
        ],
        fill=fg,
    )

    # 3. Bold outer circular stopwatch bezel
    outer_box = [cx - radius, cy - radius, cx + radius, cy + radius]
    draw.ellipse(outer_box, fill=(0, 0, 0, 210), outline=fg, width=bezel_w)

    # 4. Remaining progress fraction (drains smoothly across the whole countdown up to 10s)
    total_s = max(1.0, float(max(1, min(10, int(countdown_start)))))
    rem_frac = max(0.0, min(1.0, (float(countdown_value) - sub_progress * 0.92) / total_s))
    span_deg = rem_frac * 360.0

    # 5. Thin crisp radial tick marks visible in the cleared right-hand sector
    t_out = radius - bezel_w * 1.35
    t_in = t_out - sz * 0.056
    t_w = max(2, int(sz * 0.011))
    # Arc runs counter-clockwise from -90 deg (12 o'clock) back by span_deg:
    # Covered angles in [0, 360) clockwise from 12 o'clock are [360 - span_deg, 360]
    cleared_deg = 360.0 - span_deg
    for i in range(1, 12):
        deg_cw = i * 30.0
        if deg_cw < cleared_deg - 4.0:
            a = math.radians(-90.0 + deg_cw)
            ca, sa = math.cos(a), math.sin(a)
            draw.line(
                [(cx + t_in * ca, cy + t_in * sa), (cx + t_out * ca, cy + t_out * sa)],
                fill=(fg[0], fg[1], fg[2], 235),
                width=t_w,
            )

    # 6. Thick bold white inner progress arc sweeping smoothly counter-clockwise from 12 o'clock
    if span_deg > 2.0:
        arc_r = radius - bezel_w * 1.48
        arc_w = max(6, int(sz * 0.068))
        arc_box = [cx - arc_r, cy - arc_r, cx + arc_r, cy + arc_r]
        start_a = -90.0 - span_deg
        end_a = -90.0
        draw.arc(arc_box, start=start_a, end=end_a, fill=fg, width=arc_w)

    # 7. Crisp bold white numeral centered in stopwatch face
    num_str = str(max(0, int(countdown_value)))
    try:
        big_font = ImageFont.truetype(font.path, size=max(26, int(sz * 0.28))) if hasattr(font, "path") and font.path else font
    except Exception:
        big_font = font
    bb = draw.textbbox((0, 0), num_str, font=big_font)
    tw, th = bb[2] - bb[0], bb[3] - bb[1]
    draw.text((cx - tw / 2.0 - bb[0], cy - th / 2.0 - bb[1]), num_str, font=big_font, fill=fg)

    return tile.resize((diameter, diameter), Image.Resampling.LANCZOS)


def _lerp_rgb(stops: list, t: float) -> Tuple[int, int, int]:
    t = max(0.0, min(1.0, float(t)))
    if t <= stops[0][0]:
        return stops[0][1]
    for i in range(len(stops) - 1):
        p0, c0 = stops[i]
        p1, c1 = stops[i + 1]
        if p0 <= t <= p1:
            k = (t - p0) / max(1e-6, (p1 - p0))
            return (
                int(round(c0[0] + (c1[0] - c0[0]) * k)),
                int(round(c0[1] + (c1[1] - c0[1]) * k)),
                int(round(c0[2] + (c1[2] - c0[2]) * k)),
            )
    return stops[-1][1]


def _render_neon_hourglass_tile(
    diameter: int,
    countdown_value: int,
    countdown_start: int,
    sub_progress: float,
    font: ImageFont.FreeTypeFont,
    number_color: tuple,
) -> Image.Image:
    """Variant 10: Dark Squircle + Smooth Violet-Magenta-Amber Gradient Ring + Glowing Hourglass + '00:10' COUNTDOWN."""
    ss = 2
    sz = max(72, diameter * ss)
    tile = Image.new("RGBA", (sz, sz), (0, 0, 0, 0))
    cx = cy = sz / 2.0

    # 1. Rounded dark-indigo squircle backdrop with subtle corner clipping
    pad = int(sz * 0.03)
    card_r = int(sz * 0.22)
    bg_layer = Image.new("RGBA", (sz, sz), (0, 0, 0, 0))
    bg_draw = ImageDraw.Draw(bg_layer)
    bg_draw.rounded_rectangle([pad, pad, sz - pad, sz - pad], radius=card_r, fill=(11, 14, 38, 242))
    # Soft inner ambient violet/magenta glow at upper center
    glow_bg = Image.new("RGBA", (sz, sz), (0, 0, 0, 0))
    gb_d = ImageDraw.Draw(glow_bg)
    gb_d.ellipse([sz * 0.14, sz * 0.08, sz * 0.86, sz * 0.68], fill=(118, 48, 214, 72))
    gb_d.ellipse([sz * 0.42, sz * 0.28, sz * 0.94, sz * 0.88], fill=(236, 72, 153, 44))
    glow_bg = glow_bg.filter(ImageFilter.GaussianBlur(radius=max(6, int(sz * 0.08))))
    sq_mask = Image.new("L", (sz, sz), 0)
    ImageDraw.Draw(sq_mask).rounded_rectangle([pad, pad, sz - pad, sz - pad], radius=card_r, fill=255)
    bg_layer = Image.alpha_composite(bg_layer, glow_bg)
    tile.paste(bg_layer, (0, 0), sq_mask)

    # 2. Dark subtle circular track ring
    ring_r = sz * 0.378
    ring_w = max(8, int(sz * 0.068))
    track_box = [cx - ring_r, cy - ring_r, cx + ring_r, cy + ring_r]
    draw = ImageDraw.Draw(tile)
    draw.ellipse(track_box, outline=(56, 62, 108, 125), width=ring_w)

    # 3. Smooth multi-stop neon gradient ring (Indigo -> Violet -> Magenta -> Coral -> Amber)
    total_s = max(1.0, float(max(1, min(10, int(countdown_start)))))
    rem_frac = max(0.06, min(1.0, (float(countdown_value) - sub_progress * 0.88) / total_s))
    span_deg = rem_frac * 320.0  # Sleek open-gap neon sweep like reference image
    start_deg = -150.0  # Starts upper-left indigo, sweeps clockwise through magenta to warm amber at bottom-right

    stops = [
        (0.00, (79, 70, 229)),   # Deep Indigo
        (0.28, (147, 51, 234)),  # Vivid Violet
        (0.56, (236, 72, 153)),  # Hot Magenta
        (0.80, (251, 113, 133)), # Coral Pink
        (1.00, (245, 178, 38)),  # Warm Gold-Amber
    ]

    ring_layer = Image.new("RGBA", (sz, sz), (0, 0, 0, 0))
    r_draw = ImageDraw.Draw(ring_layer)
    dot_r = ring_w / 2.0
    n_steps = max(90, int(span_deg * 1.4))
    for i in range(n_steps + 1):
        t = i / float(max(1, n_steps))
        ang = math.radians(start_deg + t * span_deg)
        px = cx + ring_r * math.cos(ang)
        py = cy + ring_r * math.sin(ang)
        cr, cg, cb = _lerp_rgb(stops, t)
        r_draw.ellipse([px - dot_r, py - dot_r, px + dot_r, py + dot_r], fill=(cr, cg, cb, 255))

    ring_glow = ring_layer.filter(ImageFilter.GaussianBlur(radius=max(3, int(sz * 0.024))))
    tile = Image.alpha_composite(tile, ring_glow)
    tile = Image.alpha_composite(tile, ring_layer)
    draw = ImageDraw.Draw(tile)

    # 4. Crisp glowing Violet-Blue Hourglass icon above digits
    hg_cx = cx
    hg_cy = cy - sz * 0.165
    hg_w = sz * 0.092
    hg_h = sz * 0.112
    hg_col = (129, 140, 248, 255)
    hg_hi = (196, 181, 253, 255)
    hg_lw = max(2, int(sz * 0.014))
    # Top & bottom caps
    draw.line([(hg_cx - hg_w * 0.62, hg_cy - hg_h * 0.5), (hg_cx + hg_w * 0.62, hg_cy - hg_h * 0.5)], fill=hg_hi, width=hg_lw)
    draw.line([(hg_cx - hg_w * 0.62, hg_cy + hg_h * 0.5), (hg_cx + hg_w * 0.62, hg_cy + hg_h * 0.5)], fill=hg_hi, width=hg_lw)
    # Upper & lower glass triangles
    draw.polygon(
        [(hg_cx - hg_w * 0.48, hg_cy - hg_h * 0.46), (hg_cx + hg_w * 0.48, hg_cy - hg_h * 0.46), (hg_cx, hg_cy)],
        outline=hg_col,
        fill=(99, 102, 241, 85),
    )
    draw.polygon(
        [(hg_cx - hg_w * 0.48, hg_cy + hg_h * 0.46), (hg_cx + hg_w * 0.48, hg_cy + hg_h * 0.46), (hg_cx, hg_cy)],
        outline=hg_col,
        fill=(139, 92, 246, 115),
    )
    # Inner bottom sand pile growing slightly as countdown drops
    sand_k = 0.25 + 0.55 * (1.0 - rem_frac)
    draw.polygon(
        [
            (hg_cx - hg_w * 0.36 * sand_k, hg_cy + hg_h * 0.44),
            (hg_cx + hg_w * 0.36 * sand_k, hg_cy + hg_h * 0.44),
            (hg_cx, hg_cy + hg_h * (0.44 - 0.34 * sand_k)),
        ],
        fill=(167, 139, 250, 240),
    )

    # 5. Bold digital '00:10' center readout
    num_str = f"00:{max(0, min(99, int(countdown_value))):02d}"
    txt_col = (255, 255, 255, 255) if _is_default_white(number_color) else (
        number_color[0], number_color[1], number_color[2], 255
    )
    try:
        big_font = ImageFont.truetype(font.path, size=max(24, int(sz * 0.20))) if hasattr(font, "path") and font.path else font
        sub_font = ImageFont.truetype(font.path, size=max(12, int(sz * 0.056))) if hasattr(font, "path") and font.path else font
    except Exception:
        big_font = font
        sub_font = font

    bb = draw.textbbox((0, 0), num_str, font=big_font)
    tw, th = bb[2] - bb[0], bb[3] - bb[1]
    draw.text((cx - tw / 2.0 - bb[0], cy + sz * 0.012 - th / 2.0 - bb[1]), num_str, font=big_font, fill=txt_col)

    # 6. Tracked 'COUNTDOWN' caption below
    cap_txt = "C O U N T D O W N"
    cbb = draw.textbbox((0, 0), cap_txt, font=sub_font)
    ctw, cth = cbb[2] - cbb[0], cbb[3] - cbb[1]
    draw.text(
        (cx - ctw / 2.0 - cbb[0], cy + sz * 0.165 - cth / 2.0 - cbb[1]),
        cap_txt,
        font=sub_font,
        fill=(196, 181, 253, 225),
    )

    return tile.resize((diameter, diameter), Image.Resampling.LANCZOS)


def _render_cinema_white_disc_tile(
    diameter: int,
    countdown_value: int,
    countdown_start: int,
    sub_progress: float,
    font: ImageFont.FreeTypeFont,
    number_color: tuple,
) -> Image.Image:
    """Variant 11: High-Contrast White Double-Ring + Sweeping Black Cutout Track + Solid White Disc & Bold Black Numeral."""
    ss = 2
    sz = max(64, diameter * ss)
    tile = Image.new("RGBA", (sz, sz), (0, 0, 0, 0))
    draw = ImageDraw.Draw(tile)
    cx = cy = sz / 2.0

    fg = (255, 255, 255, 255) if _is_default_white(number_color) else (
        number_color[0], number_color[1], number_color[2], 255
    )
    dark = (6, 8, 12, 255)

    # 1. Outer crisp white double ring enclosing a dark sweep channel
    r_outer = sz * 0.468
    w_outer = max(3, int(sz * 0.022))
    draw.ellipse([cx - r_outer, cy - r_outer, cx + r_outer, cy + r_outer], fill=dark, outline=fg, width=w_outer)

    # 2. Sweeping thick white progress ring inside outer channel (leaves a bold black gap sweeping clockwise!)
    r_band = sz * 0.422
    w_band = max(5, int(sz * 0.044))
    band_box = [cx - r_band, cy - r_band, cx + r_band, cy + r_band]
    total_s = max(1.0, float(max(1, min(10, int(countdown_start)))))
    rem_frac = max(0.05, min(0.95, (float(countdown_value) - sub_progress * 0.90) / total_s))
    white_span = rem_frac * 360.0
    # Black gap starts at 12 o'clock (-90°) going counter-clockwise as time progresses
    draw.arc(band_box, start=-90.0, end=-90.0 + white_span, fill=fg, width=w_band)

    # 3. Crisp black separator channel + solid pure-white center disc
    r_sep = sz * 0.376
    draw.ellipse([cx - r_sep, cy - r_sep, cx + r_sep, cy + r_sep], fill=dark)

    r_disc = sz * 0.354
    draw.ellipse([cx - r_disc, cy - r_disc, cx + r_disc, cy + r_disc], fill=fg)

    # 4. Bold jet-black high-impact numeral in center
    num_str = str(max(0, int(countdown_value)))
    try:
        big_font = ImageFont.truetype(font.path, size=max(28, int(sz * (0.44 if len(num_str) == 1 else 0.37)))) if hasattr(font, "path") and font.path else font
    except Exception:
        big_font = font
    bb = draw.textbbox((0, 0), num_str, font=big_font)
    tw, th = bb[2] - bb[0], bb[3] - bb[1]
    draw.text((cx - tw / 2.0 - bb[0], cy - th / 2.0 - bb[1]), num_str, font=big_font, fill=dark)

    return tile.resize((diameter, diameter), Image.Resampling.LANCZOS)


_VALID_CLOCK_STYLES = (
    "classic",
    "stopwatch_arc",
    "neon_hourglass",
    "cinema_white_disc",
    "cyber_ring",
    "radar_sweep",
    "vintage_film",
    "tahoe_glass",
    "tick_dial_sec",
    "stopwatch",
    "flip_clock",
    "glow_ticks",
)


def render_countdown_row_onto(
    canvas: Image.Image,
    draw: ImageDraw.ImageDraw,
    countdown_value: int,
    left_icon_path: Path,
    right_icon_path: Path,
    font: ImageFont.FreeTypeFont,
    center_y: int,
    scale: float = 1.0,
    icon_size: int = 130,
    number_color: tuple = (255, 255, 255, 255),
    left_offset: Tuple[int, int] = (0, 0),
    right_offset: Tuple[int, int] = (0, 0),
    countdown_offset: Tuple[int, int] = (0, 0),
    countdown_style: str = "classic",
    countdown_start: int = 10,
    sub_progress: float = 0.0,
) -> Dict[str, Tuple[int, int, int, int]]:
    """
    Renders the countdown row:
    [Left Rain Icon]          [Countdown Number or Clock Variant]          [Right Rain Icon]
    Supports all 9 studio countdown styles, smooth sub-second animation, and custom 1080p X/Y offsets.
    """
    width, height = canvas.size
    center_x = width // 2
    boxes: Dict[str, Tuple[int, int, int, int]] = {}

    cd_dx = int(round(int(countdown_offset[0]) * scale))
    cd_dy = int(round(int(countdown_offset[1]) * scale))
    style = countdown_style if countdown_style in _VALID_CLOCK_STYLES else "classic"

    # 1. Draw Countdown (Classic text or Styled Clock Variant)
    if style == "classic":
        num_text = str(countdown_value)
        bbox = draw.textbbox((0, 0), num_text, font=font)
        tw = bbox[2] - bbox[0]
        th = bbox[3] - bbox[1]
        vis_x = max(4, min(max(4, width - tw - 4), center_x - tw // 2 + cd_dx))
        vis_y = max(4, min(max(4, height - th - 4), center_y - th // 2 + cd_dy))
        draw.text((vis_x - bbox[0], vis_y - bbox[1]), num_text, font=font, fill=number_color)
        boxes["countdown"] = (int(vis_x), int(vis_y), max(1, int(tw)), max(1, int(th)))
        center_element_w = tw
    else:
        # Derive diameter proportionally from countdown font size so scrolling/sizing scales the entire clock!
        f_sz = getattr(font, "size", int(110 * scale))
        diameter = max(64, min(int(height * 0.44), int(round(f_sz * 2.15))))
        if style == "stopwatch_arc":
            tile = _render_stopwatch_arc_tile(diameter, countdown_value, countdown_start, sub_progress, font, number_color)
        elif style == "neon_hourglass":
            tile = _render_neon_hourglass_tile(diameter, countdown_value, countdown_start, sub_progress, font, number_color)
        elif style == "cinema_white_disc":
            tile = _render_cinema_white_disc_tile(diameter, countdown_value, countdown_start, sub_progress, font, number_color)
        elif style == "cyber_ring":
            tile = _render_cyber_ring_tile(diameter, countdown_value, countdown_start, sub_progress, number_color)
        elif style == "radar_sweep":
            tile = _render_radar_sweep_tile(diameter, countdown_value, countdown_start, sub_progress, number_color)
        elif style == "vintage_film":
            tile = _render_vintage_film_tile(diameter, countdown_value, countdown_start, sub_progress, font, number_color)
        elif style == "tick_dial_sec":
            tile = _render_tick_dial_sec_tile(diameter, countdown_value, countdown_start, sub_progress, number_color)
        elif style == "stopwatch":
            tile = _render_stopwatch_tile(diameter, countdown_value, countdown_start, sub_progress, font, number_color)
        elif style == "flip_clock":
            tile = _render_flip_clock_tile(diameter, countdown_value, countdown_start, sub_progress, font, number_color)
        elif style == "glow_ticks":
            tile = _render_glow_ticks_tile(diameter, countdown_value, countdown_start, sub_progress, font, number_color)
        else:
            tile = _render_tahoe_glass_tile(diameter, countdown_value, countdown_start, sub_progress, font, number_color)

        tile_w, tile_h = tile.size
        vis_x = max(4, min(max(4, width - tile_w - 4), center_x - tile_w // 2 + cd_dx))
        vis_y = max(4, min(max(4, height - tile_h - 4), center_y - tile_h // 2 + cd_dy))
        canvas.alpha_composite(tile, dest=(vis_x, vis_y))
        boxes["countdown"] = (int(vis_x), int(vis_y), int(tile_w), int(tile_h))
        center_element_w = tile_w

    # 2. Draw Left and Right Rain Icons (safely spaced outside countdown clock, shifted by custom 1080p offsets)
    clamped_base = max(40, min(320, int(icon_size)))
    scaled_icon_size = max(24, int(round(clamped_base * scale)))
    min_safe_offset = int(center_element_w // 2 + scaled_icon_size // 2 + int(48 * scale))
    icon_offset_x = max(int(310 * scale), min_safe_offset)

    max_x = max(0, width - scaled_icon_size)
    max_y = max(0, height - scaled_icon_size)

    specs = [
        ("left_icon", left_icon_path, center_x - icon_offset_x, left_offset),
        ("right_icon", right_icon_path, center_x + icon_offset_x, right_offset),
    ]
    for key, icon_path, default_cx, (off_x, off_y) in specs:
        ix_center = default_cx + int(round(int(off_x) * scale))
        iy_center = center_y + int(round(int(off_y) * scale))
        paste_x = max(0, min(max_x, ix_center - scaled_icon_size // 2))
        paste_y = max(0, min(max_y, iy_center - scaled_icon_size // 2))
        boxes[key] = (int(paste_x), int(paste_y), int(scaled_icon_size), int(scaled_icon_size))

        if icon_path.exists():
            try:
                icon_img = Image.open(icon_path).convert("RGBA")
                icon_img = icon_img.resize((scaled_icon_size, scaled_icon_size), Image.Resampling.LANCZOS)
                canvas.alpha_composite(icon_img, dest=(paste_x, paste_y))
            except Exception:
                pass

    return boxes
