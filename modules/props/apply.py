#!/usr/bin/env python3
"""
NevaOS Props Module
Reads neva_info.json and compiles ROM metadata into build.prop, default.prop,
and plat_property_contexts. Also applies NEVA system build.prop optimizations.
"""

import json
import time
from pathlib import Path
from engine.fs_utils import patch_file_content


def apply(context):
    fs_dir = Path(context["fs_dir"])
    base_dir = Path(context["base_dir"])
    config = context.get("config", {})
    logger = context["logger"]

    logger.info("Applying NevaOS ROM build properties & metadata...")

    neva_info_path = base_dir / "neva_info.json"
    if not neva_info_path.exists():
        logger.warn(f"neva_info.json not found at {neva_info_path}, using defaults")
        info = {}
    else:
        with open(neva_info_path, "r", encoding="utf-8") as f:
            info = json.load(f)

    rom_version = info.get("rom_version", "1.0")
    build_date = info.get("build_date") or time.strftime("%Y%m%d")
    build_type = info.get("build_type", "Official")
    maintainer = info.get("maintainer", "tozn")
    device_codename = info.get("device_codename", "q2q")
    timestamp = str(int(time.time()))

    device_name = config.get("device_name") or config.get("target_device", {}).get("name") or info.get("device_name", "Galaxy Z Fold 3")
    fingerprint = f"neva/{device_codename}:{rom_version}/{timestamp}:{build_type.lower()}/release-keys"

    props = [
        f"ro.neva.version={rom_version}",
        f"ro.neva.build_date={build_date}",
        f"ro.neva.codename={build_date}",
        f"ro.neva.device={device_codename}",
        f"ro.neva.device_name={device_name}",
        f"ro.neva.maintainer={maintainer}",
        f"ro.neva.build_type={build_type}",
        f"ro.neva.timestamp={timestamp}",
        f"ro.neva.fingerprint={fingerprint}",
    ]

    tweaks = config.get("build_prop_tweaks", [])
    tweaks_str = "\n" + "\n".join(tweaks) + "\n" if tweaks else ""

    prop_files = list(fs_dir.glob("**/build.prop")) + list(fs_dir.glob("**/default.prop"))
    for pf in prop_files:
        try:
            patch_file_content(pf, r'^persist\.sys\.usb\.config=.*$', 'persist.sys.usb.config=adb')
            patch_file_content(pf, r'^ro\.adb\.secure=.*$', 'ro.adb.secure=0')
            patch_file_content(pf, r'^ro\.secure=.*$', 'ro.secure=0')
            patch_file_content(pf, r'^ro\.debuggable=.*$', 'ro.debuggable=1')
            patch_file_content(pf, r'^(ro\.build\.display\.id=[^\r\n]*?)\s*\|\s*NevaOS(.*)$', r'\1\2')

            # Only inject ro.neva.* and system build.prop tweaks into system, system_ext, and product
            # Vendor and odm run under vendor_init which is denied setting build_prop
            if any(p in pf.parts for p in ("vendor", "odm")):
                logger.info(f"  [-] Skipped injecting system ROM metadata into vendor/odm prop file: {pf.relative_to(fs_dir)}")
                continue

            with open(pf, "r", encoding="utf-8", errors="ignore") as f:
                content = f.read()

            lines_to_add = []
            for p in props:
                k = p.split("=")[0]
                if f"{k}=" not in content:
                    lines_to_add.append(p)

            if lines_to_add:
                with open(pf, "a", encoding="utf-8") as f:
                    f.write("\n# NevaOS ROM Information\n" + "\n".join(lines_to_add) + "\n")

            if tweaks_str and "=== NEVA OPTIMIZATIONS & TWEAKS ===" not in content:
                with open(pf, "a", encoding="utf-8") as f:
                    f.write(tweaks_str)

            logger.info(f"  [-] Patched properties in {pf.relative_to(fs_dir)}")
        except Exception as e:
            logger.warn(f"Failed to patch {pf}: {e}")

    # Inject into plat_property_contexts
    plat_prop_ctx = fs_dir / "system" / "system" / "system" / "etc" / "selinux" / "plat_property_contexts"
    if not plat_prop_ctx.exists():
        plat_prop_ctx = fs_dir / "system" / "system" / "etc" / "selinux" / "plat_property_contexts"

    if plat_prop_ctx.exists():
        try:
            with open(plat_prop_ctx, "r", encoding="utf-8", errors="ignore") as f:
                ctx_content = f.read()
            ctx_entries = [
                "ro.neva.version u:object_r:build_prop:s0 exact string",
                "ro.neva.build_date u:object_r:build_prop:s0 exact string",
                "ro.neva.codename u:object_r:build_prop:s0 exact string",
                "ro.neva.device u:object_r:build_prop:s0 exact string",
                "ro.neva.device_name u:object_r:build_prop:s0 exact string",
                "ro.neva.maintainer u:object_r:build_prop:s0 exact string",
                "ro.neva.build_type u:object_r:build_prop:s0 exact string",
                "ro.neva.timestamp u:object_r:build_prop:s0 exact string",
                "ro.neva.fingerprint u:object_r:build_prop:s0 exact string",
            ]
            to_append = [e for e in ctx_entries if e.split()[0] not in ctx_content]
            if to_append:
                with open(plat_prop_ctx, "a", encoding="utf-8") as f:
                    f.write("\n# NevaOS build properties\n" + "\n".join(to_append) + "\n")
                logger.success(f"  [-] Added ro.neva.* to {plat_prop_ctx.name}")
        except Exception as e:
            logger.warn(f"Failed to patch plat_property_contexts: {e}")

    logger.success("NevaOS ROM metadata and build.prop tweaks applied successfully.")
    return True
