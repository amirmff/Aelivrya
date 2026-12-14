"""Generates assets/app.ico (multi-size) and assets/icon.png from the Aelivrya mark."""

from pathlib import Path

from PIL import Image, ImageDraw

OUT = Path(r"C:\Users\Parnas\Documents\Aelivrya\assets")
OUT.mkdir(parents=True, exist_ok=True)

STOPS = [(0.0, (167, 139, 250)), (0.55, (129, 140, 248)), (1.0, (34, 211, 238))]
DARK = (13, 18, 32)


def lerp(a, b, t):
    return tuple(round(x + (y - x) * t) for x, y in zip(a, b))


def gradient_color(t):
    t = max(0.0, min(1.0, t))
    for i in range(len(STOPS) - 1):
        t0, c0 = STOPS[i]
        t1, c1 = STOPS[i + 1]
        if t0 <= t <= t1:
            return lerp(c0, c1, (t - t0) / (t1 - t0))
    return STOPS[-1][1]


def render(size: int) -> Image.Image:
    s = size / 128.0
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))

    # diagonal gradient
    grad = Image.new("RGB", (size, size))
    px = grad.load()
    for y in range(size):
        for x in range(size):
            px[x, y] = gradient_color((x + y) / (2.0 * (size - 1)))

    # rounded-square mask
    mask = Image.new("L", (size, size), 0)
    ImageDraw.Draw(mask).rounded_rectangle(
        [6 * s, 6 * s, 122 * s, 122 * s], radius=30 * s, fill=255
    )
    img.paste(grad, (0, 0), mask)

    draw = ImageDraw.Draw(img)
    width = max(int(round(11 * s)), 2)
    cap = width / 2.0

    # tunnel arch: dome + legs, round caps
    draw.arc([38 * s, 42 * s, 90 * s, 94 * s], start=180, end=360, fill=DARK, width=width)
    draw.line([38 * s, 68 * s, 38 * s, 98 * s], fill=DARK, width=width)
    draw.line([90 * s, 68 * s, 90 * s, 98 * s], fill=DARK, width=width)

    # PIL has no round joins, so fill every corner with a disc
    for cx, cy in (
        (38 * s, 68 * s),  # left spring point
        (90 * s, 68 * s),  # right spring point
        (38 * s, 98 * s),  # left foot
        (90 * s, 98 * s),  # right foot
    ):
        draw.ellipse([cx - cap, cy - cap, cx + cap, cy + cap], fill=DARK)

    # tunnel mouth
    r = max(6.5 * s, 1.5)
    draw.ellipse([64 * s - r, 70 * s - r, 64 * s + r, 70 * s + r], fill=DARK)
    return img


master = render(256)
master.save(OUT / "icon.png")

# Pillow resamples the master for every entry in `sizes`
master.save(
    OUT / "app.ico",
    sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)],
)

# a big copy for docs / social previews
for size in (44, 56, 72, 88, 112, 128):
    render(size).save(OUT / f"icon-{size}.png")
render(512).save(OUT / "icon-512.png")

for p in sorted(OUT.iterdir()):
    print(f"{p.name}: {p.stat().st_size} bytes")
