"""Generate Android launcher icons matching the ROSE splash-screen orb.

Splash design (from lib/shared/screens/splash_screen.dart):
  - circular orb, RadialGradient [Color(0xFFFF6B9D) center → Color(0xFF9B7FE8) edge]
  - white `Icons.auto_awesome` sparkle in the center
"""
import math
import os
from PIL import Image, ImageDraw, ImageFilter

PINK = (255, 107, 157)    # 0xFFFF6B9D
PURPLE = (155, 127, 232)  # 0xFF9B7FE8
WHITE = (255, 255, 255, 255)

BASE_DIR = r"B:\Rose Final 2026\rose_app\android\app\src\main\res"

# Android standard launcher sizes
DENSITIES = {
    "mipmap-mdpi": 48,
    "mipmap-hdpi": 72,
    "mipmap-xhdpi": 96,
    "mipmap-xxhdpi": 144,
    "mipmap-xxxhdpi": 192,
}


def lerp(a, b, t):
    return tuple(int(round(a[i] + (b[i] - a[i]) * t)) for i in range(3))


def sparkle_points(cx, cy, outer, inner_ratio=0.22, rotation=0.0):
    """Vertices of a 4-pointed sparkle star centered at (cx, cy)."""
    pts = []
    for i in range(8):
        ang = rotation + i * math.pi / 4
        r = outer if i % 2 == 0 else outer * inner_ratio
        pts.append((cx + r * math.cos(ang), cy + r * math.sin(ang)))
    return pts


def draw_sparkle(draw, cx, cy, outer, width, color):
    """Draw a 4-pointed sparkle with a soft white glow (mimics auto_awesome)."""
    # glow halo
    glow = draw._image if hasattr(draw, "_image") else None
    if glow is not None:
        halo = Image.new("RGBA", glow.size, (0, 0, 0, 0))
        hd = ImageDraw.Draw(halo)
        pts = sparkle_points(cx, cy, outer * 1.35, 0.28)
        hd.polygon(pts, fill=(255, 255, 255, 90))
        halo = halo.filter(ImageFilter.GaussianBlur(3))
        glow.alpha_composite(halo)
    # core star
    pts = sparkle_points(cx, cy, outer, 0.20)
    draw.polygon(pts, fill=color)


def render_icon(size):
    # Supersample x4 for smooth anti-aliased edges
    S = size * 4
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    # Full-bleed circular icon: the orb fills nearly the entire canvas so it
    # looks like a bold, typical app icon. Tiny 0.5% inset is only for the
    # anti-aliased edge.
    inset = S * 0.005
    radius = (S - inset * 2) / 2
    cx = cy = S / 2

    # Orb background: radial gradient — PINK at center → PURPLE at edge
    # (matches SplashScreen RadialGradient(colors: [0xFFFF6B9D, 0xFF9B7FE8]))
    orb = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    od = ImageDraw.Draw(orb)
    max_r = radius
    steps = 220
    for i in range(steps, -1, -1):
        r = max_r * i / steps
        color = lerp(PINK, PURPLE, i / steps) + (255,)
        bbox = (cx - r, cy - r, cx + r, cy + r)
        od.ellipse(bbox, fill=color)
    # soft edge anti-alias
    orb = orb.filter(ImageFilter.GaussianBlur(1.2))
    mask = Image.new("L", (S, S), 0)
    md = ImageDraw.Draw(mask)
    md.ellipse((inset, inset, S - inset, S - inset), fill=255)
    mask = mask.filter(ImageFilter.GaussianBlur(1.0))
    img.alpha_composite(orb, (0, 0))

    # Sparkle (mimics Icons.auto_awesome arrangement)
    d = ImageDraw.Draw(img)
    # large sparkle slightly left of center
    draw_sparkle(d, cx - S * 0.04, cy + S * 0.02, S * 0.10, S, WHITE)
    # medium sparkle upper-right
    draw_sparkle(d, cx + S * 0.10, cy - S * 0.11, S * 0.045, S, WHITE)
    # small sparkle lower-right
    draw_sparkle(d, cx + S * 0.115, cy + S * 0.135, S * 0.028, S, WHITE)

    # Apply circular mask (keep it a clean circle like the splash orb)
    img.putalpha(mask)
    img = img.resize((size, size), Image.LANCZOS)
    return img


def main():
    master = render_icon(192)  # render once at xxxhdpi
    for folder, size in DENSITIES.items():
        out_dir = os.path.join(BASE_DIR, folder)
        os.makedirs(out_dir, exist_ok=True)
        out_path = os.path.join(out_dir, "ic_launcher.png")
        if size == 192:
            img = master
        else:
            # re-render at exact size for crisp edges (supersampled)
            img = render_icon(size)
        img.save(out_path)
        print(f"Wrote {out_path} ({size}x{size})")


if __name__ == "__main__":
    main()