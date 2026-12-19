"""
Business logic and service layer for Fabric.js Design Editor.
"""

from decimal import Decimal
import uuid
from PIL import Image

from apps.catalog.models import Category, PrintingMethod
from apps.common.exceptions import BadRequest
from apps.common.s3_storage import (
    PREFIX_ARTWORK,
    PREFIX_MOCKUPS,
    PREFIX_PRINT_FILES,
    PREFIX_THUMBNAILS,
    upload_bytes_to_s3,
    upload_file_to_s3,
)
from .models import DesignAsset, DesignSession, DesignVersion, PlacementDesign
from .print_processor import optimize_mockup_image, prepare_print_png


def _validate_no_ephemeral_urls(placements_data):
    """Reject ephemeral blob: or data: URLs so saved designs always reload cleanly."""
    for p_data in placements_data or []:
        for key in ("design_image_url", "preview_mockup_url"):
            val = (p_data.get(key) or "").strip().lower()
            if val.startswith("blob:") or val.startswith("data:"):
                raise BadRequest("Ephemeral blob:/data: URLs cannot be saved. Upload artwork first.")
        canvas_json = p_data.get("canvas_json") or {}
        for obj in canvas_json.get("objects") or []:
            for field in ("src", "assetUrl"):
                u = (obj.get(field) or "").strip().lower()
                if u.startswith("blob:") or u.startswith("data:"):
                    raise BadRequest("Canvas contains unsaved local image URLs. Re-upload before saving.")


def get_or_create_session(user=None, session_key="", category_id=None):
    """
    Creates a new design session for the given category owned by an authenticated user.
    Pre-populates enabled placement slots (fr, bk, lp, rp, ls, rs).
    """
    category = Category.objects.get(id=category_id)
    default_color = (
        category.default_color
        or category.colors.filter(name__iexact="White").first()
        or category.colors.first()
    )
    default_size = category.sizes.filter(name="M").first() or category.sizes.first()
    default_print = (
        category.printing_methods.filter(is_active=True, code="dtf").first()
        or category.printing_methods.filter(is_active=True).first()
    )

    color_suffix = f" — {default_color.name}" if default_color else ""
    session = DesignSession.objects.create(
        user=user if user and user.is_authenticated else None,
        session_key="",
        category=category,
        selected_color=default_color,
        selected_size=default_size,
        selected_printing_method=default_print,
        title=f"{category.name}{color_suffix}"[:200],
        is_saved=False,
    )

    # Pre-populate placement slots configured for this category
    enabled_configs = list(category.placement_configs.filter(is_enabled=True))
    if enabled_configs:
        for cfg in enabled_configs:
            PlacementDesign.objects.create(
                session=session,
                placement=cfg.placement,
                has_artwork=False,
                width_inches=Decimal("0.00"),
                height_inches=Decimal("0.00"),
            )
    else:
        for code in ["fr", "bk", "lp", "rp", "ls", "rs"]:
            PlacementDesign.objects.create(
                session=session,
                placement=code,
                has_artwork=False,
                width_inches=Decimal("0.00"),
                height_inches=Decimal("0.00"),
            )

    return session


def save_session_data(session, data, mark_saved=True, thumbnail_file=None):
    """
    Updates design session selections, placement canvas states, composite thumbnail,
    marks the design as persistently saved, and creates a version snapshot.
    """
    placements_data = data.get("placements", [])
    _validate_no_ephemeral_urls(placements_data)

    if "title" in data and (data["title"] or "").strip():
        session.title = data["title"].strip()[:200]
    if "selected_color" in data:
        session.selected_color = data["selected_color"]
    if "selected_size" in data:
        session.selected_size = data["selected_size"]
    if "selected_printing_method" in data:
        session.selected_printing_method = data["selected_printing_method"]
    if "preview_thumbnail_url" in data and data["preview_thumbnail_url"]:
        thumb = data["preview_thumbnail_url"].strip()
        if not thumb.lower().startswith(("blob:", "data:")):
            session.preview_thumbnail_url = thumb

    if thumbnail_file is not None:
        thumb_bytes, thumb_ct = optimize_mockup_image(thumbnail_file, max_dim=1000, max_bytes=1_500_000)
        session.preview_thumbnail_url = upload_bytes_to_s3(
            data_bytes=thumb_bytes,
            prefix=PREFIX_THUMBNAILS,
            filename=f"thumb_{str(session.id)[:12]}.png",
            content_type=thumb_ct,
        )

    if mark_saved:
        session.is_saved = True
        if session.status == DesignSession.Status.DRAFT:
            session.status = DesignSession.Status.SAVED
    session.save()

    for p_data in placements_data:
        code = p_data.get("placement")
        placement_obj, _ = PlacementDesign.objects.get_or_create(
            session=session,
            placement=code,
        )
        placement_obj.has_artwork = p_data.get("has_artwork", False)
        placement_obj.canvas_json = p_data.get("canvas_json", {})
        placement_obj.design_image_url = p_data.get("design_image_url", "")
        placement_obj.preview_mockup_url = p_data.get("preview_mockup_url", "")
        placement_obj.width_inches = p_data.get("width_inches", Decimal("0.00"))
        placement_obj.height_inches = p_data.get("height_inches", Decimal("0.00"))
        placement_obj.dpi = p_data.get("dpi", 300)
        placement_obj.rotation_angle = p_data.get("rotation_angle", 0.0)
        placement_obj.quality_rating = p_data.get("quality_rating", "Good")
        placement_obj.save()

    # Fallback preview thumbnail if none explicitly uploaded
    if not session.preview_thumbnail_url:
        first_preview = (
            session.placements.filter(has_artwork=True)
            .exclude(preview_mockup_url="")
            .values_list("preview_mockup_url", flat=True)
            .first()
        )
        if first_preview:
            session.preview_thumbnail_url = first_preview
            session.save(update_fields=["preview_thumbnail_url", "updated_at"])

    # Create immutable version snapshot
    version_count = session.versions.count() + 1
    snapshot_data = {
        "title": session.title,
        "category_id": str(session.category.id),
        "category_name": session.category.name,
        "selected_color_id": session.selected_color.id if session.selected_color else None,
        "selected_size_id": session.selected_size.id if session.selected_size else None,
        "selected_printing_method_id": (
            session.selected_printing_method.id if session.selected_printing_method else None
        ),
        "placements": [
            {
                "placement": p.placement,
                "has_artwork": p.has_artwork,
                "canvas_json": p.canvas_json,
                "design_image_url": p.design_image_url,
                "preview_mockup_url": p.preview_mockup_url,
                "width_inches": float(p.width_inches),
                "height_inches": float(p.height_inches),
                "dpi": p.dpi,
                "rotation_angle": p.rotation_angle,
                "quality_rating": p.quality_rating,
                "design_code": p.design_code,
            }
            for p in session.placements.all()
        ],
    }

    DesignVersion.objects.create(
        session=session,
        version_number=version_count,
        snapshot=snapshot_data,
        is_final_order=False,
    )

    return session


