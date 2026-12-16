#!/usr/bin/env python3
"""
Editorial 1000x1500 (2:3) Pinterest Static Pin generator using EB Garamond + Lato
in the Calm Hearth Studio warm cream & sage minimalist aesthetic.
"""

from __future__ import annotations

from pathlib import Path
from typing import Sequence

from PIL import Image, ImageDraw, ImageFont

PIN_W = 1000
PIN_H = 1500

SERIF_REGULAR = "/usr/share/fonts/opentype/ebgaramond/EBGaramond12-Regular.otf"
SERIF_BOLD = "/usr/share/fonts/opentype/ebgaramond/EBGaramond12-Bold.otf"
SANS_REGULAR = "/usr/share/fonts/truetype/lato/Lato-Regular.ttf"
SANS_SEMIBOLD = "/usr/share/fonts/truetype/lato/Lato-Semibold.ttf"

CREAM = (250, 247, 242)
OAT = (239, 233, 221)
SAGE = (140, 159, 134)
DEEP_SAGE = (78, 97, 75)
CHARCOAL = (44, 46, 42)
TAUPE = (110, 106, 99)
BORDER = (221, 212, 196)


def _font(path: str, size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(path, size=size)


def _cover_crop(img: Image.Image, target_w: int, target_h: int) -> Image.Image:
    src_w, src_h = img.size
    target_ratio = target_w / target_h
    src_ratio = src_w / src_h
    if src_ratio > target_ratio:
        new_w = int(round(src_h * target_ratio))
        left = (src_w - new_w) // 2
        img = img.crop((left, 0, left + new_w, src_h))
    else:
        new_h = int(round(src_w / target_ratio))
        top = (src_h - new_h) // 2
        img = img.crop((0, top, src_w, top + new_h))
    return img.resize((target_w, target_h), Image.Resampling.LANCZOS)


def _wrap_text(
    draw: ImageDraw.ImageDraw, text: str, font: ImageFont.FreeTypeFont, max_width: int
) -> list[str]:
    words = text.split()
    lines: list[str] = []
    current = ""
    for word in words:
        candidate = f"{current} {word}".strip()
        bbox = draw.textbbox((0, 0), candidate, font=font)
        if bbox[2] - bbox[0] <= max_width or not current:
            current = candidate
        else:
            lines.append(current)
            current = word
    if current:
        lines.append(current)
    return lines


def render_editorial_band_pin(
    hero_image_path: Path,
    kicker: str,
    headline: str,
    subtitle: str,
    brand_footer: str,
    output_path: Path,
) -> Path:
    """Full-bleed minimalist photo with a centered warm cream editorial card."""
    hero = Image.open(hero_image_path).convert("RGB")
    canvas = _cover_crop(hero, PIN_W, PIN_H)
    draw = ImageDraw.Draw(canvas, "RGBA")

    # Subtle cream editorial band in the center-lower area
    card_margin_x = 76
    card_top = 490
    card_bottom = 1040
    draw.rounded_rectangle(
        [card_margin_x, card_top, PIN_W - card_margin_x, card_bottom],
        radius=20,
        fill=(*CREAM, 242),
        outline=(*BORDER, 255),
        width=2,
    )

    kicker_font = _font(SANS_SEMIBOLD, 24)
    title_font = _font(SERIF_BOLD, 66)
    sub_font = _font(SANS_REGULAR, 28)
    footer_font = _font(SANS_SEMIBOLD, 22)

    # Kicker
    kicker_text = kicker.upper()
    kb = draw.textbbox((0, 0), kicker_text, font=kicker_font)
    kx = (PIN_W - (kb[2] - kb[0])) / 2
    draw.text((kx, card_top + 48), kicker_text, font=kicker_font, fill=DEEP_SAGE)

    # Decorative sage rule
    draw.line([(PIN_W // 2 - 44, card_top + 96), (PIN_W // 2 + 44, card_top + 96)], fill=SAGE, width=3)

    # Wrapped Headline
    max_text_w = PIN_W - (card_margin_x + 56) * 2
    lines = _wrap_text(draw, headline, title_font, max_text_w)[:3]
    y = card_top + 124
    for line in lines:
        lb = draw.textbbox((0, 0), line, font=title_font)
        lx = (PIN_W - (lb[2] - lb[0])) / 2
        draw.text((lx, y), line, font=title_font, fill=CHARCOAL)
        y += 78

    # Subtitle
    sub_lines = _wrap_text(draw, subtitle, sub_font, max_text_w)[:2]
    y += 18
    for line in sub_lines:
        sb = draw.textbbox((0, 0), line, font=sub_font)
        sx = (PIN_W - (sb[2] - sb[0])) / 2
        draw.text((sx, y), line, font=sub_font, fill=TAUPE)
        y += 40

    # Footer pill
    fb = draw.textbbox((0, 0), brand_footer.upper(), font=footer_font)
    fx = (PIN_W - (fb[2] - fb[0])) / 2
    draw.text((fx, card_bottom - 56), brand_footer.upper(), font=footer_font, fill=DEEP_SAGE)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(output_path, format="PNG", optimize=True)
    return output_path


def render_split_grid_pin(
    image_paths: Sequence[Path],
    kicker: str,
    headline: str,
    cta_label: str,
    brand_footer: str,
    output_path: Path,
) -> Path:
    """Editorial top-header + 2-photo framed showcase pin on warm cream canvas."""
    canvas = Image.new("RGB", (PIN_W, PIN_H), CREAM)
    draw = ImageDraw.Draw(canvas)

    kicker_font = _font(SANS_SEMIBOLD, 23)
    title_font = _font(SERIF_BOLD, 62)
    cta_font = _font(SANS_SEMIBOLD, 24)
    footer_font = _font(SANS_REGULAR, 22)

    # Top editorial header
    kicker_text = kicker.upper()
    kb = draw.textbbox((0, 0), kicker_text, font=kicker_font)
    draw.text(((PIN_W - (kb[2] - kb[0])) / 2, 68), kicker_text, font=kicker_font, fill=DEEP_SAGE)

    lines = _wrap_text(draw, headline, title_font, PIN_W - 140)[:2]
    y = 114
    for line in lines:
        lb = draw.textbbox((0, 0), line, font=title_font)
        draw.text(((PIN_W - (lb[2] - lb[0])) / 2, y), line, font=title_font, fill=CHARCOAL)
        y += 74

    # CTA sage pill
    pill_w, pill_h = 390, 56
    pill_x = (PIN_W - pill_w) // 2
    pill_y = y + 18
    draw.rounded_rectangle(
        [pill_x, pill_y, pill_x + pill_w, pill_y + pill_h],
        radius=28,
        fill=DEEP_SAGE,
    )
    cb = draw.textbbox((0, 0), cta_label.upper(), font=cta_font)
    draw.text(
        ((PIN_W - (cb[2] - cb[0])) / 2, pill_y + 14),
        cta_label.upper(),
        font=cta_font,
        fill=CREAM,
    )

    # Two stacked or side-by-side framed photos
    photo_top = pill_y + 94
    photo_h = 960
    gap = 24
    margin = 56
    if len(image_paths) >= 2:
        col_w = (PIN_W - margin * 2 - gap) // 2
        img1 = _cover_crop(Image.open(image_paths[0]).convert("RGB"), col_w, photo_h)
        img2 = _cover_crop(Image.open(image_paths[1]).convert("RGB"), col_w, photo_h)
        canvas.paste(img1, (margin, photo_top))
        canvas.paste(img2, (margin + col_w + gap, photo_top))
    else:
        full_w = PIN_W - margin * 2
        img1 = _cover_crop(Image.open(image_paths[0]).convert("RGB"), full_w, photo_h)
        canvas.paste(img1, (margin, photo_top))

    # Brand footer
    fb = draw.textbbox((0, 0), brand_footer, font=footer_font)
    draw.text(((PIN_W - (fb[2] - fb[0])) / 2, PIN_H - 68), brand_footer, font=footer_font, fill=TAUPE)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(output_path, format="PNG", optimize=True)
    return output_path
