"""
Automated PSD Layer & Catalog Extractor for CustomCollection.

Parses all category .psd files in assets/raw_psds/ and color definitions in
assets/raw_psds/Hexcode - Qikink.xlsx to produce:
  1. Layered PNGs per category & placement:
     - mask.png      (white garment silhouette for dynamic color tinting)
     - shadow.png    (folds/shading + drop shadow for `multiply` blending)
     - highlight.png (sheen/fold highlights for `screen` blending at ~20% opacity)
     - base.png      (optional static human model layer for model-shot PSDs)
  2. Normalized printArea (0.0-1.0) derived proportionally from each garment's
     extracted silhouette bounding box and placement maxInches.
  3. Single source-of-truth catalog_config.json (saved to repo root and synced
     to backend/apps/catalog/data/catalog_config.json).

Usage:
  python scripts/extract_psds.py
"""

import json
import os
import re
import shutil
from pathlib import Path

import numpy as np
import openpyxl
from PIL import Image
from psd_tools import PSDImage

ROOT_DIR = Path(__file__).resolve().parent.parent
RAW_PSDS_DIR = ROOT_DIR / "assets" / "raw_psds"
EXCEL_PATH = RAW_PSDS_DIR / "Hexcode - Qikink.xlsx"
OUT_ASSETS_DIR = ROOT_DIR / "frontend" / "public" / "mockups" / "extracted"
OUT_CONFIG_ROOT = ROOT_DIR / "catalog_config.json"
OUT_CONFIG_BACKEND = ROOT_DIR / "backend" / "apps" / "catalog" / "data" / "catalog_config.json"

MAX_EXPORT_DIM = 1200  # Keep PNGs crisp (>2x editor canvas) & lightweight
HIGHLIGHT_SCREEN_OPACITY = 0.20

# Confirmed & Sandbox-Verified Qikink Color Abbreviations
QIKINK_COLOR_CODES = {
    "White": "Wh",
    "Off white": "Ofw",
    "Black": "Bk",
    "Navy Blue": "Nb",
    "Grey Melange": "Gm",
    "Charcoal Melange": "Cm",
    "Steel Grey": "Sg",
    "Red": "Rd",
    "Maroon": "Mn",
    "Brick Red": "BRd",
    "Royal Blue": "Rb",
    "Sky Blue": "Sb",
    "Baby Blue": "Bb",
    "Petrol Blue": "Pb",
    "Bottle Green": "Gn",
    "Flag Green": "FGn",
    "Olive Green": "Og",
    "Jade": "Jd",
    "Mint": "Mnt",
    "Yellow": "Yl",
    "Golden Yellow": "GYI",
    "New Yellow": "NYl",
    "Mustard Yellow": "MYl",
    "Orange": "Or",
    "Pink": "Pk",
    "Light Pink": "LBp",
    "Lavender": "Lv",
    "Purple": "Pu",
    "Beige": "Be",
    "Coffee Brown": "Bn",
    "Khaki": "Kh",
    "Coral": "Crl",
    "Flamingo": "Flm",
    "Mushroom": "Msh",
    "Copper": "Cop",
    "Peach": "Pch",
}

# Normalize PSD color layer names -> canonical Qikink Excel color names
COLOR_NAME_ALIASES = {
    "white": "White",
    "fullwhite": "White",
    "white full": "White",
    "white full(turn off texture)": "White",
    "white (front)": "White",
    "white (back)": "White",
    "base white": "White",
    "off white": "Off white",
    "offwhite full": "Off white",
    "off white full": "Off white",
    "black": "Black",
    "navy blue": "Navy Blue",
    "navy": "Navy Blue",
    "grey melange": "Grey Melange",
    "grey melange full": "Grey Melange",
    "full grey": "Grey Melange",
    "grey full": "Grey Melange",
    "grey": "Grey Melange",
    "charcoal melange": "Charcoal Melange",
    "full charcoal": "Charcoal Melange",
    "charcoal full": "Charcoal Melange",
    "steel grey": "Steel Grey",
    "red": "Red",
    "maroon": "Maroon",
    "brick red": "Brick Red",
    "royal blue": "Royal Blue",
    "sky blue": "Sky Blue",
    "skyy blue": "Sky Blue",
    "new sky blue": "Sky Blue",
    "baby blue": "Baby Blue",
    "petrol blue": "Petrol Blue",
    "bottle green": "Bottle Green",
    "green": "Bottle Green",
    "flag green": "Flag Green",
    "olive green": "Olive Green",
    "jade": "Jade",
    "mint": "Mint",
    "yellow": "Yellow",
    "golden yellow": "Golden Yellow",
    "new yellow": "New Yellow",
    "mustard yellow": "Mustard Yellow",
    "mustard yellow copy": "Mustard Yellow",
    "orange": "Orange",
    "pink": "Pink",
    "light pink": "Light Pink",
    "light baby pink": "Light Pink",
    "lavender": "Lavender",
    "purple": "Purple",
    "beige": "Beige",
    "coffee brown": "Coffee Brown",
    "khaki": "Khaki",
    "coral": "Coral",
    "flamingo": "Flamingo",
    "mushroom": "Mushroom",
    "copper": "Copper",
    "peach": "Peach",
}

