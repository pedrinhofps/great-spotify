"""Gera dois padrões locais para atribuição temporária pelo editor do Taurilanzi."""

from io import BytesIO
from pathlib import Path
import struct
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "plugin/io.github.pedrinhofps.greatspotify.sdPlugin"))

from great_spotify.render import Surface, cairo, render


def pattern(surface):
    width, height = surface.value
    title = "LCD quadrado" if surface is Surface.LCD else "Wide Key"
    image = cairo.ImageSurface.create_from_png(BytesIO(render(surface, title, f"{width} × {height}")))
    painter = cairo.Context(image)
    painter.set_source_rgb(0.90, 0.90, 0.90)
    painter.set_line_width(2)
    painter.rectangle(4, 4, width - 8, height - 8)
    painter.stroke()
    for x, y, color in (
        (9, 9, (0.96, 0.32, 0.30)),
        (width - 25, 9, (0.26, 0.87, 0.57)),
        (9, height - 25, (0.31, 0.63, 0.98)),
        (width - 25, height - 25, (0.99, 0.78, 0.32)),
    ):
        painter.set_source_rgb(*color)
        painter.rectangle(x, y, 16, 16)
        painter.fill()
    result = BytesIO()
    image.write_to_png(result)
    return result.getvalue()


def main():
    output = ROOT / "dist" / "diagnostico-lcd"
    output.mkdir(parents=True, exist_ok=True)
    for surface in Surface:
        png = pattern(surface)
        if png[:8] != b"\x89PNG\r\n\x1a\n" or struct.unpack_from(">II", png, 16) != surface.value:
            raise ValueError("O padrão foi renderizado na geometria incorreta.")
        width, height = surface.value
        path = output / f"Great-Spotify-{width}x{height}.png"
        path.write_bytes(png)
        print(path)


if __name__ == "__main__":
    main()
