"""
Visual Placement Audit Generator (All 22 Category x Placement Views).

Renders a composite debug image for every enabled category placement in
catalog_config.json showing:
  - Garment 3-layer composite (base + tinted mask + shadow multiply + highlight screen)
  - Red dashed printArea rectangle with {x, y, w, h} and maxInches label
  - Centered sample square test logo inside the printArea

Usage:
  python scripts/render_placement_audit.py [--out-dir <dir>]
"""

import argparse
import json
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

ROOT_DIR = Path(__file__).resolve().parent.parent
CONFIG_PATH = ROOT_DIR / "catalog_config.json"
PUBLIC_DIR = ROOT_DIR / "frontend" / "public"
DEFAULT_OUT_DIR = ROOT_DIR / "audit_renders"


def draw_dashed_rect(draw, xy, color=(220, 38, 38), width=4, dash=14, gap=8):
    x0, y0, x1, y1 = xy
    for x in range(int(x0), int(x1), dash + gap):
        draw.line([(x, y0), (min(x + dash, x1), y0)], fill=color, width=width)
        draw.line([(x, y1), (min(x + dash, x1), y1)], fill=color, width=width)
    for y in range(int(y0), int(y1), dash + gap):
        draw.line([(x0, y), (x0, min(y + dash, y1))], fill=color, width=width)
        draw.line([(x1, y), (x1, min(y + dash, y1))], fill=color, width=width)


def render_view(cat, pcfg, color_entry):
    layers = pcfg["layers"]
    hex_c = (color_entry.get("canvas_hex") or color_entry.get("swatch_hex") or "#2D314A").lstrip("#")
    tint_rgb = np.array([int(hex_c[i:i + 2], 16) for i in (0, 2, 4)], dtype=np.float32) / 255.0

    mask_im = Image.open(PUBLIC_DIR / layers["mask"].lstrip("/")).convert("RGBA")
    sh_im = Image.open(PUBLIC_DIR / layers["shadow"].lstrip("/")).convert("RGBA")
    hl_im = Image.open(PUBLIC_DIR / layers["highlight"].lstrip("/")).convert("RGBA")
    w, h = mask_im.size

    canvas = np.ones((h, w, 3), dtype=np.float32)
    if layers.get("base"):
        base_im = Image.open(PUBLIC_DIR / layers["base"].lstrip("/")).convert("RGBA")
        b_arr = np.array(base_im, dtype=np.float32) / 255.0
        ba = b_arr[..., 3:4]
        canvas = canvas * (1.0 - ba) + b_arr[..., :3] * ba

    m_arr = np.array(mask_im, dtype=np.float32) / 255.0
    ma = m_arr[..., 3:4]
    canvas = canvas * (1.0 - ma) + tint_rgb[None, None, :] * ma

    s_arr = np.array(sh_im, dtype=np.float32) / 255.0
    sa = s_arr[..., 3:4]
    canvas = canvas * (1.0 - sa) + (canvas * s_arr[..., :3]) * sa

    h_arr = np.array(hl_im, dtype=np.float32) / 255.0
    ha = h_arr[..., 3:4] * 0.20
    screened = 1.0 - (1.0 - canvas) * (1.0 - h_arr[..., :3])
    canvas = canvas * (1.0 - ha) + screened * ha

    out = Image.fromarray(np.clip(canvas * 255.0, 0, 255).astype(np.uint8)).convert("RGBA")
    overlay = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)

    pa = pcfg["printArea"]
    max_in = pcfg["maxInches"]
    x0, y0 = pa["x"] * w, pa["y"] * h
    bw, bh = pa["w"] * w, pa["h"] * h
    x1, y1 = x0 + bw, y0 + bh

    # Draw sample centered square logo (65% of shorter box side)
    logo_side = min(bw, bh) * 0.65
    lx0 = x0 + (bw - logo_side) / 2.0
    ly0 = y0 + (bh - logo_side) / 2.0
    lx1, ly1 = lx0 + logo_side, ly0 + logo_side
    draw.ellipse([lx0, ly0, lx1, ly1], fill=(249, 115, 22, 230), outline=(255, 255, 255, 255), width=4)
    inner = logo_side * 0.28
    draw.rectangle([lx0 + inner, ly0 + inner, lx1 - inner, ly1 - inner], fill=(255, 255, 255, 235))

    # Draw red dashed printArea box
    draw_dashed_rect(draw, (x0, y0, x1, y1), color=(239, 68, 68, 255), width=5)

    # Label banner
    lbl = (
        f"{cat['sku_prefix']} [{pcfg['placement_sku']}] {max_in['w']}x{max_in['h']}\" | "
        f"x={pa['x']:.3f} y={pa['y']:.3f} w={pa['w']:.3f} h={pa['h']:.3f}"
    )
    draw.rectangle([10, 10, min(w - 10, 820), 48], fill=(17, 24, 39, 220))
    draw.text((20, 20), lbl, fill=(255, 255, 255, 255))

    return Image.alpha_composite(out, overlay).convert("RGB")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out-dir", type=str, default=str(DEFAULT_OUT_DIR))
    args = parser.parse_args()

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    with open(CONFIG_PATH, "r", encoding="utf-8") as f:
        cfg = json.load(f)

    rendered = []
    for cat in cfg["categories"]:
        color = next((c for c in cat["colors"] if c["name"] == "Navy Blue"), cat["colors"][0])
        for code, pcfg in cat["placements"].items():
            img = render_view(cat, pcfg, color)
            fname = f"{cat['slug']}_{code}.png"
            img.save(out_dir / fname)
            thumb = img.copy()
            thumb.thumbnail((420, 420))
            rendered.append((fname, thumb))

    # Build two high-res contact sheets (11 views each) for crisp visual inspection
    def save_sheet(items, sheet_name):
        cols = 4
        rows = (len(items) + cols - 1) // cols
        sheet = Image.new("RGB", (cols * 420, rows * 420), (240, 240, 240))
        for idx, (_, th) in enumerate(items):
            r, c = divmod(idx, cols)
            ox = c * 420 + (420 - th.width) // 2
            oy = r * 420 + (420 - th.height) // 2
            sheet.paste(th, (ox, oy))
        sheet.save(out_dir / sheet_name)

    save_sheet(rendered[:12], "audit_sheet_1.png")
    save_sheet(rendered[12:], "audit_sheet_2.png")
    print(f"Rendered {len(rendered)} placement audit views to {out_dir}")


if __name__ == "__main__":
    main()
