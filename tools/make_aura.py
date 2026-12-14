"""Generates the soft radial aura drawn behind the dial (Tk cannot do gradients)."""

from pathlib import Path

from PIL import Image

OUT = Path(r"C:\Users\Parnas\Documents\Aelivrya\assets")
OUT.mkdir(parents=True, exist_ok=True)

SIZE = 320
TINT = (167, 139, 250)  # brand violet


def make(size: int, peak_alpha: int, falloff: float) -> Image.Image:
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    px = img.load()
    center = (size - 1) / 2.0
    for y in range(size):
        for x in range(size):
            dx = (x - center) / center
            dy = (y - center) / center
            d = min(1.0, (dx * dx + dy * dy) ** 0.5)
            a = int(peak_alpha * max(0.0, 1.0 - d) ** falloff)
            if a:
                px[x, y] = (TINT[0], TINT[1], TINT[2], a)
    return img


make(SIZE, 82, 2.3).save(OUT / "aura.png")

# a smaller, tighter glow used behind the status dot inside the dial
make(72, 120, 2.2).save(OUT / "aura-dot.png")

for name in ("aura.png", "aura-dot.png"):
    p = OUT / name
    print(f"{name}: {p.stat().st_size} bytes")
