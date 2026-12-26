"""Render the README / GitHub artwork in docs/images from the SVG sources in docs/brand.

Uses rsvg-convert (brew install librsvg) with the same fonts the web app ships: the @fontsource
woff2 files in web/node_modules are converted to TTF once into a cache dir and handed to rsvg via a
private fontconfig, so no fonts need installing system-wide. Needs `npm install` in web/ first.

    python -m tools.render_brand
"""
from __future__ import annotations

import base64
import io
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from fontTools.ttLib import TTFont
from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
BRAND = ROOT / "docs" / "brand"
IMAGES = ROOT / "docs" / "images"
FONTSOURCE = ROOT / "web" / "node_modules" / "@fontsource"
FONT_CACHE = Path(tempfile.gettempdir()) / "hideseek-brand-fonts"

FONTS = [   # (fontsource package, family name the svgs use, weight)
    ("outfit", "Outfit", 700), ("outfit", "Outfit", 800),
    ("barlow", "Barlow", 600),
    ("barlow-condensed", "Barlow Condensed", 700),
    ("caveat", "Caveat", 600),
    ("permanent-marker", "Permanent Marker", 400),
]
FAMILY_NAME_IDS = (1, 16)   # legacy + typographic family; some fontsource builds say e.g. "Outfit Thin"

# (source svg, output png, output width); height follows the viewBox
RENDERS = [
    (BRAND / "banner.svg", IMAGES / "banner.webp", 2400),
    (BRAND / "social.svg", IMAGES / "social-preview.png", 1280),
    (IMAGES / "logo.svg", IMAGES / "logo.png", 512),
]


def prepare_fonts() -> Path:
    """Convert the needed woff2 files to TTF and write a fontconfig that only sees them."""
    FONT_CACHE.mkdir(exist_ok=True)
    for pkg, family, weight in FONTS:
        src = FONTSOURCE / pkg / "files" / f"{pkg}-latin-{weight}-normal.woff2"
        if not src.exists():
            sys.exit(f"missing {src} -- run `npm install` in web/")
        dst = FONT_CACHE / f"{pkg}-{weight}.ttf"
        if not dst.exists():
            font = TTFont(src)
            font.flavor = None
            for rec in font["name"].names:
                if rec.nameID in FAMILY_NAME_IDS:
                    rec.string = family
            font.save(dst)
    conf = FONT_CACHE / "fonts.conf"
    conf.write_text(f'<?xml version="1.0"?>\n<fontconfig><dir>{FONT_CACHE}</dir>'
                    f'<cachedir>{FONT_CACHE / "cache"}</cachedir></fontconfig>\n')
    return conf


def inline_images(svg_path: Path) -> str:
    """rsvg refuses files outside the svg's own folder, so embed referenced svgs as data URIs."""
    def embed(m: re.Match) -> str:
        data = base64.b64encode((svg_path.parent / m.group(1)).read_bytes()).decode()
        return f'href="data:image/svg+xml;base64,{data}"'
    return re.sub(r'href="([^":]+\.svg)"', embed, svg_path.read_text())


def main():
    if not shutil.which("rsvg-convert"):
        sys.exit("rsvg-convert not found -- brew install librsvg")
    # on macOS pango defaults to CoreText, which ignores FONTCONFIG_FILE
    env = {**os.environ, "FONTCONFIG_FILE": str(prepare_fonts()), "PANGOCAIRO_BACKEND": "fontconfig"}
    for src, out, width in RENDERS:
        png = subprocess.run(["rsvg-convert", "--width", str(width), "--keep-aspect-ratio"],
                             input=inline_images(src).encode(), env=env, check=True, capture_output=True).stdout
        Image.open(io.BytesIO(png)).save(out, quality=84)
        print(f"wrote {out.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
