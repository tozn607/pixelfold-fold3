#!/usr/bin/env python3
"""
NevaOS Core Boot & Kernel Adaptation Module
Ensures seamless booting on Linux 5.4 kernel with AVB/Encryption disablement,
BPF loader safety, cgroup compatibility, and early init configuration.
"""

import os
import re
import shutil
import subprocess
from pathlib import Path
from engine.fs_utils import patch_file_content, inject_xml_feature


def elf_build_id(data):
    if len(data) < 0x40 or data[:4] != b"\x7fELF" or data[4] != 2 or data[5] != 1:
        return None
    import struct
    try:
        e_phoff = struct.unpack_from("<Q", data, 0x20)[0]
        e_phentsize = struct.unpack_from("<H", data, 0x36)[0]
        e_phnum = struct.unpack_from("<H", data, 0x38)[0]
        for i in range(e_phnum):
            off = e_phoff + i * e_phentsize
            if struct.unpack_from("<I", data, off)[0] != 4:
                continue
            p_offset = struct.unpack_from("<Q", data, off + 8)[0]
            p_filesz = struct.unpack_from("<Q", data, off + 32)[0]
            pos, end = p_offset, p_offset + p_filesz
            while pos + 12 <= end:
                namesz, descsz, ntype = struct.unpack_from("<III", data, pos)
                desc_off = pos + 12 + ((namesz + 3) & ~3)
                if ntype == 3:
                    return data[desc_off:desc_off + descsz].hex()
                pos = desc_off + ((descsz + 3) & ~3)
    except Exception:
        return None
    return None


