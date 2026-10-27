#!/usr/bin/env python3
"""
Neva Signature Module
Patches services.jar to accept our custom AOSP platform certificate as a legitimate platform signature.
This ensures modified SecSettings.apk and other system apps with sharedUserId="android.uid.system"
are accepted by One UI without verification failure.
"""

import base64
import subprocess
import tempfile
import shutil
from pathlib import Path


def apply(context):
    fs_dir = context["fs_dir"]
    base_dir = context["base_dir"]
    logger = context["logger"]

    logger.info("Applying Custom Platform Signature patch to services.jar...")

    services_jar = fs_dir / "system" / "system" / "system" / "framework" / "services.jar"
    if not services_jar.exists():
        services_jar = fs_dir / "system" / "system" / "framework" / "services.jar"

    if not services_jar.exists():
        logger.warn(f"services.jar not found in {fs_dir}")
        return False

    cert_pem = base_dir / "security" / "aosp_platform.x509.pem"
    if not cert_pem.exists():
        logger.warn(f"aosp_platform.x509.pem not found at {cert_pem}")
        return False

    with open(cert_pem, "r") as f:
        lines = [l.strip() for l in f if "CERTIFICATE" not in l]
    cert_hex = base64.b64decode("".join(lines)).hex()

    apktool_jar = base_dir / "bin" / "apktool.jar"
    java_bin = "/opt/homebrew/opt/openjdk/bin/java"

    with tempfile.TemporaryDirectory() as td:
        tdp = Path(td).resolve()
        out_dir = tdp / "services"

        # Decode services.jar
        cmd_d = [java_bin, "-jar", str(apktool_jar), "d", "-f", "-o", str(out_dir), str(services_jar)]
        res_d = subprocess.run(cmd_d, capture_output=True, text=True)
        if res_d.returncode != 0:
            logger.warn(f"apktool d failed for services.jar: {res_d.stderr}")
            return False

        pmsu = out_dir / "smali_classes2" / "com" / "android" / "server" / "pm" / "PackageManagerServiceUtils.smali"
        if not pmsu.exists():
            logger.warn(f"PackageManagerServiceUtils.smali not found at {pmsu}")
            return False

        # Clean up any legacy half-applied patch_services_manual.py edits in InstallPackageHelper & ScanPackageUtils
        iph = out_dir / "smali_classes2" / "com" / "android" / "server" / "pm" / "InstallPackageHelper.smali"
        if iph.exists():
            iph_text = iph.read_text(encoding="utf-8")
            import re
            iph_text = re.sub(
                r'\n\s*\.field public final mCustomPlatformSignatures:\[Landroid/content/pm/Signature;\n',
                '\n', iph_text
            )
            iph_text = re.sub(
                r'\s*const-string p1, "[0-9A-Fa-f]+"\s+filled-new-array \{p1\}, \[Ljava/lang/String;\s+move-result-object p1\s+invoke-static \{p1\}, Lcom/android/server/pm/InstallPackageHelper;->createSignatures\(\[Ljava/lang/String;\)\[Landroid/content/pm/Signature;\s+move-result-object p1\s+iput-object p1, p0, Lcom/android/server/pm/InstallPackageHelper;->mCustomPlatformSignatures:\[Landroid/content/pm/Signature;\n',
                '\n', iph_text
            )
            iph_text = re.sub(
                r'\s*iget-object v3, v1[45], Lcom/android/server/pm/InstallPackageHelper;->mCustomPlatformSignatures:\[Landroid/content/pm/Signature;\s+invoke-static \{v1, v10, v2, v5, v3\}, Lcom/android/server/pm/ScanPackageUtils;->applyPolicy\(Lcom/android/internal/pm/parsing/pkg/ParsedPackage;ILcom/android/server/pm/pkg/AndroidPackage;Z\[Landroid/content/pm/Signature;\)V',
                '\n\n    invoke-static {v1, v10, v2, v5}, Lcom/android/server/pm/ScanPackageUtils;->applyPolicy(Lcom/android/internal/pm/parsing/pkg/ParsedPackage;ILcom/android/server/pm/pkg/AndroidPackage;Z)V',
                iph_text
            )
            iph.write_text(iph_text, encoding="utf-8")

        spu = out_dir / "smali_classes2" / "com" / "android" / "server" / "pm" / "ScanPackageUtils.smali"
        if spu.exists():
            spu_text = spu.read_text(encoding="utf-8")
            spu_text = spu_text.replace(
                ".method public static applyPolicy(Lcom/android/internal/pm/parsing/pkg/ParsedPackage;ILcom/android/server/pm/pkg/AndroidPackage;Z[Landroid/content/pm/Signature;)V",
                ".method public static applyPolicy(Lcom/android/internal/pm/parsing/pkg/ParsedPackage;ILcom/android/server/pm/pkg/AndroidPackage;Z)V"
            )
            import re
            spu_text = re.sub(
                r'if-nez p1, :cond_c\s+if-eqz p2, :cond_b\s+invoke-interface \{p2\}, Lcom/android/server/pm/pkg/AndroidPackage;->getSigningDetails\(\)Landroid/content/pm/SigningDetails;\s+move-result-object p1\s+invoke-interface \{p0\}, Lcom/android/internal/pm/parsing/pkg/ParsedPackage;->getSigningDetails\(\)Landroid/content/pm/SigningDetails;\s+move-result-object p2\s+invoke-static \{p1, p2\}, Lcom/android/server/pm/PackageManagerServiceUtils;->compareSignatures\(Landroid/content/pm/SigningDetails;Landroid/content/pm/SigningDetails;\)I\s+move-result p1\s+if-nez p1, :cond_c\s+:cond_b\s+invoke-interface \{p0\}, Lcom/android/internal/pm/parsing/pkg/ParsedPackage;->getSigningDetails\(\)Landroid/content/pm/SigningDetails;\s+move-result-object p1\s+invoke-virtual \{p1\}, Landroid/content/pm/SigningDetails;->getSignatures\(\)\[Landroid/content/pm/Signature;\s+move-result-object p1\s+invoke-static \{p4, p1\}, Lcom/android/server/pm/ScanPackageUtils;->signedWithCustomSignatures\(\[Landroid/content/pm/Signature;\[Landroid/content/pm/Signature;\)Z\s+move-result p1\s+if-eqz p1, :cond_(?:custom_)?d\s+:cond_c\s+move v1, v2\s+:cond_(?:custom_)?d',
                """if-nez p1, :cond_b

    if-eqz p2, :cond_c

    invoke-interface {p2}, Lcom/android/server/pm/pkg/AndroidPackage;->getSigningDetails()Landroid/content/pm/SigningDetails;

    move-result-object p1

    invoke-interface {p0}, Lcom/android/internal/pm/parsing/pkg/ParsedPackage;->getSigningDetails()Landroid/content/pm/SigningDetails;

    move-result-object p2

    invoke-static {p1, p2}, Lcom/android/server/pm/PackageManagerServiceUtils;->compareSignatures(Landroid/content/pm/SigningDetails;Landroid/content/pm/SigningDetails;)I

    move-result p1

    if-nez p1, :cond_c

    :cond_b
    move v1, v2

    :cond_c""",
                spu_text
            )
            spu.write_text(spu_text, encoding="utf-8")

        content = pmsu.read_text(encoding="utf-8")
        if cert_hex in content:
            logger.info("  [-] services.jar already has custom platform signature hook.")
            return True

        target = ".method public static compareSignatureArrays([Landroid/content/pm/Signature;[Landroid/content/pm/Signature;)I\n    .locals 6"
        if target not in content:
            logger.warn("  [!] Target compareSignatureArrays method header not found in PackageManagerServiceUtils.smali")
            return False

        replacement = f"""{target}

    # Custom Platform Signature Bypass for NevaOS
    if-nez p0, :cond_check_p0
    goto :cond_check_p1

    :cond_check_p0
    array-length v1, p0
    if-lez v1, :cond_check_p1
    const/4 v2, 0x0
    aget-object v3, p0, v2
    invoke-virtual {{v3}}, Landroid/content/pm/Signature;->toCharsString()Ljava/lang/String;
    move-result-object v3
    const-string v4, "{cert_hex}"
    invoke-virtual {{v4, v3}}, Ljava/lang/String;->equals(Ljava/lang/Object;)Z
    move-result v3
    if-eqz v3, :cond_check_p1
    return v2

    :cond_check_p1
    if-nez p1, :cond_orig_start
    array-length v1, p1
    if-lez v1, :cond_orig_start
    const/4 v2, 0x0
    aget-object v3, p1, v2
    invoke-virtual {{v3}}, Landroid/content/pm/Signature;->toCharsString()Ljava/lang/String;
    move-result-object v3
    const-string v4, "{cert_hex}"
    invoke-virtual {{v4, v3}}, Ljava/lang/String;->equals(Ljava/lang/Object;)Z
    move-result v3
    if-eqz v3, :cond_orig_start
    return v2

    :cond_orig_start"""

        content = content.replace(target, replacement, 1)
        pmsu.write_text(content, encoding="utf-8")

        # Build services.jar
        cmd_b = [java_bin, "-jar", str(apktool_jar), "b", str(out_dir)]
        res_b = subprocess.run(cmd_b, capture_output=True, text=True)
        if res_b.returncode != 0:
            logger.warn(f"apktool b failed for services.jar: {res_b.stderr}")
            return False

        dist_jar = out_dir / "dist" / "services.jar"
        if not dist_jar.exists():
            logger.warn(f"Rebuilt services.jar not found at {dist_jar}")
            return False

        shutil.copy2(dist_jar, services_jar)
        prof_file = services_jar.parent / f"{services_jar.name}.prof"
        if prof_file.exists():
            prof_file.unlink()
        bprof_file = services_jar.parent / f"{services_jar.name}.bprof"
        if bprof_file.exists():
            bprof_file.unlink()
        logger.success(f"Custom platform signature successfully injected into {services_jar.relative_to(fs_dir)}")

    return True
