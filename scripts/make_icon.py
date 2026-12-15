"""Draw the brand icon (a bus seen from the front, inside radar rings).

Usage: python scripts/make_icon.py custom_components/trafiklab_vehicles/brand
Writes icon.png (256x256) and icon@2x.png (512x512); needs Pillow.
"""

import sys

from PIL import Image, ImageDraw


def icon(size):
    k = 4  # supersample for smooth edges
    W = size * k
    im = Image.new("RGBA", (W, W), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    c = W / 2
    # scope disc
    d.ellipse(
        [W * 0.02, W * 0.02, W * 0.98, W * 0.98],
        fill=(12, 28, 22, 255),
        outline=(70, 200, 140, 255),
        width=int(W * 0.03),
    )
    # range rings and sweep wedge, blended onto the disc (drawing with alpha
    # directly would punch see-through holes into it)
    ov = Image.new("RGBA", (W, W), (0, 0, 0, 0))
    o = ImageDraw.Draw(ov)
    for r in (0.33, 0.22):
        o.ellipse(
            [c - W * r, c - W * r, c + W * r, c + W * r],
            outline=(70, 200, 140, 120),
            width=int(W * 0.012),
        )
    o.pieslice([W * 0.045, W * 0.045, W * 0.955, W * 0.955], -95, -50, fill=(80, 220, 150, 80))
    im = Image.alpha_composite(im, ov)
    d = ImageDraw.Draw(im)
    # bus, front view
    bw, bh = W * 0.40, W * 0.44
    x0, y0 = c - bw / 2, c - bh / 2 + W * 0.02
    amber = (255, 196, 64, 255)
    d.rounded_rectangle([x0, y0, x0 + bw, y0 + bh * 0.88], radius=W * 0.06, fill=amber)
    # windscreen and destination sign
    d.rounded_rectangle(
        [x0 + bw * 0.1, y0 + bh * 0.05, x0 + bw * 0.9, y0 + bh * 0.14],
        radius=W * 0.012,
        fill=(12, 28, 22, 255),
    )
    d.rounded_rectangle(
        [x0 + bw * 0.1, y0 + bh * 0.2, x0 + bw * 0.9, y0 + bh * 0.52],
        radius=W * 0.025,
        fill=(12, 28, 22, 255),
    )
    # headlights
    for hx in (0.2, 0.8):
        r = bw * 0.07
        d.ellipse(
            [x0 + bw * hx - r, y0 + bh * 0.68 - r, x0 + bw * hx + r, y0 + bh * 0.68 + r],
            fill=(255, 250, 225, 255),
        )
    # wheels
    for wx in (0.12, 0.7):
        d.rounded_rectangle(
            [x0 + bw * wx, y0 + bh * 0.84, x0 + bw * (wx + 0.18), y0 + bh * 0.98],
            radius=W * 0.015,
            fill=(12, 28, 22, 255),
        )
    return im.resize((size, size), Image.LANCZOS)


out = sys.argv[1]
icon(256).save(f"{out}/icon.png", optimize=True)
icon(512).save(f"{out}/icon@2x.png", optimize=True)
