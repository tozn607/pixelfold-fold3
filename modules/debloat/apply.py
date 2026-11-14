#!/usr/bin/env python3
"""
PixelFold-Fold3 Debloat Module
Removes Tensor-specific services, telemetry, carrier bloat, conflicting comet overlays, and Google bloat.
"""

import glob
import shutil
from pathlib import Path


def _resolve_part_roots(fs_dir: Path):
    """Return lists of candidate roots for system, product, and system_ext."""
    sys_root = fs_dir / "system" / "system"
    if not sys_root.exists():
        sys_root = fs_dir / "system"

    prod_root = fs_dir / "product" / "product"
    if not prod_root.exists():
        prod_root = fs_dir / "product"

    sys_ext_root = fs_dir / "system_ext" / "system_ext"
    if not sys_ext_root.exists():
        sys_ext_root = fs_dir / "system_ext"

    return sys_root, prod_root, sys_ext_root


def _expand_debloat_globs(pat: str, fs_dir: Path, sys_root: Path, prod_root: Path, sys_ext_root: Path):
    """Expand a config debloat pattern across both flat and nested SAR partition layouts."""
    prefix_roots = {
        "system/": [fs_dir / "system" / "system", fs_dir / "system", sys_root],
        "product/": [fs_dir / "product" / "product", fs_dir / "product", prod_root, sys_root / "product"],
        "system_ext/": [fs_dir / "system_ext" / "system_ext", fs_dir / "system_ext", sys_ext_root, sys_root / "system_ext"],
    }
    globs = [str(fs_dir / pat)]
    for prefix, roots in prefix_roots.items():
        if pat.startswith(prefix):
            rel = pat[len(prefix):]
            for root in roots:
                globs.append(str(root / rel))
    return globs


def apply(context):
    fs_dir = Path(context["fs_dir"])
    config = context.get("config", {})
    logger = context["logger"]

    logger.info("Executing Pixel aggressive debloat & Tensor cleanup...")

    sys_root, prod_root, sys_ext_root = _resolve_part_roots(fs_dir)

    purged_count = 0
    debloat_categories = config.get("debloat", {})

    for cat, patterns in debloat_categories.items():
        cat_purged = 0
        for pat in patterns:
            candidate_globs = _expand_debloat_globs(pat, fs_dir, sys_root, prod_root, sys_ext_root)
            matched = []
            for cg in candidate_globs:
                matched.extend(glob.glob(cg))
            for m in sorted(set(matched)):
                m_path = Path(m)
                if m_path.exists() or m_path.is_symlink():
                    if m_path.is_dir() and not m_path.is_symlink():
                        shutil.rmtree(m_path, ignore_errors=True)
                    else:
                        m_path.unlink(missing_ok=True)
                    purged_count += 1
                    cat_purged += 1
        if cat_purged > 0:
            logger.info(f"  [-] Debloated {cat_purged} targets from category '{cat}'")

    # Remove conflicting Pixel donor (felix/comet) overlays so Fold 3 / Treble overlays take precedence
    donor_overlays = [
        "framework-res__felix__auto_generated_rro_product.apk",
        "PixelDisplayService__felix__auto_generated_rro_product.apk",
        "ShannonIms__felix__auto_generated_rro_product.apk",
        "framework-res__comet__auto_generated_rro_product.apk",
        "PixelDisplayService__comet__auto_generated_rro_product.apk",
        "ShannonIms__comet__auto_generated_rro_product.apk",
    ]
    for overlay_dir in {prod_root / "overlay", fs_dir / "product" / "overlay"}:
        if not overlay_dir.exists():
            continue
        for ov_name in donor_overlays:
            ov_path = overlay_dir / ov_name
            if ov_path.exists() or ov_path.is_symlink():
                if ov_path.is_dir() and not ov_path.is_symlink():
                    shutil.rmtree(ov_path, ignore_errors=True)
                else:
                    ov_path.unlink(missing_ok=True)
                purged_count += 1
                logger.info(f"  [-] Removed conflicting donor overlay: {ov_name}")

    # Clean stale dexpreopt boot images, oat directories, and vdex files
    logger.info("  [*] Purging stale dexpreopt boot caches and oat directories...")
    for fw_dir in {sys_root / "framework", fs_dir / "system" / "system" / "framework"}:
        if fw_dir.exists():
            shutil.rmtree(fw_dir / "arm", ignore_errors=True)
            shutil.rmtree(fw_dir / "arm64", ignore_errors=True)
            for ext in ("*.vdex", "*.art", "*.oat"):
                for cache_file in fw_dir.glob(ext):
                    cache_file.unlink(missing_ok=True)

    for etc_dir in {sys_root / "etc", fs_dir / "system" / "system" / "etc"}:
        if etc_dir.exists():
            (etc_dir / "boot-image.prof").unlink(missing_ok=True)
            (etc_dir / "boot-image.bprof").unlink(missing_ok=True)

    for part_root in {sys_root, prod_root, sys_ext_root, fs_dir / "system", fs_dir / "product", fs_dir / "system_ext"}:
        if part_root.exists():
            for oat_dir in part_root.glob("**/oat"):
                if oat_dir.is_dir():
                    shutil.rmtree(oat_dir, ignore_errors=True)

    logger.success(f"Purged {purged_count} bloatware, telemetry, and Tensor-specific items total.")
    return True
