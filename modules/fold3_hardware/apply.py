#!/usr/bin/env python3
"""
NevaOS Fold 3 Hardware Adaptation Module
Adapts Android 17 (One UI 9) Fold 5 system for Galaxy Z Fold 3 (SM-F926B, q2q / Lahaina).
Includes:
- system_ext partition merge
- Preserved Fold 3 hardware files (camera, GameDriver, boot anim, VNDK 30)
- VINTF FCM & manifest sepolicy 30.0 patches
- Snapdragon 888 (SM8350) Lahaina vendor properties
- Cover display 832px scaling and SUB_BACKLIGHT fixes in services.jar
- Fold 5 identity fixes (About phone image, Setup wizard notices)
- SELinux CIL & contexts cross-partition alignment
"""

import os
import re
import zlib
import zipfile
import hashlib
import struct
import shutil
from pathlib import Path
from engine.fs_utils import patch_file_content, copy_tree_merge


def _dex_uleb128(data, off):
    res, shift = 0, 0
    while True:
        if off >= len(data):
            return 0, off
        b = data[off]
        off += 1
        res |= (b & 0x7F) << shift
        if not (b & 0x80):
            break
        shift += 7
        if shift > 35:
            return 0, off
    return res, off


def _dex_read_strings(data, header_off=0):
    string_ids_size, string_ids_off = struct.unpack_from("<II", data, header_off + 56)
    strings = []
    for i in range(string_ids_size):
        str_data_off = struct.unpack_from("<I", data, header_off + string_ids_off + i * 4)[0]
        _, off = _dex_uleb128(data, header_off + str_data_off)
        end = data.find(b"\x00", off)
        strings.append(data[off:end].decode("utf-8", "ignore"))
    return strings


def _dex_container_headers(data):
    headers = []
    off = 0
    while off + 0x70 <= len(data):
        magic = data[off:off + 8]
        if magic.startswith(b"dex\n"):
            file_size = struct.unpack_from("<I", data, off + 32)[0]
            if file_size < 0x70 or off + file_size > len(data):
                break
            headers.append((off, file_size))
            off += file_size
        else:
            break
    return headers


def _dex_find_code_items(data, header_off, target_class, target_method):
    strings = _dex_read_strings(data, header_off)
    str_idx = {s: i for i, s in enumerate(strings)}
    if target_class not in str_idx or target_method not in str_idx:
        return []
    class_str_idx = str_idx[target_class]
    method_str_idx = str_idx[target_method]

    type_ids_size, type_ids_off = struct.unpack_from("<II", data, header_off + 64)
    target_type_idx = None
    for i in range(type_ids_size):
        if struct.unpack_from("<I", data, header_off + type_ids_off + i * 4)[0] == class_str_idx:
            target_type_idx = i
            break
    if target_type_idx is None:
        return []

    method_ids_size, method_ids_off = struct.unpack_from("<II", data, header_off + 88)
    matching_method_indices = set()
    for i in range(method_ids_size):
        cls_idx, _, name_idx = struct.unpack_from("<HHI", data, header_off + method_ids_off + i * 8)
        if cls_idx == target_type_idx and name_idx == method_str_idx:
            matching_method_indices.add(i)
    if not matching_method_indices:
        return []

    class_defs_size, class_defs_off = struct.unpack_from("<II", data, header_off + 96)
    results = []
    for i in range(class_defs_size):
        c_idx, _, _, _, _, _, class_data_off, _ = struct.unpack_from("<IIIIIIII", data, header_off + class_defs_off + i * 32)
        if c_idx != target_type_idx or class_data_off == 0:
            continue
        p = header_off + class_data_off
        if p >= len(data):
            continue
        static_fields_size, p = _dex_uleb128(data, p)
        instance_fields_size, p = _dex_uleb128(data, p)
        direct_methods_size, p = _dex_uleb128(data, p)
        virtual_methods_size, p = _dex_uleb128(data, p)
        for _ in range(static_fields_size + instance_fields_size):
            if p >= len(data):
                break
            _, p = _dex_uleb128(data, p)
            _, p = _dex_uleb128(data, p)
        for m_count in (direct_methods_size, virtual_methods_size):
            cur_method_idx = 0
            for _ in range(m_count):
                if p >= len(data):
                    break
                diff, p = _dex_uleb128(data, p)
                cur_method_idx += diff
                _, p = _dex_uleb128(data, p)
                code_off, p = _dex_uleb128(data, p)
                if cur_method_idx in matching_method_indices and code_off != 0:
                    results.append((cur_method_idx, header_off + code_off))
    return results


