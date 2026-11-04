#!/usr/bin/env python3
"""
NevaOS Settings Module
Integrates:
- NevaOS Settings dashboard with custom header logo (1.png)
- Toggleable mod controls:
    * Hardware attestation spoofing (Keybox/TrickyStore)
    * Play Integrity Fix (PIF)
    * Unlimited Google Photos storage
    * App downgrade
    * Low targetSdk bypass
    * Secure screenshot allow
    * Screenshot/screen recording detection bypass
- ROM software information (version, maintainer, build type) compiled from neva_info.json
- Signs SecSettings.apk with AOSP platform key and cleans stale oat/odex bytecode.
"""

import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
import xml.etree.ElementTree as ET


def merge_xml_resources(src_file: Path, dst_file: Path, tag_name: str, key_attr: str = "name"):
    if not src_file.exists():
        return
    if not dst_file.exists():
        shutil.copy2(src_file, dst_file)
        return

    dst_content = dst_file.read_text(encoding="utf-8")
    src_content = src_file.read_text(encoding="utf-8")

    # Extract all elements from src
    items_to_add = []
    pattern = re.compile(rf'<{tag_name}\s+[^>]*{key_attr}="([^"]+)"[^>]*>(.*?)</{tag_name}>|<{tag_name}\s+[^>]*{key_attr}="([^"]+)"[^>]*/>', re.DOTALL)
    for m in pattern.finditer(src_content):
        name = m.group(1) or m.group(3)
        full_tag = m.group(0)
        if f'{key_attr}="{name}"' not in dst_content:
            items_to_add.append(full_tag)

    if items_to_add:
        idx = dst_content.rfind("</resources>")
        if idx != -1:
            addition = "\n    " + "\n    ".join(items_to_add) + "\n"
            dst_content = dst_content[:idx] + addition + dst_content[idx:]
            dst_file.write_text(dst_content, encoding="utf-8")