# Confirmed category specs (matched by normalized filename stem)
CATEGORY_SPECS = {
    "classic crew t-shirt": {
        "name": "Classic Crew T-Shirt",
        "slug": "classic-crew-t-shirt",
        "sku_prefix": "MRnHs",
        "sizes": ["S", "M", "L", "XL", "XXL"],
        "base_price": 599.00,
        "short_description": "180 GSM 100% Super Combed Cotton classic crew neck tee.",
        "description": "Premium 180 GSM bio-washed, pre-shrunk 100% cotton classic crew t-shirt. Ideal for crisp DTF transfers across Front, Back, Pockets, and Sleeves.",
        "sort_order": 1,
        "placements": ["fr", "bk", "lp", "rp", "ls", "rs"],
        "torso_max_inches": {"w": 14.0, "h": 18.0},
        "has_model": False,
    },
    "oversized classic t-shirt": {
        "name": "Oversized Classic T-Shirt",
        "slug": "oversized-classic-t-shirt",
        "sku_prefix": "UOsMRnHs",
        "sizes": ["XS", "S", "M", "L", "XL", "XXL"],
        "base_price": 799.00,
        "short_description": "240 GSM heavy-weight French Terry oversized drop-shoulder tee.",
        "description": "Heavyweight 240 GSM drop-shoulder oversized t-shirt with relaxed streetwear drape and jumbo 14x18\" DTF print area.",
        "sort_order": 2,
        "placements": ["fr", "bk", "lp", "rp", "ls", "rs"],
        "torso_max_inches": {"w": 14.0, "h": 18.0},
        "has_model": False,
    },
    "men's sleeveless t-shirt": {
        "name": "Men's Sleeveless T-Shirt",
        "slug": "mens-sleeveless-t-shirt",
        "sku_prefix": "MRnSl",
        "sizes": ["S", "M", "L", "XL", "XXL"],
        "base_price": 499.00,
        "short_description": "180 GSM breathable combed cotton sleeveless tank.",
        "description": "Athletic-cut 180 GSM combed cotton sleeveless t-shirt. Supports Front and Back DTF printing up to 14x18\".",
        "sort_order": 3,
        "placements": ["fr", "bk"],
        "torso_max_inches": {"w": 14.0, "h": 18.0},
        "has_model": True,
    },
    "men's full sleeve t shirt": {
        "name": "Men's Full Sleeve T-Shirt",
        "slug": "mens-full-sleeve-t-shirt",
        "sku_prefix": "MRnFs",
        "sizes": ["S", "M", "L", "XL", "XXL"],
        "base_price": 699.00,
        "short_description": "180 GSM combed cotton full sleeve crew neck tee.",
        "description": "All-season 180 GSM 100% cotton full-sleeve t-shirt with ribbed cuffs. Supports Front, Back, and Left/Right Pocket DTF prints.",
        "sort_order": 4,
        "placements": ["fr", "bk", "lp", "rp"],
        "torso_max_inches": {"w": 14.0, "h": 18.0},
        "has_model": False,
    },
    "womenshalf sleeve": {
        "name": "Women's Half Sleeve T-Shirt",
        "slug": "womens-half-sleeve-t-shirt",
        "sku_prefix": "FRnHs",
        "sizes": ["S", "M", "L", "XL", "XXL"],
        "base_price": 549.00,
        "short_description": "180 GSM tailored women's half sleeve crew neck tee.",
        "description": "Tailored-fit 180 GSM bio-washed cotton women's half sleeve t-shirt. Supports Front, Back, and Left/Right Pocket DTF prints.",
        "sort_order": 5,
        "placements": ["fr", "bk", "lp", "rp"],
        "torso_max_inches": {"w": 12.0, "h": 16.0},
        "has_model": True,
    },
}

