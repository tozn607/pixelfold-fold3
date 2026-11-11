#!/usr/bin/env python3
"""
NevaOS Core Boot & Kernel Adaptation Module
Ensures seamless booting on Linux 5.4 kernel with AVB/Encryption disablement,
BPF loader safety, cgroup compatibility, SELinux precompilation, tethering ringbuf shim,
and early init configuration.
"""

import glob
import hashlib
import io
import json
import os
import re
import shutil
import struct
import subprocess
import tempfile
import zipfile
import zlib
from pathlib import Path
from engine.fs_utils import patch_file_content, inject_xml_feature


def elf_build_id(data):
    if len(data) < 0x40 or data[:4] != b"\x7fELF" or data[4] != 2 or data[5] != 1:
        return None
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


def elf_vma_to_offset(data, vma):
    """Translate ELF virtual address (VMA) to physical file offset."""
    if len(data) < 0x30 or data[:4] != b"\x7fELF":
        return None
    ei_class = data[4]
    is_64 = (ei_class == 2)
    try:
        phoff = struct.unpack_from("<Q" if is_64 else "<I", data, 32 if is_64 else 28)[0]
        phentsize = struct.unpack_from("<H", data, 54 if is_64 else 42)[0]
        phnum = struct.unpack_from("<H", data, 56 if is_64 else 44)[0]
        for i in range(phnum):
            off = phoff + i * phentsize
            if is_64:
                p_type, p_flags, p_offset, p_vaddr, p_paddr, p_filesz, p_memsz, p_align = struct.unpack_from("<IIQQQQQQ", data, off)
            else:
                p_type, p_offset, p_vaddr, p_paddr, p_filesz, p_memsz, p_flags, p_align = struct.unpack_from("<IIIIIIII", data, off)
            if p_type == 1:  # PT_LOAD
                if p_vaddr <= vma < p_vaddr + p_filesz:
                    return p_offset + (vma - p_vaddr)
    except Exception:
        return None
    return None


BPF_STUB_R1 = bytes.fromhex("b7000000010000009500000000000000")  # mov r0, 1; exit
BPF_STUB_R0 = bytes.fromhex("b7000000000000009500000000000000")  # mov r0, 0; exit


def patch_bpfloader_stubs(bpfloader_path, logger):
    """Rewrite the fake loader's shared BPF stub template to return 0."""
    path = Path(bpfloader_path)
    if not path.exists():
        logger.warn(f"  [!] {path} not found; skipping BPF stub patch")
        return False
    data = bytearray(path.read_bytes())
    count = data.count(BPF_STUB_R1)
    if count == 1:
        offset = data.find(BPF_STUB_R1)
        data[offset:offset + len(BPF_STUB_R1)] = BPF_STUB_R0
    elif data.count(BPF_STUB_R0) < 1:
        logger.warn(
            f"  [!] Expected BPF stub template in {path.name}, found {count}; "
            "cellular data may still be rejected by netd's bw_penalty_box"
        )
        return False
    tmp = path.with_name(path.name + ".tmp")
    with open(tmp, "wb") as f:
        f.write(data)
    os.chmod(tmp, 0o755)
    os.replace(tmp, path)
    logger.success(
        "  [-] Patched fake BPF stubs to return 0 (no-match); "
        "netd bw_penalty_box will no longer REJECT cellular traffic"
    )
    return True


RINGBUF_SHIM_BUILD_ID = "ca9e5f8016202a5e6a8a149f066d4930"
RINGBUF_SHIM_OFFSET = 0xDF18
RINGBUF_SHIM_ORIG = bytes.fromhex("f21b0094001840b9c1808052e2031f2af21b0094")
RINGBUF_SHIM_PATCH = bytes.fromhex("0000805201008052841c00941f2003d51f2003d5")
RINGBUF_LOOPBACK_BRANCH_OFFSET = 0x11F8C
RINGBUF_LOOPBACK_BRANCH_ORIG = bytes.fromhex("680a0035")
RINGBUF_LOOPBACK_BRANCH_PATCH = bytes.fromhex("1f2003d5")
RINGBUF_LOOPBACK_START_OFFSET = 0x12110
RINGBUF_LOOPBACK_START_ORIG = bytes.fromhex("3f2303d5ff4301d1")
RINGBUF_LOOPBACK_START_PATCH = bytes.fromhex("20008052c0035fd6")
RINGBUF_CLAT_SPAWN_OFFSET = 0xD2A8
RINGBUF_CLAT_SPAWN_ORIG = bytes.fromhex("01288052")
RINGBUF_CLAT_SPAWN_PATCH = bytes.fromhex("01088052")
RINGBUF_CLAT_ABORT_OFFSET = 0xBE58
RINGBUF_CLAT_ABORT_ORIG = bytes.fromhex("000a0054")
RINGBUF_CLAT_ABORT_PATCH = bytes.fromhex("1f2003d5")


