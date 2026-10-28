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


def patch_selinux_platform_policy(fs_dir: Path, cert_hex: str, logger):
    """
    Registers the custom AOSP platform certificate in plat_mac_permissions.xml
    and ensures com.android.settings is explicitly mapped to system_app in plat_seapp_contexts.
    This guarantees that SecSettings.apk runs in u:r:system_app:s0 with access to proprietary
    services like sem_wifi (preventing WifiSettings crash in Setup Wizard).
    """
    logger.info("Aligning SELinux MMAC & seapp_contexts for custom platform signature...")

    signer_xml = f'    <signer signature="{cert_hex}">\n      <seinfo value="platform"/>\n    </signer>\n'
    for plat_mac in [
        fs_dir / "system" / "system" / "system" / "etc" / "selinux" / "plat_mac_permissions.xml",
        fs_dir / "system" / "system" / "etc" / "selinux" / "plat_mac_permissions.xml",
    ]:
        if plat_mac.exists():
            content = plat_mac.read_text(encoding="utf-8")
            if cert_hex not in content:
                if "</policy>" in content:
                    new_content = content.replace("</policy>", f"{signer_xml}</policy>", 1)
                    plat_mac.write_text(new_content, encoding="utf-8")
                    logger.success(f"  [-] Registered custom platform signer in {plat_mac.relative_to(fs_dir)}")
            else:
                logger.info(f"  [-] Custom platform signer already registered in {plat_mac.relative_to(fs_dir)}")

    settings_rule = "user=system name=com.android.settings domain=system_app type=system_app_data_file\n"
    for seapp in [
        fs_dir / "system" / "system" / "system" / "etc" / "selinux" / "plat_seapp_contexts",
        fs_dir / "system" / "system" / "etc" / "selinux" / "plat_seapp_contexts",
        fs_dir / "system" / "system" / "system_ext" / "etc" / "selinux" / "system_ext_seapp_contexts",
    ]:
        if seapp.exists():
            content = seapp.read_text(encoding="utf-8")
            if "name=com.android.settings" not in content:
                new_content = settings_rule + content
                seapp.write_text(new_content, encoding="utf-8")
                logger.success(f"  [-] Injected system_app rule for Settings into {seapp.relative_to(fs_dir)}")


