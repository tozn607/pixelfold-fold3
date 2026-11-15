#!/usr/bin/env python3
"""
PixelFold-Fold3 Hardware Adaptation Module
Adapts Android 17 (Pixel) system for Galaxy Z Fold 3 (SM-F926B, q2q / Lahaina).
Includes:
- system_ext partition merge
- Preserved Fold 3 hardware files (camera, GameDriver, boot anim, VNDK 30, 32-bit runtime)
- VINTF FCM & manifest sepolicy 30.0 patches
- Snapdragon 888 (SM8350) Lahaina vendor properties
- AppZygote bypass and RemoteDisplay safeguard in framework/services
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


def _dex_is_v41_container(data, header_off=0):
    return data[header_off:header_off + 8] == b"dex\n041\x00"


def _dex_read_strings(data, header_off=0):
    base_off = 0 if _dex_is_v41_container(data, header_off) else header_off
    string_ids_size, string_ids_off = struct.unpack_from("<II", data, header_off + 56)
    strings = []
    for i in range(string_ids_size):
        str_data_off = struct.unpack_from("<I", data, base_off + string_ids_off + i * 4)[0]
        _, off = _dex_uleb128(data, base_off + str_data_off)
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


def _dex_find_code_items(data, header_off, target_class, target_method, strings=None):
    base_off = 0 if _dex_is_v41_container(data, header_off) else header_off
    if strings is None:
        strings = _dex_read_strings(data, header_off)
    str_idx = {s: i for i, s in enumerate(strings)}
    if target_class not in str_idx or target_method not in str_idx:
        return []
    class_str_idx = str_idx[target_class]
    method_str_idx = str_idx[target_method]

    type_ids_size, type_ids_off = struct.unpack_from("<II", data, header_off + 64)
    target_type_idx = None
    for i in range(type_ids_size):
        if struct.unpack_from("<I", data, base_off + type_ids_off + i * 4)[0] == class_str_idx:
            target_type_idx = i
            break
    if target_type_idx is None:
        return []

    method_ids_size, method_ids_off = struct.unpack_from("<II", data, header_off + 88)
    matching_method_indices = set()
    for i in range(method_ids_size):
        cls_idx, _, name_idx = struct.unpack_from("<HHI", data, base_off + method_ids_off + i * 8)
        if cls_idx == target_type_idx and name_idx == method_str_idx:
            matching_method_indices.add(i)
    if not matching_method_indices:
        return []

    class_defs_size, class_defs_off = struct.unpack_from("<II", data, header_off + 96)
    results = []
    for i in range(class_defs_size):
        c_idx, _, _, _, _, _, class_data_off, _ = struct.unpack_from("<IIIIIIII", data, base_off + class_defs_off + i * 32)
        if c_idx != target_type_idx or class_data_off == 0:
            continue
        p = base_off + class_data_off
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
                    results.append((cur_method_idx, base_off + code_off))
    return results


def _dex_method_name(data, header_off, method_idx, strings):
    base_off = 0 if _dex_is_v41_container(data, header_off) else header_off
    method_ids_size, method_ids_off = struct.unpack_from("<II", data, header_off + 88)
    if method_idx >= method_ids_size:
        return ""
    _, _, name_idx = struct.unpack_from("<HHI", data, base_off + method_ids_off + method_idx * 8)
    return strings[name_idx] if name_idx < len(strings) else ""


def _dex_bypass_app_zygote(dex):
    data = bytearray(dex)
    headers = _dex_container_headers(data)
    if not headers:
        return bytes(dex), 0, False

    sites = 0
    already = 0
    seen_code_offs = set()
    shared_strings = None
    for header_off, _file_size in headers:
        if _dex_is_v41_container(data, header_off):
            if shared_strings is None:
                shared_strings = _dex_read_strings(data, header_off)
            strings = shared_strings
        else:
            strings = _dex_read_strings(data, header_off)

        for _, code_off in _dex_find_code_items(
            data, header_off,
            "Lcom/android/server/am/ProcessList;", "startProcess",
            strings=strings,
        ):
            if code_off in seen_code_offs or code_off + 16 > len(data):
                continue
            seen_code_offs.add(code_off)
            registers, ins, outs, tries, debug_off, insns_size = struct.unpack_from(
                "<HHHHII", data, code_off
            )
            base = code_off + 16
            if base + insns_size * 2 > len(data):
                continue
            insns = list(struct.unpack_from(f"<{insns_size}H", data, base))
            mutated = False
            for i, unit in enumerate(insns):
                offset = struct.unpack("<h", struct.pack("<H", insns[i + 1]))[0] if i + 1 < insns_size else 0
                target = i + offset
                # Pixel 17 / AOSP: invoke-virtual(/range) HostingRecord.usesAppZygote -> move-result vA -> if-eqz vA, +offset (-> after goto)
                if (
                    i >= 4
                    and (insns[i - 4] & 0xFF) in (0x6E, 0x74)
                    and (insns[i - 1] & 0xFF) == 0x0A
                    and offset > 0
                    and 0 < target < insns_size - 1
                    and (insns[target - 1] & 0xFF) in (0x28, 0x29)
                    and _dex_method_name(data, header_off, insns[i - 3], strings) == "usesAppZygote"
                ):
                    if (unit & 0xFF) == 0x38 and (unit >> 8) == (insns[i - 1] >> 8):
                        insns[i] = 0x0029  # goto/16 :target
                        sites += 1
                        mutated = True
                        continue
                    if unit == 0x0029:
                        already += 1
                        continue
                # Legacy OneUI fallback pattern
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
                        mutated = True
                elif unit == 0x0029 and 0 <= target < insns_size - 1:
                    if (insns[target] == 0x1202 and insns[target + 1] == 0x0009
                            and i >= 2 and insns[i - 2] == 0x1202 and insns[i - 1] == 0x0001):
                        already += 1
            if mutated:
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


def _dex_allow_sub_backlight(dex):
    """Let LightsService expose Samsung SUB_BACKLIGHT (type 9) for the cover panel."""
    data = bytearray(dex)
    headers = _dex_container_headers(data)
    if not headers:
        return bytes(dex), 0, False

    original = [0x0013, 0x000B, 0x0132, 0x0007, 0x012B, 0x0008, 0x0000]
    replacement = [
        0x0013, 0x000B,  # const/16 v0, 0xb
        0x0133, 0x000A,  # if-eq v1, v0, :true
        0x0013, 0x0007,  # const/16 v0, 0x7
        0x0137, 0x0006,  # if-le v1, v0, :true
        0x0013, 0x0009,  # const/16 v0, 0x9
        0x0133, 0x0004,  # if-eq v1, v0, :false
        0x1112,          # const/4 v1, 1   (:true)
        0x010F,          # return v1
        0x0112,          # const/4 v1, 0   (:false)
        0x010F,          # return v1
    ]

    sites = 0
    already = 0
    for header_off, file_size in headers:
        matched_offsets = []
        for method_name in ("isSystemLight", "-$$Nest$misSystemLight"):
            matched_offsets.extend(
                _dex_find_code_items(
                    data, header_off,
                    "Lcom/android/server/lights/LightsService$LightImpl;",
                    method_name,
                )
            )
        for _, code_off in matched_offsets:
            registers, ins, _outs, _tries, _dbg, insns_size = struct.unpack_from(
                "<HHHHII", data, code_off
            )
            if registers < 2 or ins != 1 or insns_size < 36:
                continue
            base = code_off + 16
            insns = list(struct.unpack_from(f"<{insns_size}H", data, base))
            if insns[4:11] == original:
                patched = list(insns)
                patched[4:4 + len(replacement)] = replacement
                for i in range(4 + len(replacement), insns_size):
                    patched[i] = 0x0000
                struct.pack_into(f"<{insns_size}H", data, base, *patched)
                sites += 1
            elif insns[4:4 + len(replacement)] == replacement:
                already += 1

    if not sites:
        return bytes(dex), 0, already > 0

    for header_off, file_size in headers:
        end = header_off + file_size
        data[header_off + 12:header_off + 32] = hashlib.sha1(
            bytes(data[header_off + 32:end])
        ).digest()
        struct.pack_into(
            "<I", data, header_off + 8,
            zlib.adler32(bytes(data[header_off + 12:end])) & 0xFFFFFFFF,
        )
    return bytes(data), sites, False


def patch_services_sub_backlight(sys_root, logger):
    """Patch services.jar so the cover display's SUB_BACKLIGHT (type 9) is exposed."""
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
        if sites:
            logger.success(
                f"  [-] Patched {name} in services.jar: SUB_BACKLIGHT (type 9) exposed for cover display"
            )
        break

    if changed:
        tmp_jar = services_jar.with_name("services.jar.backlight.tmp")
        with zipfile.ZipFile(tmp_jar, "w") as zout:
            for info in infos:
                zout.writestr(info, entries[info.filename])
        shutil.move(tmp_jar, services_jar)
        oat_dir = services_jar.parent / "oat"
        for oat in oat_dir.glob("*/services.*"):
            if oat.suffix in (".odex", ".vdex", ".art"):
                oat.unlink(missing_ok=True)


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
        shared_strings = None
        for h_off, h_sz in headers:
            if _dex_is_v41_container(dex, h_off):
                if shared_strings is None:
                    shared_strings = _dex_read_strings(dex, h_off)
                strings = shared_strings
            else:
                strings = None
            for m_idx, code_off in _dex_find_code_items(dex, h_off, "Landroid/media/RemoteDisplay;", "startListening", strings=strings):
                base = code_off + 16
                unit = struct.unpack_from("<H", dex, base + 24)[0]
                if (unit & 0xff) == 0x38:
                    offset = struct.unpack_from("<H", dex, base + 26)[0]
                    if offset in (0x000a, 0x000b):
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