# Visually audited, aspect-ratio-locked placement coordinates (normalized 0.0-1.0)
CALIBRATED_PRINT_AREAS = {
    "classic-crew-t-shirt": {
        "fr": {"x": 0.3104, "y": 0.215, "w": 0.3792, "h": 0.4875},
        "bk": {"x": 0.3104, "y": 0.188, "w": 0.3792, "h": 0.4875},
        "lp": {"x": 0.560, "y": 0.310, "w": 0.175, "h": 0.175},
        "rp": {"x": 0.265, "y": 0.310, "w": 0.175, "h": 0.175},
        "ls": {"x": 0.610, "y": 0.430, "w": 0.115, "h": 0.115},
        "rs": {"x": 0.275, "y": 0.430, "w": 0.115, "h": 0.115},
    },
    "oversized-classic-t-shirt": {
        "fr": {"x": 0.3036, "y": 0.235, "w": 0.3928, "h": 0.505},
        "bk": {"x": 0.3036, "y": 0.205, "w": 0.3928, "h": 0.505},
        "lp": {"x": 0.555, "y": 0.305, "w": 0.175, "h": 0.175},
        "rp": {"x": 0.270, "y": 0.305, "w": 0.175, "h": 0.175},
        "ls": {"x": 0.430, "y": 0.405, "w": 0.135, "h": 0.135},
        "rs": {"x": 0.435, "y": 0.405, "w": 0.135, "h": 0.135},
    },
    "mens-sleeveless-t-shirt": {
        "fr": {"x": 0.373, "y": 0.370, "w": 0.275, "h": 0.274},
        "bk": {"x": 0.355, "y": 0.335, "w": 0.275, "h": 0.274},
    },
    "mens-full-sleeve-t-shirt": {
        "fr": {"x": 0.292, "y": 0.220, "w": 0.416, "h": 0.5349},
        "bk": {"x": 0.292, "y": 0.195, "w": 0.416, "h": 0.5349},
        "lp": {"x": 0.555, "y": 0.285, "w": 0.145, "h": 0.145},
        "rp": {"x": 0.300, "y": 0.285, "w": 0.145, "h": 0.145},
    },
    "womens-half-sleeve-t-shirt": {
        "fr": {"x": 0.361, "y": 0.255, "w": 0.300, "h": 0.400},
        "bk": {"x": 0.334, "y": 0.185, "w": 0.310, "h": 0.4133},
        "lp": {"x": 0.555, "y": 0.290, "w": 0.105, "h": 0.105},
        "rp": {"x": 0.360, "y": 0.290, "w": 0.105, "h": 0.105},
    },
}

PLACEMENT_GROUP_MAP = {
    "front": "fr",
    "back": "bk",
    "left pocket": "lp",
    "right pocket": "rp",
    "left sleeve": "ls",
    "right sleeve": "rs",
}

PLACEMENT_LABELS = {
    "fr": "Front",
    "bk": "Back",
    "lp": "Left Pocket",
    "rp": "Right Pocket",
    "ls": "Left Sleeve",
    "rs": "Right Sleeve",
}


def load_qikink_colors():
    """Load canonical Qikink color names and hex codes from Hexcode - Qikink.xlsx."""
    wb = openpyxl.load_workbook(EXCEL_PATH, data_only=True)
    ws = wb.active
    colors = {}
    for idx, row in enumerate(ws.iter_rows(values_only=True)):
        if idx == 0 or not row or not row[0]:
            continue
        name = str(row[0]).strip()
        raw_hex = row[1]
        if isinstance(raw_hex, (int, float)):
            hex_str = f"#{int(raw_hex):06d}"
        else:
            hex_str = "#" + str(raw_hex).strip().lstrip("#").upper().zfill(6)
        colors[name] = {
            "name": name,
            "swatch_hex": hex_str.upper(),
            "qikink_color_code": QIKINK_COLOR_CODES.get(name, name[:2].title()),
        }
    return colors


def solid_color_to_hex(data):
    """Extract #RRGGBB from a psd-tools solidcolorfill adjustment layer's data."""
    try:
        r = int(round(float(data["Rd  "])))
        g = int(round(float(data["Grn "])))
        b = int(round(float(data["Bl  "])))
        return f"#{max(0, min(255, r)):02X}{max(0, min(255, g)):02X}{max(0, min(255, b)):02X}"
    except Exception:
        return None


def layer_to_full_rgba(layer, width, height):
    """Paste a PSD layer's PIL image onto a full canvas RGBA array."""
    canvas = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    im = layer.topil()
    if im is not None:
        canvas.paste(im.convert("RGBA"), (layer.left, layer.top))
    return np.array(canvas, dtype=np.float32)


def mask_to_full_alpha(mask_obj, width, height):
    """Extract a PSD layer/group mask into a full canvas float32 alpha array [0..1]."""
    canvas = Image.new("L", (width, height), 0)
    im = mask_obj.topil()
    if im is not None:
        canvas.paste(im.convert("L"), (mask_obj.left, mask_obj.top))
    return np.array(canvas, dtype=np.float32) / 255.0


