#!/usr/bin/env python3
"""
NevaOS System Hooks & Mod Engine
Applies toggleable system-level hooks to framework.jar and services.jar:
- TrickyStore Keybox spoofing (hardware attestation imitation)
- Play Integrity Fix (PIF) props and certificate chain hooks
- Unlimited Google Photos storage bypass
- Allow app downgrade toggle
- Allow app targetSdk bypass toggle
- Allow secure screenshot toggle
- Screen recording & screenshot detection toggle
- Samsung props & launcher animation hooks
- Developer status hiding
"""

import os
import re
import shutil
import subprocess
import tempfile
import zipfile
from pathlib import Path


def patch_file(path: Path, target: str, replacement: str, count: int = 1) -> bool:
    if not path.exists():
        return False
    content = path.read_text(encoding="utf-8")
    if target not in content:
        return False
    content = content.replace(target, replacement, count)
    path.write_text(content, encoding="utf-8")
    return True


def apply_framework_mods(decoded_dir: Path, smali_hooks_dir: Path, logger) -> bool:
    logger.info("  [*] Injecting NevaOS classes into framework.jar...")
    # Copy NevaOS classes into smali_classes6/io/nevaos/neva
    src_neva = smali_hooks_dir / "framework" / "smali_classes6" / "io" / "nevaos" / "neva"
    dst_neva = decoded_dir / "smali_classes6" / "io" / "nevaos" / "neva"
    dst_neva.mkdir(parents=True, exist_ok=True)
    for f in src_neva.glob("*.smali"):
        shutil.copy2(f, dst_neva / f.name)

    # 1. Instrumentation.smali
    inst_smali = list(decoded_dir.glob("smali*/android/app/Instrumentation.smali"))
    if inst_smali:
        target_inst = "invoke-virtual {p0, p3}, Landroid/app/Application;->attach(Landroid/content/Context;)V\n\n    return-object p0"
        repl_inst = """invoke-virtual {p0, p3}, Landroid/app/Application;->attach(Landroid/content/Context;)V

    invoke-static {p3}, Lio/nevaos/neva/PlayIntegrityHooks;->setProps(Landroid/content/Context;)V

    invoke-static {p3}, Lio/nevaos/neva/SamsungPropsHooks;->init(Landroid/content/Context;)V

    return-object p0"""
        patch_file(inst_smali[0], target_inst, repl_inst)

    # 2. ApplicationPackageManager.smali (Google Photos unlimited storage)
    apm_smali = list(decoded_dir.glob("smali*/android/app/ApplicationPackageManager.smali"))
    if apm_smali:
        p = apm_smali[0]
        c = p.read_text(encoding="utf-8")
        if "FEATURES_NEXUS:[Ljava/lang/String;" not in c:
            # Add field
            c = c.replace(
                ".field private static final greylist-max-o DEFAULT_EPHEMERAL_COOKIE_MAX_SIZE_BYTES:I = 0x4000\n",
                ".field private static final greylist-max-o DEFAULT_EPHEMERAL_COOKIE_MAX_SIZE_BYTES:I = 0x4000\n\n.field private static final blacklist FEATURES_NEXUS:[Ljava/lang/String;\n",
                1
            )
            # Add <clinit> initialization
            clinit_target = "sput-object v0, Landroid/app/ApplicationPackageManager;->mHasSystemFeatureCache:Landroid/app/PropertyInvalidatedCache;\n"
            clinit_repl = """sput-object v0, Landroid/app/ApplicationPackageManager;->mHasSystemFeatureCache:Landroid/app/PropertyInvalidatedCache;

    const-string v0, "com.google.android.feature.GOOGLE_BUILD"
    const-string v1, "com.google.android.feature.GOOGLE_EXPERIENCE"
    const-string v3, "com.google.android.apps.photos.NEXUS_PRELOAD"
    const-string v5, "com.google.android.apps.photos.nexus_preload"
    const-string v6, "com.google.android.feature.PIXEL_EXPERIENCE"
    filled-new-array {v3, v5, v6, v0, v1}, [Ljava/lang/String;
    move-result-object v0
    sput-object v0, Landroid/app/ApplicationPackageManager;->FEATURES_NEXUS:[Ljava/lang/String;
"""
            c = c.replace(clinit_target, clinit_repl, 1)

            # Inject hasSystemFeature hook
            has_feat_target = ".method public whitelist hasSystemFeature(Ljava/lang/String;I)Z\n    .locals 2\n"
            has_feat_repl = """.method public whitelist hasSystemFeature(Ljava/lang/String;I)Z
    .locals 3

    invoke-static {}, Landroid/app/ActivityThread;->currentPackageName()Ljava/lang/String;
    move-result-object v0
    if-eqz v0, :cond_gphotos_next

    const-string/jumbo v1, "persist.sys.neva.gphotos"
    const/4 v2, 0x1
    invoke-static {v1, v2}, Landroid/os/SemSystemProperties;->getBoolean(Ljava/lang/String;Z)Z
    move-result v1
    if-eqz v1, :cond_gphotos_next

    const-string v1, "com.google.android.apps.photos"
    invoke-virtual {v0, v1}, Ljava/lang/Object;->equals(Ljava/lang/Object;)Z
    move-result v0
    if-eqz v0, :cond_gphotos_next

    sget-object v0, Landroid/app/ApplicationPackageManager;->FEATURES_NEXUS:[Ljava/lang/String;
    invoke-static {v0}, Ljava/util/Arrays;->asList([Ljava/lang/Object;)Ljava/util/List;
    move-result-object v0
    invoke-interface {v0, p1}, Ljava/util/List;->contains(Ljava/lang/Object;)Z
    move-result v0
    if-eqz v0, :cond_gphotos_next
    return v2

    :cond_gphotos_next
"""
            c = c.replace(has_feat_target, has_feat_repl, 1)
            p.write_text(c, encoding="utf-8")

    # 3. AndroidKeyStoreSpi.smali (Play Integrity certificate chain hook)
    aks_smali = list(decoded_dir.glob("smali*/android/security/keystore2/AndroidKeyStoreSpi.smali"))
    if aks_smali:
        target_aks = ".method public whitelist test-api engineGetCertificateChain(Ljava/lang/String;)[Ljava/security/cert/Certificate;\n    .locals 4\n"
        repl_aks = target_aks + "\n    invoke-static {}, Lio/nevaos/neva/PlayIntegrityHooks;->onEngineGetCertificateChain()V\n"
        patch_file(aks_smali[0], target_aks, repl_aks)

    # 4. KeyStore2.smali (Keybox setSecurityLevel hook)
    ks2_smali = list(decoded_dir.glob("smali*/android/security/KeyStore2.smali"))
    if ks2_smali:
        p = ks2_smali[0]
        c = p.read_text(encoding="utf-8")
        target_ks2 = """invoke-interface {p1, p0}, Landroid/system/keystore2/IKeystoreService;->getSecurityLevel(I)Landroid/system/keystore2/IKeystoreSecurityLevel;

    move-result-object p0

    invoke-direct {v0, p0}, Landroid/security/KeyStoreSecurityLevel;-><init>(Landroid/system/keystore2/IKeystoreSecurityLevel;)V"""
        repl_ks2 = """invoke-interface {p1, p0}, Landroid/system/keystore2/IKeystoreService;->getSecurityLevel(I)Landroid/system/keystore2/IKeystoreSecurityLevel;

    move-result-object v1

    invoke-direct {v0, v1}, Landroid/security/KeyStoreSecurityLevel;-><init>(Landroid/system/keystore2/IKeystoreSecurityLevel;)V

    invoke-static {v1, p0}, Lio/nevaos/neva/KeyboxImitationHooks;->setSecurityLevel(Landroid/system/keystore2/IKeystoreSecurityLevel;I)V"""
        c = c.replace(".method static synthetic blacklist lambda$getSecurityLevel$6(ILandroid/system/keystore2/IKeystoreService;)Landroid/security/KeyStoreSecurityLevel;\n    .locals 1",
                      ".method static synthetic blacklist lambda$getSecurityLevel$6(ILandroid/system/keystore2/IKeystoreService;)Landroid/security/KeyStoreSecurityLevel;\n    .locals 2")
        c = c.replace(target_ks2, repl_ks2)
        p.write_text(c, encoding="utf-8")

    # 5. IKeystoreSecurityLevel$Stub$Proxy.smali
    sec_lvl_proxy = list(decoded_dir.glob("smali*/android/system/keystore2/IKeystoreSecurityLevel$Stub$Proxy.smali"))
    if sec_lvl_proxy:
        p = sec_lvl_proxy[0]
        c = p.read_text(encoding="utf-8")
        target_co = ".method public blacklist createOperation(Landroid/system/keystore2/KeyDescriptor;[Landroid/hardware/security/keymint/KeyParameter;Z)Landroid/system/keystore2/CreateOperationResponse;\n    .locals 3\n    .annotation system Ldalvik/annotation/Throws;\n        value = {\n            Landroid/os/RemoteException;\n        }\n    .end annotation\n"
        repl_co = target_co + """
    invoke-static {p1, p2}, Lio/nevaos/neva/KeyboxImitationHooks;->onCreateOperation(Landroid/system/keystore2/KeyDescriptor;[Landroid/hardware/security/keymint/KeyParameter;)Landroid/system/keystore2/CreateOperationResponse;
    move-result-object v0
    if-eqz v0, :cond_kb_co
    return-object v0
    :cond_kb_co
"""
        c = c.replace(target_co, repl_co, 1)

        target_dk = ".method public blacklist deleteKey(Landroid/system/keystore2/KeyDescriptor;)V\n    .locals 3\n    .annotation system Ldalvik/annotation/Throws;\n        value = {\n            Landroid/os/RemoteException;\n        }\n    .end annotation\n"
        repl_dk = target_dk + """
    invoke-static {p1}, Lio/nevaos/neva/KeyboxImitationHooks;->onDeleteKey(Landroid/system/keystore2/KeyDescriptor;)Z
    move-result v0
    if-eqz v0, :cond_kb_dk
    return-void
    :cond_kb_dk
"""
        c = c.replace(target_dk, repl_dk, 1)

        target_gk = ".method public blacklist generateKey(Landroid/system/keystore2/KeyDescriptor;Landroid/system/keystore2/KeyDescriptor;[Landroid/hardware/security/keymint/KeyParameter;I[B)Landroid/system/keystore2/KeyMetadata;\n    .locals 3\n    .annotation system Ldalvik/annotation/Throws;\n        value = {\n            Landroid/os/RemoteException;\n        }\n    .end annotation\n"
        repl_gk = target_gk + """
    invoke-static {p1, p2, p3}, Lio/nevaos/neva/KeyboxImitationHooks;->onGenerateKey(Landroid/system/keystore2/KeyDescriptor;Landroid/system/keystore2/KeyDescriptor;[Landroid/hardware/security/keymint/KeyParameter;)Landroid/system/keystore2/KeyMetadata;
    move-result-object v0
    if-eqz v0, :cond_kb_gk
    return-object v0
    :cond_kb_gk
"""
        c = c.replace(target_gk, repl_gk, 1)

        target_ik = ".method public blacklist importKey(Landroid/system/keystore2/KeyDescriptor;Landroid/system/keystore2/KeyDescriptor;[Landroid/hardware/security/keymint/KeyParameter;I[B)Landroid/system/keystore2/KeyMetadata;\n    .locals 3\n    .annotation system Ldalvik/annotation/Throws;\n        value = {\n            Landroid/os/RemoteException;\n        }\n    .end annotation\n"
        repl_ik = target_ik + """
    invoke-static {p1, p3, p5}, Lio/nevaos/neva/KeyboxImitationHooks;->onImportKey(Landroid/system/keystore2/KeyDescriptor;[Landroid/hardware/security/keymint/KeyParameter;[B)Landroid/system/keystore2/KeyMetadata;
    move-result-object v0
    if-eqz v0, :cond_kb_ik
    return-object v0
    :cond_kb_ik
"""
        c = c.replace(target_ik, repl_ik, 1)
        p.write_text(c, encoding="utf-8")

    # 6. IKeystoreService$Stub$Proxy.smali
    svc_proxy = list(decoded_dir.glob("smali*/android/system/keystore2/IKeystoreService$Stub$Proxy.smali"))
    if svc_proxy:
        p = svc_proxy[0]
        c = p.read_text(encoding="utf-8")
        target_sv_dk = ".method public blacklist deleteKey(Landroid/system/keystore2/KeyDescriptor;)V\n    .locals 3\n    .annotation system Ldalvik/annotation/Throws;\n        value = {\n            Landroid/os/RemoteException;\n        }\n    .end annotation\n"
        repl_sv_dk = target_sv_dk + """
    invoke-static {p1}, Lio/nevaos/neva/KeyboxImitationHooks;->onDeleteKey(Landroid/system/keystore2/KeyDescriptor;)Z
    move-result v0
    if-eqz v0, :cond_kb_sv_dk
    return-void
    :cond_kb_sv_dk
"""
        c = c.replace(target_sv_dk, repl_sv_dk, 1)

        target_sv_le = ".method public blacklist listEntries(I)[Landroid/system/keystore2/KeyDescriptor;\n    .locals 3\n    .annotation system Ldalvik/annotation/Throws;\n        value = {\n            Landroid/os/RemoteException;\n        }\n    .end annotation\n"
        repl_sv_le = target_sv_le + """
    invoke-static {p1}, Lio/nevaos/neva/KeyboxImitationHooks;->onListEntries(I)[Landroid/system/keystore2/KeyDescriptor;
    move-result-object v0
    if-eqz v0, :cond_kb_sv_le
    return-object v0
    :cond_kb_sv_le
"""
        c = c.replace(target_sv_le, repl_sv_le, 1)

        target_sv_leb = ".method public blacklist listEntriesBatched(ILjava/lang/String;)[Landroid/system/keystore2/KeyDescriptor;\n    .locals 3\n    .annotation system Ldalvik/annotation/Throws;\n        value = {\n            Landroid/os/RemoteException;\n        }\n    .end annotation\n"
        repl_sv_leb = target_sv_leb + """
    invoke-static {p1, p2}, Lio/nevaos/neva/KeyboxImitationHooks;->onListEntriesBatched(ILjava/lang/String;)[Landroid/system/keystore2/KeyDescriptor;
    move-result-object v0
    if-eqz v0, :cond_kb_sv_leb
    return-object v0
    :cond_kb_sv_leb
"""
        c = c.replace(target_sv_leb, repl_sv_leb, 1)

        target_sv_ug = ".method public blacklist ungrant(Landroid/system/keystore2/KeyDescriptor;I)V\n    .locals 3\n    .annotation system Ldalvik/annotation/Throws;\n        value = {\n            Landroid/os/RemoteException;\n        }\n    .end annotation\n"
        repl_sv_ug = target_sv_ug + """
    invoke-static {p1, p2}, Lio/nevaos/neva/KeyboxImitationHooks;->onUngrant(Landroid/system/keystore2/KeyDescriptor;I)Z
    move-result v0
    if-eqz v0, :cond_kb_sv_ug
    return-void
    :cond_kb_sv_ug
"""
        c = c.replace(target_sv_ug, repl_sv_ug, 1)

        target_sv_us = ".method public blacklist updateSubcomponent(Landroid/system/keystore2/KeyDescriptor;[B[B)V\n    .locals 3\n    .annotation system Ldalvik/annotation/Throws;\n        value = {\n            Landroid/os/RemoteException;\n        }\n    .end annotation\n"
        repl_sv_us = target_sv_us + """
    invoke-static {p1, p2, p3}, Lio/nevaos/neva/KeyboxImitationHooks;->onUpdateSubcomponent(Landroid/system/keystore2/KeyDescriptor;[B[B)Z
    move-result v0
    if-eqz v0, :cond_kb_sv_us
    return-void
    :cond_kb_sv_us
"""
        c = c.replace(target_sv_us, repl_sv_us, 1)
        p.write_text(c, encoding="utf-8")

    # 7. EC$Mappings.smali
    ec_map = list(decoded_dir.glob("smali*/com/android/internal/org/bouncycastle/jcajce/provider/asymmetric/EC$Mappings.smali"))
    if ec_map:
        target_ec = ".method public blacklist configure(Lcom/android/internal/org/bouncycastle/jcajce/provider/config/ConfigurableProvider;)V\n    .locals 0\n\n    return-void\n.end method"
        repl_ec = """.method public blacklist configure(Lcom/android/internal/org/bouncycastle/jcajce/provider/config/ConfigurableProvider;)V
    .locals 2

    const-string v0, "KeyPairGenerator.EC"
    const-string v1, "com.android.internal.org.bouncycastle.jcajce.provider.asymmetric.ec.KeyPairGeneratorSpi$EC"
    invoke-interface {p1, v0, v1}, Lcom/android/internal/org/bouncycastle/jcajce/provider/config/ConfigurableProvider;->addAlgorithm(Ljava/lang/String;Ljava/lang/String;)V

    const-string v0, "KeyPairGenerator.ECDSA"
    const-string v1, "com.android.internal.org.bouncycastle.jcajce.provider.asymmetric.ec.KeyPairGeneratorSpi$ECDSA"
    invoke-interface {p1, v0, v1}, Lcom/android/internal/org/bouncycastle/jcajce/provider/config/ConfigurableProvider;->addAlgorithm(Ljava/lang/String;Ljava/lang/String;)V

    return-void
.end method"""
        patch_file(ec_map[0], target_ec, repl_ec)

    # 8. KeymasterUtils.smali (isKeyMintDevice)
    km_utils = list(decoded_dir.glob("smali*/android/security/keystore2/KeymasterUtils.smali"))
    if km_utils:
        target_km = ".method public static blacklist isKeyMintDevice(I)Z\n    .locals 4\n"
        repl_km = target_km + """
    const-string v0, "persist.sys.neva.keybox"
    const/4 v1, 0x0
    invoke-static {v0, v1}, Landroid/os/SemSystemProperties;->getBoolean(Ljava/lang/String;Z)Z
    move-result v0
    const/4 v2, 0x1
    if-eqz v0, :cond_orig_km
    return v2
    :cond_orig_km
"""
        patch_file(km_utils[0], target_km, repl_km)

    # 9. Settings$Global.smali (HideDeveloperStatus)
    set_glob = list(decoded_dir.glob("smali*/android/provider/Settings$Global.smali"))
    if set_glob:
        p = set_glob[0]
        c = p.read_text(encoding="utf-8")
        target_sg = "sget-object v0, Landroid/provider/Settings$Global;->sNameValueCache:Landroid/provider/Settings$NameValueCache;\n\n    invoke-virtual {v0, p0, p1, p2}, Landroid/provider/Settings$NameValueCache;->getStringForUser(Landroid/content/ContentResolver;Ljava/lang/String;I)Ljava/lang/String;"
        repl_sg = """invoke-virtual {p0}, Landroid/content/ContentResolver;->getPackageName()Ljava/lang/String;
    move-result-object v0
    invoke-static {p0, v0, p1}, Lio/nevaos/neva/HideDeveloperStatusUtils;->shouldHideDevStatus(Landroid/content/ContentResolver;Ljava/lang/String;Ljava/lang/String;)Z
    move-result v0
    if-eqz v0, :cond_hidedev_ok
    const-string p0, "0"
    return-object p0
    :cond_hidedev_ok

    """ + target_sg
        c = c.replace(target_sg, repl_sg, 1)
        p.write_text(c, encoding="utf-8")

    # 10. SemFloatingFeature.smali (FloatingFeatureHooks)
    sff_list = list(decoded_dir.glob("smali*/com/samsung/android/feature/SemFloatingFeature.smali"))
    if sff_list:
        p = sff_list[0]
        c = p.read_text(encoding="utf-8")

        new_get_boolean = """.method public whitelist getBoolean(Ljava/lang/String;)Z
    .locals 2

    const/4 v0, 0x0

    if-nez p1, :cond_0

    const-string p0, "The first argument of getBoolean() cannot be null."

    invoke-static {p0}, Lcom/samsung/android/feature/SemFloatingFeature;->loge(Ljava/lang/Object;)V

    return v0

    :cond_0
    invoke-static {p1}, Lio/nevaos/neva/FloatingFeatureHooks;->onGetBoolean(Ljava/lang/String;)Ljava/lang/Boolean;

    move-result-object v1

    if-eqz v1, :cond_1

    invoke-virtual {v1}, Ljava/lang/Boolean;->booleanValue()Z

    move-result p0

    return p0

    :cond_1
    iget-object p0, p0, Lcom/samsung/android/feature/SemFloatingFeature;->mFeatureList:Ljava/util/Hashtable;

    invoke-virtual {p0, p1}, Ljava/util/Hashtable;->get(Ljava/lang/Object;)Ljava/lang/Object;

    move-result-object p0

    check-cast p0, Ljava/lang/String;

    if-nez p0, :cond_2

    return v0

    :cond_2
    invoke-static {p0}, Ljava/lang/Boolean;->parseBoolean(Ljava/lang/String;)Z

    move-result p0

    return p0
.end method"""

        new_get_int = """.method public whitelist getInt(Ljava/lang/String;)I
    .locals 2

    const/4 v0, -0x1

    if-nez p1, :cond_0

    const-string p0, "The first argument of getInt() cannot be null."

    invoke-static {p0}, Lcom/samsung/android/feature/SemFloatingFeature;->loge(Ljava/lang/Object;)V

    return v0

    :cond_0
    invoke-static {p1}, Lio/nevaos/neva/FloatingFeatureHooks;->onGetInt(Ljava/lang/String;)Ljava/lang/Integer;

    move-result-object v1

    if-eqz v1, :cond_1

    invoke-virtual {v1}, Ljava/lang/Integer;->intValue()I

    move-result p0

    return p0

    :cond_1
    iget-object p0, p0, Lcom/samsung/android/feature/SemFloatingFeature;->mFeatureList:Ljava/util/Hashtable;

    invoke-virtual {p0, p1}, Ljava/util/Hashtable;->get(Ljava/lang/Object;)Ljava/lang/Object;

    move-result-object p0

    check-cast p0, Ljava/lang/String;

    if-nez p0, :cond_2

    return v0

    :cond_2
    :try_start_0
    invoke-static {p0}, Ljava/lang/Integer;->parseInt(Ljava/lang/String;)I

    move-result p0
    :try_end_0
    .catch Ljava/lang/Exception; {:try_start_0 .. :try_end_0} :catch_0

    return p0

    :catch_0
    const-string p1, "[%s] cannot be parsed to Integer value"

    filled-new-array {p0}, [Ljava/lang/Object;

    move-result-object p0

    invoke-static {p1, p0}, Ljava/lang/String;->format(Ljava/lang/String;[Ljava/lang/Object;)Ljava/lang/String;

    move-result-object p0

    invoke-static {p0}, Lcom/samsung/android/feature/SemFloatingFeature;->loge(Ljava/lang/Object;)V

    return v0
.end method"""

        new_get_string = """.method public whitelist getString(Ljava/lang/String;)Ljava/lang/String;
    .locals 2

    const-string v0, ""

    if-nez p1, :cond_0

    const-string p0, "The first argument of getString() cannot be null."

    invoke-static {p0}, Lcom/samsung/android/feature/SemFloatingFeature;->loge(Ljava/lang/Object;)V

    return-object v0

    :cond_0
    invoke-static {p1}, Lio/nevaos/neva/FloatingFeatureHooks;->onGetString(Ljava/lang/String;)Ljava/lang/String;

    move-result-object v1

    if-eqz v1, :cond_1

    return-object v1

    :cond_1
    iget-object p0, p0, Lcom/samsung/android/feature/SemFloatingFeature;->mFeatureList:Ljava/util/Hashtable;

    invoke-virtual {p0, p1}, Ljava/util/Hashtable;->get(Ljava/lang/Object;)Ljava/lang/Object;

    move-result-object p0

    check-cast p0, Ljava/lang/String;

    if-nez p0, :cond_2

    return-object v0

    :cond_2
    return-object p0
.end method"""

        c = re.sub(r'\.method public whitelist getBoolean\(Ljava/lang/String;\)Z.*?\n\.end method', new_get_boolean, c, flags=re.DOTALL)
        c = re.sub(r'\.method public whitelist getInt\(Ljava/lang/String;\)I.*?\n\.end method', new_get_int, c, flags=re.DOTALL)
        c = re.sub(r'\.method public whitelist getString\(Ljava/lang/String;\)Ljava/lang/String;.*?\n\.end method', new_get_string, c, flags=re.DOTALL)
        p.write_text(c, encoding="utf-8")

    # 13. RefreshRateConfig & CoreRune Fold 3 adaptation (fixes 120Hz idle stuck)
    for rrc in decoded_dir.glob("smali*/**/RefreshRateConfig*.smali"):
        txt = rrc.read_text(encoding="utf-8")
        orig_txt = txt
        txt = txt.replace('"24,10,30,48,60,96,120"', '"60,48,96,120"')
        txt = txt.replace('"24,30,48,60,96,120"', '"60,48,96,120"')
        txt = re.sub(
            r'const-string v3, "36"\s+const-string v4, "50"\s+invoke-direct \{v0, v3, v4, v1, v2\}, Lcom/samsung/android/hardware/display/RefreshRateConfig\$BrightnessThreshold;-><init>\(Ljava/lang/String;Ljava/lang/String;Ljava/lang/String;Ljava/lang/String;\)V\s+const-string v1, "3"',
            'const-string v3, "84,91"\n\n    const-string v4, "200,2500"\n\n    invoke-direct {v0, v3, v4, v1, v2}, Lcom/samsung/android/hardware/display/RefreshRateConfig$BrightnessThreshold;-><init>(Ljava/lang/String;Ljava/lang/String;Ljava/lang/String;Ljava/lang/String;)V\n\n    const-string v1, "2"',
            txt
        )
        if txt != orig_txt:
            rrc.write_text(txt, encoding="utf-8")
            logger.info(f"  [-] Patched RefreshRateConfig for Fold 3 VRR profile in {rrc.name}")

    for cr in decoded_dir.glob("smali*/**/CoreRune.smali"):
        txt = cr.read_text(encoding="utf-8")
        orig_txt = txt
        target_vrr = 'sput-boolean v4, Lcom/samsung/android/rune/CoreRune;->FW_RESOLUTION_VOTE_FOR_BLOCK_APP:Z\n\n    .line 994\n    const-string v0, "3"'
        repl_vrr = 'sput-boolean v4, Lcom/samsung/android/rune/CoreRune;->FW_RESOLUTION_VOTE_FOR_BLOCK_APP:Z\n\n    .line 994\n    const-string v0, "2"'
        if target_vrr in txt:
            txt = txt.replace(target_vrr, repl_vrr)
        else:
            txt = re.sub(
                r'(sput-boolean [a-z0-9]+, Lcom/samsung/android/rune/CoreRune;->FW_RESOLUTION_VOTE_FOR_BLOCK_APP:Z[\s\S]*?)const-string ([a-z0-9]+), "3"(\s+invoke-static \{\2\}, Ljava/lang/Integer;->parseInt)',
                r'\1const-string \2, "2"\3',
                txt
            )
        if txt != orig_txt:
            cr.write_text(txt, encoding="utf-8")
            logger.info("  [-] Patched CoreRune VRR policy from '3' to '2' (Seamless VRR for Fold 3)")

    return True