def _dex_patch_cover_display_metrics(dex):
    data = bytearray(dex)
    headers = _dex_container_headers(data)
    if not headers:
        return bytes(dex), 0, False
    sites, already = 0, 0
    for header_off, _ in headers:
        for _, code_off in _dex_find_code_items(data, header_off, "Lcom/android/server/wm/DisplayContent;", "updateBaseDisplayMetrics"):
            if code_off + 16 > len(data):
                continue
            _, _, _, _, _, insns_size = struct.unpack_from("<HHHHII", data, code_off)
            base = code_off + 16
            if base + insns_size * 2 > len(data):
                continue
            insns = list(struct.unpack_from(f"<{insns_size}H", data, base))
            for i in range(1, insns_size - 1):
                if insns[i] == 0x0113 and (insns[i - 1] & 0xFF) == 0x87:
                    if insns[i + 1] == 0x0348:
                        insns[i + 1] = 0x0340
                        sites += 1
                    elif insns[i + 1] == 0x0340:
                        already += 1
            if sites:
                struct.pack_into(f"<{insns_size}H", data, base, *insns)
    if not (sites or already):
        return bytes(dex), 0, False
    for header_off, file_size in headers:
        end = header_off + file_size
        data[header_off + 12:header_off + 32] = hashlib.sha1(bytes(data[header_off + 32:end])).digest()
        struct.pack_into("<I", data, header_off + 8, zlib.adler32(bytes(data[header_off + 12:end])) & 0xFFFFFFFF)
    return bytes(data), sites, sites == 0


def _dex_allow_sub_backlight(dex):
    data = bytearray(dex)
    headers = _dex_container_headers(data)
    if not headers:
        return bytes(dex), 0, False
    original = [0x0013, 0x000B, 0x0132, 0x0007, 0x012B, 0x0008, 0x0000]
    old_broken = [
        0x0013, 0x000B, 0x0133, 0x000A, 0x0013, 0x0007,
        0x0137, 0x0006, 0x0013, 0x0009, 0x0133, 0x0004,
        0x1112, 0x010F, 0x0112, 0x010F,
    ]
    replacement = [
        0x0013, 0x000B,  # const/16 v0, 0xb
        0x0132, 0x000C,  # if-eq v1, v0, :true (+12)
        0x0013, 0x0007,  # const/16 v0, 0x7
        0x0137, 0x0008,  # if-le v1, v0, :true (+8)
        0x0013, 0x0009,  # const/16 v0, 0x9
        0x0132, 0x0004,  # if-eq v1, v0, :true (+4)
        0x0112,          # const/4 v1, 0   (:false)
        0x010F,          # return v1
        0x1112,          # const/4 v1, 1   (:true)
        0x010F,          # return v1
    ]
    muted_orig = [0x0738, 0x0021, 0x3732, 0x001F, 0x2812, 0x8732, 0x001C]
    muted_repl = [0x2812, 0x8737, 0x0020, 0x0813, 0x0009, 0x8732, 0x001C]

    sites, already = 0, 0
    for header_off, _ in headers:
        for _, code_off in _dex_find_code_items(data, header_off, "Lcom/android/server/lights/LightsService$LightImpl;", "-$$Nest$misSystemLight"):
            if code_off + 16 > len(data):
                continue
            registers, ins, _, _, _, insns_size = struct.unpack_from("<HHHHII", data, code_off)
            if registers < 2 or ins != 1 or insns_size < 36:
                continue
            base = code_off + 16
            if base + insns_size * 2 > len(data):
                continue
            insns = list(struct.unpack_from(f"<{insns_size}H", data, base))
            if insns[4:11] == original or insns[4:4 + len(old_broken)] == old_broken:
                insns[4:4 + len(replacement)] = replacement
                for i in range(4 + len(replacement), insns_size):
                    insns[i] = 0x0000
                struct.pack_into(f"<{insns_size}H", data, base, *insns)
                sites += 1
            elif insns[4:4 + len(replacement)] == replacement:
                already += 1

        for _, code_off in _dex_find_code_items(data, header_off, "Lcom/android/server/lights/LightsService;", "setMutedState"):
            if code_off + 16 > len(data):
                continue
            _, _, _, _, _, insns_size = struct.unpack_from("<HHHHII", data, code_off)
            base = code_off + 16
            if base + insns_size * 2 > len(data):
                continue
            insns = list(struct.unpack_from(f"<{insns_size}H", data, base))
            for i in range(len(insns) - len(muted_orig) + 1):
                if insns[i:i + len(muted_orig)] == muted_orig:
                    insns[i:i + len(muted_repl)] = muted_repl
                    struct.pack_into(f"<{insns_size}H", data, base, *insns)
                    sites += 1
                    break
                elif insns[i:i + len(muted_repl)] == muted_repl:
                    already += 1
                    break
    if not (sites or already):
        return bytes(dex), 0, False
    for header_off, file_size in headers:
        end = header_off + file_size
        data[header_off + 12:header_off + 32] = hashlib.sha1(bytes(data[header_off + 32:end])).digest()
        struct.pack_into("<I", data, header_off + 8, zlib.adler32(bytes(data[header_off + 12:end])) & 0xFFFFFFFF)
    return bytes(data), sites, sites == 0


