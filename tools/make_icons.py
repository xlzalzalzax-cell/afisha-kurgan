#!/usr/bin/env python3
"""Иконки приложения: 192, 512 и maskable-512. Без сторонних ассетов — рисуем сами."""

from pathlib import Path

from PIL import Image, ImageDraw

OUT = Path(__file__).resolve().parent.parent / "app" / "icons"


def rounded_bg(size: int, radius_ratio: float = 0.22) -> Image.Image:
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    # мягкий вертикальный градиент «вечернего» фона
    top, bottom = (63, 75, 200), (23, 27, 58)
    for y in range(size):
        t = y / max(1, size - 1)
        color = tuple(int(top[i] + (bottom[i] - top[i]) * t) for i in range(3)) + (255,)
        draw.line([(0, y), (size, y)], fill=color)
    mask = Image.new("L", (size, size), 0)
    ImageDraw.Draw(mask).rounded_rectangle([0, 0, size - 1, size - 1], radius=int(size * radius_ratio), fill=255)
    img.putalpha(mask)
    return img


def draw_pin(draw: ImageDraw.ImageDraw, size: int, scale: float = 1.0) -> None:
    """Белая метка-пин с «точкой события» внутри."""
    s = size * scale
    cx, cy = size / 2, size / 2 - s * 0.04
    r = s * 0.235
    top = (cx, cy - r * 1.18)
    left = (cx - r, cy)
    right = (cx + r, cy)
    bottom = (cx, cy + r * 1.62)
    draw.polygon([left, right, bottom], fill=(255, 255, 255, 255))
    draw.ellipse([cx - r, top[1], cx + r, top[1] + 2 * r], fill=(255, 255, 255, 255))
    hole = r * 0.42
    draw.ellipse([cx - hole, cy - hole, cx + hole, cy + hole], fill=(63, 75, 200, 255))


def make(path: Path, size: int, pad_ratio: float, scale: float, opaque_bg: bool = False) -> None:
    if opaque_bg:
        img = Image.new("RGBA", (size, size), (63, 75, 200, 255))
        draw = ImageDraw.Draw(img)
        top, bottom = (63, 75, 200), (23, 27, 58)
        for y in range(size):
            t = y / max(1, size - 1)
            color = tuple(int(top[i] + (bottom[i] - top[i]) * t) for i in range(3)) + (255,)
            draw.line([(0, y), (size, y)], fill=color)
    else:
        img = rounded_bg(size)
    draw = ImageDraw.Draw(img)
    draw_pin(draw, size, scale=scale)
    img.save(path, "PNG", optimize=True)
    print(f"{path.name}: {size}x{size}, {path.stat().st_size // 1024} KB")


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    make(OUT / "icon-192.png", 192, 0.0, 0.92)
    make(OUT / "icon-512.png", 512, 0.0, 0.92)
    # maskable: пин меньше и по центру, фон без прозрачности и скруглений
    make(OUT / "icon-maskable-512.png", 512, 0.0, 0.62, opaque_bg=True)
    print("Готово:", OUT)


if __name__ == "__main__":
    main()
