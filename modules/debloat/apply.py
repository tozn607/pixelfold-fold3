#!/usr/bin/env python3
"""
NevaOS Debloat Module
Removes bloatware, Knox containers, telemetry, carrier bloat, and incompatible services.
"""

import glob
import shutil
from pathlib import Path


def apply(context):
    fs_dir = context["fs_dir"]
    config = context.get("config", {})
    logger = context["logger"]

    logger.info("Executing comprehensive debloat...")

    sys_root = fs_dir / "system" / "system"
    if not sys_root.exists():
        sys_root = fs_dir / "system"

    prod_root = fs_dir / "product" / "product"
    if not prod_root.exists():
        prod_root = fs_dir / "product"

    purged_count = 0
    debloat_categories = config.get("debloat", {})

    for cat, patterns in debloat_categories.items():
        cat_purged = 0
        for pat in patterns:
            candidate_globs = [str(fs_dir / pat)]
            if pat.startswith("system/"):
                candidate_globs.append(str(fs_dir / "system" / pat))
            elif pat.startswith("product/"):
                candidate_globs.append(str(fs_dir / "product" / pat))
            matched = []
            for cg in candidate_globs:
                matched.extend(glob.glob(cg))
            for m in set(matched):
                m_path = Path(m)
                m_lower = m_path.name.lower()
                if any(x in m_lower for x in [
                    "clockpackage", "calculator", "calendar", "voicenote", "reminder", "thombrowne", "arialnarrow"
                ]):
                    continue
                if m_path.exists() or m_path.is_symlink():
                    if m_path.is_dir() and not m_path.is_symlink():
                        shutil.rmtree(m_path, ignore_errors=True)
                    else:
                        m_path.unlink(missing_ok=True)
                    purged_count += 1
                    cat_purged += 1
        if cat_purged > 0:
            logger.info(f"  [-] Debloated {cat_purged} targets from category '{cat}'")

    # Disable incompatible Qualcomm HAL services from Snapdragon 8 Gen 2 / donor system_ext
    for qcc_rc in [
        sys_root / "system_ext/etc/init/vendor.qti.hardware.qccsyshal@1.2-service.rc",
        sys_root / "system_ext/etc/init/vendor.qti.qccsyshal_aidl-service.rc",
        fs_dir / "system_ext/system_ext/etc/init/vendor.qti.hardware.qccsyshal@1.2-service.rc",
        fs_dir / "system_ext/system_ext/etc/init/vendor.qti.qccsyshal_aidl-service.rc",
    ]:
        if qcc_rc.exists():
            qcc_rc.unlink(missing_ok=True)
            logger.info(f"  [-] Removed incompatible Qualcomm service init script: {qcc_rc.name}")

    # Disable incompatible Qualcomm loc_sys_service from Snapdragon 8 Gen 2 / donor system_ext
    # Fold 3 (SM8350) uses HIDL GNSS (android.hardware.gnss@2.1-service-qti), not AIDL ILocAidlGnss
    for loc_target in [
        sys_root / "system_ext/etc/init/loc_sys_service.rc",
        fs_dir / "system_ext/system_ext/etc/init/loc_sys_service.rc",
        fs_dir / "system_ext/etc/init/loc_sys_service.rc",
        sys_root / "system_ext/bin/loc_sys_service",
        fs_dir / "system_ext/system_ext/bin/loc_sys_service",
        fs_dir / "system_ext/bin/loc_sys_service",
    ]:
        if loc_target.exists():
            loc_target.unlink(missing_ok=True)
            logger.info(f"  [-] Removed incompatible Qualcomm GNSS service target: {loc_target.name}")

    # Debloat Fold 5 Qualcomm QCC app to stop 15s ANR loop and debuggerd dump storm
    for qcc_app in [
        sys_root / "system_ext/app/QCC",
        fs_dir / "system_ext/system_ext/app/QCC",
        sys_root / "system_ext/priv-app/QCC",
        fs_dir / "system_ext/system_ext/priv-app/QCC",
    ]:
        if qcc_app.exists():
            shutil.rmtree(qcc_app, ignore_errors=True)
            logger.info(f"  [-] Removed incompatible Fold 5 QCC app: {qcc_app}")

    # Remove Fold 5 RRO overlay so Fold 3 RRO overlay takes precedence
    q5q_rro = prod_root / "overlay/framework-res__q5qxxx__auto_generated_rro_product.apk"
    if q5q_rro.exists():
        q5q_rro.unlink()
        logger.info("  [-] Removed Fold 5 q5q RRO product overlay")

    # Remove Fold 5 product SoftapOverlay so Fold 3 vendor SoftapOverlay takes precedence
    q5q_softap = prod_root / "overlay/SoftapOverlay"
    if q5q_softap.exists():
        shutil.rmtree(q5q_softap, ignore_errors=True)
        logger.info("  [-] Removed Fold 5 product SoftapOverlay (vendor SoftapOverlay will take precedence)")

    # Clean stale dexpreopt boot images, oat directories, and vdex files (UN1CA debloat parity)
    # Required whenever framework.jar or system components are modified
    logger.info("  [*] Purging stale dexpreopt boot caches and oat directories...")
    fw_dir = sys_root / "framework"
    if not fw_dir.exists():
        fw_dir = fs_dir / "system" / "system" / "framework"

    if fw_dir.exists():
        shutil.rmtree(fw_dir / "arm", ignore_errors=True)
        shutil.rmtree(fw_dir / "arm64", ignore_errors=True)
        for vdex in fw_dir.glob("*.vdex"):
            vdex.unlink(missing_ok=True)
        for art in fw_dir.glob("*.art"):
            art.unlink(missing_ok=True)
        for oat in fw_dir.glob("*.oat"):
            oat.unlink(missing_ok=True)

    for etc_dir in [sys_root / "etc", fs_dir / "system" / "system" / "etc"]:
        if etc_dir.exists():
            (etc_dir / "boot-image.prof").unlink(missing_ok=True)
            (etc_dir / "boot-image.bprof").unlink(missing_ok=True)

    for part_root in [sys_root, prod_root, fs_dir / "system", fs_dir / "product"]:
        if part_root.exists():
            for oat_dir in part_root.glob("**/oat"):
                if oat_dir.is_dir():
                    shutil.rmtree(oat_dir, ignore_errors=True)

    logger.success(f"Purged {purged_count} bloatware, telemetry, and Knox items total.")
    return True