def patch_services_sub_backlight(sys_root, logger):
    services_jar = sys_root / "system" / "framework" / "services.jar"
    if not services_jar.exists():
        services_jar = sys_root / "framework" / "services.jar"
    if not services_jar.exists():
        return
    with zipfile.ZipFile(services_jar, "r") as zin:
        infos = zin.infolist()
        entries = {info.filename: zin.read(info.filename) for info in infos}
    changed = False
    for name in sorted(n for n in entries if re.fullmatch(r"classes\d*\.dex", n)):
        new_dex, sites, already = _dex_allow_sub_backlight(entries[name])
        if not (sites or already):
            continue
        if new_dex != entries[name]:
            entries[name] = new_dex
            changed = True
        break
    if changed:
        tmp_jar = services_jar.parent / "services.jar.tmp"
        with zipfile.ZipFile(tmp_jar, "w") as zout:
            for info in infos:
                zout.writestr(info, entries[info.filename])
        shutil.move(tmp_jar, services_jar)
        logger.success("  [-] Exposed SUB_BACKLIGHT & prevented cover dimming in services.jar")


def _dex_bypass_app_zygote(dex):
    data = bytearray(dex)
    headers = _dex_container_headers(data)
    if not headers:
        return bytes(dex), 0, False

    sites = 0
    already = 0
    for header_off, _file_size in headers:
        for _, code_off in _dex_find_code_items(
            data, header_off,
            "Lcom/android/server/am/ProcessList;", "startProcess"
        ):
            if code_off + 16 > len(data):
                continue
            registers, ins, outs, tries, debug_off, insns_size = struct.unpack_from(
                "<HHHHII", data, code_off
            )
            base = code_off + 16
            if base + insns_size * 2 > len(data):
                continue
            insns = list(struct.unpack_from(f"<{insns_size}H", data, base))
            for i, unit in enumerate(insns):
                offset = struct.unpack("<h", struct.pack("<H", insns[i + 1]))[0] if i + 1 < insns_size else 0
                target = i + offset
                if unit == 0x1238 and 0 <= target < insns_size - 1:
                    is_normal_path = (
                        insns[target] == 0x1202 and insns[target + 1] == 0x0009
                    )  # move/from16 v18, v9
                    is_source = (
                        i >= 2 and insns[i - 2] == 0x1202 and insns[i - 1] == 0x0001
                    )  # move/from16 v18, v1
                    if is_normal_path and is_source:
                        insns[i] = 0x0029              # goto/16 :target
                        sites += 1
                elif unit == 0x0029 and 0 <= target < insns_size - 1:
                    if (insns[target] == 0x1202 and insns[target + 1] == 0x0009
                            and i >= 2 and insns[i - 2] == 0x1202 and insns[i - 1] == 0x0001):
                        already += 1
            if sites:
                struct.pack_into(f"<{insns_size}H", data, base, *insns)

    if not (sites or already):
        return bytes(dex), 0, False

    for header_off, file_size in headers:
        end = header_off + file_size
        data[header_off + 12:header_off + 32] = hashlib.sha1(
            bytes(data[header_off + 32:end])
        ).digest()
        struct.pack_into(
            "<I", data, header_off + 8,
            zlib.adler32(bytes(data[header_off + 12:end])) & 0xFFFFFFFF,
        )
    return bytes(data), sites, sites == 0