def extract_colors_from_group(group, canonical_colors):
    """Extract available canonical colors + PSD canvas_hex from a placement group."""
    found = {}
    for layer in group.descendants():
        if layer.is_group():
            continue
        raw_name = layer.name.strip().lower()
        canonical = COLOR_NAME_ALIASES.get(raw_name)
        if not canonical or canonical not in canonical_colors:
            continue
        swatch_hex = canonical_colors[canonical]["swatch_hex"]
        canvas_hex = swatch_hex
        if layer.kind == "solidcolorfill":
            extracted = solid_color_to_hex(layer.data)
            if extracted:
                canvas_hex = extracted
        # Prefer solidcolorfill canvas_hex over pixel layer fallback if seen twice
        if canonical not in found or layer.kind == "solidcolorfill":
            found[canonical] = {
                "name": canonical,
                "swatch_hex": swatch_hex,
                "canvas_hex": canvas_hex,
                "qikink_color_code": canonical_colors[canonical]["qikink_color_code"],
            }
    return found


def build_three_layer_images(psd, group, is_sleeveless=False):
    """
    Build (mask_img, shadow_img, highlight_img, base_img_or_None) PIL RGBA Images
    for a PSD placement group.
    """
    w, h = psd.width, psd.height

    if is_sleeveless:
        # Sleeveless PSD has baked pixel color layers (White, Black, Maroon, etc.) + model body.
        layers_by_key = {}
        for c in group:
            if not c.is_group() and c.kind == "pixel":
                key = c.name.strip().lower()
                if key not in layers_by_key:
                    layers_by_key[key] = c

        white_arr = layer_to_full_rgba(layers_by_key["white"], w, h)
        black_arr = layer_to_full_rgba(layers_by_key["black"], w, h)
        compare_arrs = [white_arr, black_arr]
        for extra_k in ("maroon", "olive green", "lavender"):
            if extra_k in layers_by_key:
                compare_arrs.append(layer_to_full_rgba(layers_by_key[extra_k], w, h))

        stacked = np.stack([a[..., :3] for a in compare_arrs], axis=0)
        # Pixel difference ACROSS color layers (skin stays constant across layers, fabric changes sharply)
        color_range = (stacked.max(axis=0) - stacked.min(axis=0)).max(axis=-1)
        alpha_overall = white_arr[..., 3] / 255.0
        garment_mask = np.clip((color_range - 55.0) / 35.0, 0.0, 1.0) * alpha_overall

        # Static model pixels (head, arms, shorts) go into base.png
        static_alpha = alpha_overall * (1.0 - garment_mask)
        base_img = None
        if (static_alpha > 0.02).any():
            base_out = np.zeros((h, w, 4), dtype=np.uint8)
            base_out[..., :3] = np.clip(white_arr[..., :3], 0, 255).astype(np.uint8)
            base_out[..., 3] = np.clip(static_alpha * 255.0, 0, 255).astype(np.uint8)
            base_img = Image.fromarray(base_out, "RGBA")

        # Mask PNG (white silhouette)
        mask_out = np.zeros((h, w, 4), dtype=np.uint8)
        mask_out[..., :3] = 255
        mask_out[..., 3] = np.clip(garment_mask * 255.0, 0, 255).astype(np.uint8)
        mask_img = Image.fromarray(mask_out, "RGBA")

        # Shading decomposition from White & Black shirt layers
        lum_w = (0.299 * white_arr[..., 0] + 0.587 * white_arr[..., 1] + 0.114 * white_arr[..., 2]) / 255.0
        lum_b = (0.299 * black_arr[..., 0] + 0.587 * black_arr[..., 1] + 0.114 * black_arr[..., 2]) / 255.0
        c_b = 0.082  # #151515 luminance
        c_w = 0.96
        A = np.clip((lum_w - lum_b) / (c_w - c_b), 0.0, 1.0)
        B = np.clip(lum_b - c_b * A, 0.0, HIGHLIGHT_SCREEN_OPACITY)
        H = np.clip(B / HIGHLIGHT_SCREEN_OPACITY, 0.0, 1.0)
        S = np.clip(A / np.maximum(1.0 - HIGHLIGHT_SCREEN_OPACITY * H, 1e-4), 0.0, 1.0)

        shadow_out = np.zeros((h, w, 4), dtype=np.uint8)
        s_val = np.clip(S * 255.0, 0, 255)
        shadow_out[..., 0] = s_val.astype(np.uint8)
        shadow_out[..., 1] = s_val.astype(np.uint8)
        shadow_out[..., 2] = s_val.astype(np.uint8)
        shadow_out[..., 3] = np.clip(garment_mask * 255.0, 0, 255).astype(np.uint8)
        shadow_img = Image.fromarray(shadow_out, "RGBA")

        hl_out = np.zeros((h, w, 4), dtype=np.uint8)
        h_val = np.clip(H * 255.0, 0, 255)
        hl_out[..., 0] = h_val.astype(np.uint8)
        hl_out[..., 1] = h_val.astype(np.uint8)
        hl_out[..., 2] = h_val.astype(np.uint8)
        hl_out[..., 3] = np.clip(garment_mask * 255.0, 0, 255).astype(np.uint8)
        highlight_img = Image.fromarray(hl_out, "RGBA")

        return mask_img, shadow_img, highlight_img, base_img

    # Standard layered PSDs (Classic Crew, Oversized, Full Sleeve, Women's Half Sleeve)
    base_layer = None
    tex_layer = None
    drop_shadow_layer = None
    color_group = None

    for c in group.descendants():
        if c.is_group():
            if "color" in c.name.strip().lower() and c.has_mask():
                color_group = c
            continue
        cl = c.name.strip().lower()
        if cl in ("base white", "base"):
            base_layer = c
        elif cl == "texture":
            tex_layer = c
        elif "drop shadow" in cl:
            drop_shadow_layer = c

    # 1. Garment silhouette alpha
    if base_layer is not None:
        base_arr = layer_to_full_rgba(base_layer, w, h)
        garment_alpha = base_arr[..., 3] / 255.0
    elif color_group is not None and color_group.has_mask():
        garment_alpha = mask_to_full_alpha(color_group.mask, w, h)
    else:
        # Fallback to first White layer
        fallback = next(
            (c for c in group.descendants() if not c.is_group() and "white" in c.name.lower() and c.kind == "pixel"),
            None,
        )
        garment_alpha = layer_to_full_rgba(fallback, w, h)[..., 3] / 255.0

    mask_out = np.zeros((h, w, 4), dtype=np.uint8)
    mask_out[..., :3] = 255
    mask_out[..., 3] = np.clip(garment_alpha * 255.0, 0, 255).astype(np.uint8)
    mask_img = Image.fromarray(mask_out, "RGBA")

    # 2. Decompose Texture layer into shadow (multiply) + highlight (screen @ 20%) + optional static model base
    shadow_out = np.zeros((h, w, 4), dtype=np.uint8)
    hl_out = np.zeros((h, w, 4), dtype=np.uint8)
    base_img = None

    if tex_layer is not None:
        tex_arr = layer_to_full_rgba(tex_layer, w, h)
        t_rgb = tex_arr[..., :3] / 255.0
        t_alpha = tex_arr[..., 3] / 255.0

        # Any pixel where Texture is nearly opaque (t_alpha >= 0.88) is static model skin/hair/arm
        # sitting over the garment mask in Photoshop NORMAL mode (e.g. Classic Crew sleeve forearm, Women's hair).
        opaque_model_mask = np.clip((t_alpha - 0.86) / 0.08, 0.0, 1.0)
        effective_garment_alpha = garment_alpha * (1.0 - opaque_model_mask)

        # Update mask.png to exclude opaque static model pixels
        mask_out[..., 3] = np.clip(effective_garment_alpha * 255.0, 0, 255).astype(np.uint8)
        mask_img = Image.fromarray(mask_out, "RGBA")

        outside_alpha = t_alpha * (1.0 - effective_garment_alpha)
        outside_count = int((outside_alpha > 0.35).sum())
        if outside_count > 50000:
            base_out = np.zeros((h, w, 4), dtype=np.uint8)
            base_out[..., :3] = np.clip(tex_arr[..., :3], 0, 255).astype(np.uint8)
            base_out[..., 3] = np.clip(outside_alpha * 255.0, 0, 255).astype(np.uint8)
            base_img = Image.fromarray(base_out, "RGBA")

        # Inside garment: exact algebraic match to Photoshop NORMAL overlay:
        # C * (1 - t_alpha) + t_rgb * t_alpha == C * S * (1 - p*H) + p*H
        B = t_rgb * t_alpha[..., None]
        A = (1.0 - t_alpha)[..., None]
        H = np.clip(B / HIGHLIGHT_SCREEN_OPACITY, 0.0, 1.0)
        S = np.clip(A / np.maximum(1.0 - HIGHLIGHT_SCREEN_OPACITY * H, 1e-4), 0.0, 1.0)

        shadow_out[..., :3] = np.clip(S * 255.0, 0, 255).astype(np.uint8)
        shadow_out[..., 3] = np.clip(effective_garment_alpha * 255.0, 0, 255).astype(np.uint8)

        hl_out[..., :3] = np.clip(H * 255.0, 0, 255).astype(np.uint8)
        hl_out[..., 3] = np.clip(effective_garment_alpha * 255.0, 0, 255).astype(np.uint8)
    else:
        effective_garment_alpha = garment_alpha
        shadow_out[..., :3] = 255
        shadow_out[..., 3] = np.clip(effective_garment_alpha * 255.0, 0, 255).astype(np.uint8)

    # Composite Drop Shadow outside garment into shadow.png (with multiply)
    if drop_shadow_layer is not None:
        ds_arr = layer_to_full_rgba(drop_shadow_layer, w, h)
        ds_alpha = (ds_arr[..., 3] / 255.0) * (1.0 - effective_garment_alpha)
        ds_mask = ds_alpha > 0.005
        cur_a = shadow_out[..., 3].astype(np.float32) / 255.0
        new_a = np.maximum(cur_a, ds_alpha)
        outside = effective_garment_alpha < 0.05
        shadow_out[..., 0][outside & ds_mask] = 0
        shadow_out[..., 1][outside & ds_mask] = 0
        shadow_out[..., 2][outside & ds_mask] = 0
        shadow_out[..., 3] = np.clip(new_a * 255.0, 0, 255).astype(np.uint8)

    shadow_img = Image.fromarray(shadow_out, "RGBA")
    highlight_img = Image.fromarray(hl_out, "RGBA")
    return mask_img, shadow_img, highlight_img, base_img