def apply(context):
    fs_dir = context["fs_dir"]
    base_dir = context["base_dir"]
    logger = context["logger"]

    cert_pem = base_dir / "security" / "aosp_platform.x509.pem"
    if not cert_pem.exists():
        logger.warn(f"aosp_platform.x509.pem not found at {cert_pem}")
        return False

    with open(cert_pem, "r") as f:
        lines = [l.strip() for l in f if "CERTIFICATE" not in l]
    cert_hex = base64.b64decode("".join(lines)).hex().lower()

    # 1. Align SELinux MMAC & seapp_contexts so custom-signed platform apps run in system_app domain
    patch_selinux_platform_policy(fs_dir, cert_hex, logger)

    logger.info("Applying Custom Platform Signature patch to services.jar...")

    services_jar = fs_dir / "system" / "system" / "system" / "framework" / "services.jar"
    if not services_jar.exists():
        services_jar = fs_dir / "system" / "system" / "framework" / "services.jar"

    if not services_jar.exists():
        logger.warn(f"services.jar not found in {fs_dir}")
        return False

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

        # 1. Patch PackageManagerServiceUtils.smali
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

        # Patch canJoinSharedUserId
        join_target = """.method public static canJoinSharedUserId(Ljava/lang/String;Landroid/content/pm/SigningDetails;Lcom/android/server/pm/SharedUserSetting;I)Z
    .locals 6"""
        join_replacement = f""".method public static canJoinSharedUserId(Ljava/lang/String;Landroid/content/pm/SigningDetails;Lcom/android/server/pm/SharedUserSetting;I)Z
    .locals 6

    # NevaOS bypass
    if-eqz p0, :cond_neva_join_check_p1

    const-string v0, "com.android.settings"

    invoke-virtual {{v0, p0}}, Ljava/lang/String;->equals(Ljava/lang/Object;)Z

    move-result v0

    if-eqz v0, :cond_neva_join_check_p1

    const/4 v0, 0x1

    return v0

    :cond_neva_join_check_p1
    if-eqz p1, :cond_neva_join_done

    invoke-virtual {{p1}}, Landroid/content/pm/SigningDetails;->getSignatures()[Landroid/content/pm/Signature;

    move-result-object v0

    if-eqz v0, :cond_neva_join_done

    array-length v1, v0

    if-lez v1, :cond_neva_join_done

    const/4 v1, 0x0

    aget-object v0, v0, v1

    invoke-virtual {{v0}}, Landroid/content/pm/Signature;->toCharsString()Ljava/lang/String;

    move-result-object v0

    const-string v1, "{cert_hex}"

    invoke-virtual {{v1, v0}}, Ljava/lang/String;->equals(Ljava/lang/Object;)Z

    move-result v0

    if-eqz v0, :cond_neva_join_done

    const/4 v0, 0x1

    return v0

    :cond_neva_join_done"""
        if "cond_neva_join_check_p1" not in new_content and join_target in new_content:
            new_content = new_content.replace(join_target, join_replacement, 1)

        # Patch verifySignatures
        verify_target = """.method public static verifySignatures(Lcom/android/server/pm/PackageSetting;Lcom/android/server/pm/SharedUserSetting;Lcom/android/server/pm/PackageSetting;Landroid/content/pm/SigningDetails;ZZZ)Z
    .locals 7

    iget-object v0, p0, Lcom/android/server/pm/PackageSetting;->mName:Ljava/lang/String;"""
        verify_replacement = f""".method public static verifySignatures(Lcom/android/server/pm/PackageSetting;Lcom/android/server/pm/SharedUserSetting;Lcom/android/server/pm/PackageSetting;Landroid/content/pm/SigningDetails;ZZZ)Z
    .locals 7

    # NevaOS bypass
    if-eqz p0, :cond_neva_check_p3

    iget-object v0, p0, Lcom/android/server/pm/PackageSetting;->mName:Ljava/lang/String;

    if-eqz v0, :cond_neva_check_p3

    const-string v1, "com.android.settings"

    invoke-virtual {{v1, v0}}, Ljava/lang/String;->equals(Ljava/lang/Object;)Z

    move-result v0

    if-eqz v0, :cond_neva_check_p3

    const/4 v0, 0x0

    return v0

    :cond_neva_check_p3
    if-eqz p3, :cond_neva_done

    invoke-virtual {{p3}}, Landroid/content/pm/SigningDetails;->getSignatures()[Landroid/content/pm/Signature;

    move-result-object v0

    if-eqz v0, :cond_neva_done

    array-length v1, v0

    if-lez v1, :cond_neva_done

    const/4 v1, 0x0

    aget-object v0, v0, v1

    invoke-virtual {{v0}}, Landroid/content/pm/Signature;->toCharsString()Ljava/lang/String;

    move-result-object v0

    const-string v1, "{cert_hex}"

    invoke-virtual {{v1, v0}}, Ljava/lang/String;->equals(Ljava/lang/Object;)Z

    move-result v0

    if-eqz v0, :cond_neva_done

    const/4 v0, 0x0

    return v0

    :cond_neva_done
    iget-object v0, p0, Lcom/android/server/pm/PackageSetting;->mName:Ljava/lang/String;"""
        if "cond_neva_check_p3" not in new_content and verify_target in new_content:
            new_content = new_content.replace(verify_target, verify_replacement, 1)

        if new_content != content:
            pmsu.write_text(new_content, encoding="utf-8")
            modified = True

        # 2. Patch ReconcilePackageUtils.smali
        rpu = out_dir / "smali_classes2" / "com" / "android" / "server" / "pm" / "ReconcilePackageUtils.smali"
        if rpu.exists():
            rpu_text = rpu.read_text(encoding="utf-8")
            if "cond_neva_keep_su_sigs" not in rpu_text:
                rpu_pattern = re.compile(
                    r'(invoke-static \{v0, v3, v15, v11\}, Lcom/android/server/pm/PackageManagerServiceUtils;->canJoinSharedUserId\(Ljava/lang/String;Landroid/content/pm/SigningDetails;Lcom/android/server/pm/SharedUserSetting;I\)Z\s+move-result v0\s+)if-nez v0, :cond_1e.*?(:cond_1e\s+)(iget-object v0, v15, Lcom/android/server/pm/SharedUserSetting;->signatures:Lcom/android/server/pm/PackageSignatures;\s+invoke-interface/range \{v24 \.\. v24\}, Lcom/android/internal/pm/parsing/pkg/ParsedPackage;->getSigningDetails\(\)Landroid/content/pm/SigningDetails;\s+move-result-object v3\s+iput-object v3, v0, Lcom/android/server/pm/PackageSignatures;->mSigningDetails:Landroid/content/pm/SigningDetails;\s+sget-object v0, Ljava/lang/Boolean;->TRUE:Ljava/lang/Boolean;\s+iput-object v0, v15, Lcom/android/server/pm/SharedUserSetting;->signaturesChanged:Ljava/lang/Boolean;\s+goto :goto_1a)',
                    re.DOTALL
                )
                def rpu_repl(m):
                    return (
                        m.group(1)
                        + "if-nez v0, :cond_1e\n\n    goto :goto_1a\n\n    :cond_1d\n    const/4 v11, 0x2\n\n    "
                        + m.group(2)
                        + "invoke-interface/range {v24 .. v24}, Lcom/android/internal/pm/parsing/pkg/ParsedPackage;->getPackageName()Ljava/lang/String;\n\n    move-result-object v0\n\n    const-string v3, \"com.android.settings\"\n\n    invoke-virtual {v3, v0}, Ljava/lang/String;->equals(Ljava/lang/Object;)Z\n\n    move-result v0\n\n    if-eqz v0, :cond_neva_keep_su_sigs\n\n    goto :goto_1a\n\n    :cond_neva_keep_su_sigs\n    "
                        + m.group(3)
                    )
                new_rpu_text, count = rpu_pattern.subn(rpu_repl, rpu_text)
                if count > 0:
                    rpu.write_text(new_rpu_text, encoding="utf-8")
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