def patch_services_app_zygote_bypass(sys_root, logger):
    services_jar = sys_root / "system" / "framework" / "services.jar"
    if not services_jar.exists():
        services_jar = sys_root / "framework" / "services.jar"
    if not services_jar.exists():
        return

    entries = {}
    patched_dex = None
    changed = False
    with zipfile.ZipFile(services_jar, "r") as zin:
        infos = zin.infolist()
        for info in infos:
            entries[info.filename] = zin.read(info.filename)

    dex_names = sorted(n for n in entries if re.fullmatch(r"classes\d*\.dex", n))
    for name in dex_names:
        new_dex, sites, already = _dex_bypass_app_zygote(entries[name])
        if not (sites or already):
            continue
        if new_dex != entries[name]:
            entries[name] = new_dex
            changed = True
        patched_dex = name
        if sites:
            logger.success(
                f"  [-] Patched {name} in services.jar: ProcessList.startProcess() now "
                f"bypasses AppZygote ({sites} site{'s' if sites != 1 else ''})"
            )
        break

    if changed:
        tmp_jar = services_jar.with_name("services.jar.tmp")
        with zipfile.ZipFile(tmp_jar, "w") as zout:
            for info in infos:
                zout.writestr(info, entries[info.filename])
        shutil.move(tmp_jar, services_jar)


def patch_services_cover_display_metrics(sys_root, logger):
    services_jar = sys_root / "system" / "framework" / "services.jar"
    if not services_jar.exists():
        services_jar = sys_root / "framework" / "services.jar"
    if not services_jar.exists():
        return
    with zipfile.ZipFile(services_jar, "r") as zin:
        infos = zin.infolist()
        entries = {info.filename: zin.read(info.filename) for info in infos}
    changed = False
    for name in sorted(n for n in entries if re.fullmatch(r"classes\d*\.dex", n)):
        new_dex, sites, already = _dex_patch_cover_display_metrics(entries[name])
        if not (sites or already):
            continue
        if new_dex != entries[name]:
            entries[name] = new_dex
            changed = True
        break
    if changed:
        tmp_jar = services_jar.parent / "services.jar.tmp"
        with zipfile.ZipFile(tmp_jar, "w") as zout:
            for info in infos:
                zout.writestr(info, entries[info.filename])
        shutil.move(tmp_jar, services_jar)
        logger.success("  [-] Fixed Fold 3 832px cover display scaling in services.jar")