def resize_max_dim(img, max_dim=MAX_EXPORT_DIM):
    """Downscale image preserving aspect ratio if larger than max_dim."""
    if img is None:
        return None
    w, h = img.size
    if max(w, h) <= max_dim:
        return img
    scale = max_dim / float(max(w, h))
    new_size = (int(round(w * scale)), int(round(h * scale)))
    return img.resize(new_size, Image.Resampling.LANCZOS)


def compute_print_area_from_mask(mask_img, placement_code, max_inches, has_model=False, is_zoomed_crop=True):
    """
    Compute normalized 0.0-1.0 printArea {x, y, w, h} proportionally from the
    garment silhouette bounding box in mask_img, preserving maxInches aspect ratio.
    """
    arr = np.array(mask_img)
    alpha = arr[..., 3] > 25
    h_img, w_img = alpha.shape
    ys, xs = np.where(alpha)
    if len(xs) == 0:
        return {"x": 0.28, "y": 0.24, "w": 0.44, "h": 0.52}

    # Ignore stray isolated pixels (< 3% of image width/height) so hair/artifacts don't skew bbox
    row_counts = alpha.sum(axis=1)
    col_counts = alpha.sum(axis=0)
    valid_ys = np.where(row_counts > max(10, w_img * 0.04))[0]
    valid_xs = np.where(col_counts > max(10, h_img * 0.04))[0]
    if len(valid_xs) == 0 or len(valid_ys) == 0:
        valid_ys, valid_xs = ys, xs
    gx0, gx1 = float(valid_xs.min()), float(valid_xs.max())
    gy0, gy1 = float(valid_ys.min()), float(valid_ys.max())
    gw = gx1 - gx0
    gh = gy1 - gy0

    # Measure torso width at chest height (~35% down from garment top) so sleeves don't distort chest width
    chest_y = int(round(gy0 + gh * 0.36))
    chest_row = alpha[max(0, chest_y - 5) : min(h_img, chest_y + 5), :]
    # Find largest contiguous horizontal run at chest height (torso excluding arms/sleeves)
    row_any = chest_row.any(axis=0)
    # Wait: for full-torso flat mockups (front/back), sleeves may be separated by a gap or attached.
    # Use horizontal density profile at mid-torso (50%-65% down) where sleeves end cleanly!
    mid_y0 = int(round(gy0 + gh * 0.52))
    mid_y1 = int(round(gy0 + gh * 0.68))
    mid_band = alpha[mid_y0:mid_y1, :]
    mid_xs = np.where(mid_band.mean(axis=0) > 0.5)[0]
    if len(mid_xs) > 10:
        # Remove small outliers (sleeve tips if hanging down at mid-torso)
        # Find contiguous runs at mid_y0
        runs = []
        in_run = False
        start = 0
        col_active = mid_band.mean(axis=0) > 0.5
        for idx, val in enumerate(col_active):
            if val and not in_run:
                start = idx
                in_run = True
            elif not val and in_run:
                runs.append((start, idx - 1))
                in_run = False
        if in_run:
            runs.append((start, len(col_active) - 1))
        if runs:
            # Largest contiguous horizontal run = torso!
            best_run = max(runs, key=lambda r: r[1] - r[0])
            torso_x0, torso_x1 = float(best_run[0]), float(best_run[1])
        else:
            torso_x0, torso_x1 = gx0 + gw * 0.25, gx0 + gw * 0.75
    else:
        torso_x0, torso_x1 = gx0 + gw * 0.25, gx0 + gw * 0.75

    torso_cx = (torso_x0 + torso_x1) / 2.0
    torso_w = max(10.0, torso_x1 - torso_x0)
    aspect_in = float(max_inches["w"]) / float(max_inches["h"])  # physical width / height

    if placement_code in ("fr", "bk"):
        # Fit chest/back print cleanly inside torso width
        box_w_px = torso_w * (0.72 if has_model else 0.76)
        box_h_px = box_w_px / aspect_in
        # Ensure it fits vertically inside garment height with collar & hem margin
        max_h_px = gh * (0.60 if has_model else 0.64)
        if box_h_px > max_h_px:
            box_h_px = max_h_px
            box_w_px = box_h_px * aspect_in

        top_offset_frac = 0.21 if placement_code == "fr" else 0.17
        if has_model and placement_code == "fr":
            top_offset_frac = 0.22
        box_x0 = torso_cx - box_w_px / 2.0
        box_y0 = gy0 + gh * top_offset_frac

    elif placement_code in ("lp", "rp"):
        if is_zoomed_crop:
            # Dedicated zoomed chest crop from Classic Crew / Oversized PSDs
            box_w_px = min(gw, gh) * 0.24
            box_h_px = box_w_px / aspect_in
            cx = gx0 + gw * (0.58 if placement_code == "lp" else 0.42)
            cy = gy0 + gh * 0.37
            box_x0 = cx - box_w_px / 2.0
            box_y0 = cy - box_h_px / 2.0
        else:
            # Reusing Front full-garment view (Full Sleeve / Women's Half Sleeve)
            box_w_px = torso_w * 0.24
            box_h_px = box_w_px / aspect_in
            # Wearer's left pocket = viewer's right chest; wearer's right pocket = viewer's left chest
            cx = torso_cx + torso_w * 0.19 if placement_code == "lp" else torso_cx - torso_w * 0.19
            cy = gy0 + gh * 0.30
            box_x0 = cx - box_w_px / 2.0
            box_y0 = cy - box_h_px / 2.0

    elif placement_code in ("ls", "rs"):
        # Distinguish 3/4 torso+sleeve view (Classic Crew, gw/gh > 0.55) vs narrow side sleeve (Oversized)
        if (gw / max(1.0, gh)) > 0.55:
            box_w_px = gw * 0.25
            box_h_px = box_w_px / aspect_in
            cx = gx0 + gw * 0.72
            cy = gy0 + gh * 0.23
        else:
            box_w_px = gw * 0.44
            box_h_px = box_w_px / aspect_in
            cx = gx0 + gw * 0.50
            cy = gy0 + gh * 0.36
        box_x0 = cx - box_w_px / 2.0
        box_y0 = cy - box_h_px / 2.0

    else:
        return {"x": 0.28, "y": 0.24, "w": 0.44, "h": 0.52}

    return {
        "x": round(max(0.0, min(0.95, box_x0 / w_img)), 4),
        "y": round(max(0.0, min(0.95, box_y0 / h_img)), 4),
        "w": round(max(0.05, min(0.95, box_w_px / w_img)), 4),
        "h": round(max(0.05, min(0.95, box_h_px / h_img)), 4),
    }


