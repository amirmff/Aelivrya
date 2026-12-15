"""Per-size ICO writer + crisp dial faces.

Windows picks an icon size from the .ico; resampling one master blurs the small
entries. This renders every size natively and writes the ICO by hand.
The dial's rings and ticks are rasterised here too, because Tk canvas ovals are
aliased and read as "cheap" at 1x.
"""

import math
import struct
from pathlib import Path

from PIL import Image, ImageDraw

ASSETS = Path(r"C:\Users\Parnas\Documents\Aelivrya\assets")

STOPS = [(0.0, (167, 139, 250)), (0.55, (129, 140, 248)), (1.0, (34, 211, 238))]
DARK = (13, 18, 32)

HAIR = (26, 31, 38)
TICK_MINOR = (28, 34, 42)
TICK_MAJOR = (43, 51, 61)
OK = (91, 227, 166)
BAD = (242, 104, 107)


# --------------------------------------------------------------------- icon

def _lerp(a, b, t):
    return tuple(round(x + (y - x) * t) for x, y in zip(a, b))


def _grad(t):
    t = max(0.0, min(1.0, t))
    for i in range(len(STOPS) - 1):
        t0, c0 = STOPS[i]
        t1, c1 = STOPS[i + 1]
        if t0 <= t <= t1:
            return _lerp(c0, c1, (t - t0) / (t1 - t0))
    return STOPS[-1][1]


def render_mark(size: int) -> Image.Image:
    # Small sizes need a bolder, edge-to-edge mark: the arch is unreadable when it
    # keeps the roomy 128px proportions inside a 16px tile.
    compact = size <= 32
    s = size / (96.0 if compact else 128.0)
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))

    grad = Image.new("RGB", (size, size))
    px = grad.load()
    for y in range(size):
        for x in range(size):
            px[x, y] = _grad((x + y) / (2.0 * (size - 1)))

    mask = Image.new("L", (size, size), 0)
    if compact:
        ImageDraw.Draw(mask).rounded_rectangle(
            [0, 0, size - 1, size - 1], radius=size * 0.24, fill=255
        )
    else:
        ImageDraw.Draw(mask).rounded_rectangle(
            [6 * s, 6 * s, 122 * s, 122 * s], radius=30 * s, fill=255
        )
    img.paste(grad, (0, 0), mask)

    draw = ImageDraw.Draw(img)
    width = max(int(round((15 if compact else 11) * s)), 1)
    cap = width / 2.0

    draw.arc([38 * s, 42 * s, 90 * s, 94 * s], start=180, end=360, fill=DARK, width=width)
    draw.line([38 * s, 68 * s, 38 * s, 98 * s], fill=DARK, width=width)
    draw.line([90 * s, 68 * s, 90 * s, 98 * s], fill=DARK, width=width)
    for cx, cy in (
        (38 * s, 68 * s),
        (90 * s, 68 * s),
        (38 * s, 98 * s),
        (90 * s, 98 * s),
    ):
        draw.ellipse([cx - cap, cy - cap, cx + cap, cy + cap], fill=DARK)

    r = max(6.5 * s, 1.2)
    draw.ellipse([64 * s - r, 70 * s - r, 64 * s + r, 70 * s + r], fill=DARK)
    return img


def write_ico(path: Path, sizes) -> None:
    """Write a PNG-compressed multi-size ICO with one image per size."""
    images = [(size, render_mark(size)) for size in sizes]

    header = struct.pack("<HHH", 0, 1, len(images))
    offset = 6 + 16 * len(images)
    entries = b""
    blobs = b""
    for size, image in images:
        import io

        buffer = io.BytesIO()
        image.save(buffer, format="PNG")
        data = buffer.getvalue()
        entries += struct.pack(
            "<BBBBHHII",
            size if size < 256 else 0,
            size if size < 256 else 0,
            0,
            0,
            1,
            32,
            len(data),
            offset,
        )
        blobs += data
        offset += len(data)
    path.write_bytes(header + entries + blobs)


# ---------------------------------------------------------------- dial face

def dial_face(size: int, ring, with_ring: bool) -> Image.Image:
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    centre = size / 2.0
    radius = centre - 10
    width = max(1, int(round(size / 320 * 1.6)))

    if with_ring:
        draw.ellipse(
            [centre - radius, centre - radius, centre + radius, centre + radius],
            outline=ring + (255,),
            width=max(1, int(round(size / 320 * 2.2))),
        )
    else:
        draw.ellipse(
            [centre - radius, centre - radius, centre + radius, centre + radius],
            outline=HAIR + (255,),
            width=width,
        )

    for i in range(72):
        angle = math.radians(i * 5 - 90)
        major = i % 6 == 0
        r_out = radius - 6 * size / 320
        r_in = radius - (18 if major else 12) * size / 320
        colour = TICK_MAJOR if major else TICK_MINOR
        draw.line(
            [
                centre + r_in * math.cos(angle),
                centre + r_in * math.sin(angle),
                centre + r_out * math.cos(angle),
                centre + r_out * math.sin(angle),
            ],
            fill=colour + (255,),
            width=width,
        )
    return img


for scale in (1.0, 1.25, 1.5):
    size = int(320 * scale)
    for label, ring, with_ring in (
        ("idle", HAIR, False),
        ("ok", OK, True),
        ("err", BAD, True),
    ):
        dial_face(size, ring, with_ring).save(ASSETS / f"dial-{label}-{size}.png")

write_ico(ASSETS / "app.ico", [16, 20, 24, 32, 40, 48, 64, 96, 128, 256])
for size in (16, 24, 32, 48, 56, 64, 72, 88, 112, 128, 256):
    render_mark(size).save(ASSETS / f"icon-{size}.png")

print("assets:", len(list(ASSETS.glob("*.png"))), "pngs")
for p in sorted(ASSETS.glob("dial-*.png")):
    print(" ", p.name, p.stat().st_size)