def apply_fold5_identity_fixes(sys_root, vendor_root, logger):
    vendor_prop = vendor_root / "build.prop"
    patch_file_content(vendor_prop, r'^ro\.product\.vendor\.device=.*$', 'ro.product.vendor.device=q5q')
    src_rc = vendor_root / "etc/init/hw/init.q2q.rc"
    dst_rc = vendor_root / "etc/init/hw/init.q5q.rc"
    if src_rc.exists():
        if not dst_rc.exists():
            shutil.copy2(src_rc, dst_rc)
            logger.success("  [-] Cloned vendor init.q2q.rc to init.q5q.rc")
        for fc_cand in [
            vendor_root.parent / "config/vendor_file_contexts",
            vendor_root / "config/vendor_file_contexts",
            vendor_root / "etc/selinux/vendor_file_contexts",
        ]:
            if fc_cand.exists():
                with open(fc_cand, "r", encoding="utf-8", errors="ignore") as f:
                    fc_data = f.read()
                if "init.q5q.rc" not in fc_data:
                    with open(fc_cand, "a", encoding="utf-8") as f:
                        f.write("\n/vendor/etc/init/hw/init\\.q5q\\.rc u:object_r:vendor_configs_file:s0\n")
                    logger.success("  [-] Added SELinux vendor_configs_file context for init.q5q.rc")
        for fs_cand in [
            vendor_root.parent / "config/vendor_fs_config",
            vendor_root / "config/vendor_fs_config",
        ]:
            if fs_cand.exists():
                with open(fs_cand, "r", encoding="utf-8", errors="ignore") as f:
                    fs_data = f.read()
                if "init.q5q.rc" not in fs_data:
                    with open(fs_cand, "a", encoding="utf-8") as f:
                        f.write("\nvendor/etc/init/hw/init.q5q.rc 0 0 0644\n")

    icon_rc = sys_root / "system/etc/init/neva_fold5.rc"
    icon_rc.parent.mkdir(parents=True, exist_ok=True)
    icon_rc.write_text(
        "on boot\n"
        "    setprop ril.product_code SM-F946BZKDXXV\n"
        "    setprop wlan.wfd.hdcp disable\n\n"
        "on property:sys.boot_completed=1\n"
        "    setprop ril.product_code SM-F946BZKDXXV\n"
        "    setprop wlan.wfd.hdcp disable\n",
        encoding="utf-8"
    )

    display_cfg_dir = vendor_root / "etc/displayconfig"
    for port in (130, 131):
        stale = display_cfg_dir / f"display_port_{port}.xml"
        if stale.exists():
            stale.unlink()

    patch_services_sub_backlight(sys_root, logger)
    patch_file_content(vendor_prop, r'^ro\.sf\.lcd_density=.*$', 'ro.sf.lcd_density=416')
    patch_services_cover_display_metrics(sys_root, logger)
    patch_services_app_zygote_bypass(sys_root, logger)


def patch_framework_remote_display_safeguard(sys_root, logger):
    framework_jar = sys_root / "system" / "framework" / "framework.jar"
    if not framework_jar.exists():
        framework_jar = sys_root / "framework" / "framework.jar"
    if not framework_jar.exists():
        return

    with zipfile.ZipFile(framework_jar, "r") as zin:
        infos = zin.infolist()
        entries = {info.filename: zin.read(info.filename) for info in infos}

    changed = False
    for name in sorted(n for n in entries if re.fullmatch(r"classes\d*\.dex", n)):
        dex = bytearray(entries[name])
        headers = _dex_container_headers(dex)
        sites = 0
        already = 0
        for h_off, h_sz in headers:
            for m_idx, code_off in _dex_find_code_items(dex, h_off, "Landroid/media/RemoteDisplay;", "startListening"):
                base = code_off + 16
                unit = struct.unpack_from("<H", dex, base + 24)[0]
                if (unit & 0xff) == 0x38:
                    offset = struct.unpack_from("<H", dex, base + 26)[0]
                    if offset == 0x000a:
                        struct.pack_into("<HH", dex, base + 24, 0x0000, 0x0000)
                        sites += 1
                elif unit == 0x0000 and struct.unpack_from("<H", dex, base + 26)[0] == 0x0000:
                    already += 1

        if sites:
            for h_off, file_size in headers:
                end = h_off + file_size
                dex[h_off + 12:h_off + 32] = hashlib.sha1(bytes(dex[h_off + 32:end])).digest()
                struct.pack_into("<I", dex, h_off + 8, zlib.adler32(bytes(dex[h_off + 12:end])) & 0xFFFFFFFF)
            entries[name] = bytes(dex)
            changed = True
            logger.success(f"  [-] Patched RemoteDisplay.startListening in {name} ({sites} site{'s' if sites != 1 else ''}) to safeguard system_server from soft reboot")
            break
        elif already:
            logger.info(f"  [-] RemoteDisplay.startListening already safeguarded in {name}")
            break

    if changed:
        tmp_jar = framework_jar.parent / "framework.jar.tmp"
        with zipfile.ZipFile(tmp_jar, "w") as zout:
            for info in infos:
                zout.writestr(info, entries[info.filename])
        shutil.move(tmp_jar, framework_jar)