def handle_artwork_upload(file_obj, user=None):
    """
    Processes an uploaded artwork file, gets its dimensions with PIL,
    uploads to AWS S3, and saves a DesignAsset record.
    """
    img = Image.open(file_obj)
    width_px, height_px = img.size
    mime_type = Image.MIME.get(img.format, "image/png")
    file_obj.seek(0)
    file_size_bytes = file_obj.size

    image_url = upload_file_to_s3(
        file_obj,
        prefix=PREFIX_ARTWORK,
        content_type=mime_type,
        filename=file_obj.name,
    )

    asset = DesignAsset.objects.create(
        user=user if user and user.is_authenticated else None,
        image_url=image_url,
        original_filename=file_obj.name,
        width_px=width_px,
        height_px=height_px,
        file_size_bytes=file_size_bytes,
        mime_type=mime_type,
    )

    return asset


def export_placement_files(
    session,
    placement_code,
    design_file,
    mockup_file,
    target_width_inches=None,
    target_height_inches=None,
):
    """
    Process and upload the 2 checkout assets for an active placement to AWS S3:
      1. design_file: Prepared via print_processor (trimmed, smart upscaled or downscaled
         to exact 300 DPI matching target inches, kept <= 24.5 MB).
      2. mockup_file: Composite garment + design preview optimized <= 1200 px / < 1.5 MB.

    Updates PlacementDesign with the resulting HTTPS S3 URLs and exact physical dimensions.
    """
    placement_obj, _ = PlacementDesign.objects.get_or_create(
        session=session,
        placement=placement_code,
    )
    placement_cfg = session.category.placement_configs.filter(placement=placement_code).first()
    max_w = float(placement_cfg.max_width_inches) if placement_cfg else 18.0
    max_h = float(placement_cfg.max_height_inches) if placement_cfg else 20.0

    result = prepare_print_png(
        design_file=design_file,
        target_width_inches=target_width_inches,
        target_height_inches=target_height_inches,
        max_width_inches=max_w,
        max_height_inches=max_h,
    )

    tag = f"{str(session.id)[:8]}_{placement_code}_{uuid.uuid4().hex[:6]}"
    design_url = upload_bytes_to_s3(
        data_bytes=result.png_bytes,
        prefix=PREFIX_PRINT_FILES,
        filename=f"print_{tag}.png",
        content_type="image/png",
    )

    mockup_bytes, mockup_ct = optimize_mockup_image(mockup_file, max_dim=1200, max_bytes=1_500_000)
    mockup_ext = "jpg" if mockup_ct == "image/jpeg" else "png"
    mockup_url = upload_bytes_to_s3(
        data_bytes=mockup_bytes,
        prefix=PREFIX_MOCKUPS,
        filename=f"mockup_{tag}.{mockup_ext}",
        content_type=mockup_ct,
    )

    placement_obj.has_artwork = True
    placement_obj.design_image_url = design_url
    placement_obj.preview_mockup_url = mockup_url
    placement_obj.width_inches = Decimal(f"{result.width_inches:.2f}")
    placement_obj.height_inches = Decimal(f"{result.height_inches:.2f}")
    placement_obj.dpi = result.actual_dpi
    placement_obj.save()

    return {
        "placement": placement_code,
        "design_link": design_url,
        "mockup_link": mockup_url,
        "width_px": result.width_px,
        "height_px": result.height_px,
        "width_inches": result.width_inches,
        "height_inches": result.height_inches,
        "dpi": result.actual_dpi,
        "operation": result.operation,
        "file_size_bytes": result.file_size_bytes,
        "design_code": placement_obj.design_code,
    }