def apply_services_mods(decoded_dir: Path, logger) -> bool:
    logger.info("  [*] Applying toggleable hooks to services.jar...")

    # 1. PackageManagerServiceUtils.smali (Allow app downgrade)
    pmsu = list(decoded_dir.glob("smali*/com/android/server/pm/PackageManagerServiceUtils.smali"))
    if pmsu:
        p = pmsu[0]
        c = p.read_text(encoding="utf-8")
        if "neva_allow_downgrade" not in c:
            # isDowngradePermitted
            target_idp = ".method public static isDowngradePermitted(IZ)Z\n    .locals 3\n"
            repl_idp = target_idp + """
    invoke-static {}, Landroid/app/ActivityThread;->currentApplication()Landroid/app/Application;
    move-result-object v0
    if-eqz v0, :cond_dg_chk
    invoke-virtual {v0}, Landroid/app/Application;->getContentResolver()Landroid/content/ContentResolver;
    move-result-object v0
    const-string v1, "neva_allow_downgrade"
    const/4 v2, 0x0
    invoke-static {v0, v1, v2}, Landroid/provider/Settings$System;->getInt(Landroid/content/ContentResolver;Ljava/lang/String;I)I
    move-result v0
    if-eqz v0, :cond_dg_chk
    const/4 v0, 0x1
    return v0
    :cond_dg_chk
"""
            c = c.replace(target_idp, repl_idp, 1)

            # checkDowngrade
            target_cd = ".method public static checkDowngrade(JI[Ljava/lang/String;[ILandroid/content/pm/PackageInfoLite;)V\n    .locals 5\n"
            repl_cd = target_cd + """
    invoke-static {}, Landroid/app/ActivityThread;->currentApplication()Landroid/app/Application;
    move-result-object v0
    if-eqz v0, :cond_cd_chk
    invoke-virtual {v0}, Landroid/app/Application;->getContentResolver()Landroid/content/ContentResolver;
    move-result-object v0
    const-string v1, "neva_allow_downgrade"
    const/4 v2, 0x0
    invoke-static {v0, v1, v2}, Landroid/provider/Settings$System;->getInt(Landroid/content/ContentResolver;Ljava/lang/String;I)I
    move-result v0
    if-eqz v0, :cond_cd_chk
    return-void
    :cond_cd_chk
"""
            c = c.replace(target_cd, repl_cd, 1)
            p.write_text(c, encoding="utf-8")

    # 2. InstallPackageHelper.smali (Allow app targetSdk bypass)
    iph = list(decoded_dir.glob("smali*/com/android/server/pm/InstallPackageHelper.smali"))
    if iph:
        p = iph[0]
        c = p.read_text(encoding="utf-8")
        broken_iph = "iget-object v3, v14, Lcom/android/server/pm/InstallPackageHelper;->mCustomPlatformSignatures:[Landroid/content/pm/Signature;"
        fixed_iph = "iget-object v3, v15, Lcom/android/server/pm/InstallPackageHelper;->mCustomPlatformSignatures:[Landroid/content/pm/Signature;"
        if broken_iph in c:
            c = c.replace(broken_iph, fixed_iph)
        if "neva_allow_sdkbypass" not in c:
            target_iph = "sget v15, Lcom/android/server/pm/PackageManagerService;->MIN_INSTALLABLE_TARGET_SDK:I\n\n    if-lt v0, v15, :cond_18"
            if target_iph in c:
                repl_iph = """iget-object v13, v1, Lcom/android/server/pm/InstallPackageHelper;->mContext:Landroid/content/Context;
    invoke-virtual {v13}, Landroid/content/Context;->getContentResolver()Landroid/content/ContentResolver;
    move-result-object v13
    const-string/jumbo v15, "neva_allow_sdkbypass"
    invoke-static {v13, v15, v8}, Landroid/provider/Settings$System;->getInt(Landroid/content/ContentResolver;Ljava/lang/String;I)I
    move-result v13
    if-eqz v13, :cond_sdk_check
    goto :goto_12
    :cond_sdk_check
    sget v15, Lcom/android/server/pm/PackageManagerService;->MIN_INSTALLABLE_TARGET_SDK:I

    if-lt v0, v15, :cond_18"""
                c = c.replace(target_iph, repl_iph, 1)
        p.write_text(c, encoding="utf-8")

    # 3. WindowManagerService$SettingsObserver.smali (Allow secure screenshot)
    wm_so = list(decoded_dir.glob("smali*/com/android/server/wm/WindowManagerService$SettingsObserver.smali"))
    if wm_so:
        p = wm_so[0]
        c = p.read_text(encoding="utf-8")
        # Change URI to Settings$System and neva_secure_ss
        c = c.replace(
            'const-string/jumbo v9, "disable_secure_windows"\n\n    invoke-static {v9}, Landroid/provider/Settings$Secure;->getUriFor(Ljava/lang/String;)Landroid/net/Uri;',
            'const-string/jumbo v9, "neva_secure_ss"\n\n    invoke-static {v9}, Landroid/provider/Settings$System;->getUriFor(Ljava/lang/String;)Landroid/net/Uri;'
        )
        # In updateDisableSecureWindows()
        target_udsw = """.method public final updateDisableSecureWindows()V
    .locals 3

    const-string/jumbo v0, "ro.debuggable"

    const/4 v1, 0x0

    invoke-static {v0, v1}, Landroid/os/SystemProperties;->getBoolean(Ljava/lang/String;Z)Z

    move-result v0

    if-nez v0, :cond_0

    goto :goto_0

    :cond_0
    :try_start_0
    iget-object v0, p0, Lcom/android/server/wm/WindowManagerService$SettingsObserver;->this$0:Lcom/android/server/wm/WindowManagerService;

    iget-object v0, v0, Lcom/android/server/wm/WindowManagerService;->mContext:Landroid/content/Context;

    invoke-virtual {v0}, Landroid/content/Context;->getContentResolver()Landroid/content/ContentResolver;

    move-result-object v0

    const-string/jumbo v2, "disable_secure_windows"

    invoke-static {v0, v2, v1}, Landroid/provider/Settings$Secure;->getIntForUser(Landroid/content/ContentResolver;Ljava/lang/String;I)I

    move-result v0
    :try_end_0
    .catch Landroid/provider/Settings$SettingNotFoundException; {:try_start_0 .. :try_end_0} :catch_0

    if-eqz v0, :cond_1

    const/4 v1, 0x1

    :catch_0
    :cond_1"""
        repl_udsw = """.method public final updateDisableSecureWindows()V
    .locals 3

    iget-object v0, p0, Lcom/android/server/wm/WindowManagerService$SettingsObserver;->this$0:Lcom/android/server/wm/WindowManagerService;
    iget-object v0, v0, Lcom/android/server/wm/WindowManagerService;->mContext:Landroid/content/Context;
    invoke-virtual {v0}, Landroid/content/Context;->getContentResolver()Landroid/content/ContentResolver;
    move-result-object v0
    const-string/jumbo v2, "neva_secure_ss"
    const/4 v1, 0x0
    invoke-static {v0, v2, v1}, Landroid/provider/Settings$System;->getInt(Landroid/content/ContentResolver;Ljava/lang/String;I)I
    move-result v0
    if-eqz v0, :cond_1
    const/4 v1, 0x1
    :cond_1"""
        c = c.replace(target_udsw, repl_udsw, 1)
        p.write_text(c, encoding="utf-8")

    # 4. WindowManagerService.smali (Screen capture / recording detection toggle)
    wms = list(decoded_dir.glob("smali*/com/android/server/wm/WindowManagerService.smali"))
    if wms:
        p = wms[0]
        c = p.read_text(encoding="utf-8")
        target_src = ".method public final registerScreenRecordingCallback(Landroid/window/IScreenRecordingCallback;)Z\n    .locals 8\n\n    invoke-virtual {p0}, Landroid/view/IWindowManager$Stub;->registerScreenRecordingCallback_enforcePermission()V\n"
        repl_src = target_src + """
    iget-object v0, p0, Lcom/android/server/wm/WindowManagerService;->mContext:Landroid/content/Context;
    invoke-virtual {v0}, Landroid/content/Context;->getContentResolver()Landroid/content/ContentResolver;
    move-result-object v0
    const-string/jumbo v1, "neva_ss_detection"
    const/4 v2, 0x0
    invoke-static {v0, v1, v2}, Landroid/provider/Settings$System;->getInt(Landroid/content/ContentResolver;Ljava/lang/String;I)I
    move-result v0
    if-eqz v0, :cond_neva_ss_det
    return v2
    :cond_neva_ss_det
"""
        c = c.replace(target_src, repl_src, 1)
        p.write_text(c, encoding="utf-8")

    # 5. ASKSManagerService.smali
    asks = list(decoded_dir.glob("smali*/com/android/server/asks/ASKSManagerService.smali"))
    if asks:
        p = asks[0]
        c = p.read_text(encoding="utf-8")
        c = c.replace('"ro.build.official.release"', '"persist.sys.neva.asks"')
        p.write_text(c, encoding="utf-8")

    # 6. ActivityTaskManagerService.smali (PlayIntegrity task permission bypass)
    atms = list(decoded_dir.glob("smali*/com/android/server/wm/ActivityTaskManagerService.smali"))
    if atms:
        p = atms[0]
        c = p.read_text(encoding="utf-8")
        # getFocusedRootTaskInfo
        target_atms_f = '.method public final getFocusedRootTaskInfo()Landroid/app/ActivityTaskManager$RootTaskInfo;\n    .locals 5\n\n    const-string/jumbo v0, "getFocusedRootTaskInfo()"\n\n    invoke-static {v0}, Lcom/android/server/wm/ActivityTaskManagerService;->enforceTaskPermission(Ljava/lang/String;)V'
        repl_atms_f = """.method public final getFocusedRootTaskInfo()Landroid/app/ActivityTaskManager$RootTaskInfo;
    .locals 5

    iget-object v0, p0, Lcom/android/server/wm/ActivityTaskManagerService;->mContext:Landroid/content/Context;
    invoke-static {v0}, Lio/nevaos/neva/PlayIntegrityHooks;->shouldBypassTaskPermission(Landroid/content/Context;)Z
    move-result v0
    if-nez v0, :cond_byp_foc
    const-string/jumbo v0, "getFocusedRootTaskInfo()"
    invoke-static {v0}, Lcom/android/server/wm/ActivityTaskManagerService;->enforceTaskPermission(Ljava/lang/String;)V
    :cond_byp_foc"""
        c = c.replace(target_atms_f, repl_atms_f, 1)

        # registerTaskStackListener
        target_atms_r = '.method public final registerTaskStackListener(Landroid/app/ITaskStackListener;)V\n    .locals 2\n\n    const-string/jumbo v0, "registerTaskStackListener()"\n\n    invoke-static {v0}, Lcom/android/server/wm/ActivityTaskManagerService;->enforceTaskPermission(Ljava/lang/String;)V'
        repl_atms_r = """.method public final registerTaskStackListener(Landroid/app/ITaskStackListener;)V
    .locals 2

    iget-object v0, p0, Lcom/android/server/wm/ActivityTaskManagerService;->mContext:Landroid/content/Context;
    invoke-static {v0}, Lio/nevaos/neva/PlayIntegrityHooks;->shouldBypassTaskPermission(Landroid/content/Context;)Z
    move-result v0
    if-nez v0, :cond_byp_reg
    const-string/jumbo v0, "registerTaskStackListener()"
    invoke-static {v0}, Lcom/android/server/wm/ActivityTaskManagerService;->enforceTaskPermission(Ljava/lang/String;)V
    :cond_byp_reg"""
        c = c.replace(target_atms_r, repl_atms_r, 1)

        # unregisterTaskStackListener
        target_atms_u = '.method public final unregisterTaskStackListener(Landroid/app/ITaskStackListener;)V\n    .locals 1\n\n    const-string/jumbo v0, "unregisterTaskStackListener()"\n\n    invoke-static {v0}, Lcom/android/server/wm/ActivityTaskManagerService;->enforceTaskPermission(Ljava/lang/String;)V'
        repl_atms_u = """.method public final unregisterTaskStackListener(Landroid/app/ITaskStackListener;)V
    .locals 1

    iget-object v0, p0, Lcom/android/server/wm/ActivityTaskManagerService;->mContext:Landroid/content/Context;
    invoke-static {v0}, Lio/nevaos/neva/PlayIntegrityHooks;->shouldBypassTaskPermission(Landroid/content/Context;)Z
    move-result v0
    if-nez v0, :cond_byp_unreg
    const-string/jumbo v0, "unregisterTaskStackListener()"
    invoke-static {v0}, Lcom/android/server/wm/ActivityTaskManagerService;->enforceTaskPermission(Ljava/lang/String;)V
    :cond_byp_unreg"""
        c = c.replace(target_atms_u, repl_atms_u, 1)
        p.write_text(c, encoding="utf-8")

    # 7. DisplayContent.smali (Bypass bootanim deadlock when Keyguard is drawn)
    dc_list = list(decoded_dir.glob("smali*/com/android/server/wm/DisplayContent.smali"))
    if dc_list:
        p = dc_list[0]
        c = p.read_text(encoding="utf-8")
        target_dc = "if-nez v3, :cond_4\n\n    if-nez v6, :cond_4\n\n    goto :goto_1"
        repl_dc = """if-nez v3, :cond_4

    if-nez v6, :cond_neva_check

    goto :cond_4

    :cond_neva_check
    if-eqz v1, :cond_neva_wait

    goto :cond_4

    :cond_neva_wait
    goto :goto_1"""
        if target_dc in c:
            c = c.replace(target_dc, repl_dc, 1)
            p.write_text(c, encoding="utf-8")
            logger.info("  [-] Injected Keyguard draw unblock patch into DisplayContent.smali")

    return True


