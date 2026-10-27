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
import re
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
    cert_hex = base64.b64decode("".join(lines)).hex().lower()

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

        modified = False

        # Clean up any legacy half-applied patch_services_manual.py edits in InstallPackageHelper & ScanPackageUtils
        iph = out_dir / "smali_classes2" / "com" / "android" / "server" / "pm" / "InstallPackageHelper.smali"
        if iph.exists():
            iph_text = iph.read_text(encoding="utf-8")
            new_iph = re.sub(
                r'\n\s*\.field public final mCustomPlatformSignatures:\[Landroid/content/pm/Signature;\n',
                '\n', iph_text
            )
            new_iph = re.sub(
                r'\s*const-string p1, "[0-9A-Fa-f]+"\s+filled-new-array \{p1\}, \[Ljava/lang/String;\s+move-result-object p1\s+invoke-static \{p1\}, Lcom/android/server/pm/InstallPackageHelper;->createSignatures\(\[Ljava/lang/String;\)\[Landroid/content/pm/Signature;\s+move-result-object p1\s+iput-object p1, p0, Lcom/android/server/pm/InstallPackageHelper;->mCustomPlatformSignatures:\[Landroid/content/pm/Signature;\n',
                '\n', new_iph
            )
            new_iph = re.sub(
                r'\s*iget-object v3, v1[45], Lcom/android/server/pm/InstallPackageHelper;->mCustomPlatformSignatures:\[Landroid/content/pm/Signature;\s+invoke-static \{v1, v10, v2, v5, v3\}, Lcom/android/server/pm/ScanPackageUtils;->applyPolicy\(Lcom/android/internal/pm/parsing/pkg/ParsedPackage;ILcom/android/server/pm/pkg/AndroidPackage;Z\[Landroid/content/pm/Signature;\)V',
                '\n\n    invoke-static {v1, v10, v2, v5}, Lcom/android/server/pm/ScanPackageUtils;->applyPolicy(Lcom/android/internal/pm/parsing/pkg/ParsedPackage;ILcom/android/server/pm/pkg/AndroidPackage;Z)V',
                new_iph
            )

            # Neuter tryToRecover to prevent Samsung recoveryDecompressedApex reboot loops
            new_iph = re.sub(
                r'\.method public static tryToRecover\(Landroid/apex/ApexInfo;\)V.*?\n\.end method',
                """.method public static tryToRecover(Landroid/apex/ApexInfo;)V
    .locals 0

    return-void
.end method""",
                new_iph,
                flags=re.DOTALL
            )

            # Prevent scanApexPackages from aborting on any single apex failure
            target_scan_abort = r':goto_5\s+invoke-static \{v15\}, Lcom/android/server/pm/InstallPackageHelper;->tryToRecover\(Landroid/apex/ApexInfo;\)V\s+const-string v1, "Failed to scan: "\s+iget-object v2, v15, Landroid/apex/ApexInfo;->modulePath:Ljava/lang/String;\s+invoke-static \{v1, v2, v0\}, Lcom/android/server/pm/PackageUsage\$\$ExternalSyntheticBUOutline0;->m\(Ljava/lang/String;Ljava/lang/Object;Ljava/lang/Throwable;\)V\s+return-object v10\s+:cond_5\s+instance-of v0, v4, Lcom/android/server/pm/PackageManagerException;\s+if-eqz v0, :cond_6\s+invoke-static \{v15\}, Lcom/android/server/pm/InstallPackageHelper;->tryToRecover\(Landroid/apex/ApexInfo;\)V\s+const-string/jumbo v0, "Unable to parse: "\s+iget-object v1, v15, Landroid/apex/ApexInfo;->modulePath:Ljava/lang/String;\s+invoke-static \{v0, v1, v4\}, Lcom/android/server/pm/PackageUsage\$\$ExternalSyntheticBUOutline0;->m\(Ljava/lang/String;Ljava/lang/Object;Ljava/lang/Throwable;\)V\s+return-object v10\s+:cond_6\s+const-string/jumbo v0, "Unexpected exception occurred while parsing "\s+iget-object v1, v15, Landroid/apex/ApexInfo;->modulePath:Ljava/lang/String;\s+invoke-static \{v0, v1, v4\}, Lcom/android/server/pm/PackageUsage\$\$ExternalSyntheticBUOutline0;->m\(Ljava/lang/String;Ljava/lang/Object;Ljava/lang/Throwable;\)V\s+return-object v10'
            repl_scan_continue = """:goto_5
    const-string v1, "Failed to scan: "

    iget-object v2, v15, Landroid/apex/ApexInfo;->modulePath:Ljava/lang/String;

    invoke-static {v1, v2, v0}, Lcom/android/server/pm/PackageUsage$$ExternalSyntheticBUOutline0;->m(Ljava/lang/String;Ljava/lang/Object;Ljava/lang/Throwable;)V

    add-int/lit8 v13, v13, 0x1

    move-object/from16 v3, p0

    goto :goto_2

    :cond_5
    const-string/jumbo v0, "Unable to parse: "

    iget-object v1, v15, Landroid/apex/ApexInfo;->modulePath:Ljava/lang/String;

    invoke-static {v0, v1, v4}, Lcom/android/server/pm/PackageUsage$$ExternalSyntheticBUOutline0;->m(Ljava/lang/String;Ljava/lang/Object;Ljava/lang/Throwable;)V

    add-int/lit8 v13, v13, 0x1

    move-object/from16 v3, p0

    goto :goto_2

    :cond_6
    const-string/jumbo v0, "Unexpected exception occurred while parsing "

    iget-object v1, v15, Landroid/apex/ApexInfo;->modulePath:Ljava/lang/String;

    invoke-static {v0, v1, v4}, Lcom/android/server/pm/PackageUsage$$ExternalSyntheticBUOutline0;->m(Ljava/lang/String;Ljava/lang/Object;Ljava/lang/Throwable;)V

    add-int/lit8 v13, v13, 0x1

    move-object/from16 v3, p0

    goto :goto_2"""
            new_iph = re.sub(target_scan_abort, repl_scan_continue, new_iph)
            if new_iph != iph_text:
                iph.write_text(new_iph, encoding="utf-8")
                modified = True

        spu = out_dir / "smali_classes2" / "com" / "android" / "server" / "pm" / "ScanPackageUtils.smali"
        if spu.exists():
            spu_text = spu.read_text(encoding="utf-8")
            new_spu = spu_text.replace(
                ".method public static applyPolicy(Lcom/android/internal/pm/parsing/pkg/ParsedPackage;ILcom/android/server/pm/pkg/AndroidPackage;Z[Landroid/content/pm/Signature;)V",
                ".method public static applyPolicy(Lcom/android/internal/pm/parsing/pkg/ParsedPackage;ILcom/android/server/pm/pkg/AndroidPackage;Z)V"
            )
            new_spu = re.sub(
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
                new_spu
            )
            new_spu = re.sub(
                r"\.method private static signedWithCustomSignatures.*?\n\.end method",
                "",
                new_spu,
                flags=re.DOTALL
            )
            if new_spu != spu_text:
                spu.write_text(new_spu, encoding="utf-8")
                modified = True

        content = pmsu.read_text(encoding="utf-8")
        method_pattern = r"\.method public static compareSignatureArrays\(\[Landroid/content/pm/Signature;\[Landroid/content/pm/Signature;\)I.*?\n\.end method"
        clean_method = f""".method public static compareSignatureArrays([Landroid/content/pm/Signature;[Landroid/content/pm/Signature;)I
    .locals 6

    # Custom Platform Signature Bypass for NevaOS
    if-eqz p0, :cond_check_p1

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
    if-eqz p1, :cond_orig_start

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

    :cond_orig_start
    const/4 v0, 0x0

    if-nez p0, :cond_0

    if-nez p1, :cond_1

    return v0

    :cond_1
    const/4 p0, -0x1

    return p0

    :cond_0
    if-nez p1, :cond_2

    const/4 p0, -0x2

    return p0

    :cond_2
    array-length v1, p0

    array-length v2, p1

    const/4 v3, -0x3

    if-eq v1, v2, :cond_3

    return v3

    :cond_3
    const/4 v1, 0x1

    if-ne v2, v1, :cond_4

    const/4 v1, 0x0

    aget-object p0, p0, v1

    aget-object p1, p1, v1

    invoke-virtual {{p0, p1}}, Landroid/content/pm/Signature;->equals(Ljava/lang/Object;)Z

    move-result p0

    if-eqz p0, :cond_5

    return v0

    :cond_5
    return v3

    :cond_4
    new-instance v1, Landroid/util/ArraySet;

    invoke-direct {{v1, p0}}, Landroid/util/ArraySet;-><init>([Ljava/lang/Object;)V

    new-instance p0, Landroid/util/ArraySet;

    invoke-direct {{p0, p1}}, Landroid/util/ArraySet;-><init>([Ljava/lang/Object;)V

    invoke-virtual {{v1, p0}}, Landroid/util/ArraySet;->equals(Ljava/lang/Object;)Z

    move-result p0

    if-eqz p0, :cond_6

    return v0

    :cond_6
    return v3
.end method"""

        new_content = re.sub(method_pattern, clean_method, content, flags=re.DOTALL)
        if new_content != content:
            pmsu.write_text(new_content, encoding="utf-8")
            modified = True

        if not modified:
            logger.info("  [-] services.jar already has clean custom platform signature hook.")
            return True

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