def apply(context):
    fs_dir = context["fs_dir"]
    base_dir = context["base_dir"]
    config = context.get("config", {})
    logger = context["logger"]

    logger.info("Applying Core Boot & Kernel Compatibility Patches...")

    sys_root = fs_dir / "system" / "system"
    if not sys_root.exists():
        sys_root = fs_dir / "system"

    vendor_root = fs_dir / "vendor" / "vendor"
    if not vendor_root.exists():
        vendor_root = fs_dir / "vendor"

    # 1. Patch Fstab (Disable Encryption, AVB, Verity)
    logger.info("  [*] Patching fstab entries...")
    for fstab in fs_dir.glob("**/fstab.*"):
        patch_file_content(fstab, r'^[ \t]*system_ext[ \t]+[^\r\n]*[\r\n]*', '')
        patch_file_content(
            fstab,
            r'^([ \t]*(?:system|vendor|product|odm)[ \t]+/[^ \t\r\n]+[ \t]+)ext4[ \t]+[^ \t\r\n]+',
            r'\1erofs ro'
        )
        patch_file_content(fstab, r',?avb_keys=[^, \t\r\n]+', '')
        patch_file_content(fstab, r',?avb=[^, \t\r\n]+', '')
        patch_file_content(fstab, r',avb,', ',')
        patch_file_content(fstab, r',avb(?=[ \t\r\n]|$)', '')
        patch_file_content(fstab, r',?fileencryption=[^, \t\r\n]+', '')
        patch_file_content(fstab, r',?metadata_encryption=[^, \t\r\n]+', '')
        patch_file_content(fstab, r',?inlinecrypt', '')
        patch_file_content(fstab, r',?wrappedkey', '')
        patch_file_content(fstab, r',?keydirectory=[^, \t\r\n]+', '')
        patch_file_content(fstab, r',,+', ',')
        patch_file_content(fstab, r',([ \t])', r'\1')

    fstab_default = vendor_root / "etc/fstab.default"
    if fstab_default.exists():
        for fstab_copy in ["fstab.qcom", "fstab.emmc"]:
            shutil.copy2(fstab_default, vendor_root / f"etc/{fstab_copy}")

    # 2. BPF Loader & Netbpfload safety
    netbpf_rc = sys_root / "system/etc/init/netbpfload.rc"
    if netbpf_rc.exists():
        netbpf_rc.write_text(
            "# 5 4 36 1 0 #\n"
            "# Patched for Fold 3 Linux 5.4 kernel compatibility\n"
            "service bpfloader /system/bin/bpfloader\n"
            "    capabilities CHOWN SYS_ADMIN NET_ADMIN\n"
            "    group root graphics network_stack net_admin net_bw_acct net_bw_stats net_raw system\n"
            "    user root\n"
            "    file /dev/kmsg w\n"
            "    rlimit memlock 1073741824 1073741824\n"
            "    seclabel u:r:bpfloader:s0\n"
            "    oneshot\n\n"
            "on load-bpf-programs\n"
            "    start bpfloader\n"
            "    setprop bpf.progs_loaded 1\n"
            "    start netd\n\n"
            "on property:bpf.progs_loaded=1\n"
            "    start netd\n",
            encoding="utf-8"
        )

    # Disable critical in lmkd and perfmond
    lmkd_rc = sys_root / "system/etc/init/lmkd.rc"
    if lmkd_rc.exists():
        patch_file_content(lmkd_rc, r'^\s*critical\s*$', '# critical (disabled for ROM stability)')
    perfmond_rc = sys_root / "system/etc/init/perfmond.rc"
    if perfmond_rc.exists():
        patch_file_content(perfmond_rc, r'^\s*critical\s*$', '# critical (disabled for ROM stability)')

    # Bootchecker stub
    bootchecker_rc = sys_root / "system/etc/init/bootchecker.rc"
    if bootchecker_rc.exists():
        patch_file_content(bootchecker_rc, r'service bootchecker /system/bin/bootchecker', 'service bootchecker /system/bin/true')
        patch_file_content(bootchecker_rc, r'service bootchecker-bootc /system/bin/bootchecker --writebootc', 'service bootchecker-bootc /system/bin/true')
        patch_file_content(bootchecker_rc, r'^\s*restart bootchecker\s*$', '')

    bootchecker_bin = sys_root / "system/bin/bootchecker"
    if bootchecker_bin.exists():
        bootchecker_bin.unlink(missing_ok=True)
        bootchecker_bin.write_text("#!/system/bin/sh\nexit 0\n", encoding="utf-8")
        bootchecker_bin.chmod(0o755)

    # Vold.rc reboot_on_failure disablement
    vold_rc = sys_root / "system/etc/init/vold.rc"
    if vold_rc.exists():
        patch_file_content(vold_rc, r'^\s*reboot_on_failure\s+reboot,vold-failed\s*$', '# reboot_on_failure reboot,vold-failed')

    # Netd.rc
    netd_rc = sys_root / "system/etc/init/netd.rc"
    if netd_rc.exists():
        patch_file_content(netd_rc, r'^\s*onrestart restart zygote.*$', '# onrestart restart zygote')
        patch_file_content(netd_rc, r'^\s*updatable\s*$', '# updatable')
        patch_file_content(netd_rc, r'^\s*reboot_on_failure\s+reboot,netd1shot-fail\s*$', '# reboot_on_failure reboot,netd1shot-fail')
        patch_file_content(netd_rc, r'service netd /system/bin/netd\n\s+disabled', 'service netd /system/bin/netd\n    # disabled')
        nrc_text = netd_rc.read_text(encoding="utf-8")
        if "on property:bpf.progs_loaded=1" not in nrc_text:
            nrc_text += "\non load-bpf-programs\n    start netd\n\non property:bpf.progs_loaded=1\n    start netd\n"
            netd_rc.write_text(nrc_text, encoding="utf-8")

    # 3. Patch .rc files for unencrypted /data compatibility
    for rc in fs_dir.glob("**/*.rc"):
        patch_file_content(rc, r'encryption=Require', 'encryption=None')

    # 4. Patch init.rc for Android 17 module hash and persistent logger
    init_rc = sys_root / "system/etc/init/hw/init.rc"
    if not init_rc.exists():
        init_rc = fs_dir / "system/etc/init/hw/init.rc"
    if init_rc.exists():
        init_text = init_rc.read_text(encoding="utf-8", errors="ignore")
        if "setprop keystore.module_hash.sent 1" not in init_text:
            patch_file_content(
                init_rc,
                r'(on late-init\b[^\r\n]*)',
                r'\1\n    setprop keystore.module_hash.sent 1\n    setprop odsign.verification.done 1'
            )

    # 5. Ueventd.rc permissions for /dev/ion and /dev/qseecom
    ueventd_rc = sys_root / "system/etc/ueventd.rc"
    if ueventd_rc.exists():
        u_text = ueventd_rc.read_text(encoding="utf-8", errors="ignore")
        adds = []
        if "/dev/ion" not in u_text:
            adds.append("/dev/ion                   0666   system     system")
        if "/dev/qseecom" not in u_text:
            adds.append("/dev/qseecom               0660   system     drmrpc")
        if adds:
            ueventd_rc.write_text(u_text + "\n" + "\n".join(adds) + "\n", encoding="utf-8")

    # 6. Early ADB enablement in vendor init.qcom.usb.rc
    for usb_rc in [vendor_root / "etc/init/hw/init.qcom.usb.rc", vendor_root / "etc/init/init.qcom.usb.rc"]:
        if usb_rc.exists():
            patch_file_content(
                usb_rc,
                r'(on\s+fs\b[^\r\n]*)',
                r'\1\n    setprop sys.usb.config adb\n    setprop persist.sys.usb.config adb'
            )

    # 7. Floating Feature & CSC Feature Injection
    logger.info("  [*] Injecting One UI floating and CSC features...")
    xml_files = list(fs_dir.glob("**/floating_feature.xml")) + list(fs_dir.glob("**/cscfeature.xml"))
    for xml in xml_files:
        for k, v in config.get("floating_features", {}).items():
            inject_xml_feature(xml, k, v)

    # 8. macOS Artifact Sanitization
    logger.info("  [*] Sanitizing macOS metadata files (.DS_Store, ._*)...")
    for pattern in ["**/.DS_Store", "**/._*"]:
        for p in fs_dir.glob(pattern):
            try:
                p.unlink()
            except Exception:
                pass

    logger.success("Core boot and kernel adaptation patches applied successfully.")
    return True