def apply(context):
    fs_dir = context["fs_dir"]
    target_part_dir = context.get("target_part_dir")
    logger = context["logger"]

    logger.info("Applying Fold 3 Hardware Adaptation...")

    sys_root = fs_dir / "system" / "system"
    if not sys_root.exists():
        sys_root = fs_dir / "system"

    prod_root = fs_dir / "product" / "product"
    if not prod_root.exists():
        prod_root = fs_dir / "product"

    vendor_root = fs_dir / "vendor" / "vendor"
    if not vendor_root.exists():
        vendor_root = fs_dir / "vendor"

    odm_root = fs_dir / "odm" / "odm"
    if not odm_root.exists():
        odm_root = fs_dir / "odm"

    # 1. Merge system_ext into system/system/system_ext
    sys_ext_src = fs_dir / "system_ext" / "system_ext"
    if not sys_ext_src.exists():
        sys_ext_src = fs_dir / "system_ext"

    sys_ext_dest = sys_root / "system_ext"
    if sys_ext_src.exists() and any(sys_ext_src.iterdir()):
        logger.info("Merging system_ext into system/system/system_ext for Fold 3 compatibility...")
        sys_ext_dest.mkdir(parents=True, exist_ok=True)
        for item in sys_ext_src.iterdir():
            if item.name in ("config", ".DS_Store"):
                continue
            dest_path = sys_ext_dest / item.name
            if not dest_path.exists():
                if item.is_dir():
                    shutil.copytree(item, dest_path, symlinks=True)
                else:
                    shutil.copy2(item, dest_path, follow_symlinks=False)

    # 2. Inject preserved Fold 3 hardware files
    if target_part_dir:
        preserve_dir = target_part_dir / "fold3_preserve"
        if preserve_dir.exists():
            logger.info("Injecting preserved Fold 3 hardware adaptation files...")
            for item in ["cameradata", "priv-app", "media"]:
                p_item = preserve_dir / "system" / item
                if p_item.exists():
                    copy_tree_merge(p_item, sys_root / "system" / item, overwrite=True)
            c1 = copy_tree_merge(preserve_dir / "system", sys_root / "system", overwrite=False)
            c2 = copy_tree_merge(preserve_dir / "system_ext", sys_root / "system_ext", overwrite=False)
            c3 = copy_tree_merge(preserve_dir / "product", prod_root, overwrite=True)

            for part_key, dest_dir in [
                ("system", sys_root / "system/etc/selinux/mapping"),
                ("system_ext", sys_root / "system_ext/etc/selinux/mapping"),
                ("product", prod_root / "etc/selinux/mapping"),
            ]:
                src_map = preserve_dir / part_key / "etc/selinux/mapping"
                if src_map.exists():
                    dest_dir.mkdir(parents=True, exist_ok=True)
                    for f in src_map.glob("30.0*.cil"):
                        shutil.copy2(f, dest_dir / f.name)
                        logger.success(f"  [-] Injected Treble mapping: {part_key}/etc/selinux/mapping/{f.name}")

            logger.success(f"Injected {c1 + c2 + c3} Fold 3 hardware files.")

    # 3. VINTF manifest & VNDK v30 compatibility
    sysext_manifest = sys_root / "system_ext/etc/vintf/manifest.xml"
    if sysext_manifest.exists():
        with open(sysext_manifest, "r", encoding="utf-8") as f:
            m_content = f.read()
        if "<version>30</version>" not in m_content:
            m_content = m_content.replace(
                "<vendor-ndk>\n        <version>33</version>\n    </vendor-ndk>",
                "<vendor-ndk>\n        <version>30</version>\n    </vendor-ndk>\n    <vendor-ndk>\n        <version>33</version>\n    </vendor-ndk>"
            )
            with open(sysext_manifest, "w", encoding="utf-8") as f:
                f.write(m_content)
            logger.success("  [-] Added <vendor-ndk><version>30</version></vendor-ndk> to system_ext VINTF manifest")

    vendor_matrix = vendor_root / "etc/vintf/compatibility_matrix.xml"
    if vendor_matrix.exists():
        patch_file_content(vendor_matrix, r'optional="false"', 'optional="true"')

    for fcm_name in ["compatibility_matrix.device.xml", "compatibility_matrix.xml"]:
        fcm_path = sys_root / "system/etc/vintf" / fcm_name
        if not fcm_path.exists():
            continue
        with open(fcm_path, "r", encoding="utf-8", errors="ignore") as f:
            fcm_text = f.read()
        if "<sepolicy-version>30.0</sepolicy-version>" not in fcm_text:
            new_fcm, count = re.subn(
                r"(<sepolicy>)",
                r"\1\n        <sepolicy-version>30.0</sepolicy-version>",
                fcm_text,
                count=1,
            )
            if count:
                with open(fcm_path, "w", encoding="utf-8") as f:
                    f.write(new_fcm)
                logger.success(f"  [-] Added sepolicy 30.0 to {fcm_name}")

    vintf_dir = vendor_root / "etc/vintf"
    lahaina_manifest = vintf_dir / "manifest_lahaina.xml"
    default_manifest = vintf_dir / "manifest.xml"
    if lahaina_manifest.exists():
        shutil.copy2(lahaina_manifest, default_manifest)
        logger.success("  [-] Cloned manifest_lahaina.xml to default vendor manifest.xml")

    # 4. Hardcode Qualcomm SoC properties for Lahaina
    vendor_props_to_add = [
        "ro.vendor.qti.soc_name=lahaina",
        "ro.vendor.qti.soc_model=SM8350",
        "ro.boot.product.vendor.sku=lahaina",
    ]
    for prop_f in [vendor_root / "build.prop", vendor_root / "default.prop"]:
        if prop_f.exists():
            with open(prop_f, "r", encoding="utf-8", errors="ignore") as f:
                p_content = f.read()
            added = [p for p in vendor_props_to_add if p.split("=")[0] not in p_content]
            if added:
                with open(prop_f, "a", encoding="utf-8") as f:
                    f.write("\n" + "\n".join(added) + "\n")

    # 5. Fold 5 identity and cover display fixes
    apply_fold5_identity_fixes(sys_root, vendor_root, logger)

    # 6. SELinux CIL & contexts fixes
    for cil_30_cand in [
        sys_root / "system_ext/etc/selinux/mapping/30.0.cil",
        sys_root / "system/etc/selinux/mapping/30.0.cil",
        prod_root / "etc/selinux/mapping/30.0.cil",
    ]:
        if cil_30_cand.exists():
            with open(cil_30_cand, "r", encoding="utf-8") as f:
                cil_text = f.read()
            if "(typeattribute vendor_smcinvoke_device_30_0)" not in cil_text:
                cil_text = "(typeattribute vendor_smcinvoke_device_30_0)\n" + cil_text
                with open(cil_30_cand, "w", encoding="utf-8") as f:
                    f.write(cil_text)

    for precomp in odm_root.glob("etc/selinux/precompiled_sepolicy*"):
        precomp.unlink(missing_ok=True)

    sysext_prop_ctx = sys_root / "system_ext/etc/selinux/system_ext_property_contexts"
    if sysext_prop_ctx.exists():
        patch_file_content(
            sysext_prop_ctx,
            r'^(init\.svc\.vendor\.wvkprov_server_hal\s+.*)$',
            r'# \1'
        )

    # 7. Patch vendor hardware init scripts for cgroup freezer permissions
    for q2q_rc in [
        vendor_root / "etc/init/hw/init.q2q.rc",
        vendor_root / "etc/init/init.q2q.rc",
        vendor_root / "etc/init/hw/init.q5q.rc",
        vendor_root / "etc/init/init.q5q.rc",
    ]:
        if q2q_rc.exists():
            # Comment out obsolete freezer cgroup.procs nodes that do not exist on Linux 5.4 / cgroup v2
            patch_file_content(q2q_rc, r'^(.*\/cgroup\.procs.*)$', r'# \1')
            # Clean up any bad legacy /dev/null permissions if previously injected
            patch_file_content(q2q_rc, r'^(.*system system /dev/null.*)$', r'# \1')
            patch_file_content(q2q_rc, r'^(.*chmod 0644 /dev/null.*)$', r'# \1')

    # 8. Patch libremotedisplay_wfd.so to fix Smart View and Wireless DeX without HDCP HAL
    for wfd_so in [
        sys_root / "system/lib64/libremotedisplay_wfd.so",
        sys_root / "lib64/libremotedisplay_wfd.so",
        fs_dir / "system/system/system/lib64/libremotedisplay_wfd.so",
    ]:
        if wfd_so.exists():
            try:
                data = bytearray(wfd_so.read_bytes())
                patched = False

                # Patch 1: WifiDisplaySource HDCP capability -> force 0 (disable)
                # mov w8, #1; strb w8, [x19, #0x4ca] (28 00 80 52 68 2a 13 39)
                # -> mov w8, wzr; strb w8, [x19, #0x4ca] (e8 03 1f 2a 68 2a 13 39)
                p1_src = bytes.fromhex("28008052682a1339")
                p1_dst = bytes.fromhex("e8031f2a682a1339")
                if p1_src in data:
                    data = data.replace(p1_src, p1_dst, 1)
                    patched = True
                    logger.info("  [-] Disabled WifiDisplaySource HDCP flag in libremotedisplay_wfd.so")

                # Patch 2: WifiDisplaySink HDCP capability -> force 0 (disable)
                # mov w8, #1; strb w8, [x19, #0x3da] (28 00 80 52 68 6a 0f 39)
                # -> mov w8, wzr; strb w8, [x19, #0x3da] (e8 03 1f 2a 68 6a 0f 39)
                p2_src = bytes.fromhex("28008052686a0f39")
                p2_dst = bytes.fromhex("e8031f2a686a0f39")
                if p2_src in data:
                    data = data.replace(p2_src, p2_dst, 1)
                    patched = True
                    logger.info("  [-] Disabled WifiDisplaySink HDCP flag in libremotedisplay_wfd.so")

                # Patch 3: On makeHDCP() failure in onReceiveM3Response, continue without HDCP instead of aborting
                # strb wzr, [x19, #0x414]; mov w19, #-0x3f9; b #0x12a848 (7f 52 10 39 13 7f 80 12 ff fe ff 17)
                # -> strb wzr, [x19, #0x414]; b #0x12aab8; b #0x12a848 (7f 52 10 39 9c ff ff 17 ff fe ff 17)
                p3_src = bytes.fromhex("7f521039137f8012fffeff17")
                p3_dst = bytes.fromhex("7f5210399cffff17fffeff17")
                if p3_src in data:
                    data = data.replace(p3_src, p3_dst, 1)
                    patched = True
                    logger.info("  [-] Bypassed HDCP instantiation error abort in libremotedisplay_wfd.so")

                if patched:
                    wfd_so.write_bytes(bytes(data))
                    logger.success(f"  [-] Successfully patched {wfd_so.name} for Smart View & Wireless DeX")
            except Exception as e:
                logger.warn(f"Failed to patch {wfd_so}: {e}")

    # 9. Safeguard framework RemoteDisplay against soft reboot on listener connection failure
    patch_framework_remote_display_safeguard(sys_root, logger)

    return True