def build_ringbuf_shim_lib(capex, bin_dir, logger):
    """Extract, verify and patch libservice-connectivity.so. Returns bytes or None."""
    sevenzip_bin = shutil.which("7z") or shutil.which("7zz") or shutil.which("7za")
    lib = None
    if capex.exists() and sevenzip_bin:
        tmpdir = Path(tempfile.mkdtemp(prefix="neva_ringbuf_"))
        try:
            with zipfile.ZipFile(capex) as z:
                inner = z.read("original_apex")
            inner_path = tmpdir / "original.apex"
            inner_path.write_bytes(inner)
            with zipfile.ZipFile(inner_path) as z:
                payload = z.read("apex_payload.img")
            payload_path = tmpdir / "apex_payload.img"
            payload_path.write_bytes(payload)
            outdir = tmpdir / "ext"
            res = subprocess.run(
                [str(sevenzip_bin), "x", "-y", str(payload_path),
                 "lib64/libservice-connectivity.so", f"-o{outdir}"],
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            cand = outdir / "lib64" / "libservice-connectivity.so"
            if res.returncode in (0, 1) and cand.exists():
                lib = cand.read_bytes()
        except Exception as e:
            logger.warn(f"  [!] Could not extract libservice-connectivity.so from APEX: {e}")
        finally:
            shutil.rmtree(tmpdir, ignore_errors=True)

    if lib is None:
        fallback = bin_dir / "tethering_libs" / "libservice-connectivity.so"
        if fallback.exists():
            lib = fallback.read_bytes()
    if lib is None:
        logger.warn("  [!] Ringbuf shim: libservice-connectivity.so unavailable; skipping")
        return None

    build_id = elf_build_id(lib)
    if build_id != RINGBUF_SHIM_BUILD_ID:
        logger.warn(f"  [!] Ringbuf shim: unexpected BuildId {build_id} "
                    f"(expected {RINGBUF_SHIM_BUILD_ID}); skipping")
        return None
    off = RINGBUF_SHIM_OFFSET
    if lib[off:off + len(RINGBUF_SHIM_ORIG)] not in (RINGBUF_SHIM_ORIG, RINGBUF_SHIM_PATCH):
        logger.warn("  [!] Ringbuf shim: unexpected bytes at patch offset; skipping")
        return None
    patched = bytearray(lib)
    patched[off:off + len(RINGBUF_SHIM_PATCH)] = RINGBUF_SHIM_PATCH

    extra_patches = (
        (RINGBUF_LOOPBACK_BRANCH_OFFSET, RINGBUF_LOOPBACK_BRANCH_ORIG,
         RINGBUF_LOOPBACK_BRANCH_PATCH, "loopback error branch"),
        (RINGBUF_LOOPBACK_START_OFFSET, RINGBUF_LOOPBACK_START_ORIG,
         RINGBUF_LOOPBACK_START_PATCH, "loopback Start()"),
        (RINGBUF_CLAT_SPAWN_OFFSET, RINGBUF_CLAT_SPAWN_ORIG,
         RINGBUF_CLAT_SPAWN_PATCH, "ClatCoordinator posix_spawnattr_setflags"),
        (RINGBUF_CLAT_ABORT_OFFSET, RINGBUF_CLAT_ABORT_ORIG,
         RINGBUF_CLAT_ABORT_PATCH, "ClatCoordinator mode check abort branch"),
    )
    for eoff, eorig, epatch, label in extra_patches:
        if patched[eoff:eoff + len(eorig)] not in (eorig, epatch):
            logger.warn(f"  [!] Ringbuf shim: unexpected bytes at {label}; skipping")
            return None
        patched[eoff:eoff + len(epatch)] = epatch
    return bytes(patched)


def apply(context):
    fs_dir = Path(context["fs_dir"])
    base_dir = Path(context["base_dir"])
    bin_dir = base_dir / "bin"
    config = context.get("config", {})
    logger = context["logger"]

    logger.info("Applying Core Boot & Kernel Compatibility Patches...")

    sys_root = fs_dir / "system" / "system"
    if not sys_root.exists():
        sys_root = fs_dir / "system"

    vendor_root = fs_dir / "vendor" / "vendor"
    if not vendor_root.exists():
        vendor_root = fs_dir / "vendor"

    prod_root = fs_dir / "product" / "product"
    if not prod_root.exists():
        prod_root = fs_dir / "product"

    odm_root = fs_dir / "odm" / "odm"
    if not odm_root.exists():
        odm_root = fs_dir / "odm"

    # =========================================================================
    # 1. Patch Fstab (Disable Encryption, AVB, Verity, Read-Only EROFS)
    # =========================================================================
    logger.info("  [*] Patching fstab entries to disable AVB, dm-verity, and forced encryption...")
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
        logger.success("  [-] Synced /vendor/etc/fstab.qcom and fstab.emmc from patched fstab.default")

    # =========================================================================
    # 2. BPF Loader & Early Init Safety Patches for Fold 3 Linux 5.4 Kernel
    # =========================================================================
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
            "    exec_start bpfloader\n"
            "    setprop bpf.progs_loaded 1\n"
            "    start netd\n\n"
            "on property:bpf.progs_loaded=1\n"
            "    mkdir /dev/var 0777 root root\n"
            "    mkdir /dev/var/run 0777 root root\n"
            "    chmod 0777 /sys/fs/bpf/tethering\n"
            "    chown root network_stack /sys/fs/bpf/tethering\n"
            "    exec u:r:init:s0 root root -- /system/bin/sh -c \"chown -R root:network_stack /sys/fs/bpf/tethering; chmod 0777 /sys/fs/bpf/tethering; chmod 0660 /sys/fs/bpf/tethering/*; chmod 0770 /sys/fs/bpf/tethering/prog_*\"\n"
            "    start netd\n",
            encoding="utf-8"
        )
        logger.success("  [-] Patched netbpfload.rc: Configured bpfloader with valid header, trigger, tethering DAC fix, and bpf.progs_loaded prop")

    # Patch libmeminfo.so static constructor anti-tamper abort and GPU BPF usage aborts
    for meminfo_path in [sys_root / "system/lib64/libmeminfo.so", sys_root / "system/lib/libmeminfo.so"]:
        if meminfo_path.exists():
            with open(meminfo_path, "rb") as f:
                so_bytes = bytearray(f.read())
            # In 64-bit: offset 0x1ef64: 8c 00 00 54 -> 01 00 00 14 (b.gt -> b +4)
            target_seq = b"\x8c\x00\x00\x54"
            pos = so_bytes.find(target_seq)
            if pos != -1:
                so_bytes[pos:pos+4] = b"\x01\x00\x00\x14"
                logger.success(f"  [-] Patched {meminfo_path.name} to bypass netbpf anti-tamper abort check")

            # Patch ReadPerProcessGpuMem, ReadProcessGpuUsageKb, and ReadGpuTotalUsageKb to safely return 0 on Linux 5.4 kernel
            try:
                nm_out = subprocess.check_output(["nm", "-gD", str(meminfo_path)], text=True)
                syms = {}
                for line in nm_out.splitlines():
                    parts = line.split()
                    if len(parts) >= 3:
                        syms[parts[2]] = int(parts[0], 16)
                if "lib64" in str(meminfo_path):
                    # ReadPerProcessGpuMem(out): mov w0, #0; ret
                    vma_per = syms.get("_ZN7android7meminfo20ReadPerProcessGpuMemEPNSt3__113unordered_mapIjmNS1_4hashIjEENS1_8equal_toIjEENS1_9allocatorINS1_4pairIKjmEEEEEE")
                    if vma_per:
                        off_per = elf_vma_to_offset(so_bytes, vma_per)
                        if off_per and off_per + 8 <= len(so_bytes):
                            so_bytes[off_per:off_per+8] = bytes.fromhex("00008052c0035fd6")
                    # ReadProcessGpuUsageKb(pid, gpu_id, out): cbz x2, +8; str xzr, [x2]; mov x0, #0; ret
                    vma_proc = syms.get("_ZN7android7meminfo21ReadProcessGpuUsageKbEjjPm")
                    if vma_proc:
                        off_proc = elf_vma_to_offset(so_bytes, vma_proc)
                        if off_proc and off_proc + 16 <= len(so_bytes):
                            so_bytes[off_proc:off_proc+16] = bytes.fromhex("420000b45f0000f9000080d2c0035fd6")
                    # ReadGpuTotalUsageKb(out): cbz x0, +8; str xzr, [x0]; mov x0, #0; ret
                    vma_tot = syms.get("_ZN7android7meminfo19ReadGpuTotalUsageKbEPm")
                    if vma_tot:
                        off_tot = elf_vma_to_offset(so_bytes, vma_tot)
                        if off_tot and off_tot + 16 <= len(so_bytes):
                            so_bytes[off_tot:off_tot+16] = bytes.fromhex("400000b41f0000f9000080d2c0035fd6")
                else:
                    # 32-bit ARM Thumb-2
                    # ReadPerProcessGpuMem(out): movs r0, #0; bx lr
                    vma_per = syms.get("_ZN7android7meminfo20ReadPerProcessGpuMemEPNSt3__113unordered_mapIjyNS1_4hashIjEENS1_8equal_toIjEENS1_9allocatorINS1_4pairIKjyEEEEEE")
                    if vma_per:
                        off_per = elf_vma_to_offset(so_bytes, vma_per)
                        if off_per and off_per + 4 <= len(so_bytes):
                            so_bytes[off_per:off_per+4] = bytes.fromhex("00207047")
                    # ReadProcessGpuUsageKb(pid, gpu_id, out): cbz r2, +4; movs r3, #0; str r3, [r2]; str r3, [r2, #4]; movs r0, #0; bx lr
                    vma_proc = syms.get("_ZN7android7meminfo21ReadProcessGpuUsageKbEjjPy")
                    if vma_proc:
                        off_proc = elf_vma_to_offset(so_bytes, vma_proc)
                        if off_proc and off_proc + 12 <= len(so_bytes):
                            so_bytes[off_proc:off_proc+12] = bytes.fromhex("12b100231360536000207047")
                    # ReadGpuTotalUsageKb(out): cbz r0, +4; movs r3, #0; str r3, [r0]; str r3, [r0, #4]; movs r0, #0; bx lr
                    vma_tot = syms.get("_ZN7android7meminfo19ReadGpuTotalUsageKbEPy")
                    if vma_tot:
                        off_tot = elf_vma_to_offset(so_bytes, vma_tot)
                        if off_tot and off_tot + 12 <= len(so_bytes):
                            so_bytes[off_tot:off_tot+12] = bytes.fromhex("10b100230360436000207047")
                logger.success(f"  [-] Patched {meminfo_path.name} GPU BPF usage functions to prevent system_server native abort")
            except Exception as e:
                logger.warn(f"  [!] Failed to patch {meminfo_path.name} GPU functions: {e}")

            with open(meminfo_path, "wb") as f:
                f.write(so_bytes)

    # Disable 'critical' on lmkd and perfmond to prevent fatal init panics
    lmkd_rc = sys_root / "system/etc/init/lmkd.rc"
    if lmkd_rc.exists():
        patch_file_content(lmkd_rc, r'^\s*critical\s*$', '# critical (disabled for ROM port stability)')
    perfmond_rc = sys_root / "system/etc/init/perfmond.rc"
    if perfmond_rc.exists():
        patch_file_content(perfmond_rc, r'^\s*critical\s*$', '# critical (disabled for ROM port stability)')

    # Restore clean netd binary instructions and stub Samsung initMaps routines
    netd_bin = sys_root / "system/bin/netd"
    if netd_bin.exists():
        with open(netd_bin, "rb") as f:
            netd_data = bytearray(f.read())

        # 1. Revert 0x95918-0x95920 if corrupted
        if len(netd_data) > 0x95920 and netd_data[0x95918:0x95920] == bytes.fromhex("00008052c0035fd6"):
            netd_data[0x95918:0x95920] = bytes.fromhex("24940114550300d0")
            logger.success("  [-] Reverted netd at 0x95918 to clean original branch and adrp instructions")

        # 2. Revert 0x959c0 if corrupted
        if len(netd_data) > 0x959c4 and netd_data[0x959c0:0x959c4] == bytes.fromhex("00008052"):
            netd_data[0x959c0:0x959c4] = bytes.fromhex("fa930194")
            logger.success("  [-] Reverted netd at 0x959c0 to clean bl libnetd_updatable_init instruction")

        # 3. Revert Controllers::init exit branch overrides if present
        for patch_off, old_b, clean_b in [
            (0xae638, bytes.fromhex("c2ffff17"), bytes.fromhex("20008052")),  # mov w0, #1
            (0xae660, bytes.fromhex("b8ffff17"), bytes.fromhex("40008052")),  # mov w0, #2
            (0xae688, bytes.fromhex("aeffff17"), bytes.fromhex("60008052")),  # mov w0, #3
            (0xae6cc, bytes.fromhex("9dffff17"), bytes.fromhex("80008052")),  # mov w0, #4
        ]:
            if patch_off + 4 <= len(netd_data) and netd_data[patch_off:patch_off+4] == old_b:
                netd_data[patch_off:patch_off+4] = clean_b
                logger.success(f"  [-] Restored clean instruction at 0x{patch_off:x} in netd")

        # Restore original bytes at 0x8d714 if corrupted
        if len(netd_data) > 0x8d71c and netd_data[0x8d714:0x8d71c] == b"\x7b\x7a\x01\x94\x1f\x20\x03\xd5":
            netd_data[0x8d714:0x8d71c] = bytes.fromhex("4a55e1f2ebf301b2")

        # Stub the 8 Samsung controller initMaps() routines (EOPNOTSUPP)
        netd_stub = bytes.fromhex("1f7d00a91f7d01a9e90b8052090100b9e00b8052c0035fd6")
        paciasp = bytes.fromhex("3f2303d5")
        expected_netd_build_id = "2b369729fa569cf03415245cc199fd51"
        samsung_initmaps = {
            0xbd6fc: "SemApeController::initMaps",
            0x4aa24: "L4sController::initMaps",
            0x5171c: "SmartHotspotMbbController::initMaps",
            0xe3fb8: "TsmController::initMaps",
            0xe3004: "EtsmController::initMaps",
            0xeae10: "DnsEventController::initMaps",
            0xedb08: "NetworkBlockController::initMaps",
            0xc1214: "TosMarkerController::initMaps",
        }
        actual_build_id = elf_build_id(netd_data)
        if actual_build_id and actual_build_id == expected_netd_build_id:
            stubbed = 0
            for stub_off, stub_name in samsung_initmaps.items():
                if stub_off + len(netd_stub) > len(netd_data):
                    continue
                if netd_data[stub_off:stub_off+4] != paciasp and netd_data[stub_off:stub_off+len(netd_stub)] != netd_stub:
                    continue
                if netd_data[stub_off:stub_off+len(netd_stub)] == netd_stub:
                    stubbed += 1
                    continue
                netd_data[stub_off:stub_off+len(netd_stub)] = netd_stub
                stubbed += 1
            if stubbed:
                logger.success(f"  [-] Stubbed {stubbed}/8 Samsung controller initMaps routines in netd (EOPNOTSUPP)")

            # Patch TetherController::startTethering posix_spawnattr_setflags:
            # Clear POSIX_SPAWN_CLOEXEC_DEFAULT (0x100) so Bionic's ApplyAttrs does not
            # call close_range(3, ~0U, CLOSE_RANGE_CLOEXEC) which fails on Linux 5.4
            # and causes the dnsmasq child to _exit(127) before execve.
            if len(netd_data) > 0xCDBCC and netd_data[0xCDBC8:0xCDBCC] in (
                bytes.fromhex("01288052"),
                bytes.fromhex("01088052"),
            ):
                netd_data[0xCDBC8:0xCDBCC] = bytes.fromhex("01088052")  # mov w1, #0x40 (POSIX_SPAWN_USEVFORK)
                logger.success("  [-] Patched netd TetherController::startTethering posix_spawn flags (0x140 -> 0x40) for Linux 5.4 dnsmasq spawn")

        with open(netd_bin, "wb") as f:
            f.write(netd_data)

    # Patch bootstrap libc.so ApplyAttrs to ignore close_range(CLOSE_RANGE_CLOEXEC) failure on Linux 5.4
    bootstrap_libc = sys_root / "system/lib64/bootstrap/libc.so"
    if bootstrap_libc.exists():
        with open(bootstrap_libc, "rb") as f:
            blc_data = bytearray(f.read())
        if len(blc_data) > 0xC3E54 and blc_data[0xC3E4C:0xC3E54] in (
            bytes.fromhex("df710194e0000035"),
            bytes.fromhex("df7101941f2003d5"),
        ):
            blc_data[0xC3E50:0xC3E54] = bytes.fromhex("1f2003d5")  # nop out cbnz w0, _exit
            with open(bootstrap_libc, "wb") as f:
                f.write(blc_data)
            logger.success("  [-] Patched bootstrap/libc.so ApplyAttrs to ignore close_range(CLOSE_RANGE_CLOEXEC) failure on Linux 5.4")

    # Relax mremap and expand seccomp policy in media.c2 to prevent SIGSYS/SIGABRT
    c2_pol = vendor_root / "etc/seccomp_policy/samsung.software.media.c2-base-policy"
    if c2_pol.exists():
        patch_file_content(c2_pol, r'mremap:\s*arg3\s*==\s*3', 'mremap: 1')
        logger.success("  [-] Patched samsung.software.media.c2-base-policy: allowed mremap")

    # Patch Qualcomm hardware Codec2 seccomp policy to include crash_dump/Bionic debuggerd syscalls
    qti_c2_pol = vendor_root / "etc/seccomp_policy/codec2.vendor.base-arm.policy"
    if qti_c2_pol.exists():
        qti_pol_text = qti_c2_pol.read_text(encoding="utf-8")
        if "# Allow all debuggerd and bionic syscalls" not in qti_pol_text:
            extra_syscalls = """
# Allow all debuggerd and bionic syscalls
mremap: 1
mmap2: 1
mprotect: 1
prctl: 1
futex: 1
ioctl: 1
setsockopt: 1
getppid: 1
uname: 1
sendmsg: 1
recvmsg: 1
socket: 1
connect: 1
fcntl64: 1
fstat64: 1
getrandom: 1
process_vm_readv: 1
sysinfo: 1
ppoll: 1
pipe2: 1
readlinkat: 1
faccessat: 1
dup3: 1
tgkill: 1
rt_sigprocmask: 1
rt_sigaction: 1
rt_tgsigqueueinfo: 1
"""
            qti_pol_text = re.sub(r'mremap:\s*arg3\s*==\s*3\s*\|\|\s*arg3\s*==\s*MREMAP_MAYMOVE', 'mremap: 1', qti_pol_text)
            qti_pol_text = re.sub(r'mprotect:\s*arg2\s*in\s*~PROT_EXEC\s*\|\|\s*arg2\s*in\s*~PROT_WRITE', 'mprotect: 1', qti_pol_text)
            qti_pol_text = re.sub(r'mmap2:\s*arg2\s*in\s*~PROT_EXEC\s*\|\|\s*arg2\s*in\s*~PROT_WRITE', 'mmap2: 1', qti_pol_text)
            qti_pol_text += extra_syscalls
            qti_c2_pol.write_text(qti_pol_text, encoding="utf-8")
            logger.success("  [-] Patched codec2.vendor.base-arm.policy: allowed debuggerd/bionic syscalls")

    # Patch netd.rc
    netd_rc = sys_root / "system/etc/init/netd.rc"
    if netd_rc.exists():
        patch_file_content(netd_rc, r'^\s*onrestart restart zygote.*$', '# onrestart restart zygote (disabled to prevent zygote bootloop)')
        patch_file_content(netd_rc, r'^\s*updatable\s*$', '# updatable (disabled to prevent watchdog kill)')
        patch_file_content(netd_rc, r'^\s*reboot_on_failure\s+reboot,netd1shot-fail\s*$', '# reboot_on_failure reboot,netd1shot-fail')
        patch_file_content(netd_rc, r'service netd /system/bin/netd\n\s+disabled', 'service netd /system/bin/netd\n    # disabled (auto-started with class main)')
        nrc_text = netd_rc.read_text(encoding="utf-8")
        if "on property:bpf.progs_loaded=1" not in nrc_text:
            nrc_text += "\non load-bpf-programs\n    start netd\n\non property:bpf.progs_loaded=1\n    start netd\n"
            netd_rc.write_text(nrc_text, encoding="utf-8")
        logger.success("  [-] Patched netd.rc: enabled netd service and added load-bpf-programs triggers")

    # Disable bootchecker stub to prevent infinite reset rescueparty reboot
    bootchecker_rc = sys_root / "system/etc/init/bootchecker.rc"
    if bootchecker_rc.exists():
        patch_file_content(bootchecker_rc, r'service bootchecker /system/bin/bootchecker', 'service bootchecker /system/bin/true')
        patch_file_content(bootchecker_rc, r'service bootchecker-bootc /system/bin/bootchecker --writebootc', 'service bootchecker-bootc /system/bin/true')
        patch_file_content(bootchecker_rc, r'^\s*restart bootchecker\s*$', '')
        logger.success("  [-] Neutralized bootchecker.rc: replaced service with /system/bin/true")

    bootchecker_bin = sys_root / "system/bin/bootchecker"
    if bootchecker_bin.exists():
        bootchecker_bin.unlink(missing_ok=True)
        bootchecker_bin.write_text("#!/system/bin/sh\nexit 0\n", encoding="utf-8")
        bootchecker_bin.chmod(0o755)
        logger.success("  [-] Replaced /system/bin/bootchecker with exit-0 stub")

    # Disable reboot_on_failure in vold.rc
    vold_rc = sys_root / "system/etc/init/vold.rc"
    if vold_rc.exists():
        patch_file_content(vold_rc, r'^\s*reboot_on_failure\s+reboot,vold-failed\s*$', '# reboot_on_failure reboot,vold-failed')
        logger.success("  [-] Disabled reboot_on_failure in vold.rc")

    # Install bpffake binary to /system/bin/bpfloader
    bpfloader_bin = sys_root / "system/bin/bpfloader"
    fake_bpf = bin_dir / "bpffake"
    if fake_bpf.exists():
        shutil.copy2(fake_bpf, bpfloader_bin)
        bpfloader_bin.chmod(0o755)
        patch_bpfloader_stubs(bpfloader_bin, logger)
        logger.success("  [-] Installed Neva eBPF loader binary to /system/bin/bpfloader")

    # Install neva_netstatsd feeder daemon to /system/bin/neva_netstatsd
    netstatsd_bin = sys_root / "system/bin/neva_netstatsd"
    src_netstatsd = bin_dir / "neva_netstatsd"
    if src_netstatsd.exists():
        shutil.copy2(src_netstatsd, netstatsd_bin)
        netstatsd_bin.chmod(0o755)
        netstatsd_rc = sys_root / "system/etc/init/neva_netstatsd.rc"
        netstatsd_rc.parent.mkdir(parents=True, exist_ok=True)
        netstatsd_rc.write_text(
            "service neva_netstatsd /system/bin/neva_netstatsd\n"
            "    class late_start\n"
            "    user root\n"
            "    group root system net_admin\n"
            "    disabled\n"
            "    seclabel u:r:init:s0\n\n"
            "on property:bpf.progs_loaded=1\n"
            "    start neva_netstatsd\n\n"
            "on property:sys.boot_completed=1\n"
            "    start neva_netstatsd\n",
            encoding="utf-8"
        )
        logger.success("  [-] Installed Neva netstats feeder daemon to /system/bin/neva_netstatsd")

    # Inject standalone tethering libraries into system/lib64
    tethering_dir = bin_dir / "tethering_libs"
    if tethering_dir.exists():
        for lib_f in tethering_dir.glob("*.so"):
            dest = sys_root / "system/lib64" / lib_f.name
            shutil.copy2(lib_f, dest)
            dest.chmod(0o644)
            if lib_f.name == "libnetd_updatable.so":
                with open(dest, "rb") as f:
                    lnd_data = bytearray(f.read())
                if len(lnd_data) > 0x13988:
                    lnd_data[0x13980:0x13988] = bytes.fromhex("00008052c0035fd6")
                    with open(dest, "wb") as f:
                        f.write(lnd_data)
            logger.success(f"  [-] Injected standalone {lib_f.name} into /system/lib64 for netd linkage")

    # Patch dnsmasq binary: replace default pidfile /var/run/dnsmasq.pid with /dev/dnsmasq.pid
    dnsmasq_bin = sys_root / "system/bin/dnsmasq"
    if dnsmasq_bin.exists():
        with open(dnsmasq_bin, "rb") as f:
            d_bytes = bytearray(f.read())
        orig_runfile = b"/var/run/dnsmasq.pid\0"
        new_runfile = b"/dev/dnsmasq.pid\0\0\0\0\0"
        if orig_runfile in d_bytes:
            d_bytes = d_bytes.replace(orig_runfile, new_runfile)
            with open(dnsmasq_bin, "wb") as f:
                f.write(d_bytes)
            logger.success("  [-] Patched dnsmasq: /var/run/dnsmasq.pid -> /dev/dnsmasq.pid")

    # Ensure /var symlinks point to /dev/var for legacy daemons
    for var_link in [sys_root / "var", sys_root / "system/var"]:
        try:
            if var_link.is_symlink() or var_link.exists():
                var_link.unlink()
            var_link.symlink_to("/dev/var")
            logger.success(f"  [-] Created symlink {var_link} -> /dev/var")
        except Exception as e:
            logger.warn(f"  [!] Failed to create symlink {var_link}: {e}")

    # Remove Fold 5 SoftapOverlay so Fold 3 vendor SoftapOverlay takes precedence
    q5q_softap = prod_root / "overlay/SoftapOverlay"
    if q5q_softap.exists():
        shutil.rmtree(q5q_softap, ignore_errors=True)
        logger.success("  [-] Removed Fold 5 product SoftapOverlay (vendor SoftapOverlay will take precedence)")

    # =========================================================================
    # 3. Patch all .rc files for unencrypted /data compatibility
    # =========================================================================
    logger.info("  [*] Normalizing init .rc encryption tags for unencrypted /data compatibility...")
    rc_files = list((sys_root / "system/etc/init").glob("**/*.rc")) + \
               list((sys_root / "system_ext/etc/init").glob("**/*.rc")) + \
               list((vendor_root / "etc/init").glob("**/*.rc"))
    enc_patched_count = 0
    for rc_f in rc_files:
        p1 = patch_file_content(rc_f, r'\bencryption=(?:Require|DeleteIfNecessary|Attempt)\b(?:\s+key=[^\s]+)?', 'encryption=None')
        if p1:
            enc_patched_count += 1
    logger.success(f"  [-] Normalized encryption=Require/DeleteIfNecessary -> encryption=None in {enc_patched_count} init .rc files")

    # =========================================================================
    # 4. Patch main init.rc for Android 17 compatibility and persistent logger
    # =========================================================================
    main_init_rc = sys_root / "system/etc/init/hw/init.rc"
    if main_init_rc.exists():
        with open(main_init_rc, "r", encoding="utf-8", errors="ignore") as f:
            init_text = f.read()

        init_text = init_text.replace(
            "    exec - system system -- /system/bin/vdc keymaster earlyBootEnded",
            "    exec_background - system system -- /system/bin/vdc keymaster earlyBootEnded"
        )
        init_text = init_text.replace(
            "exec - system system -- /system/bin/vdc keymaster earlyBootEnded",
            "exec_background - system system -- /system/bin/vdc keymaster earlyBootEnded"
        )

        if "chmod 0666 /dev/ion" not in init_text:
            init_text = init_text.replace(
                "on early-init\n",
                "on early-init\n    chmod 0666 /dev/ion\n    chown system system /dev/ion\n    chmod 0666 /dev/qseecom\n    chown system drmrpc /dev/qseecom\n"
            )

        if "mkdir /dev/var" not in init_text:
            init_text = init_text.replace(
                "on early-init\n",
                "on early-init\n    mkdir /dev/var 0777 root root\n    mkdir /dev/var/run 0777 root root\n",
                1
            )

        init_text = re.sub(
            r"(?:    trigger load-bpf-programs\n)(?:    setprop bpf\.progs_loaded[^\n]*\n|    start netd\n)*",
            "    trigger load-bpf-programs\n    setprop bpf.progs_loaded 1\n    setprop bpf.progs_loaded.netd 1\n    start netd\n",
            init_text
        )
        init_text = init_text.replace("setprop persist.sys.usb.config mtp,adb", "setprop persist.sys.usb.config adb")
        init_text = init_text.replace("setprop sys.usb.config mtp,adb", "setprop sys.usb.config adb")
        if "setprop sys.usb.config adb" not in init_text:
            init_text = init_text.replace(
                "on boot\n",
                "on boot\n    setprop persist.sys.usb.config adb\n    setprop sys.usb.config adb\n    start netd\n"
            )

        init_text = re.sub(
            r"(?:^    setprop keystore\.module_hash\.sent true\n)+",
            "",
            init_text,
            flags=re.MULTILINE,
        )
        init_text = init_text.replace(
            "    wait_for_prop keystore.module_hash.sent true",
            "    setprop keystore.module_hash.sent true\n    wait_for_prop keystore.module_hash.sent true"
        )

        init_text = init_text.replace(
            "    start odsign\n\n    # Wait for odsign to be done with the key.\n    wait_for_prop odsign.key.done 1",
            "    setprop odsign.key.done 1\n    setprop odsign.verification.done 1\n    setprop odsign.verification.success 0\n    # start odsign\n    # wait_for_prop odsign.key.done 1"
        )
        init_text = init_text.replace(
            "    wait_for_prop odsign.verification.done 1",
            "    setprop odsign.verification.done 1"
        )

        if "service neva_bootlog" not in init_text:
            init_text = init_text.replace(
                "    # We restorecon /cache in case the cache partition has been reset.\n    restorecon_recursive /cache\n",
                "    # We restorecon /cache in case the cache partition has been reset.\n    restorecon_recursive /cache\n    mkdir /cache/neva 0777 shell shell\n    start neva_bootlog\n"
            )
            init_text += (
                "\n# NEVA persistent boot logger to /cache/neva/boot.log\n"
                "service neva_bootlog /system/bin/sh -c \"rm -f /cache/neva/boot.log; "
                "/system/bin/logcat -b all -v threadtime -f /cache/neva/boot.log & "
                "while true; do /system/bin/getprop > /cache/neva/props.txt; sleep 2; done\"\n"
                "    user shell\n"
                "    group shell log readproc system cache\n"
                "    seclabel u:r:shell:s0\n"
                "    disabled\n"
                "    oneshot\n"
            )

        with open(main_init_rc, "w", encoding="utf-8") as f:
            f.write(init_text)
        logger.success("  [-] Patched init.rc (keystore.module_hash.sent, odsign non-blocking, and /cache/neva/boot.log service)")

    # =========================================================================
    # 5. Tethering Ringbuf Shim for Linux 5.4 Kernel
    # =========================================================================
    (sys_root / "system/etc/init/neva_connectivity.rc").unlink(missing_ok=True)
    (sys_root / "system/lib64/libservice-connectivity.so").unlink(missing_ok=True)
    tethering_capex = sys_root / "system/apex/com.google.android.tethering_compressed.apex"
    shim_lib = build_ringbuf_shim_lib(tethering_capex, bin_dir, logger)
    if shim_lib is not None:
        shim_src_disk = sys_root / "system/lib64/libneva-ringbuf-shim.so"
        with open(shim_src_disk, "wb") as f:
            f.write(shim_lib)
        shim_src_disk.chmod(0o644)
        shim_src = "/system/lib64/libneva-ringbuf-shim.so"
        shim_target = "/apex/com.android.tethering/lib64/libservice-connectivity.so"
        shim_verify = (
            "    exec - root root -- /system/bin/sh -c \""
            "mkdir -p /cache/neva; "
            f"cp {shim_target} /cache/neva/apex-lib-after-mount.so; "
            "cat /proc/self/mountinfo > /cache/neva/mountinfo.txt; "
            f"cmp -s {shim_src} {shim_target}; echo $? > /cache/neva/shim-cmp.txt\"\n"
        )
        shim_cmd = f"    mount none {shim_src} {shim_target} bind\n" + shim_verify
        if main_init_rc.exists():
            with open(main_init_rc, "r", encoding="utf-8", errors="ignore") as f:
                init_text = f.read()
            init_text = re.sub(
                r"^    mount none /system/lib64/libneva-ringbuf-shim\.so .*?\n"
                r"(?:^    exec - root root -- /system/bin/sh -c .*?\n)?",
                "",
                init_text,
                flags=re.MULTILINE,
            )
            if "    wait_for_prop apexd.status activated\n" in init_text:
                init_text = init_text.replace(
                    "    wait_for_prop apexd.status activated\n",
                    "    wait_for_prop apexd.status activated\n" + shim_cmd,
                    1,
                )
                with open(main_init_rc, "w", encoding="utf-8") as f:
                    f.write(init_text)
        shim_rc = sys_root / "system/etc/init/neva_apex_ringbuf_shim.rc"
        shim_rc.write_text(
            "# NEVA: 5.4 kernels cannot create BPF_MAP_TYPE_RINGBUF. The stock\n"
            "# libservice-connectivity.so LOG(FATAL)s when the netd ringbuf map is\n"
            "# missing, killing system_server. Overlay a patched copy whose\n"
            "# nativeGetLocalNetAccessRingbufFd returns an idle eventfd and whose\n"
            "# LoopbackEventHandler::Start() is a no-op.\n"
            "on property:apexd.status=ready\n"
            + shim_cmd,
            encoding="utf-8",
        )
        shim_rc.chmod(0o644)
        logger.success("  [-] Installed libservice-connectivity ringbuf shim + init bind mount")

    # =========================================================================
    # 6. Device permissions in system ueventd.rc
    # =========================================================================
    system_ueventd = sys_root / "system/etc/ueventd.rc"
    if system_ueventd.exists():
        with open(system_ueventd, "r", encoding="utf-8", errors="ignore") as f:
            ueventd_text = f.read()
        adds = []
        if "/dev/ion" not in ueventd_text:
            adds.append("/dev/ion                  0666   system     system")
        if "/dev/qseecom" not in ueventd_text:
            adds.append("/dev/qseecom              0666   system     drmrpc")
        if adds:
            ueventd_text += "\n" + "\n".join(adds) + "\n"
            with open(system_ueventd, "w", encoding="utf-8") as f:
                f.write(ueventd_text)
            logger.success("  [-] Added /dev/ion and /dev/qseecom permissions to system ueventd.rc")

    # =========================================================================
    # 7. SELinux Plat CIL, Permissive Rules & secilc Precompilation
    # =========================================================================
    plat_cil = sys_root / "system/etc/selinux/plat_sepolicy.cil"
    if plat_cil.exists():
        with open(plat_cil, "r", encoding="utf-8", errors="ignore") as f:
            cil_content = f.read()
        shell_cache_rules = (
            "\n(allow shell cache_file (dir (ioctl read write create getattr setattr lock append map unlink rename open watch add_name remove_name reparent search rmdir)))\n"
            "(allow shell cache_file (file (ioctl read write create getattr setattr lock append map unlink rename open watch)))\n"
            "(allow init bpf_progs_loaded_prop (property_service (set)))\n"
            "(allow init bpf_progs_loaded_prop (file (read getattr map open)))\n"
            "(allow domain bpf_progs_loaded_prop (file (read getattr map open)))\n"
            "(allow domain ion_device (chr_file (ioctl read write getattr lock append map open watch watch_reads)))\n"
            "(allow domain ion_device (file (ioctl read write getattr lock append map open watch watch_reads)))\n"
            "(allow hal_keymaster_default ion_device (chr_file (ioctl read write getattr lock append map open watch watch_reads)))\n"
            "(allow vendor_hal_keymaster_qti ion_device (chr_file (ioctl read write getattr lock append map open watch watch_reads)))\n"
            "(typepermissive hal_keymaster_default)\n"
            "(typepermissive vendor_hal_keymaster_qti)\n"
            "(typepermissive hal_fkey_default)\n"
            "(typepermissive vendor_sensors)\n"
            "(typepermissive bpfloader)\n"
            "(typepermissive netd)\n"
            "(typepermissive zygote)\n"
        )
        if "(allow domain ion_device" not in cil_content:
            cil_content += shell_cache_rules
            logger.success("  [-] Injected ion_device allow rules and permissive domains into plat_sepolicy.cil")

        if "(allow system_app logpersistd_logging_prop (property_service (set)))" not in cil_content:
            cil_content += (
                "\n(allow system_app logpersistd_logging_prop (property_service (set)))\n"
                "(allow system_app logpersistd_logging_prop (file (read getattr map open)))\n"
            )
            logger.success("  [-] Allowed system_app to set logpersistd_logging_prop (Developer Options fix)")

        cil_content = cil_content.replace("(allow init apex_file (file (mounton)))\n", "")
        if "(allow init system_lib_file (file (mounton)))" not in cil_content:
            cil_content = cil_content.rstrip("\n") + (
                "\n\n(allow init system_lib_file (file (mounton)))\n"
                "(allow init system_file (file (mounton)))\n"
                "(allow init system_file (dir (mounton)))\n"
                "(typepermissive init)\n"
            )
            logger.success("  [-] Allowed init to bind-mount the tethering ringbuf shim")

        if "(typepermissive dnsmasq)" not in cil_content:
            cil_content = cil_content.rstrip("\n") + (
                "\n(allow network_stack fs_bpf (dir (ioctl read getattr lock open watch watch_reads search)))\n"
                "(allow network_stack fs_bpf (file (ioctl read write getattr lock append map open watch watch_reads)))\n"
                "(allow network_stack fs_bpf_tethering (dir (ioctl read getattr lock open watch watch_reads search)))\n"
                "(allow network_stack fs_bpf_tethering (file (ioctl read write getattr lock append map open watch watch_reads)))\n"
                "(typepermissive dnsmasq)\n"
                "(typepermissive network_stack)\n"
            )
            logger.success("  [-] Added SELinux BPF rules and permissive domains for dnsmasq and network_stack")

        extra_svc_rules = (
            "\n(typepermissive su)\n"
            "(allow domain default_android_service (service_manager (find)))\n"
            "(allow domain default_android_hwservice (hwservice_manager (find)))\n"
            "(allow domain ctl_start_prop (property_service (set)))\n"
        )
        if "(allow domain default_android_service" not in cil_content:
            cil_content = cil_content.rstrip("\n") + extra_svc_rules
            logger.success("  [-] Injected default service find rules and permissive su into plat_sepolicy.cil")

        with open(plat_cil, "w", encoding="utf-8") as f:
            f.write(cil_content)

    # Allow shared_relro to find edm_proxy_service in system_ext_sepolicy.cil
    for se_cand in [
        sys_root / "system_ext/etc/selinux/system_ext_sepolicy.cil",
        fs_dir / "system_ext/system_ext/etc/selinux/system_ext_sepolicy.cil",
        fs_dir / "system_ext/etc/selinux/system_ext_sepolicy.cil",
    ]:
        if se_cand.exists():
            with open(se_cand, "r", encoding="utf-8", errors="ignore") as f:
                se_content = f.read()
            if "(allow shared_relro edm_proxy_service" not in se_content:
                se_content = se_content.rstrip("\n") + "\n(allow shared_relro edm_proxy_service (service_manager (find)))\n"
                with open(se_cand, "w", encoding="utf-8") as f:
                    f.write(se_content)
                logger.success(f"  [-] Allowed shared_relro to find edm_proxy_service in {se_cand.name}")

    # Resolve duplicate context definitions between Android 17 and Android 15 vendor
    for plat_fc in [
        sys_root / "system/etc/selinux/plat_file_contexts",
        sys_root / "system_ext/etc/selinux/system_ext_file_contexts",
    ]:
        if plat_fc.exists():
            with open(plat_fc, "r", encoding="utf-8", errors="ignore") as f:
                fc_data = f.read()
            fc_data = re.sub(r"^/vendor/bin/hw/android\.hardware\.vibrator-service\.example.*$", "", fc_data, flags=re.MULTILINE)
            fc_data = re.sub(r"^/vendor/bin/hw/vendor\.qti\.hardware\.wvkprov_server_hal.*$", "", fc_data, flags=re.MULTILINE)
            if "/dev/ion" not in fc_data and "plat_file_contexts" in plat_fc.name:
                fc_data += "\n/dev/ion u:object_r:ion_device:s0\n/dev/qseecom u:object_r:ion_device:s0\n"
            if "/var" not in fc_data and "plat_file_contexts" in plat_fc.name:
                fc_data += "\n/var u:object_r:rootfs:s0\n/(system|system/system)/var u:object_r:system_file:s0\n"
            with open(plat_fc, "w", encoding="utf-8") as f:
                f.write(fc_data)

    # Precompile SELinux policy into vendor/etc/selinux/precompiled_sepolicy
    secilc_bin = bin_dir / "secilc"
    if secilc_bin.exists():
        vendor_sepolicy_dir = vendor_root / "etc/selinux"
        vendor_sepolicy_dir.mkdir(parents=True, exist_ok=True)
        precompiled_out = vendor_sepolicy_dir / "precompiled_sepolicy"
        cil_inputs = [
            str(sys_root / "system/etc/selinux/plat_sepolicy.cil"),
            str(sys_root / "system/etc/selinux/mapping/30.0.cil"),
            str(sys_root / "system/etc/selinux/mapping/30.0.compat.cil"),
            str(sys_root / "system_ext/etc/selinux/system_ext_sepolicy.cil"),
            str(sys_root / "system_ext/etc/selinux/mapping/30.0.cil"),
            str(sys_root / "system_ext/etc/selinux/mapping/30.0.compat.cil"),
            str(prod_root / "etc/selinux/product_sepolicy.cil"),
            str(prod_root / "etc/selinux/mapping/30.0.cil"),
            str(prod_root / "etc/selinux/mapping/30.0.compat.cil"),
            str(vendor_sepolicy_dir / "vendor_sepolicy.cil"),
            str(vendor_sepolicy_dir / "plat_pub_versioned.cil"),
        ]
        valid_cils = [c for c in cil_inputs if Path(c).exists()]
        cmd = [
            str(secilc_bin),
            "-m", "-M", "true", "-G", "-N", "-c", "30",
            "-o", str(precompiled_out),
            "-f", "/dev/null"
        ] + valid_cils
        res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        if res.returncode == 0 and precompiled_out.exists() and precompiled_out.stat().st_size > 0:
            logger.success(f"  [-] Precompiled SELinux policy ({precompiled_out.stat().st_size / (1024**2):.1f} MB) into vendor/etc/selinux/precompiled_sepolicy")
            for src_sha, name in [
                (sys_root / "system/etc/selinux/plat_sepolicy_and_mapping.sha256", "precompiled_sepolicy.plat_sepolicy_and_mapping.sha256"),
                (sys_root / "system_ext/etc/selinux/system_ext_sepolicy_and_mapping.sha256", "precompiled_sepolicy.system_ext_sepolicy_and_mapping.sha256"),
                (prod_root / "etc/selinux/product_sepolicy_and_mapping.sha256", "precompiled_sepolicy.product_sepolicy_and_mapping.sha256"),
            ]:
                if src_sha.exists():
                    shutil.copy2(src_sha, vendor_sepolicy_dir / name)
            v_fc = vendor_sepolicy_dir / "vendor_file_contexts"
            if v_fc.exists():
                with open(v_fc, "r", encoding="utf-8", errors="ignore") as f:
                    fc_text = f.read()
                if "precompiled_sepolicy" not in fc_text:
                    with open(v_fc, "a", encoding="utf-8") as f:
                        f.write("\n/(vendor|system/vendor)/etc/selinux/precompiled_sepolicy.* u:object_r:sepolicy_file:s0\n")
        else:
            logger.warn(f"  [!] secilc precompilation exited with code {res.returncode}: {res.stderr}")

    # =========================================================================
    # 8. Enable early ADB in vendor init.qcom.usb.rc
    # =========================================================================
    qcom_usb_rc = vendor_root / "etc/init/hw/init.qcom.usb.rc"
    if qcom_usb_rc.exists():
        patch_file_content(
            qcom_usb_rc,
            r'^on property:sys\.boot_completed=1 && property:(sys\.usb\..*)$',
            r'on property:\1'
        )
        logger.success("  [-] Enabled early USB ADB gadget in init.qcom.usb.rc prior to boot_completed")

    # =========================================================================
    # 9. Android 17 cgroups & Linux 5.4 Kernel Compatibility
    # =========================================================================
    logger.info("  [*] Configuring cgroups2 controllers for Linux 5.4 (memory + freezer)...")
    cgroups_json = sys_root / "system/etc/cgroups.json"
    if cgroups_json.exists():
        with open(cgroups_json, "r", encoding="utf-8") as f:
            cg_data = json.load(f)
        if "Cgroups2" in cg_data:
            desired = [
                {"Controller": "freezer", "Path": "."},
                {
                    "Controller": "memory",
                    "Path": ".",
                    "NeedsActivation": True,
                    "MaxActivationDepth": 3,
                    "Optional": True,
                },
            ]
            if cg_data["Cgroups2"].get("Controllers") != desired:
                cg_data["Cgroups2"]["Controllers"] = desired
                with open(cgroups_json, "w", encoding="utf-8") as f:
                    json.dump(cg_data, f, indent=2)
                    f.write("\n")
                logger.success("  [-] Restored Cgroups2.Controllers (freezer + memory, activation depth 3)")

    vendor_cgroups = vendor_root / "etc/cgroups.json"
    if vendor_cgroups.exists():
        try:
            vc_data = json.loads(vendor_cgroups.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError):
            vc_data = {"Cgroups": []}
        vc_list = vc_data.get("Cgroups", [])
        supported = [c for c in vc_list if c.get("Controller") != "schedtune"]
        if len(supported) != len(vc_list):
            if supported:
                vc_data["Cgroups"] = supported
                vendor_cgroups.write_text(json.dumps(vc_data, indent=2) + "\n", encoding="utf-8")
                logger.success("  [-] Dropped unsupported schedtune controller from /vendor/etc/cgroups.json")
            else:
                vendor_cgroups.unlink()
                logger.success("  [-] Removed /vendor/etc/cgroups.json (only declared schedtune, absent on Linux 5.4)")

    apexd_rc = sys_root / "system/etc/init/apexd.rc"
    if apexd_rc.exists():
        patch_file_content(apexd_rc, r'^(\s*reboot_on_failure\s+reboot,.*)$', r'    # \1')
        logger.success("  [-] Patched apexd.rc to remove reboot_on_failure on apexd & apexd-bootstrap")

    if main_init_rc.exists():
        with open(main_init_rc, "r", encoding="utf-8", errors="ignore") as f:
            init_text = f.read()

        stale_cgroup_mount = (
            "    # Cgroup v2 sys/app isolation directories for Android 15/16 libprocessgroup compatibility\n"
            "    mount cgroup2 none /sys/fs/cgroup\n"
        )
        if stale_cgroup_mount in init_text:
            init_text = init_text.replace(
                stale_cgroup_mount,
                "    # Cgroup v2 sys/app isolation directories (mounted by libprocessgroup SetupCgroups)\n",
                1,
            )
        cgroup_early_init = (
            "on early-init\n"
            "    # Cgroup v2 sys/app isolation directories (mounted by libprocessgroup SetupCgroups)\n"
            "    mkdir /sys/fs/cgroup/system 0775 system system\n"
            "    mkdir /sys/fs/cgroup/apps 0775 system system\n"
            "    chown system system /sys/fs/cgroup/system\n"
            "    chown system system /sys/fs/cgroup/apps\n"
            "    chmod 0775 /sys/fs/cgroup/system\n"
            "    chmod 0775 /sys/fs/cgroup/apps\n"
        )
        if "mkdir /sys/fs/cgroup/system" not in init_text:
            init_text = init_text.replace("on early-init\n", cgroup_early_init, 1)

        apexd_bootstrap_prep = (
            "    mkdir /sys/fs/cgroup/system/uid_0 0750 system system\n"
            "    chown system system /sys/fs/cgroup/system/uid_0\n"
            "    chmod 0750 /sys/fs/cgroup/system/uid_0\n"
            "    exec_start apexd-bootstrap"
        )
        if "mkdir /sys/fs/cgroup/system/uid_0" not in init_text:
            init_text = init_text.replace("    exec_start apexd-bootstrap", apexd_bootstrap_prep, 1)

        if "cgroup.subtree_control +memory" not in init_text:
            uid0_marker = "    chmod 0750 /sys/fs/cgroup/system/uid_0\n"
            subtree_writes = (
                "    write /sys/fs/cgroup/system/cgroup.subtree_control +memory\n"
                "    write /sys/fs/cgroup/apps/cgroup.subtree_control +memory\n"
            )
            if uid0_marker in init_text:
                init_text = init_text.replace(uid0_marker, uid0_marker + subtree_writes, 1)

        # Remove reboot_on_failure from boringssl self test
        init_text = re.sub(
            r'^[ \t]*reboot_on_failure[ \t]+reboot,boringssl-self-check-failed',
            r'    # reboot_on_failure reboot,boringssl-self-check-failed',
            init_text,
            flags=re.MULTILINE
        )

        # Ensure bpfloader execution in on load-bpf-programs
        init_text = re.sub(
            r'^[ \t]*#[ \t]*exec_start[ \t]+bpfloader\b',
            r'    exec_start bpfloader',
            init_text,
            flags=re.MULTILINE
        )

        if "chmod 1777 /sys/fs/bpf/net_shared" not in init_text:
            init_text = init_text.replace(
                "    exec_start bpfloader\n",
                "    exec_start bpfloader\n"
                "    setprop bpf.progs_loaded 1\n"
                "    chmod 1777 /sys/fs/bpf/net_shared\n"
                "    chmod 1777 /sys/fs/bpf/netd_shared\n"
                "    chown root system /sys/fs/bpf/netd_shared\n",
                1
            )

        if "on bpf-progs-loaded\n    setprop bpf.progs_loaded 1" not in init_text:
            init_text = init_text.replace(
                "on bpf-progs-loaded\n",
                "on bpf-progs-loaded\n    setprop bpf.progs_loaded 1\n",
                1
            )

        init_text = init_text.replace(
            "    chown system system /dev/freezer/cgroup.procs\n",
            "    chown system system /dev/freezer/cgroup.procs\n"
            "    chmod 0664 /dev/freezer/cgroup.procs\n"
            "    chmod 0775 /dev/freezer\n"
        )

        # Ensure /dev/null permissions are protected against corruption
        if "chmod 0666 /dev/null" not in init_text:
            dev_null_fix = (
                "\non early-init\n"
                "    chmod 0666 /dev/null\n"
                "    chown root root /dev/null\n"
                "\non boot\n"
                "    chmod 0666 /dev/null\n"
                "    chown root root /dev/null\n"
            )
            init_text += dev_null_fix

        # iOS Emojis dynamic bind mount
        if "persist.sys.neva.ios_emoji" not in init_text:
            emoji_rc = (
                "\non property:persist.sys.neva.ios_emoji=1\n"
                "    mount none /system/fonts/AppleColorEmoji.ttf /system/fonts/SamsungColorEmoji.ttf bind\n"
                "    mount none /system/fonts/AppleColorEmoji.ttf /system/fonts/NotoColorEmoji.ttf bind\n"
                "\non property:persist.sys.neva.ios_emoji=0\n"
                "    umount /system/fonts/SamsungColorEmoji.ttf\n"
                "    umount /system/fonts/NotoColorEmoji.ttf\n"
            )
            init_text += emoji_rc

        # Tethering BPF & dnsmasq PID permissions fix
        init_text = init_text.replace(
            '    exec - root root -- /system/bin/sh -c "chown -R root:network_stack /sys/fs/bpf/tethering; chmod 0777 /sys/fs/bpf/tethering; chmod 0660 /sys/fs/bpf/tethering/*; chmod 0770 /sys/fs/bpf/tethering/prog_*"\n',
            '    exec u:r:init:s0 root root -- /system/bin/sh -c "chown -R root:network_stack /sys/fs/bpf/tethering; chmod 0777 /sys/fs/bpf/tethering; chmod 0660 /sys/fs/bpf/tethering/*; chmod 0770 /sys/fs/bpf/tethering/prog_*"\n',
        )
        if "chown -R root:network_stack /sys/fs/bpf/tethering" not in init_text:
            tether_bpf_fix = (
                "\non property:bpf.progs_loaded=1\n"
                "    mkdir /dev/var 0777 root root\n"
                "    mkdir /dev/var/run 0777 root root\n"
                "    chmod 0777 /sys/fs/bpf/tethering\n"
                "    chown root network_stack /sys/fs/bpf/tethering\n"
                "    exec u:r:init:s0 root root -- /system/bin/sh -c \"chown -R root:network_stack /sys/fs/bpf/tethering; chmod 0777 /sys/fs/bpf/tethering; chmod 0660 /sys/fs/bpf/tethering/*; chmod 0770 /sys/fs/bpf/tethering/prog_*\"\n"
            )
            init_text += tether_bpf_fix

        with open(main_init_rc, "w", encoding="utf-8") as f:
            f.write(init_text)
        logger.success("  [-] Injected cgroup v2 directories, bpfloader bypass, safe boringssl test, and freezer permissions into init.rc")

    # =========================================================================
    # 10. Zygote Next Capability Compat Shim
    # =========================================================================
    zygote_next_rc = sys_root / "system/etc/init/zygote_next.rc"
    compat_lib_src = base_dir / "assets" / "zygote_cap_compat" / "libzygote_cap_compat.so"
    compat_lib_dst = sys_root / "system/lib64" / "libzygote_cap_compat.so"
    if zygote_next_rc.exists() and compat_lib_src.exists():
        compat_lib_dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(compat_lib_src, compat_lib_dst)
        compat_lib_dst.chmod(0o644)
        rc_text = zygote_next_rc.read_text(encoding="utf-8", errors="ignore")
        if "libzygote_cap_compat.so" not in rc_text:
            rc_text = rc_text.replace(
                "    socket zygote_next seqpacket 660 root system\n",
                "    socket zygote_next seqpacket 660 root system\n"
                "    setenv LD_PRELOAD /system/lib64/libzygote_cap_compat.so\n",
                1,
            )
            zygote_next_rc.write_text(rc_text, encoding="utf-8")
            logger.success("  [-] Installed zygote_next kernel capability compat shim")

    # =========================================================================
    # 11. Custom Emoji Font (iOS / Stock toggleable), LibrePods APK & SDHMS Warning Suppression
    # =========================================================================
    ios_font = base_dir / "assets" / "AppleColorEmoji.ttf"
    if not ios_font.exists():
        ios_font = base_dir / "assets" / "NotoColorEmoji.ttf"
    stock_font = base_dir / "assets" / "SamsungColorEmoji.ttf"

    font_dir = sys_root / "system/fonts"
    if font_dir.exists():
        try:
            # Install stock emoji font as default
            if stock_font.exists():
                dst_samsung = font_dir / "SamsungColorEmoji.ttf"
                shutil.copyfile(stock_font, dst_samsung)
                dst_samsung.chmod(0o644)
                dst_noto = font_dir / "NotoColorEmoji.ttf"
                shutil.copyfile(stock_font, dst_noto)
                dst_noto.chmod(0o644)
            # Install iOS emoji font as AppleColorEmoji.ttf for toggleable bind mount
            if ios_font.exists():
                dst_apple = font_dir / "AppleColorEmoji.ttf"
                shutil.copyfile(ios_font, dst_apple)
                dst_apple.chmod(0o644)
            logger.success("  [-] Emoji fonts installed (Stock default + AppleColorEmoji.ttf toggleable)")
        except Exception as e:
            logger.warn(f"  [!] Emoji font installation failed: {e}")

    whitelist_xml = sys_root / "system/etc/sysconfig/hiddenapi-package-whitelist.xml"
    if whitelist_xml.exists():
        try:
            with open(whitelist_xml, "r", encoding="utf-8") as f:
                whitelist_content = f.read()
            if 'me.kavishdevar.librepods' not in whitelist_content:
                whitelist_content = whitelist_content.replace(
                    '</config>',
                    '  <hidden-api-whitelisted-app package="me.kavishdevar.librepods" />\n</config>'
                )
                with open(whitelist_xml, "w", encoding="utf-8") as f:
                    f.write(whitelist_content)
                logger.success('  [-] Added librepods to hidden API whitelist for Bluetooth metadata access')
        except Exception as e:
            logger.warn(f"Failed to patch hidden API whitelist: {e}")

    sdhms_apk = sys_root / "system/priv-app/SamsungDeviceHealthManagerService/SamsungDeviceHealthManagerService.apk"
    if sdhms_apk.exists():
        try:
            with open(sdhms_apk, "rb") as f:
                apk_bytes = f.read()
            zin = zipfile.ZipFile(io.BytesIO(apk_bytes))
            dex_bytes = bytearray(zin.read("classes.dex"))
            code_off = 0x12cf88 + 16
            if code_off + 2 <= len(dex_bytes) and dex_bytes[code_off:code_off+2] == b"\x38\x01":
                dex_bytes[code_off] = 0x0e      # return-void
                dex_bytes[code_off + 1] = 0x00
                sig = hashlib.sha1(dex_bytes[32:]).digest()
                dex_bytes[12:32] = sig
                chk = zlib.adler32(dex_bytes[12:]) & 0xffffffff
                dex_bytes[8:12] = struct.pack("<I", chk)

                out_buf = io.BytesIO()
                with zipfile.ZipFile(out_buf, "w", compression=zipfile.ZIP_DEFLATED) as zout:
                    for item in zin.infolist():
                        if item.filename == "classes.dex":
                            zout.writestr(item, dex_bytes)
                        else:
                            zout.writestr(item, zin.read(item.filename))
                with open(sdhms_apk, "wb") as f:
                    f.write(out_buf.getvalue())
                logger.success("  [-] Patched SamsungDeviceHealthManagerService.apk: Suppressed SSRM debug dialog popup")
        except Exception as e:
            logger.warn(f"Failed to patch SDHMS apk: {e}")

    librepods_apk_src = base_dir / "librepods" / "LibrePods-FOSS-v1.0.4-100040301-release.apk"
    if not librepods_apk_src.exists():
        librepods_apk_src = base_dir / "input" / "LibrePods-FOSS-v1.0.4-100040301-release.apk"
    if not librepods_apk_src.exists():
        librepods_apk_src = base_dir / ".." / "librepods" / "LibrePods-FOSS-v1.0.4-100040301-release.apk"
    if librepods_apk_src.exists():
        for dest_priv in [sys_root / "system/priv-app", prod_root / "priv-app"]:
            if dest_priv.exists():
                librepods_dir = dest_priv / "LibrePods"
                librepods_dir.mkdir(parents=True, exist_ok=True)
                librepods_apk_dst = librepods_dir / "LibrePods.apk"
                shutil.copyfile(librepods_apk_src, librepods_apk_dst)
                librepods_apk_dst.chmod(0o644)

        perm_content = '''<?xml version="1.0" encoding="utf-8"?>
<!-- LibrePods privileged permissions -->
<permissions>
    <privapp-permissions package="me.kavishdevar.librepods">
        <permission name="android.permission.BLUETOOTH_PRIVILEGED" />
        <permission name="android.permission.MODIFY_PHONE_STATE" />
        <permission name="android.permission.LOCAL_MAC_ADDRESS" />
        <permission name="android.permission.INTERACT_ACROSS_USERS" />
    </privapp-permissions>
</permissions>
'''
        for pdir in [sys_root / "system/etc/permissions", prod_root / "etc/permissions"]:
            if pdir.exists():
                pfile = pdir / "privapp-permissions-librepods.xml"
                pfile.write_text(perm_content, encoding="utf-8")
                pfile.chmod(0o644)

        # Allow LibrePods in Samsung PackageManager preload allowlist (PMRune.PM_ALLOWED_SYSTEM_PRELOAD_APPS)
        for sdir in [sys_root / "system/etc/sysconfig", prod_root / "etc/sysconfig"]:
            if sdir.exists():
                preload_xml = sdir / "allowed-system-preload-apps.xml"
                if preload_xml.exists():
                    ptext = preload_xml.read_text(encoding="utf-8", errors="ignore")
                    if 'package="me.kavishdevar.librepods"' not in ptext:
                        ptext = ptext.replace("</config>", "    <allowed-system-preload package=\"me.kavishdevar.librepods\"/>\n</config>")
                        preload_xml.write_text(ptext, encoding="utf-8")
                standalone_preload = sdir / "allowed-system-preload-librepods.xml"
                standalone_preload.write_text(
                    '<?xml version="1.0" encoding="utf-8"?>\n'
                    '<config>\n'
                    '    <allowed-system-preload package="me.kavishdevar.librepods" />\n'
                    '</config>\n',
                    encoding="utf-8"
                )
                standalone_preload.chmod(0o644)

        logger.success("  [-] Bundled LibrePods APK, permissions & allowed-system-preload entries")

    # =========================================================================
    # 11b. Install One UI 9 Core Utilities & Theme Assets (from donor preload)
    # =========================================================================
    donor_preload = Path(context.get("work_dir", base_dir / "work")) / "donor_preload"

    PRELOAD_TARGETS = [
        ("apps/ClockPackage", "ClockPackage", "com.sec.android.app.clockpackage", False),
        ("apps/SecCalculator_R", "SecCalculator_R", "com.sec.android.app.popupcalculator", False),
        ("apps/SamsungCalendar", "SamsungCalendar", "com.samsung.android.calendar", False),
        ("apps/VoiceNote_5.0", "VoiceNote_5.0", "com.sec.android.app.voicenote", False),
        ("apps/SmartReminder", "SmartReminder", "com.samsung.android.app.reminder", False),
        ("theme/COS_Q5_Thom_Browne_Edition_Theme", "COS_Q5_Thom_Browne_Edition_Theme", "com.samsung.ThomBrowne4thEdition_Fold", True),
        ("theme/thom_browne_1.1_33_20210707.133-release", "thom_browne_1.1_33_20210707.133-release", "com.blackandwhite.thombrowne", True),
        ("theme/ArialNarrowProRegular", "ArialNarrowProRegular", "com.monotype.android.font.ArialNarrowProRegular", True),
    ]

    installed_packages = []
    for rel_src, app_folder, pkg_name, is_theme in PRELOAD_TARGETS:
        apk_src = donor_preload / rel_src / f"{app_folder}.apk"
        if not apk_src.exists():
            continue

        target_dir = sys_root / "system" / "app" / app_folder
        target_dir.mkdir(parents=True, exist_ok=True)
        target_apk = target_dir / f"{app_folder}.apk"
        shutil.copy2(apk_src, target_apk)
        target_apk.chmod(0o644)

        # Extract native arm64 libraries if bundled in APK
        try:
            with zipfile.ZipFile(target_apk, "r") as z_apk:
                for z_info in z_apk.infolist():
                    if z_info.filename.startswith("lib/arm64-v8a/") and z_info.filename.endswith(".so"):
                        so_name = Path(z_info.filename).name
                        lib_dir = target_dir / "lib" / "arm64"
                        lib_dir.mkdir(parents=True, exist_ok=True)
                        dst_so = lib_dir / so_name
                        dst_so.write_bytes(z_apk.read(z_info))
                        dst_so.chmod(0o644)
        except Exception as e:
            logger.warn(f"Failed to check native libs for {app_folder}: {e}")

        installed_packages.append(pkg_name)
        category_label = "theme" if is_theme else "core utility"
        logger.success(f"  [-] Installed {category_label} app: {app_folder} -> /system/app/{app_folder}")

    # Register allowed-system-preload XML entries
    if installed_packages:
        for sdir in [sys_root / "system/etc/sysconfig", prod_root / "etc/sysconfig"]:
            if not sdir.exists():
                continue
            preload_xml = sdir / "allowed-system-preload-apps.xml"
            if preload_xml.exists():
                ptext = preload_xml.read_text(encoding="utf-8", errors="ignore")
                for pkg in installed_packages:
                    if f'package="{pkg}"' not in ptext:
                        ptext = ptext.replace("</config>", f'    <allowed-system-preload package="{pkg}"/>\n</config>')
                preload_xml.write_text(ptext, encoding="utf-8")

            # Clean up old single-app XML if present
            (sdir / "allowed-system-preload-clockpackage.xml").unlink(missing_ok=True)

            standalone_xml = sdir / "allowed-system-preload-neva.xml"
            xml_lines = ['<?xml version="1.0" encoding="utf-8"?>\n<config>\n']
            for pkg in installed_packages:
                xml_lines.append(f'    <allowed-system-preload package="{pkg}" />\n')
            xml_lines.append('</config>\n')
            standalone_xml.write_text("".join(xml_lines), encoding="utf-8")
            standalone_xml.chmod(0o644)

    # Install Thom Browne wallpapers to /system/etc/common/wallpaper
    wp_src_dir = donor_preload / "theme" / "wallpaper"
    if wp_src_dir.exists():
        wp_dst_dir = sys_root / "system" / "etc" / "common" / "wallpaper"
        wp_dst_dir.mkdir(parents=True, exist_ok=True)
        for root, dirs, files in os.walk(wp_src_dir):
            rel = Path(root).relative_to(wp_src_dir)
            target_sub = wp_dst_dir / rel
            target_sub.mkdir(parents=True, exist_ok=True)
            for f in files:
                sf = Path(root) / f
                df = target_sub / f
                shutil.copy2(sf, df)
                df.chmod(0o644)
        logger.success("  [-] Installed Thom Browne Edition wallpapers to /system/etc/common/wallpaper")

    # =========================================================================
    # 12. Floating Feature & CSC Feature Injection
    # =========================================================================
    logger.info("  [*] Injecting One UI floating and CSC features...")
    xml_files = list(fs_dir.glob("**/floating_feature.xml")) + list(fs_dir.glob("**/cscfeature.xml"))
    for xml in xml_files:
        for k, v in config.get("floating_features", {}).items():
            inject_xml_feature(xml, k, v)

    # =========================================================================
    # 13. macOS Artifact Sanitization
    # =========================================================================
    logger.info("  [*] Sanitizing macOS metadata files (.DS_Store, ._*)...")
    for pattern in ["**/.DS_Store", "**/._*"]:
        for p in fs_dir.glob(pattern):
            try:
                p.unlink()
            except Exception:
                pass

    logger.success("Core boot and kernel adaptation patches applied successfully.")
    return True