def patch_semwifi_hotspot_usage(semwifi_jar: Path, apktool_jar: Path, java_bin: str, logger) -> bool:
    if not semwifi_jar.exists():
        return False
    with zipfile.ZipFile(semwifi_jar, "r") as zin:
        entries = {info.filename: zin.read(info.filename) for info in zin.infolist()}
    if "classes.dex" not in entries:
        return False
    if (b"readSysfsUsage" in entries["classes.dex"] and
        b"overall data is " in entries["classes.dex"]):
        logger.info("  [-] semwifi-service.jar already contains clean Hotspot sysfs fallback & null guards")
        return True

    with tempfile.TemporaryDirectory() as td:
        tdp = Path(td).resolve()
        dex_path = tdp / "classes.dex"
        dex_path.write_bytes(entries["classes.dex"])
        smali_dir = tdp / "smali"

        cmd_d = [java_bin, "-cp", str(apktool_jar), "com.android.tools.smali.baksmali.Main", "d", str(dex_path), "-o", str(smali_dir)]
        if subprocess.run(cmd_d, capture_output=True).returncode != 0:
            logger.warn("Failed to baksmali semwifi-service.jar")
            return False

        ebpf_smali = smali_dir / "com" / "samsung" / "android" / "server" / "wifi" / "ap" / "datausage" / "SemWifiApEbpf.smali"
        if not ebpf_smali.exists():
            logger.warn("SemWifiApEbpf.smali not found in semwifi-service.jar")
            return False

        content = ebpf_smali.read_text(encoding="utf-8")

        # Clean corrupted goto_2a3 if present from prior builds
        bad_goto_2a3 = """:goto_2a3
    iget-object v0, v1, Lcom/samsung/android/server/wifi/ap/datausage/SemWifiApEbpf;->mGlobalDataUsageStats:Lcom/samsung/android/server/wifi/ap/datausage/SemWifiApEbpf$GlobalDataUsageStats;

    iget-wide v3, v0, Lcom/samsung/android/server/wifi/ap/datausage/SemWifiApEbpf$GlobalDataUsageStats;->mTotalDataBytes:J

    iput-wide v6, v0, Lcom/samsung/android/server/wifi/ap/datausage/SemWifiApEbpf$GlobalDataUsageStats;->mTotalDataBytes:J

    cmp-long v0, v9, v10

    if-nez v0, :cond_2b3

    cmp-long v0, v6, v3

    if-lez v0, :cond_2b3

    sub-long v9, v6, v3

    :cond_2b3"""
        good_goto_2a3 = """:goto_2a3
    iget-object v0, v1, Lcom/samsung/android/server/wifi/ap/datausage/SemWifiApEbpf;->mGlobalDataUsageStats:Lcom/samsung/android/server/wifi/ap/datausage/SemWifiApEbpf$GlobalDataUsageStats;

    iput-wide v6, v0, Lcom/samsung/android/server/wifi/ap/datausage/SemWifiApEbpf$GlobalDataUsageStats;->mTotalDataBytes:J"""
        if bad_goto_2a3 in content:
            content = content.replace(bad_goto_2a3, good_goto_2a3, 1)

        # Strip previous readSysfsUsage if present
        if ".method public static readSysfsUsage(" in content:
            content = re.sub(r"\.method public static readSysfsUsage\(.*?\.end method\n", "", content, flags=re.DOTALL)

        read_sysfs_method = """
.method public static readSysfsUsage(Ljava/lang/String;)J
    .registers 8

    const-wide/16 v0, 0x0

    if-eqz p0, :cond_a

    invoke-virtual {p0}, Ljava/lang/String;->isEmpty()Z

    move-result v2

    if-eqz v2, :cond_c

    :cond_a
    const-string p0, "swlan0"

    :cond_c
    const/4 v2, 0x0

    :try_start_d
    new-instance v3, Ljava/lang/StringBuilder;

    invoke-direct {v3}, Ljava/lang/StringBuilder;-><init>()V

    const-string v4, "/sys/class/net/"

    invoke-virtual {v3, v4}, Ljava/lang/StringBuilder;->append(Ljava/lang/String;)Ljava/lang/StringBuilder;

    invoke-virtual {v3, p0}, Ljava/lang/StringBuilder;->append(Ljava/lang/String;)Ljava/lang/StringBuilder;

    const-string v4, "/statistics/rx_bytes"

    invoke-virtual {v3, v4}, Ljava/lang/StringBuilder;->append(Ljava/lang/String;)Ljava/lang/StringBuilder;

    invoke-virtual {v3}, Ljava/lang/StringBuilder;->toString()Ljava/lang/String;

    move-result-object v3

    new-array v4, v2, [Ljava/lang/String;

    invoke-static {v3, v4}, Ljava/nio/file/Paths;->get(Ljava/lang/String;[Ljava/lang/String;)Ljava/nio/file/Path;

    move-result-object v3

    invoke-static {v3}, Ljava/nio/file/Files;->readAllBytes(Ljava/nio/file/Path;)[B

    move-result-object v3

    new-instance v4, Ljava/lang/String;

    invoke-direct {v4, v3}, Ljava/lang/String;-><init>([B)V

    invoke-virtual {v4}, Ljava/lang/String;->trim()Ljava/lang/String;

    move-result-object v3

    invoke-static {v3}, Ljava/lang/Long;->parseLong(Ljava/lang/String;)J

    move-result-wide v3

    add-long/2addr v0, v3
    :try_end_3b
    .catchall {:try_start_d .. :try_end_3b} :catchall_3c

    :catchall_3c
    :try_start_3c
    new-instance v3, Ljava/lang/StringBuilder;

    invoke-direct {v3}, Ljava/lang/StringBuilder;-><init>()V

    const-string v4, "/sys/class/net/"

    invoke-virtual {v3, v4}, Ljava/lang/StringBuilder;->append(Ljava/lang/String;)Ljava/lang/StringBuilder;

    invoke-virtual {v3, p0}, Ljava/lang/StringBuilder;->append(Ljava/lang/String;)Ljava/lang/StringBuilder;

    const-string v4, "/statistics/tx_bytes"

    invoke-virtual {v3, v4}, Ljava/lang/StringBuilder;->append(Ljava/lang/String;)Ljava/lang/StringBuilder;

    invoke-virtual {v3}, Ljava/lang/StringBuilder;->toString()Ljava/lang/String;

    move-result-object v3

    new-array v2, v2, [Ljava/lang/String;

    invoke-static {v3, v2}, Ljava/nio/file/Paths;->get(Ljava/lang/String;[Ljava/lang/String;)Ljava/nio/file/Path;

    move-result-object v2

    invoke-static {v2}, Ljava/nio/file/Files;->readAllBytes(Ljava/nio/file/Path;)[B

    move-result-object v2

    new-instance v3, Ljava/lang/String;

    invoke-direct {v3, v2}, Ljava/lang/String;-><init>([B)V

    invoke-virtual {v3}, Ljava/lang/String;->trim()Ljava/lang/String;

    move-result-object v2

    invoke-static {v2}, Ljava/lang/Long;->parseLong(Ljava/lang/String;)J

    move-result-wide v2

    add-long/2addr v0, v2
    :try_end_69
    .catchall {:try_start_3c .. :try_end_69} :catchall_6a

    :catchall_6a
    return-wide v0
.end method
"""
        content += read_sysfs_method

        clean_get_overall = """
.method public final getWifiApDataUsageForOverAllMhs()J
    .registers 8

    const-string v0, "getWifiApDataUsageForOverAllMhs():  overall data is "

    const-wide/16 v1, 0x0

    :try_start_4
    invoke-virtual {p0}, Lcom/samsung/android/server/wifi/ap/datausage/SemWifiApEbpf;->getOemNetd()Lcom/android/internal/net/IOemNetd;

    move-result-object v3

    sget-object v4, Lcom/samsung/android/server/wifi/ap/datausage/SemWifiApEbpf;->mSoftApInterface:Ljava/lang/String;

    invoke-interface {v3, v4}, Lcom/android/internal/net/IOemNetd;->getTotalDataUsage(Ljava/lang/String;)J

    move-result-wide v1
    :try_end_e
    .catch Ljava/lang/Exception; {:try_start_4 .. :try_end_e} :catch_f

    goto :goto_17

    :catch_f
    move-exception v3

    invoke-virtual {v3}, Ljava/lang/Exception;->printStackTrace()V

    const-wide/16 v1, 0x0

    :goto_17
    const-wide/16 v4, 0x0

    cmp-long v6, v1, v4

    if-gtz v6, :cond_25

    sget-object v3, Lcom/samsung/android/server/wifi/ap/datausage/SemWifiApEbpf;->mSoftApInterface:Ljava/lang/String;

    invoke-static {v3}, Lcom/samsung/android/server/wifi/ap/datausage/SemWifiApEbpf;->readSysfsUsage(Ljava/lang/String;)J

    move-result-wide v1

    :cond_25
    const-string v3, "SemWifiApEbpf"

    new-instance v4, Ljava/lang/StringBuilder;

    invoke-direct {v4, v0}, Ljava/lang/StringBuilder;-><init>(Ljava/lang/String;)V

    invoke-virtual {v4, v1, v2}, Ljava/lang/StringBuilder;->append(J)Ljava/lang/StringBuilder;

    invoke-virtual {v4}, Ljava/lang/StringBuilder;->toString()Ljava/lang/String;

    move-result-object v4

    invoke-static {v3, v4}, Landroid/util/Log;->d(Ljava/lang/String;Ljava/lang/String;)I

    return-wide v1
.end method
"""
        content = re.sub(r"\.method public final getWifiApDataUsageForOverAllMhs\(\)J.*?\.end method\n", clean_get_overall, content, flags=re.DOTALL)
        ebpf_smali.write_text(content, encoding="utf-8")

        # Patch SemWifiApDataUsage.smali with null guards to prevent NullPointerException in Settings
        usage_smali = smali_dir / "com" / "samsung" / "android" / "server" / "wifi" / "ap" / "datausage" / "SemWifiApDataUsage.smali"
        if usage_smali.exists():
            utxt = usage_smali.read_text(encoding="utf-8")

            # 1. getTopHotspotClientsToday
            repl_top = """.method public getTopHotspotClientsToday(II)Ljava/util/List;
    .registers 4

    new-instance v0, Ljava/util/ArrayList;

    invoke-direct {v0}, Ljava/util/ArrayList;-><init>()V

    invoke-virtual {p0}, Lcom/samsung/android/server/wifi/ap/datausage/SemWifiApDataUsage;->getClientListAndDataUsageManager()Lcom/samsung/android/server/wifi/ap/datausage/SemWifiApClientListAndTotalDataUsageManager;

    move-result-object p0

    if-nez p0, :cond_top_ok

    return-object v0

    :cond_top_ok
    invoke-virtual {p0, p1, p2, v0}, Lcom/samsung/android/server/wifi/ap/datausage/SemWifiApClientListAndTotalDataUsageManager;->getTopHotspotClientsToday(IILjava/lang/Object;)I

    return-object v0
.end method
"""
            utxt = re.sub(r"\.method public getTopHotspotClientsToday\(II\)Ljava/util/List;.*?\.end method\n", repl_top, utxt, flags=re.DOTALL)

            # 2. getTodayTotalDataUsage
            repl_today = """.method public getTodayTotalDataUsage()J
    .registers 3

    invoke-virtual {p0}, Lcom/samsung/android/server/wifi/ap/datausage/SemWifiApDataUsage;->getClientListAndDataUsageManager()Lcom/samsung/android/server/wifi/ap/datausage/SemWifiApClientListAndTotalDataUsageManager;

    move-result-object p0

    if-nez p0, :cond_today_ok

    const-wide/16 v0, 0x0

    return-wide v0

    :cond_today_ok
    invoke-virtual {p0, p1, p2, v0}, Lcom/samsung/android/server/wifi/ap/datausage/SemWifiApClientListAndTotalDataUsageManager;->getTodayTotalDataUsage()J

    move-result-wide v0

    return-wide v0
.end method
"""
            # Note: getTodayTotalDataUsage in stock takes no args: .method public getTodayTotalDataUsage()J
            repl_today_clean = """.method public getTodayTotalDataUsage()J
    .registers 3

    invoke-virtual {p0}, Lcom/samsung/android/server/wifi/ap/datausage/SemWifiApDataUsage;->getClientListAndDataUsageManager()Lcom/samsung/android/server/wifi/ap/datausage/SemWifiApClientListAndTotalDataUsageManager;

    move-result-object p0

    if-nez p0, :cond_today_ok

    const-wide/16 v0, 0x0

    return-wide v0

    :cond_today_ok
    invoke-virtual {p0}, Lcom/samsung/android/server/wifi/ap/datausage/SemWifiApClientListAndTotalDataUsageManager;->getTodayTotalDataUsage()J

    move-result-wide v0

    return-wide v0
.end method
"""
            utxt = re.sub(r"\.method public getTodayTotalDataUsage\(\)J.*?\.end method\n", repl_today_clean, utxt, flags=re.DOTALL)

            # 3. getTotalAndTop3ClientsDataUsageBetweenGivenDates
            repl_dates = """.method public getTotalAndTop3ClientsDataUsageBetweenGivenDates(JJ)Ljava/util/List;
    .registers 11

    invoke-virtual {p0}, Lcom/samsung/android/server/wifi/ap/datausage/SemWifiApDataUsage;->getHistoryDb()Lcom/samsung/android/server/wifi/ap/datausage/db/SemWifiApDbHistory;

    move-result-object v0

    iget-object p0, p0, Lcom/samsung/android/server/wifi/ap/datausage/SemWifiApDataUsage;->mSemWifiApClientListManagerAndTotalDataUsage:Lcom/samsung/android/server/wifi/ap/datausage/SemWifiApClientListAndTotalDataUsageManager;

    if-nez p0, :cond_dates_ok

    new-instance p0, Ljava/util/ArrayList;

    invoke-direct {p0}, Ljava/util/ArrayList;-><init>()V

    return-object p0

    :cond_dates_ok
    invoke-virtual {p0}, Lcom/samsung/android/server/wifi/ap/datausage/SemWifiApClientListAndTotalDataUsageManager;->getCurrentViewStreamTag()Ljava/lang/String;

    move-result-object v1

    move-wide v2, p1

    move-wide v4, p3

    invoke-virtual/range {v0 .. v5}, Lcom/samsung/android/server/wifi/ap/datausage/db/SemWifiApDbHistory;->getWeeklyDataList(Ljava/lang/String;JJ)Ljava/util/List;

    move-result-object p0

    return-object p0
.end method
"""
            utxt = re.sub(r"\.method public getTotalAndTop3ClientsDataUsageBetweenGivenDates\(JJ\)Ljava/util/List;.*?\.end method\n", repl_dates, utxt, flags=re.DOTALL)

            # 4. getWifiApClientDetails
            repl_details = """.method public getWifiApClientDetails(Ljava/lang/String;)Lcom/samsung/android/wifi/SemWifiApClientDetails;
    .registers 2

    invoke-virtual {p0}, Lcom/samsung/android/server/wifi/ap/datausage/SemWifiApDataUsage;->getClientListAndDataUsageManager()Lcom/samsung/android/server/wifi/ap/datausage/SemWifiApClientListAndTotalDataUsageManager;

    move-result-object p0

    if-nez p0, :cond_details_ok

    const/4 p0, 0x0

    return-object p0

    :cond_details_ok
    invoke-virtual {p0, p1}, Lcom/samsung/android/server/wifi/ap/datausage/SemWifiApClientListAndTotalDataUsageManager;->getDeepCopyClientDetailsObject(Ljava/lang/String;)Lcom/samsung/android/wifi/SemWifiApClientDetails;

    move-result-object p0

    return-object p0
.end method
"""
            utxt = re.sub(r"\.method public getWifiApClientDetails\(Ljava/lang/String;\)Lcom/samsung/android/wifi/SemWifiApClientDetails;.*?\.end method\n", repl_details, utxt, flags=re.DOTALL)

            usage_smali.write_text(utxt, encoding="utf-8")

        new_dex = tdp / "classes_new.dex"
        cmd_a = [java_bin, "-cp", str(apktool_jar), "com.android.tools.smali.smali.Main", "a", "-a", "34", str(smali_dir), "-o", str(new_dex)]
        if subprocess.run(cmd_a, capture_output=True).returncode != 0:
            logger.warn("Failed to assemble modified SemWifiApEbpf dex")
            return False

        entries["classes.dex"] = new_dex.read_bytes()
        tmp_jar = semwifi_jar.parent / "semwifi-service.jar.tmp"
        with zipfile.ZipFile(tmp_jar, "w") as zout:
            for k, v in entries.items():
                zout.writestr(k, v)
        shutil.move(tmp_jar, semwifi_jar)

        oat_dir = semwifi_jar.parent / "oat"
        if oat_dir.exists():
            shutil.rmtree(oat_dir, ignore_errors=True)

        logger.success("  [-] Patched Hotspot sysfs data usage fallback in semwifi-service.jar")
        return True