def _inject_rc_setenv(rc_path: Path, env_name: str, env_val: str) -> bool:
    """Insert `setenv <env_name> <env_val>` inside every service block in an init .rc file."""
    with open(rc_path, "r", encoding="utf-8", errors="ignore") as f:
        lines = f.readlines()

    out = []
    modified = False
    i = 0
    target_line = f"    setenv {env_name} {env_val}\n"
    while i < len(lines):
        line = lines[i]
        out.append(line)
        if re.match(r"^\s*service\s+\S+", line):
            j = i + 1
            block = []
            while j < len(lines):
                nxt = lines[j]
                if nxt.strip() == "" or (nxt[0:1] not in (" ", "\t", "#")):
                    break
                block.append(nxt)
                j += 1
            has_env = any(re.search(rf"^\s*setenv\s+{re.escape(env_name)}\b", b) for b in block)
            if not has_env:
                out.append(target_line)
                modified = True
            out.extend(block)
            i = j
            continue
        i += 1

    if modified:
        with open(rc_path, "w", encoding="utf-8") as f:
            f.writelines(out)
    return modified


def inject_fold3_32bit_runtime(sys_root: Path, vendor_root: Path, preserve_dir: Path, fs_dir: Path, logger):
    """Install Fold 3 32-bit linker/libc/LLNDK libs and configure 32-bit vendor HAL init scripts."""
    android_sys = sys_root / "system" if (sys_root / "system").is_dir() else sys_root
    lib32_sys = preserve_dir / "lib32_runtime" / "system"
    if not lib32_sys.exists():
        logger.warn("Preserved Fold 3 32-bit runtime directory not found; skipping 32-bit HAL runtime injection.")
        return

    # 1. Copy /system/bin/bootstrap/linker* (32-bit bionic dynamic linker)
    src_boot = lib32_sys / "bin" / "bootstrap"
    dst_boot = android_sys / "bin" / "bootstrap"
    if src_boot.exists():
        dst_boot.mkdir(parents=True, exist_ok=True)
        for item in src_boot.iterdir():
            if item.name.startswith("linker"):
                dst = dst_boot / item.name
                if dst.exists() or dst.is_symlink():
                    dst.unlink()
                shutil.copy2(item, dst, follow_symlinks=False)
                if not dst.is_symlink():
                    dst.chmod(0o755)
        logger.success("  [-] Installed Fold 3 32-bit /system/bin/bootstrap/linker")

    # 2. Point /system/bin/linker -> /system/bin/bootstrap/linker (Pixel runtime APEX has 64-bit only)
    dst_linker = android_sys / "bin" / "linker"
    if (dst_boot / "linker").exists() or (dst_boot / "linker").is_symlink():
        dst_linker.parent.mkdir(parents=True, exist_ok=True)
        if dst_linker.exists() or dst_linker.is_symlink():
            dst_linker.unlink()
        os.symlink("/system/bin/bootstrap/linker", dst_linker)
        logger.success("  [-] Symlinked /system/bin/linker -> /system/bin/bootstrap/linker")

    # 3. Copy /system/lib/*.so and /system/lib/bootstrap/*.so (32-bit Bionic + LLNDK)
    # Must overwrite Pixel A17's 32-bit libs (e.g. liblog.so/libc++.so) so Fold 3's
    # 32-bit VNDK v30 vendor HALs (audio, c2, omx, widevine) link without symbol mismatches.
    copied_libs = 0
    for rel_sub in ("lib", "lib/bootstrap"):
        src_dir = lib32_sys / rel_sub
        if src_dir.exists():
            copied_libs += copy_tree_merge(src_dir, android_sys / rel_sub, overwrite=True)
    if copied_libs:
        logger.success(f"  [-] Injected {copied_libs} Fold 3 32-bit Bionic/LLNDK libraries into /system/lib")

    # 4. Inject LD_LIBRARY_PATH into 32-bit Fold 3 vendor HAL service .rc files
    hal_rc_patterns = [
        "android.hardware.audio.service.rc",
        "vendor.qti.media.c2@1.0-service.rc",
        "android.hardware.media.omx@1.0-service.rc",
        "android.hardware.drm@1.3-service.widevine.rc",
        "android.hardware.cas@1.2-service*.rc",
    ]
    hal_ld_path = "/vendor/lib:/vendor/lib/hw:/apex/com.android.vndk.v30/lib:/system/lib:/system/lib/bootstrap"
    vendor_init_dir = vendor_root / "etc" / "init"
    if vendor_init_dir.exists():
        seen_rcs = set()
        for pat in hal_rc_patterns:
            for rc_path in sorted(vendor_init_dir.glob(pat)):
                if rc_path in seen_rcs or not rc_path.is_file():
                    continue
                seen_rcs.add(rc_path)
                if _inject_rc_setenv(rc_path, "LD_LIBRARY_PATH", hal_ld_path):
                    logger.success(f"  [-] Added 32-bit LD_LIBRARY_PATH env to vendor HAL init: {rc_path.name}")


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

            # Install Fold 3 32-bit vendor HAL runtime & Foldable/Display configs
            inject_fold3_32bit_runtime(sys_root, vendor_root, preserve_dir, fs_dir, logger)

            lib32_etc = preserve_dir / "lib32_runtime" / "system" / "etc"
            android_sys = sys_root / "system" if (sys_root / "system").is_dir() else sys_root
            for cfg_name in ("device_state_configuration.xml", "display_settings.xml", "displayconfig"):
                src_cfg = lib32_etc / cfg_name
                if src_cfg.exists():
                    dst_cfg = android_sys / "etc" / cfg_name
                    if src_cfg.is_dir():
                        copy_tree_merge(src_cfg, dst_cfg, overwrite=True)
                    else:
                        dst_cfg.parent.mkdir(parents=True, exist_ok=True)
                        shutil.copy2(src_cfg, dst_cfg)
                    logger.success(f"  [-] Restored Fold 3 config: system/etc/{cfg_name}")

    # 2b. Remove conflicting Pixel donor display configs, install Fold 3 overlays,
    #     and configure 120Hz DisplayDeviceConfig for inner (port 130) & cover (port 131) panels
    donor_disp = prod_root / "etc" / "displayconfig"
    if donor_disp.exists():
        shutil.rmtree(donor_disp, ignore_errors=True)
        logger.info("  [-] Removed conflicting Pixel donor product/etc/displayconfig")

    vendor_disp_dir = vendor_root / "etc" / "displayconfig"
    vendor_disp_dir.mkdir(parents=True, exist_ok=True)
    disp_120hz_xml = (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        "<displayConfiguration>\n"
        "    <refreshRate>\n"
        "        <defaultRefreshRate>120</defaultRefreshRate>\n"
        "        <defaultPeakRefreshRate>120</defaultPeakRefreshRate>\n"
        "    </refreshRate>\n"
        "</displayConfiguration>\n"
    )
    for port in (130, 131):
        (vendor_disp_dir / f"display_port_{port}.xml").write_text(disp_120hz_xml, encoding="utf-8")
    logger.success("  [-] Configured 120Hz defaultRefreshRate/defaultPeakRefreshRate in vendor/etc/displayconfig/display_port_130/131.xml")

    # 2c. Expose android.hardware.fingerprint feature so SystemServer starts FingerprintService
    fp_perm = vendor_root / "etc" / "permissions" / "android.hardware.fingerprint.xml"
    fp_perm.parent.mkdir(parents=True, exist_ok=True)
    fp_perm.write_text(
        '<?xml version="1.0" encoding="utf-8"?>\n'
        "<permissions>\n"
        '    <feature name="android.hardware.fingerprint" />\n'
        "</permissions>\n",
        encoding="utf-8",
    )
    logger.success("  [-] Added vendor/etc/permissions/android.hardware.fingerprint.xml")

    base_dir = Path(context["base_dir"])
    overlay_src_dir = base_dir / "assets" / "overlays"
    overlay_files = [
        ("treble-overlay-tethering-nobpf.apk", "q2q-overlay-tethering-nobpf.apk"),
        ("treble-overlay-sec-ims.apk", "q2q-overlay-sec-ims.apk"),
        ("treble-overlay-caf-ims.apk", "q2q-overlay-caf-ims.apk"),
        ("treble-overlay-telephony-caf-ims.apk", "q2q-overlay-telephony-caf-ims.apk"),
        ("treble-overlay-misc-spen-pointer.apk", "q2q-overlay-misc-spen-pointer.apk"),
        ("q2q-overlay-framework.apk", "q2q-overlay-framework.apk"),
        ("q2q-overlay-systemui.apk", "q2q-overlay-systemui.apk"),
    ]
    if overlay_src_dir.exists():
        dest_ov_dir = prod_root / "overlay"
        dest_ov_dir.mkdir(parents=True, exist_ok=True)
        for stale in dest_ov_dir.glob("treble-overlay-*.apk"):
            stale.unlink()
        ov_count = 0
        for src_name, dst_name in overlay_files:
            src_ov = overlay_src_dir / src_name
            if src_ov.exists():
                shutil.copy2(src_ov, dest_ov_dir / dst_name)
                ov_count += 1
        if ov_count:
            logger.success(f"  [-] Installed {ov_count} Fold 3 compatibility overlays into product/overlay")

    # 3. VINTF manifest & VNDK v30 compatibility
    sysext_manifest = sys_root / "system_ext/etc/vintf/manifest.xml"
    if sysext_manifest.exists():
        with open(sysext_manifest, "r", encoding="utf-8") as f:
            m_content = f.read()
        if "<version>30</version>" not in m_content:
            vndk30_block = "    <vendor-ndk>\n        <version>30</version>\n    </vendor-ndk>\n"
            if "<vendor-ndk>" in m_content:
                m_content = re.sub(r"([ \t]*<vendor-ndk>)", vndk30_block + r"\1", m_content, count=1)
            elif "</manifest>" in m_content:
                m_content = m_content.replace("</manifest>", vndk30_block + "</manifest>")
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

    # 5. Services AppZygote bypass & cover SUB_BACKLIGHT exposure
    patch_services_app_zygote_bypass(sys_root, logger)
    patch_services_sub_backlight(sys_root, logger)

    # 6. SELinux CIL & contexts fixes
    mapping_cands = [
        sys_root / "system_ext/etc/selinux/mapping/30.0.cil",
        sys_root / "system_ext/etc/selinux/mapping/30.0.compat.cil",
        sys_root / "system/etc/selinux/mapping/30.0.cil",
        sys_root / "system/etc/selinux/mapping/30.0.compat.cil",
        prod_root / "etc/selinux/mapping/30.0.cil",
        prod_root / "etc/selinux/mapping/30.0.compat.cil",
    ]
    for cil_30_cand in [p for p in mapping_cands if p.name == "30.0.cil"]:
        if cil_30_cand.exists():
            with open(cil_30_cand, "r", encoding="utf-8") as f:
                cil_text = f.read()
            if "(typeattribute vendor_smcinvoke_device_30_0)" not in cil_text:
                cil_text = "(typeattribute vendor_smcinvoke_device_30_0)\n" + cil_text
                with open(cil_30_cand, "w", encoding="utf-8") as f:
                    f.write(cil_text)

    # Prune unresolved OneUI/deprecated type references in preserved 30.0 mapping CILs
    declared_cil_syms = set()
    sepolicy_sources = [
        sys_root / "system/etc/selinux/plat_sepolicy.cil",
        sys_root / "system_ext/etc/selinux/system_ext_sepolicy.cil",
        prod_root / "etc/selinux/product_sepolicy.cil",
        vendor_root / "etc/selinux/vendor_sepolicy.cil",
        vendor_root / "etc/selinux/plat_pub_versioned.cil",
        odm_root / "etc/selinux/odm_sepolicy.cil",
    ] + mapping_cands
    for sp in sepolicy_sources:
        if sp.exists():
            sp_txt = sp.read_text(encoding="utf-8", errors="ignore")
            declared_cil_syms.update(re.findall(r'\((?:type|typeattribute|typealias)\s+([^\s)]+)', sp_txt))
            declared_cil_syms.update(re.findall(r'\(roletype\s+[^\s)]+\s+([^\s)]+)', sp_txt))

    pruned_cil_count = 0
    for map_cil in mapping_cands:
        if not map_cil.exists():
            continue
        orig_lines = map_cil.read_text(encoding="utf-8", errors="ignore").splitlines()
        out_lines = []
        changed_cil = False
        for line in orig_lines:
            s = line.strip()
            m_set = re.match(r'^\(typeattributeset\s+([^\s()]+)\s+\(([^()]+)\)\)$', s)
            if m_set:
                attr, members = m_set.group(1), m_set.group(2).split()
                kept = [x for x in members if x in declared_cil_syms or x in ("and", "or", "not", "all")]
                if not kept:
                    pruned_cil_count += 1
                    changed_cil = True
                    continue
                if len(kept) != len(members):
                    line = f"(typeattributeset {attr} ({' '.join(kept)}))"
                    pruned_cil_count += 1
                    changed_cil = True
            else:
                m_exp = re.match(r'^\(expandtypeattribute\s+\(([^()]+)\)\s+([^\s)]+)\)$', s)
                if m_exp:
                    attrs = m_exp.group(1).split()
                    kept = [x for x in attrs if x in declared_cil_syms]
                    if not kept:
                        pruned_cil_count += 1
                        changed_cil = True
                        continue
                    if len(kept) != len(attrs):
                        line = f"(expandtypeattribute ({' '.join(kept)}) {m_exp.group(2)})"
                        pruned_cil_count += 1
                        changed_cil = True
            out_lines.append(line)
        if changed_cil:
            map_cil.write_text("\n".join(out_lines) + "\n", encoding="utf-8")
    if pruned_cil_count:
        logger.success(f"  [-] Pruned {pruned_cil_count} unresolved 30.0 CIL mapping statements for secilc compatibility")

    for precomp in odm_root.glob("etc/selinux/precompiled_sepolicy*"):
        precomp.unlink(missing_ok=True)

    sysext_prop_ctx = sys_root / "system_ext/etc/selinux/system_ext_property_contexts"
    if sysext_prop_ctx.exists():
        patch_file_content(
            sysext_prop_ctx,
            r'^(init\.svc\.vendor\.wvkprov_server_hal\s+.*)$',
            r'# \1'
        )
        with open(sysext_prop_ctx, "r", encoding="utf-8", errors="ignore") as f:
            prop_ctx_lines = f.readlines()
        filtered_ctx = [ln for ln in prop_ctx_lines if not ln.lstrip().startswith("vendor.camera")]
        if len(filtered_ctx) != len(prop_ctx_lines):
            with open(sysext_prop_ctx, "w", encoding="utf-8") as f:
                f.writelines(filtered_ctx)
            logger.success(
                f"  [-] Removed {len(prop_ctx_lines) - len(filtered_ctx)} vendor.camera lines from system_ext_property_contexts"
            )

    # 7. Patch vendor hardware init scripts for cgroup freezer permissions
    for q2q_rc in [
        vendor_root / "etc/init/hw/init.q2q.rc",
        vendor_root / "etc/init/init.q2q.rc",
    ]:
        if q2q_rc.exists():
            # Comment out obsolete freezer cgroup.procs nodes that do not exist on Linux 5.4 / cgroup v2
            patch_file_content(q2q_rc, r'^(.*\/cgroup\.procs.*)$', r'# \1')
            # Clean up any bad legacy /dev/null permissions if previously injected
            patch_file_content(q2q_rc, r'^(.*system system /dev/null.*)$', r'# \1')
            patch_file_content(q2q_rc, r'^(.*chmod 0644 /dev/null.*)$', r'# \1')

    q2q_disp_rc = vendor_root / "etc/init/q2q_display.rc"
    q2q_disp_rc.parent.mkdir(parents=True, exist_ok=True)
    q2q_disp_rc.write_text(
        "on property:sys.boot_completed=1\n"
        "    write /sys/class/sec/tsp/cmd aot_enable,1\n",
        encoding="utf-8",
    )
    logger.success("  [-] Added vendor/etc/init/q2q_display.rc (enable tap-to-wake aot_enable on boot)")

    # 8. Safeguard framework RemoteDisplay against soft reboot on listener connection failure
    patch_framework_remote_display_safeguard(sys_root, logger)

    return True