def apply(context):
    fs_dir = context["fs_dir"]
    base_dir = context["base_dir"]
    logger = context["logger"]

    logger.info("Applying NevaOS Enhancements to SecSettings.apk...")

    java_bin = "/opt/homebrew/opt/openjdk/bin/java"
    apktool_jar = base_dir / "bin" / "apktool.jar"
    signapk_jar = base_dir / "bin" / "signapk.jar"
    zipalign_bin = base_dir / "bin" / "zipalign"
    cert_pem = base_dir / "security" / "aosp_platform.x509.pem"
    cert_pk8 = base_dir / "security" / "aosp_platform.pk8"

    sec_apk = fs_dir / "system" / "system" / "system" / "priv-app" / "SecSettings" / "SecSettings.apk"
    if not sec_apk.exists():
        sec_apk = fs_dir / "system" / "system" / "priv-app" / "SecSettings" / "SecSettings.apk"

    fw_apk = fs_dir / "system" / "system" / "system" / "framework" / "framework-res.apk"
    if not fw_apk.exists():
        fw_apk = fs_dir / "system" / "system" / "framework" / "framework-res.apk"

    if not sec_apk.exists():
        logger.warn(f"SecSettings.apk not found in {fs_dir}")
        return False

    settings_mod_dir = Path(__file__).resolve().parent / "SecSettings.apk"

    # Check if already patched and whether mod files have been updated
    import zipfile
    with zipfile.ZipFile(sec_apk, "r") as z:
        already_patched = False
        for n in z.namelist():
            if n.endswith(".dex"):
                if b"Lio/nevaos/neva/" in z.read(n):
                    already_patched = True
                    break

        needs_update = False
        if sec_apk.exists():
            apk_mtime = sec_apk.stat().st_mtime
            for f in settings_mod_dir.rglob("*"):
                if f.is_file() and f.stat().st_mtime > apk_mtime:
                    needs_update = True
                    break

        if already_patched and not needs_update:
            raw_data = sec_apk.read_bytes()
            if b"APK Sig Block 42" in raw_data:
                logger.info("  [-] SecSettings.apk already contains NevaOS modifications and valid v2/v3 signature. Skipping re-patch.")
                return True
            else:
                logger.info("  [*] SecSettings.apk contains NevaOS modifications but lacks v2/v3 signature. Re-signing with signapk -a 4...")
                with tempfile.TemporaryDirectory() as td:
                    tdp = Path(td).resolve()
                    signed_apk = tdp / "SecSettings-signed.apk"
                    cmd_sign = [
                        java_bin, "-jar", str(signapk_jar),
                        "-a", "4",
                        str(cert_pem), str(cert_pk8),
                        str(sec_apk), str(signed_apk)
                    ]
                    res_sign = subprocess.run(cmd_sign, capture_output=True, text=True)
                    if res_sign.returncode != 0:
                        logger.warn(f"signapk failed: {res_sign.stderr}")
                        return False
                    shutil.copy2(signed_apk, sec_apk)
                    logger.success("SecSettings.apk re-signed successfully with v2/v3 signatures.")
                    return True

    with tempfile.TemporaryDirectory() as td:
        tdp = Path(td).resolve()
        framework_dir = tdp / "apktool_framework"
        framework_dir.mkdir(parents=True, exist_ok=True)

        # 1. Install framework-res into temp framework dir
        logger.info("  [*] Installing framework-res.apk into apktool cache...")
        cmd_if = [java_bin, "-jar", str(apktool_jar), "if", "-p", str(framework_dir), str(fw_apk)]
        subprocess.run(cmd_if, capture_output=True, check=True)

        # 2. Decompile SecSettings.apk
        sec_out = tdp / "sec_decoded"
        logger.info("  [*] Decompiling SecSettings.apk...")
        cmd_d = [java_bin, "-jar", str(apktool_jar), "d", "-f", "-p", str(framework_dir), "-o", str(sec_out), str(sec_apk)]
        res_d = subprocess.run(cmd_d, capture_output=True, text=True)
        if res_d.returncode != 0:
            logger.warn(f"apktool d failed: {res_d.stderr}")
            return False

        # 3. Copy smali classes (including stability fixes and NevaOS classes)
        logger.info("  [*] Merging NevaOS smali classes and stability fixes into SecSettings...")
        for smali_dir in sorted(settings_mod_dir.glob("smali*")):
            if smali_dir.is_dir():
                dst_smali = sec_out / smali_dir.name
                shutil.copytree(smali_dir, dst_smali, dirs_exist_ok=True)

        # Dynamically inject device_name from config.json into DeviceNamePreferenceController
        cfg = context.get("config", {})
        device_name = cfg.get("device_name") or cfg.get("target_device", {}).get("name", "Galaxy Z Fold 3")
        dev_ctrl_smali = sec_out / "smali_classes4" / "io" / "nevaos" / "neva" / "settings" / "DeviceNamePreferenceController.smali"
        if dev_ctrl_smali.exists():
            content = dev_ctrl_smali.read_text(encoding="utf-8")
            content = re.sub(r'const-string v0, ".*?"', f'const-string v0, "{device_name}"', content)
            dev_ctrl_smali.write_text(content, encoding="utf-8")
            logger.info(f"  [-] Configured DeviceNamePreferenceController default device_name: {device_name}")

        # Patch SecDisplayUtils refresh rate tables for Fold 3 (60,48,96,120)
        for s_file in sec_out.glob("smali*/**/SecDisplayUtils*.smali"):
            s_text = s_file.read_text(encoding="utf-8")
            if "24,10,30,48,60,96,120" in s_text or "24,30,48,60,96,120" in s_text:
                s_text = s_text.replace("24,10,30,48,60,96,120", "60,48,96,120")
                s_text = s_text.replace("24,30,48,60,96,120", "60,48,96,120")
                s_file.write_text(s_text, encoding="utf-8")
                logger.info(f"  [-] Patched refresh rate table in {s_file.name} to Fold 3 rates (60,48,96,120)")

        # 4. Copy drawables, layout, and xml
        logger.info("  [*] Merging layouts, drawables, and XML preferences...")
        for res_type in ["drawable", "drawable-nodpi", "layout", "xml"]:
            src_res = settings_mod_dir / "res" / res_type
            dst_res = sec_out / "res" / res_type
            if src_res.exists():
                dst_res.mkdir(parents=True, exist_ok=True)
                for item in src_res.glob("*"):
                    if item.is_file():
                        shutil.copy2(item, dst_res / item.name)

        # 5. Merge values directories (strings, colors, ids)
        logger.info("  [*] Merging localized strings, colors, and resource IDs...")
        for val_dir in (settings_mod_dir / "res").glob("values*"):
            dst_val = sec_out / "res" / val_dir.name
            dst_val.mkdir(parents=True, exist_ok=True)
            for xml_name, tag in [("strings.xml", "string"), ("colors.xml", "color"), ("ids.xml", "item")]:
                src_xml = val_dir / xml_name
                dst_xml = dst_val / xml_name
                merge_xml_resources(src_xml, dst_xml, tag)

        # 6. Inject top_level_neva into sec_top_level_settings.xml
        logger.info("  [*] Injecting NevaOS entry into Top Level Settings...")
        top_xml = sec_out / "res" / "xml" / "sec_top_level_settings.xml"
        if top_xml.exists():
            content = top_xml.read_text(encoding="utf-8")
            if "top_level_neva" not in content:
                neva_entry = '<com.android.settings.widget.HomepagePreference android:icon="@drawable/sec_ic_settings_neva" android:title="@string/neva_settings_title" android:key="top_level_neva" android:summary="@string/summary_placeholder" android:order="390000" android:fragment="io.nevaos.neva.settings.NevaSettingsFragment" settings:controller="io.nevaos.neva.settings.TopLevelNevaSettingsPreferenceController" settings:highlightableMenuKey="@string/menu_key_neva_top_settings" />'
                content = content.replace("</PreferenceScreen>", f"    {neva_entry}\n</PreferenceScreen>", 1)
                top_xml.write_text(content, encoding="utf-8")

        # 7. Inject ROM info into sec_software_info_settings.xml
        logger.info("  [*] Injecting NevaOS Software Information entries...")
        soft_xml = sec_out / "res" / "xml" / "sec_software_info_settings.xml"
        if soft_xml.exists():
            content = soft_xml.read_text(encoding="utf-8")
            if "neva_rom_version" not in content:
                soft_entries = """    <Preference android:title="@string/neva_rom_version_title" android:key="neva_rom_version" android:summary="@string/summary_placeholder" settings:controller="io.nevaos.neva.settings.ROMVersionPreferenceController" />
    <Preference android:title="@string/neva_build_type_title" android:key="neva_build_type" android:summary="@string/summary_placeholder" settings:controller="io.nevaos.neva.settings.BuildTypePreferenceController" />
    <Preference android:title="@string/neva_maintainer_title" android:key="neva_maintainer" android:summary="@string/summary_placeholder" settings:controller="io.nevaos.neva.settings.MaintainerPreferenceController" />
    <com.samsung.android.settings.widget.SecInsetCategoryPreference />
"""
                # Place right after <PreferenceScreen ...>
                m = re.search(r"<PreferenceScreen[^>]*>", content)
                if m:
                    idx = m.end()
                    content = content[:idx] + "\n" + soft_entries + content[idx:]
                    soft_xml.write_text(content, encoding="utf-8")

        # 8. Inject Activities into AndroidManifest.xml
        manifest_file = sec_out / "AndroidManifest.xml"
        src_manifest = settings_mod_dir / "AndroidManifest.xml"
        if manifest_file.exists() and src_manifest.exists():
            logger.info("  [*] Declaring NevaOS activities in AndroidManifest.xml...")
            activities = src_manifest.read_text(encoding="utf-8").strip()
            content = manifest_file.read_text(encoding="utf-8")
            if "NevaSettingsActivity" not in content:
                content = content.replace("</application>", f"{activities}\n</application>", 1)
                manifest_file.write_text(content, encoding="utf-8")

        # Remove cached/original AndroidManifest so apktool compiles our injected manifest
        orig_manifest = sec_out / "original" / "AndroidManifest.xml"
        if orig_manifest.exists():
            orig_manifest.unlink()
        build_manifest = sec_out / "build" / "apk" / "AndroidManifest.xml"
        if build_manifest.exists():
            build_manifest.unlink()

        # 9. Recompile SecSettings.apk
        logger.info("  [*] Recompiling modified SecSettings.apk...")
        cmd_b = [java_bin, "-jar", str(apktool_jar), "b", "-f", "-p", str(framework_dir), str(sec_out)]
        res_b = subprocess.run(cmd_b, capture_output=True, text=True)
        if res_b.returncode != 0:
            logger.warn(f"apktool b failed: {res_b.stderr}")
            return False

        dist_apk = sec_out / "dist" / "SecSettings.apk"
        if not dist_apk.exists():
            logger.warn(f"Recompiled APK not found at {dist_apk}")
            return False

        # 10. Clean stale oat / odex / vdex and profiles
        logger.info("  [*] Cleaning stale ART precompiled bytecode and profiles...")
        oat_dir = sec_apk.parent / "oat"
        if oat_dir.exists():
            shutil.rmtree(oat_dir)
        for p in sec_apk.parent.glob("*.prof"):
            p.unlink()
        for p in sec_apk.parent.glob("*.bprof"):
            p.unlink()

        # 11. Sign and align with AOSP platform certificate
        # Note: signapk with '-a 4' aligns uncompressed files to 4 bytes and creates the APK Signing Block (v2/v3).
        # Running zipalign after signapk strips/breaks the APK signing block, so do NOT run zipalign afterwards.
        logger.info("  [*] Signing and aligning SecSettings.apk with platform keys (v2/v3 scheme)...")
        signed_apk = tdp / "SecSettings-signed.apk"
        cmd_sign = [
            java_bin, "-jar", str(signapk_jar),
            "-a", "4",
            str(cert_pem), str(cert_pk8),
            str(dist_apk), str(signed_apk)
        ]
        res_sign = subprocess.run(cmd_sign, capture_output=True, text=True)
        if res_sign.returncode != 0:
            logger.warn(f"signapk failed: {res_sign.stderr}")
            return False

        # 12. Replace original APK
        shutil.copy2(signed_apk, sec_apk)
        logger.success(f"SecSettings.apk successfully modified and installed to {sec_apk.relative_to(fs_dir)}")

    return True