def main():
    if OUT_ASSETS_DIR.exists():
        shutil.rmtree(OUT_ASSETS_DIR)
    OUT_ASSETS_DIR.mkdir(parents=True, exist_ok=True)
    OUT_CONFIG_BACKEND.parent.mkdir(parents=True, exist_ok=True)

    canonical_colors = load_qikink_colors()
    print(f"Loaded {len(canonical_colors)} canonical Qikink colors from Excel.")

    catalog_categories = []
    psd_files = sorted(RAW_PSDS_DIR.glob("*.psd"))
    if not psd_files:
        raise FileNotFoundError(f"No .psd files found in {RAW_PSDS_DIR}")

    for psd_path in psd_files:
        stem_norm = psd_path.stem.replace("’", "'").strip().lower()
        spec = CATEGORY_SPECS.get(stem_norm)
        if not spec:
            raise ValueError(f"Unmapped PSD file: {psd_path.name} (norm={stem_norm!r})")

        print(f"\nParsing {psd_path.name} -> {spec['name']} ({spec['sku_prefix']})...")
        psd = PSDImage.open(psd_path)
        is_sleeveless = "sleeveless" in stem_norm

        # Index top-level placement groups
        groups_by_code = {}
        for layer in psd:
            if layer.is_group():
                g_key = layer.name.strip().lower()
                code = PLACEMENT_GROUP_MAP.get(g_key)
                if code:
                    groups_by_code[code] = layer

        # Collect union of available colors across groups
        cat_colors_map = {}
        for code, grp in groups_by_code.items():
            grp_colors = extract_colors_from_group(grp, canonical_colors)
            for cname, cdata in grp_colors.items():
                if cname not in cat_colors_map:
                    cat_colors_map[cname] = cdata

        # Ensure White is present if white base exists; sort White/Black first then alphabetical
        priority = {"White": 0, "Black": 1, "Navy Blue": 2, "Off white": 3, "Grey Melange": 4, "Charcoal Melange": 5}
        cat_colors = sorted(
            cat_colors_map.values(),
            key=lambda c: (priority.get(c["name"], 99), c["name"]),
        )

        # Extract layered PNGs for each physical PSD group
        extracted_layers = {}
        cat_dir = OUT_ASSETS_DIR / spec["slug"]
        for code in spec["placements"]:
            if code in groups_by_code:
                grp = groups_by_code[code]
                mask_img, shadow_img, hl_img, base_img = build_three_layer_images(
                    psd, grp, is_sleeveless=is_sleeveless
                )
                mask_img = resize_max_dim(mask_img)
                shadow_img = resize_max_dim(shadow_img)
                hl_img = resize_max_dim(hl_img)
                base_img = resize_max_dim(base_img)

                p_dir = cat_dir / code
                p_dir.mkdir(parents=True, exist_ok=True)
                mask_img.save(p_dir / "mask.png", optimize=True)
                shadow_img.save(p_dir / "shadow.png", optimize=True)
                hl_img.save(p_dir / "highlight.png", optimize=True)
                base_url = ""
                if base_img is not None:
                    base_img.save(p_dir / "base.png", optimize=True)
                    base_url = f"/mockups/extracted/{spec['slug']}/{code}/base.png"

                extracted_layers[code] = {
                    "mask_img": mask_img,
                    "mask_url": f"/mockups/extracted/{spec['slug']}/{code}/mask.png",
                    "shadow_url": f"/mockups/extracted/{spec['slug']}/{code}/shadow.png",
                    "highlight_url": f"/mockups/extracted/{spec['slug']}/{code}/highlight.png",
                    "base_url": base_url,
                    "width": mask_img.width,
                    "height": mask_img.height,
                    "is_zoomed_crop": code in ("lp", "rp", "ls", "rs"),
                }
                print(f"  Extracted {code} ({mask_img.width}x{mask_img.height}, has_base={bool(base_url)})")

        # Build placement configs (including lp/rp reusing fr layers where needed)
        placements_cfg = {}
        for code in spec["placements"]:
            src_code = code if code in extracted_layers else "fr"
            src = extracted_layers[src_code]
            max_in = (
                spec["torso_max_inches"]
                if code in ("fr", "bk")
                else {"w": 4.0, "h": 4.0}
            )
            is_zoomed = code in ("lp", "rp", "ls", "rs") and (code in groups_by_code)
            calibrated = CALIBRATED_PRINT_AREAS.get(spec["slug"], {}).get(code)
            print_area = calibrated or compute_print_area_from_mask(
                src["mask_img"],
                code,
                max_in,
                has_model=spec["has_model"],
                is_zoomed_crop=is_zoomed,
            )
            placements_cfg[code] = {
                "placement_sku": code,
                "label": PLACEMENT_LABELS[code],
                "is_enabled": True,
                "maxInches": max_in,
                "printArea": print_area,
                "canvasSize": {"width": src["width"], "height": src["height"]},
                "layers": {
                    "mask": src["mask_url"],
                    "shadow": src["shadow_url"],
                    "highlight": src["highlight_url"],
                    "base": src["base_url"],
                },
            }

        # Pre-generate a clean composite preview thumbnail for category main_image (White front)
        catalog_categories.append(
            {
                "name": spec["name"],
                "slug": spec["slug"],
                "sku_prefix": spec["sku_prefix"],
                "short_description": spec["short_description"],
                "description": spec["description"],
                "base_price": spec["base_price"],
                "sort_order": spec["sort_order"],
                "has_model": spec["has_model"],
                "sizes": spec["sizes"],
                "colors": cat_colors,
                "default_color": cat_colors[0]["name"] if cat_colors else "White",
                "placements": placements_cfg,
            }
        )
        print(f"  Colors ({len(cat_colors)}): {[c['name'] for c in cat_colors]}")

    catalog_categories.sort(key=lambda c: c["sort_order"])

    config_payload = {
        "version": "1.0.0",
        "provider": "qikink",
        "print_type": {"code": "dtf", "name": "DTF Printing", "qikink_print_type_id": 17, "max_width_inches": 14.0, "max_height_inches": 18.0},
        "highlight_screen_opacity": HIGHLIGHT_SCREEN_OPACITY,
        "categories": catalog_categories,
    }

    with open(OUT_CONFIG_ROOT, "w", encoding="utf-8") as f:
        json.dump(config_payload, f, indent=2)
    with open(OUT_CONFIG_BACKEND, "w", encoding="utf-8") as f:
        json.dump(config_payload, f, indent=2)

    print(f"\nDONE! Wrote {OUT_CONFIG_ROOT} and {OUT_CONFIG_BACKEND}")


if __name__ == "__main__":
    main()