def apply(context):
    fs_dir = context["fs_dir"]
    base_dir = context["base_dir"]
    logger = context["logger"]

    logger.info("Applying NevaOS System Mods & Hooks to framework.jar and services.jar...")

    apktool_jar = base_dir / "bin" / "apktool.jar"
    java_bin = "/opt/homebrew/opt/openjdk/bin/java"
    smali_hooks_dir = Path(__file__).resolve().parent / "smali_hooks"

    framework_jar = fs_dir / "system" / "system" / "system" / "framework" / "framework.jar"
    if not framework_jar.exists():
        framework_jar = fs_dir / "system" / "system" / "framework" / "framework.jar"

    services_jar = fs_dir / "system" / "system" / "system" / "framework" / "services.jar"
    if not services_jar.exists():
        services_jar = fs_dir / "system" / "system" / "framework" / "services.jar"

    if not framework_jar.exists() or not services_jar.exists():
        logger.warn(f"framework.jar or services.jar missing in {fs_dir}")
        return False

    semwifi_jar = fs_dir / "system" / "system" / "system" / "framework" / "semwifi-service.jar"
    if not semwifi_jar.exists():
        semwifi_jar = fs_dir / "system" / "system" / "framework" / "semwifi-service.jar"

    fw_bytes = framework_jar.read_bytes()
    svc_bytes = services_jar.read_bytes()
    fw_parent = framework_jar.parent
    if (b"Lio/nevaos/neva/FloatingFeatureHooks;->onGetInt" in fw_bytes and
        b"60,48,96,120" in fw_bytes and
        b"neva_allow_downgrade" in svc_bytes and
        not (fw_parent / "arm64").exists() and
        not (fw_parent / "arm").exists()):
        logger.info("  [-] framework.jar and services.jar already contain valid NevaOS system hooks. Skipping re-patch.")
        patch_semwifi_hotspot_usage(semwifi_jar, apktool_jar, java_bin, logger)
        return True

    with tempfile.TemporaryDirectory() as td:
        tdp = Path(td).resolve()

        # Step 1: framework.jar
        fw_out = tdp / "framework"
        cmd_d_fw = [java_bin, "-jar", str(apktool_jar), "d", "-f", "-o", str(fw_out), str(framework_jar)]
        logger.info("  [*] Decompiling framework.jar...")
        res = subprocess.run(cmd_d_fw, capture_output=True, text=True)
        if res.returncode != 0:
            logger.warn(f"Failed to decompile framework.jar: {res.stderr}")
            return False

        apply_framework_mods(fw_out, smali_hooks_dir, logger)

        logger.info("  [*] Recompiling modified framework.jar...")
        cmd_b_fw = [java_bin, "-jar", str(apktool_jar), "b", str(fw_out)]
        res_b = subprocess.run(cmd_b_fw, capture_output=True, text=True)
        if res_b.returncode != 0:
            logger.warn(f"Failed to recompile framework.jar: {res_b.stderr}")
            return False

        dist_fw = fw_out / "dist" / "framework.jar"
        if not dist_fw.exists():
            logger.warn(f"Recompiled framework.jar not found at {dist_fw}")
            return False

        shutil.copy2(dist_fw, framework_jar)
        shutil.rmtree(fw_parent / "arm", ignore_errors=True)
        shutil.rmtree(fw_parent / "arm64", ignore_errors=True)
        for p in fw_parent.glob("*.vdex"):
            p.unlink(missing_ok=True)
        for p in fw_parent.glob("*.art"):
            p.unlink(missing_ok=True)
        for p in fw_parent.glob("*.oat"):
            p.unlink(missing_ok=True)
        for p in fw_parent.glob("framework.jar.*prof"):
            p.unlink(missing_ok=True)
        logger.success(f"framework.jar patched successfully -> {framework_jar.relative_to(fs_dir)}")

        # Step 2: services.jar
        svc_out = tdp / "services"
        cmd_d_svc = [java_bin, "-jar", str(apktool_jar), "d", "-f", "-o", str(svc_out), str(services_jar)]
        logger.info("  [*] Decompiling services.jar...")
        res = subprocess.run(cmd_d_svc, capture_output=True, text=True)
        if res.returncode != 0:
            logger.warn(f"Failed to decompile services.jar: {res.stderr}")
            return False

        apply_services_mods(svc_out, logger)

        logger.info("  [*] Recompiling modified services.jar...")
        cmd_b_svc = [java_bin, "-jar", str(apktool_jar), "b", str(svc_out)]
        res_b = subprocess.run(cmd_b_svc, capture_output=True, text=True)
        if res_b.returncode != 0:
            logger.warn(f"Failed to recompile services.jar: {res_b.stderr}")
            return False

        dist_svc = svc_out / "dist" / "services.jar"
        if not dist_svc.exists():
            logger.warn(f"Recompiled services.jar not found at {dist_svc}")
            return False

        shutil.copy2(dist_svc, services_jar)
        for p in services_jar.parent.glob("services.jar.*prof"):
            p.unlink()
        logger.success(f"services.jar patched successfully -> {services_jar.relative_to(fs_dir)}")

    patch_semwifi_hotspot_usage(semwifi_jar, apktool_jar, java_bin, logger)

    return True
