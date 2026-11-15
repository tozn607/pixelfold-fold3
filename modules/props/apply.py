#!/usr/bin/env python3
"""
PixelFold-Fold3 Props Module
Reads neva_info.json and compiles ROM metadata into build.prop, default.prop,
prop.default, and plat_property_contexts. Applies Pixel Android 17 + 64-bit Zygote
+ Lahaina audio/ABI compatibility overrides without polluting vendor/odm build_prop.
"""

import json
import re
import time
from pathlib import Path
from engine.fs_utils import patch_file_content


def _upsert_props(pf: Path, pairs):
    """Replace existing key=val lines in-place or append missing ones."""
    with open(pf, "r", encoding="utf-8", errors="ignore") as f:
        content = f.read()

    to_append = []
    for key, val in pairs:
        pattern = rf"^{re.escape(key)}=.*$"
        if re.search(pattern, content, flags=re.MULTILINE):
            content = re.sub(pattern, f"{key}={val}", content, flags=re.MULTILINE)
        else:
            to_append.append(f"{key}={val}")

    if to_append:
        if content and not content.endswith("\n"):
            content += "\n"
        content += "\n# PixelFold-Fold3 Properties\n" + "\n".join(to_append) + "\n"

    with open(pf, "w", encoding="utf-8") as f:
        f.write(content)


def apply(context):
    fs_dir = Path(context["fs_dir"])
    base_dir = Path(context["base_dir"])
    config = context.get("config", {})
    logger = context["logger"]

    logger.info("Applying PixelFold-Fold3 ROM build properties & metadata...")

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
        ("ro.neva.version", rom_version),
        ("ro.neva.build_date", build_date),
        ("ro.neva.codename", build_date),
        ("ro.neva.device", device_codename),
        ("ro.neva.device_name", device_name),
        ("ro.neva.maintainer", maintainer),
        ("ro.neva.build_type", build_type),
        ("ro.neva.timestamp", timestamp),
        ("ro.neva.fingerprint", fingerprint),
    ]

    # Properties enforced across all partitions (including vendor/odm) in-place if present
    global_in_place_rules = [
        (r"^persist\.sys\.usb\.config=.*$", "persist.sys.usb.config=adb,mtp"),
        (r"^ro\.adb\.secure=.*$", "ro.adb.secure=0"),
        (r"^ro\.secure=.*$", "ro.secure=0"),
        (r"^ro\.debuggable=.*$", "ro.debuggable=1"),
        (r"^ro\.audio\.ihaladaptervendorextension_enabled=.*$", "ro.audio.ihaladaptervendorextension_enabled=false"),
        (r"^ro\.zygote=.*$", "ro.zygote=zygote64"),
        (r"^ro\.product\.cpu\.abilist=.*$", "ro.product.cpu.abilist=arm64-v8a"),
        (r"^ro\.product\.cpu\.abilist64=.*$", "ro.product.cpu.abilist64=arm64-v8a"),
        (r"^ro\.product\.cpu\.abilist32=.*$", "ro.product.cpu.abilist32="),
    ]

    # Strip generic/GSI system identity from Pixel factory system/build.prop
    donor_codename = config.get("donor_device", {}).get("codename", "felix")
    donor_name = config.get("donor_device", {}).get("name", "Pixel Fold")
    system_identity_rules = [
        (r"^ro\.product\.system\.device=generic$", f"ro.product.system.device={donor_codename}"),
        (r"^ro\.product\.system\.model=Generic System$", f"ro.product.system.model={donor_name}"),
        (r"^ro\.product\.system\.name=generic_system_google$", f"ro.product.system.name={donor_codename}"),
        (r"google/generic_system_google/generic:", f"google/{donor_codename}/{donor_codename}:"),
        (r"^ro\.build\.flavor=generic_system_google-user$", f"ro.build.flavor={donor_codename}-user"),
        (r"^ro\.build\.description=generic_system_google-user ", f"ro.build.description={donor_codename}-user "),
    ]

    # Extra vendor/system critical toggles to guarantee if in vendor/build.prop or system/build.prop
    zygote_abi_pairs = [
        ("ro.zygote", "zygote64"),
        ("ro.product.cpu.abilist", "arm64-v8a"),
        ("ro.product.cpu.abilist64", "arm64-v8a"),
        ("ro.product.cpu.abilist32", ""),
        ("ro.audio.ihaladaptervendorextension_enabled", "false"),
    ]

    tweak_pairs = []
    for line in config.get("build_prop_tweaks", []):
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        k, v = stripped.split("=", 1)
        tweak_pairs.append((k.strip(), v.strip()))

    prop_files = sorted(set(
        list(fs_dir.glob("**/build.prop"))
        + list(fs_dir.glob("**/default.prop"))
        + list(fs_dir.glob("**/prop.default"))
    ))
    for pf in prop_files:
        if not pf.is_file():
            continue
        try:
            for pattern, replacement in global_in_place_rules:
                patch_file_content(pf, pattern, replacement)
            if not any(p in pf.parts for p in ("vendor", "odm")):
                for pattern, replacement in system_identity_rules:
                    patch_file_content(pf, pattern, replacement)

            # Vendor and odm run under vendor_init which cannot set build_prop (ro.neva.*);
            # still ensure ro.zygote / CPU ABI list / audio extension disable are set in vendor build.prop if needed.
            if any(p in pf.parts for p in ("vendor", "odm")):
                if pf.name == "build.prop" and "vendor" in pf.parts:
                    _upsert_props(pf, zygote_abi_pairs)
                logger.info(f"  [-] Updated ABI/Zygote props (skipped ro.neva.*) in {pf.relative_to(fs_dir)}")
                continue

            _upsert_props(pf, props + tweak_pairs)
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

    logger.success("PixelFold-Fold3 ROM metadata and build.prop tweaks applied successfully.")
    return True
