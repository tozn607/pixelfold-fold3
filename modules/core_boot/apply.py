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
import sys
import tempfile
import zipfile
import zlib
from pathlib import Path
from engine.fs_utils import patch_file_content


def _find_llvm_tool(name):
    found = shutil.which(name) or shutil.which(name.replace("llvm-", ""))
    if found:
        return found
    for prefix in ("/opt/homebrew/opt/llvm/bin", "/usr/local/opt/llvm/bin"):
        cand = Path(prefix) / name
        if cand.exists():
            return str(cand)
    return None


def _get_elf_symbols(elf_path):
    """Return mapping of symbol name (both full and unversioned) -> VMA using llvm-nm."""
    nm_bin = _find_llvm_tool("llvm-nm")
    if not nm_bin:
        return {}
    out = subprocess.check_output([nm_bin, "-D", "--defined-only", str(elf_path)], text=True)
    syms = {}
    for line in out.splitlines():
        parts = line.split()
        if len(parts) >= 3:
            try:
                vma = int(parts[0], 16)
            except ValueError:
                continue
            name = parts[2]
            syms[name] = vma
            base = name.split("@")[0]
            syms.setdefault(base, vma)
    return syms


def _get_plt_entry_vma(elf_path, symbol_substr):
    """Return VMA of the first PLT stub whose label contains symbol_substr."""
    objdump_bin = _find_llvm_tool("llvm-objdump")
    if not objdump_bin:
        return None
    out = subprocess.check_output([objdump_bin, "-d", "-j", ".plt", str(elf_path)], text=True)
    pat = re.compile(r"^([0-9a-fA-F]+)\s+<([^>]+)>:")
    for line in out.splitlines():
        m = pat.match(line.strip())
        if m and symbol_substr in m.group(2):
            return int(m.group(1), 16)
    return None


def _get_func_span(elf_path, func_name):
    """Return (start_vma, end_vma) of func_name inside .text using llvm-nm -n."""
    nm_bin = _find_llvm_tool("llvm-nm")
    if not nm_bin:
        return None, None
    out = subprocess.check_output([nm_bin, "-D", "-n", "--defined-only", str(elf_path)], text=True)
    parsed = []
    for line in out.splitlines():
        parts = line.split()
        if len(parts) >= 3:
            try:
                parsed.append((int(parts[0], 16), parts[2].split("@")[0]))
            except ValueError:
                continue
    for idx, (vma, name) in enumerate(parsed):
        if name == func_name or name.startswith(func_name):
            end_vma = parsed[idx + 1][0] if idx + 1 < len(parsed) else vma + 0x1000
            return vma, max(end_vma, vma + 0x300)
    return None, None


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
NOP_ARM64 = struct.pack("<I", 0xD503201F)
RET_ARM64 = 0xD65F03C0


def patch_bpfloader_stubs(bpfloader_path, logger):
    """Rewrite the fake loader's shared BPF stub template and A17 map defs."""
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

    # Android 17 netd.o changed ingress_discard_map value_size from 8 to 4 bytes
    if (
        len(data) > 0x210
        and data[0xA7C:0xA7C + 52] == b"/sys/fs/bpf/netd_shared/map_netd_ingress_discard_map"
        and struct.unpack_from("<4I", data, 0x200) == (1, 16, 8, 100)
    ):
        struct.pack_into("<I", data, 0x208, 4)
        logger.success("  [-] Patched bpfloader map_netd_ingress_discard_map value_size 8 -> 4 (A17)")

    # Android 17 BpfNetMaps (isAtLeastC) requires map_netd_loopback_permission_enabled_map
    # Repurpose the unused Samsung map_tosMarker_tos_policy_mobile_map slot at 0x14410 / 0x14788
    old_slot = b"/sys/fs/bpf/netd_shared/map_tosMarker_tos_policy_mobile_map\x00"
    new_slot = b"/sys/fs/bpf/netd_shared/map_netd_loopback_permission_enabled_map\x00"
    if (
        len(data) >= 0x147D4
        and data[0x14788:0x14788 + len(old_slot)] == old_slot
        and struct.unpack_from("<5I", data, 0x14410)
        == (0x10001BCA, 0x52800020, 0x52800081, 0x52800082, 0x52808003)
    ):
        struct.pack_into("<5I", data, 0x14410, 0x10001BCA, 0x52800040, 0x52800081, 0x52800022, 0x52800023)
        data[0x14788:0x147D4] = new_slot.ljust(0x147D4 - 0x14788, b"\x00")
        logger.success("  [-] Patched bpfloader to create map_netd_loopback_permission_enabled_map (A17)")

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


def patch_init_selinux_permissive(init_path, logger):
    """Patch /system/bin/init SELinux IsEnforcing check to return permissive (0)."""
    init_path = Path(init_path)
    if not init_path.exists():
        return False
    orig = bytes.fromhex("1f0400710001005420008052")
    patched = bytes.fromhex("1f0400710001005400008052")
    data = bytearray(init_path.read_bytes())
    cnt = data.count(orig)
    if cnt >= 1:
        off = data.find(orig)
        data[off:off + len(orig)] = patched
        init_path.write_bytes(data)
        logger.success(f"  [-] Patched /system/bin/init SELinux enforcing check at {hex(off)} (count={cnt})")
        return True
    if patched in data:
        logger.info("  [-] /system/bin/init SELinux check already patched")
        return True
    logger.warn("  [!] Could not locate IsEnforcing pattern in /system/bin/init")
    return False


def patch_bionic_libc_54_compat(libc_path, logger):
    """Dynamically patch Bionic prctl(PR_SET_VMA) and close_range() in libc.so for Linux 5.4."""
    libc_path = Path(libc_path)
    if not libc_path.exists():
        return False
    data = bytearray(libc_path.read_bytes())
    syms = _get_elf_symbols(libc_path)
    changed = False

    # 1. Patch prctl@@LIBC to short-circuit PR_SET_VMA (0x53564d41) -> return 0
    vma_prctl = syms.get("prctl")
    if vma_prctl:
        off = elf_vma_to_offset(data, vma_prctl)
        if off is not None and off + 48 <= len(data):
            insns = struct.unpack_from("<12I", data, off)
            # Expected unpatched: bti c; mov x8, #0xa7; svc #0; cmn x0, #0xfff; b.hs err; ret; 6+ nops
            if insns[:4] == (0xD503245F, 0xD28014E8, 0xD4000001, 0xB13FFC1F) and insns[5] == RET_ARM64 and all(x == 0xD503201F for x in insns[6:12]):
                bhs = insns[4]
                imm19 = (bhs >> 5) & 0x7FFFF
                if imm19 & 0x40000:
                    imm19 -= 0x80000
                new_bhs = 0x54000000 | (((imm19 - 4) & 0x7FFFF) << 5) | (bhs & 0x1F)
                new_insns = (
                    0xD503245F,  # bti c
                    0x5289A829,  # mov w9, #0x4d41
                    0x72AA6AC9,  # movk w9, #0x5356, lsl #16
                    0x6B09001F,  # cmp w0, w9
                    0x540000C0,  # b.eq +24 (to off + 0x28)
                    0xD28014E8,  # mov x8, #0xa7
                    0xD4000001,  # svc #0
                    0xB13FFC1F,  # cmn x0, #0xfff
                    new_bhs,     # b.hs __set_errno_internal
                    RET_ARM64,   # ret
                    0xD2800000,  # mov x0, #0
                    RET_ARM64,   # ret
                )
                struct.pack_into("<12I", data, off, *new_insns)
                changed = True
                logger.success(f"  [-] Patched {libc_path.name} prctl(PR_SET_VMA) -> 0 at {hex(off)}")

    # 2. Patch close_range@@LIBC_U (Linux 5.9+ syscall 436) -> return 0
    vma_cr = syms.get("close_range")
    if vma_cr:
        off_cr = elf_vma_to_offset(data, vma_cr)
        if off_cr is not None and off_cr + 12 <= len(data):
            insns_cr = struct.unpack_from("<3I", data, off_cr)
            if insns_cr == (0xD503245F, 0xD2803688, 0xD4000001):
                struct.pack_into("<3I", data, off_cr, 0xD503245F, 0xD2800000, RET_ARM64)
                changed = True
                logger.success(f"  [-] Patched {libc_path.name} close_range -> 0 at {hex(off_cr)}")

    if changed:
        libc_path.write_bytes(data)
    return changed


def patch_netd_54_compat(netd_path, logger):
    """Dynamically stub libnetd_updatable_init@plt and strip 0x100 posix_spawn flag in netd."""
    netd_path = Path(netd_path)
    if not netd_path.exists():
        return False
    data = bytearray(netd_path.read_bytes())
    changed = False

    plt_vma = _get_plt_entry_vma(netd_path, "libnetd_updatable_init")
    if plt_vma:
        off = elf_vma_to_offset(data, plt_vma)
        if off is not None and off + 16 <= len(data):
            struct.pack_into("<4I", data, off, 0x52800000, RET_ARM64, 0xD503201F, 0xD503201F)
            changed = True
            logger.success(f"  [-] Stubbed netd libnetd_updatable_init@plt -> 0 at {hex(off)}")

    spawn_orig = bytes.fromhex("01288052")
    spawn_patch = bytes.fromhex("01088052")
    idx = 0
    spawn_cnt = 0
    while True:
        pos = data.find(spawn_orig, idx)
        if pos == -1:
            break
        nxt = struct.unpack_from("<I", data, pos + 4)[0] if pos + 8 <= len(data) else 0
        if (nxt >> 26) == 0x25:  # bl posix_spawnattr_setflags@plt
            data[pos:pos + 4] = spawn_patch
            spawn_cnt += 1
            changed = True
        idx = pos + 4
    if spawn_cnt:
        logger.success(f"  [-] Patched netd posix_spawnattr_setflags (0x140 -> 0x40, {spawn_cnt} site)")

    if changed:
        netd_path.write_bytes(data)
    return changed


def patch_libbinder_54_compat(libbinder_path, logger):
    """Return OK (0) instead of INVALID_OPERATION (-38) for binder freeze notifications on Linux 5.4."""
    path = Path(libbinder_path)
    if not path.exists():
        return False
    data = bytearray(path.read_bytes())
    changed = False

    # 1. IPCThreadState::requestFreezeNotification fallback: mov w0, #-38; b ...; mov w0, #2
    req_orig = bytes.fromhex("a0048012f4ffff1740008052")
    req_new = bytes.fromhex("00008052f4ffff1740008052")
    if data.count(req_orig) == 1:
        off = data.find(req_orig)
        data[off:off + len(req_orig)] = req_new
        changed = True
        logger.success(f"  [-] Patched {path.name} requestFreezeNotification(-38 -> 0) at {hex(off)}")

    # 2. IPCThreadState::clearFreezeNotification fallback: mov w0, #-38; ldr x8, [x21, #0x28]; ldur x9, [x29, #-8]
    clr_orig = bytes.fromhex("a0048012a81640f9a9835ff8")
    clr_new = bytes.fromhex("00008052a81640f9a9835ff8")
    if data.count(clr_orig) == 1:
        off = data.find(clr_orig)
        data[off:off + len(clr_orig)] = clr_new
        changed = True
        logger.success(f"  [-] Patched {path.name} clearFreezeNotification(-38 -> 0) at {hex(off)}")

    if changed:
        path.write_bytes(data)
    return changed


def build_ringbuf_shim_lib(capex, bin_dir, logger):
    """Extract libservice-connectivity.so from tethering APEX and dynamically patch for Linux 5.4."""
    sevenzip_bin = shutil.which("7z") or shutil.which("7zz") or shutil.which("7za")
    lib = None
    tmpdir = Path(tempfile.mkdtemp(prefix="neva_ringbuf_"))
    try:
        if capex and Path(capex).exists() and sevenzip_bin:
            with zipfile.ZipFile(capex) as z:
                names = set(z.namelist())
                if "original_apex" in names:
                    inner_path = tmpdir / "original.apex"
                    inner_path.write_bytes(z.read("original_apex"))
                    with zipfile.ZipFile(inner_path) as z2:
                        payload = z2.read("apex_payload.img")
                else:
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

        if lib is None:
            fallback = Path(bin_dir) / "tethering_libs" / "libservice-connectivity.so"
            if fallback.exists():
                lib = fallback.read_bytes()
        if lib is None:
            logger.warn("  [!] Ringbuf shim: libservice-connectivity.so unavailable; skipping")
            return None

        work_so = tmpdir / "libservice-connectivity.so"
        work_so.write_bytes(lib)
        syms = _get_elf_symbols(work_so)
        patched = bytearray(lib)
        patches_applied = 0

        # 1. Replace getRingbufFd fcntl(F_DUPFD_CLOEXEC) sequence with inline eventfd2(0, EFD_CLOEXEC)
        get_fd_sig = bytes.fromhex("001840b9c1808052e2031f2a")
        fd_pos = patched.find(get_fd_sig)
        if fd_pos >= 4 and fd_pos + 16 <= len(patched):
            prev_i = struct.unpack_from("<I", patched, fd_pos - 4)[0]
            next_i = struct.unpack_from("<I", patched, fd_pos + 12)[0]
            if (prev_i >> 26) == 0x25 and (next_i >> 26) == 0x25:
                struct.pack_into("<5I", patched, fd_pos - 4,
                                 0x52800000, 0x52A00101, 0xD2800268, 0xD4000001, 0xD503201F)
                patches_applied += 1
                logger.success(f"  [-] Ringbuf shim: patched getRingbufFd -> eventfd2 at {hex(fd_pos - 4)}")

        # 2. Stub LoopbackEventHandler::Start() -> return 1 (true)
        vma_loop_start = syms.get("_ZN7android3net12eventpolling20LoopbackEventHandler5StartEv")
        if vma_loop_start:
            off_ls = elf_vma_to_offset(patched, vma_loop_start)
            if off_ls is not None and off_ls + 8 <= len(patched):
                struct.pack_into("<2I", patched, off_ls, 0x52800020, RET_ARM64)
                patches_applied += 1
                logger.success(f"  [-] Ringbuf shim: stubbed LoopbackEventHandler::Start() at {hex(off_ls)}")

        # 3. Disable abort() cbnz w8 branches in GetPoller() and GetRingbuf()
        for sym_name in (
            "_ZN7android3net12eventpolling20LoopbackEventHandler9GetPollerEv",
            "_ZN7android3net12eventpolling20LocalNetEventHandler10GetRingbufEv",
        ):
            svma, evma = _get_func_span(work_so, sym_name)
            if svma is None:
                continue
            soff = elf_vma_to_offset(patched, svma)
            if soff is None:
                continue
            scan_end = min(soff + max(evma - svma, 0x200), len(patched) - 12)
            for cur in range(soff, scan_end, 4):
                w0, w1, w2 = struct.unpack_from("<3I", patched, cur)
                if (w0 >> 26) == 0x25 and (w1 & 0xFFE0001F) in (0xB9400008, 0xB8400008) and (w2 & 0xFF00001F) == 0x35000008:
                    patched[cur + 8:cur + 12] = NOP_ARM64
                    patches_applied += 1
                    logger.success(f"  [-] Ringbuf shim: nop'd ringbuf abort branch in {sym_name.split('20')[-1]} at {hex(cur + 8)}")
                    break

        # 4. ClatCoordinator: strip 0x100 from posix_spawnattr_setflags (0x140 -> 0x40) & nop mode check abort
        spawn_pos = patched.find(bytes.fromhex("01288052"))
        if spawn_pos != -1 and spawn_pos + 8 <= len(patched):
            nxt = struct.unpack_from("<I", patched, spawn_pos + 4)[0]
            if (nxt >> 26) == 0x25:
                patched[spawn_pos:spawn_pos + 4] = bytes.fromhex("01088052")
                patches_applied += 1
                logger.success(f"  [-] Ringbuf shim: patched ClatCoordinator posix_spawn flags at {hex(spawn_pos)}")

        clat_vma, clat_end = _get_func_span(work_so, "_ZN7android56register_com_android_server_connectivity_ClatCoordinatorEP7_JNIEnv")
        if clat_vma is not None:
            coff = elf_vma_to_offset(patched, clat_vma)
            if coff is not None:
                scan_end = min(coff + 0x400, len(patched) - 8)
                for cur in range(coff, scan_end, 4):
                    w0, w1 = struct.unpack_from("<2I", patched, cur)
                    if w0 == 0x7100051F and (w1 & 0xFF00001F) == 0x54000000:  # cmp w8, #1; b.eq ...
                        patched[cur + 4:cur + 8] = NOP_ARM64
                        patches_applied += 1
                        logger.success(f"  [-] Ringbuf shim: nop'd ClatCoordinator mode check at {hex(cur + 4)}")
                        break

        if patches_applied == 0:
            logger.warn("  [!] Ringbuf shim: no dynamic patch sites matched; skipping")
            return None
        return bytes(patched)
    except Exception as e:
        logger.warn(f"  [!] Could not build dynamic ringbuf shim: {e}")
        return None
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


def _find_java_for_signapk():
    """Return a Java executable capable of running bin/signapk.jar, or None."""
    candidates = []
    if os.environ.get("JAVA_HOME"):
        candidates.append(str(Path(os.environ["JAVA_HOME"]) / "bin" / "java"))
    candidates.extend([
        "/opt/homebrew/opt/openjdk/bin/java",
        "/usr/local/opt/openjdk/bin/java",
    ])
    candidates.extend(sorted(glob.glob("/opt/homebrew/Cellar/openjdk/*/libexec/openjdk.jdk/Contents/Home/bin/java"), reverse=True))
    candidates.append(shutil.which("java"))
    for cand in candidates:
        if cand and Path(cand).exists():
            return str(cand)
    return None


def _pack_apex_zip(zip_dir, out_zip):
    """Pack an APEX directory with 4KB-aligned ZIP_STORED payload/pubkey entries."""
    stored_names = {"apex_payload.img", "apex_pubkey", "assets/NOTICE.html.gz", "resources.arsc"}
    priority = ["apex_payload.img", "apex_pubkey", "assets/NOTICE.html.gz", "resources.arsc"]
    all_files = sorted(
        str(p.relative_to(zip_dir)).replace(os.sep, "/")
        for p in zip_dir.rglob("*")
        if p.is_file() and not p.relative_to(zip_dir).parts[0] == "META-INF"
    )
    ordered = [n for n in priority if n in all_files] + [n for n in all_files if n not in priority]
    with zipfile.ZipFile(out_zip, "w") as zout:
        for rel in ordered:
            data = (zip_dir / rel).read_bytes()
            zi = zipfile.ZipInfo(rel)
            if rel in stored_names:
                zi.compress_type = zipfile.ZIP_STORED
                cur_off = zout.fp.tell()
                base = cur_off + 30 + len(rel.encode("utf-8"))
                pad = (4096 - (base % 4096)) % 4096
                zi.extra = b"\x00" * pad
                zout.writestr(zi, data, compress_type=zipfile.ZIP_STORED)
            else:
                zi.compress_type = zipfile.ZIP_DEFLATED
                zout.writestr(zi, data, compress_type=zipfile.ZIP_DEFLATED)


def _sanitize_erofs_configs_for_ext4(raw_fs_cfg, raw_fc, fs_cfg_out, fc_out):
    """Strip extract.erofs apex_payload/ prefixes for e2fsdroid root mount '/'."""
    clean_fs = []
    for line in raw_fs_cfg.splitlines():
        if not line.strip() or line.startswith("apex_payload/ "):
            continue
        clean_fs.append(line[len("apex_payload/"):] if line.startswith("apex_payload/") else line)
    fs_cfg_out.write_text("\n".join(clean_fs) + "\n", encoding="utf-8")

    clean_fc = []
    for line in raw_fc.splitlines():
        if not line.strip() or line.startswith("/apex_payload ") or line.startswith("/apex_payload/ "):
            continue
        clean_fc.append(line[len("/apex_payload"):] if line.startswith("/apex_payload/") else line)
    fc_out.write_text("\n".join(clean_fc) + "\n", encoding="utf-8")


def _repack_erofs_apex_to_ext4(apex_path, bin_dir, base_dir, logger):
    """Convert an EROFS apex_payload.img inside an .apex package into AVB-signed ext4."""
    with zipfile.ZipFile(apex_path, "r") as zin:
        if "apex_payload.img" not in zin.namelist():
            return False
        with zin.open("apex_payload.img") as pf:
            hdr = pf.read(2048)
    if len(hdr) < 0x404 or struct.unpack_from("<I", hdr, 0x400)[0] != 0xE0F5E1E2:
        return False

    avbtool = bin_dir / "avbtool"
    avb_key = base_dir / "security/avb/testkey_rsa4096.pem"
    alg = "SHA256_RSA4096"
    if not avb_key.exists():
        avb_key = base_dir / "security/avb/testkey_rsa2048.pem"
        alg = "SHA256_RSA2048"

    with tempfile.TemporaryDirectory() as td_str:
        td = Path(td_str)
        zip_dir = td / "zip"
        with zipfile.ZipFile(apex_path, "r") as zin:
            zin.extractall(zip_dir)

        orig_payload = zip_dir / "apex_payload.img"
        info_out = subprocess.check_output(
            [sys.executable, str(avbtool), "info_image", "--image", str(orig_payload)],
            text=True,
        )
        m_key = re.search(r"Prop:\s+apex\.key\s+->\s+'([^']+)'", info_out)
        m_salt = re.search(r"Salt:\s+([0-9a-fA-F]+)", info_out)
        apex_key = m_key.group(1) if m_key else apex_path.stem

        erofs_out = td / "erofs"
        subprocess.run(
            [str(bin_dir / "extract.erofs"), "-i", str(orig_payload), "-x", "-o", str(erofs_out)],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        payload_fs = erofs_out / "apex_payload"
        fs_cfg = td / "fs_config"
        fc_file = td / "file_contexts"
        _sanitize_erofs_configs_for_ext4(
            (erofs_out / "config/apex_payload_fs_config").read_text(encoding="utf-8", errors="ignore"),
            (erofs_out / "config/apex_payload_file_contexts").read_text(encoding="utf-8", errors="ignore"),
            fs_cfg,
            fc_file,
        )

        entries = list(payload_fs.rglob("*"))
        total_bytes = sum(
            ((f.stat().st_size + 4095) // 4096) * 4096
            for f in entries
            if f.is_file() and not f.is_symlink()
        )
        inodes = max(256, len(entries) + 128)
        slack = max(8 * 1024 * 1024, total_bytes // 16)
        fs_size = ((total_bytes + slack + 4095) // 4096) * 4096

        new_payload = td / "apex_payload.img"
        subprocess.run(
            [
                str(bin_dir / "mke2fs"),
                "-O", "^has_journal",
                "-N", str(inodes),
                "-L", "apex_payload",
                "-b", "4096",
                "-M", "/",
                "-m", "0",
                "-t", "ext4",
                str(new_payload),
                str(fs_size // 4096),
            ],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        subprocess.run(
            [
                str(bin_dir / "e2fsdroid"),
                "-e",
                "-f", str(payload_fs),
                "-C", str(fs_cfg),
                "-S", str(fc_file),
                "-a", "/",
                str(new_payload),
            ],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )

        part_size = fs_size + max(4 * 1024 * 1024, ((fs_size // 64 + 4095) // 4096) * 4096)
        avb_cmd = [
            sys.executable, str(avbtool), "add_hashtree_footer",
            "--image", str(new_payload),
            "--partition_size", str(part_size),
            "--partition_name", "",
            "--key", str(avb_key),
            "--algorithm", alg,
            "--hash_algorithm", "sha256",
            "--prop", f"apex.key:{apex_key}",
            "--do_not_generate_fec",
        ]
        if m_salt:
            avb_cmd.extend(["--salt", m_salt.group(1)])
        subprocess.run(avb_cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        subprocess.run(
            [sys.executable, str(avbtool), "verify_image", "--image", str(new_payload), "--key", str(avb_key)],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        subprocess.run(
            [
                sys.executable, str(avbtool), "extract_public_key",
                "--key", str(avb_key),
                "--output", str(zip_dir / "apex_pubkey"),
            ],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        new_payload.replace(orig_payload)

        unaligned = td / "unaligned.apex"
        repacked = td / "repacked.apex"
        _pack_apex_zip(zip_dir, unaligned)

        java_bin = _find_java_for_signapk()
        signapk_jar = bin_dir / "signapk.jar"
        cert_pem = base_dir / "security/aosp_testkey.x509.pem"
        key_pk8 = base_dir / "security/aosp_testkey.pk8"
        if java_bin and signapk_jar.exists() and cert_pem.exists() and key_pk8.exists():
            subprocess.run(
                [
                    java_bin, "-jar", str(signapk_jar),
                    "-a", "4096",
                    str(cert_pem), str(key_pk8),
                    str(unaligned), str(repacked),
                ],
                check=True,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        else:
            repacked = unaligned

        with zipfile.ZipFile(repacked, "r") as zcheck:
            pinfo = zcheck.getinfo("apex_payload.img")
            data_off = pinfo.header_offset + 30 + len(pinfo.filename.encode("utf-8")) + len(pinfo.extra)
            if pinfo.compress_type != zipfile.ZIP_STORED or data_off % 4096 != 0:
                raise RuntimeError(
                    f"APEX alignment check failed for {apex_path.name}: "
                    f"compress={pinfo.compress_type}, offset={data_off}"
                )
            with zcheck.open("apex_payload.img") as pf:
                ext4_hdr = pf.read(2048)
            if struct.unpack_from("<H", ext4_hdr, 0x438)[0] != 0xEF53:
                raise RuntimeError(f"APEX ext4 magic check failed for {apex_path.name}")

        shutil.copy2(repacked, apex_path)
        logger.success(
            f"  [-] Converted EROFS APEX to AVB-signed ext4 ({alg}): {apex_path.name}"
        )
        return True


def _install_fallback_icu_libs(sys_root, bin_dir, logger):
    """Extract ICU libraries from com.android.i18n.apex into /system/lib64 (and /system/lib) as linker fallback."""
    i18n_apex = sys_root / "system/apex/com.android.i18n.apex"
    imgkit_bin = bin_dir / "imgkit"
    if not i18n_apex.exists() or not imgkit_bin.exists():
        return
    icu_names = ("libandroidicu.so", "libicui18n.so", "libicuuc.so")
    with tempfile.TemporaryDirectory() as td_str:
        td = Path(td_str)
        payload = td / "apex_payload.img"
        with zipfile.ZipFile(i18n_apex, "r") as z:
            if "apex_payload.img" not in z.namelist():
                return
            payload.write_bytes(z.read("apex_payload.img"))
        unpacked = td / "unpacked"
        subprocess.run(
            [str(imgkit_bin), "unpack", "-i", str(payload), "-o", str(unpacked), "-l", "0"],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        root_dir = unpacked / "apex_payload"
        if not root_dir.exists():
            root_dir = unpacked
        copied = []
        for lib_arch in ("lib64", "lib"):
            dst_dir = sys_root / "system" / lib_arch
            if not dst_dir.exists():
                continue
            for name in icu_names:
                src = root_dir / lib_arch / name
                if src.exists():
                    dst = dst_dir / name
                    shutil.copy2(src, dst)
                    dst.chmod(0o644)
                    copied.append(f"{lib_arch}/{name}")
        if copied:
            logger.success(f"  [-] Installed fallback ICU libs from com.android.i18n.apex: {', '.join(copied)}")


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

    # Dynamic Pixel Android 17 Linux 5.4 binary compatibility patches
    patch_init_selinux_permissive(sys_root / "system/bin/init", logger)
    patch_bionic_libc_54_compat(sys_root / "system/lib64/bootstrap/libc.so", logger)
    patch_bionic_libc_54_compat(sys_root / "system/lib64/libc.so", logger)
    patch_netd_54_compat(sys_root / "system/bin/netd", logger)

    # Patch libmeminfo.so syscall@plt (bpf) and GPU BPF usage readers on Linux 5.4 kernel
    for meminfo_path in [sys_root / "system/lib64/libmeminfo.so", sys_root / "system/lib/libmeminfo.so"]:
        if meminfo_path.exists():
            with open(meminfo_path, "rb") as f:
                so_bytes = bytearray(f.read())

            try:
                syms = _get_elf_symbols(meminfo_path)
                if "lib64" in str(meminfo_path):
                    plt_syscall = _get_plt_entry_vma(meminfo_path, "syscall")
                    if plt_syscall:
                        off_sc = elf_vma_to_offset(so_bytes, plt_syscall)
                        if off_sc and off_sc + 16 <= len(so_bytes):
                            struct.pack_into("<4I", so_bytes, off_sc, 0x92800000, RET_ARM64, 0xD503201F, 0xD503201F)
                            logger.success(f"  [-] Stubbed {meminfo_path.name} syscall@plt (bpf) -> -1 at {hex(off_sc)}")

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
                    vma_per = syms.get("_ZN7android7meminfo20ReadPerProcessGpuMemEPNSt3__113unordered_mapIjyNS1_4hashIjEENS1_8equal_toIjEENS1_9allocatorINS1_4pairIKjyEEEEEE")
                    if vma_per:
                        off_per = elf_vma_to_offset(so_bytes, vma_per)
                        if off_per and off_per + 4 <= len(so_bytes):
                            so_bytes[off_per:off_per+4] = bytes.fromhex("00207047")
                    vma_proc = syms.get("_ZN7android7meminfo21ReadProcessGpuUsageKbEjjPy")
                    if vma_proc:
                        off_proc = elf_vma_to_offset(so_bytes, vma_proc)
                        if off_proc and off_proc + 12 <= len(so_bytes):
                            so_bytes[off_proc:off_proc+12] = bytes.fromhex("12b100231360536000207047")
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

    # Disable 'critical' on lmkd to prevent fatal init panics
    lmkd_rc = sys_root / "system/etc/init/lmkd.rc"
    if lmkd_rc.exists():
        patch_file_content(lmkd_rc, r'^\s*critical\s*$', '# critical (disabled for ROM port stability)')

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

    patch_libbinder_54_compat(sys_root / "system/lib64/libbinder.so", logger)

    # Patch netd.rc
    netd_rc = sys_root / "system/etc/init/netd.rc"
    if netd_rc.exists():
        patch_file_content(netd_rc, r'^\s*onrestart restart zygote.*$', '# onrestart restart zygote (disabled to prevent zygote bootloop)')
        patch_file_content(netd_rc, r'^\s*updatable\s*$', '# updatable (disabled to prevent watchdog kill)')
        patch_file_content(netd_rc, r'^\s*reboot_on_failure\s+reboot,netd1shot-fail\s*$', '# reboot_on_failure reboot,netd1shot-fail')
        # Keep/restore 'disabled' on service netd so class_start main never starts netd before bpfloader
        patch_file_content(
            netd_rc,
            r'service netd /system/bin/netd\n\s*# disabled[^\n]*',
            'service netd /system/bin/netd\n    disabled # only started once bpf programs are loaded',
        )
        nrc_text = netd_rc.read_text(encoding="utf-8")
        if "on property:bpf.progs_loaded=1" not in nrc_text:
            nrc_text += "\non load-bpf-programs\n    start netd\n\non property:bpf.progs_loaded=1\n    start netd\n"
            netd_rc.write_text(nrc_text, encoding="utf-8")
        logger.success("  [-] Patched netd.rc: preserved disabled until load-bpf-programs triggers")

    # Disable reboot_on_failure in vold.rc
    vold_rc = sys_root / "system/etc/init/vold.rc"
    if vold_rc.exists():
        patch_file_content(vold_rc, r'^\s*reboot_on_failure\s+reboot,vold-failed\s*$', '# reboot_on_failure reboot,vold-failed')
        logger.success("  [-] Disabled reboot_on_failure in vold.rc")

    # Convert EROFS-payload APEXes (incompatible with Linux 5.4 compr_cfgs) to AVB-signed ext4
    apex_dirs = [
        sys_root / "system/apex",
        sys_root / "system_ext/apex",
        fs_dir / "system_ext/system_ext/apex",
        fs_dir / "system_ext/apex",
        prod_root / "apex",
        vendor_root / "apex",
    ]
    seen_apex = set()
    converted_apex = 0
    for adir in apex_dirs:
        if not adir.exists():
            continue
        for apex_file in sorted(adir.glob("*.apex")):
            resolved = apex_file.resolve()
            if resolved in seen_apex:
                continue
            seen_apex.add(resolved)
            if _repack_erofs_apex_to_ext4(apex_file, bin_dir, base_dir, logger):
                converted_apex += 1
    if converted_apex:
        logger.info(f"  [*] Converted {converted_apex} EROFS APEX package(s) to ext4 for Linux 5.4")

    # Install fallback ICU libs for keystore2/libsqlite and disable critical fatal reboot
    _install_fallback_icu_libs(sys_root, bin_dir, logger)
    keystore2_rc = sys_root / "system/etc/init/keystore2.rc"
    if keystore2_rc.exists():
        patch_file_content(keystore2_rc, r'^([ \t]*)(critical\b.*)$', r'\1# \2')
        logger.success("  [-] Patched keystore2.rc: commented out critical fatal-reboot flag")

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

    # Override stale bin/tethering_libs/libnetd_resolv.so with Android 17 donor's
    # libnetd_resolv.so from com.google.android.tethering.apex (implements IDnsResolver::getUnstableInterface)
    tethering_capex = sys_root / "system/apex/com.google.android.tethering.apex"
    if not tethering_capex.exists():
        tethering_capex = sys_root / "system/apex/com.google.android.tethering_compressed.apex"
    sevenzip_bin = shutil.which("7z") or shutil.which("7zz") or shutil.which("7za")
    if tethering_capex.exists() and sevenzip_bin:
        tmpdir_resolv = Path(tempfile.mkdtemp(prefix="neva_resolv_"))
        try:
            with zipfile.ZipFile(tethering_capex) as z:
                if "original_apex" in z.namelist():
                    inner_path = tmpdir_resolv / "original.apex"
                    inner_path.write_bytes(z.read("original_apex"))
                    with zipfile.ZipFile(inner_path) as z2:
                        payload = z2.read("apex_payload.img")
                else:
                    payload = z.read("apex_payload.img")
            payload_path = tmpdir_resolv / "apex_payload.img"
            payload_path.write_bytes(payload)
            outdir = tmpdir_resolv / "ext"
            res = subprocess.run(
                [
                    str(sevenzip_bin), "x", "-y", str(payload_path),
                    "lib64/libnetd_resolv.so", "lib64/libresolvrs_doh_ffi.so",
                    f"-o{outdir}",
                ],
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
            )
            if res.returncode in (0, 1):
                for lib_name in ("libnetd_resolv.so", "libresolvrs_doh_ffi.so"):
                    cand = outdir / "lib64" / lib_name
                    if cand.exists():
                        dest = sys_root / "system/lib64" / lib_name
                        shutil.copy2(cand, dest)
                        dest.chmod(0o644)
                        logger.success(f"  [-] Installed donor Android 17 {lib_name} from com.google.android.tethering.apex into /system/lib64")
        finally:
            shutil.rmtree(tmpdir_resolv, ignore_errors=True)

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
        corrupted_comment = (
            "# that they can be chown'd to system:system later on boot\n"
            "    setprop persist.sys.usb.config adb\n"
            "    setprop sys.usb.config adb\n"
            "    start netd\n"
        )
        if corrupted_comment in init_text:
            init_text = init_text.replace(
                corrupted_comment,
                "# that they can be chown'd to system:system later on boot\n",
            )
        init_text = init_text.replace("setprop persist.sys.usb.config mtp,adb", "setprop persist.sys.usb.config adb")
        init_text = init_text.replace("setprop sys.usb.config mtp,adb", "setprop sys.usb.config adb")
        if not re.search(r'^on boot\n\s+setprop persist\.sys\.usb\.config adb', init_text, flags=re.MULTILINE):
            init_text = re.sub(
                r'^on boot\n',
                'on boot\n    setprop persist.sys.usb.config adb\n    setprop sys.usb.config adb\n    start netd\n',
                init_text,
                count=1,
                flags=re.MULTILINE,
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
                "while true; do /system/bin/getprop > /cache/neva/props.txt; /system/bin/sleep 2 || break; done\"\n"
                "    user shell\n"
                "    group shell log readproc system cache\n"
                "    seclabel u:r:shell:s0\n"
                "    disabled\n"
                "    oneshot\n"
            )
        else:
            init_text = init_text.replace(
                "while true; do /system/bin/getprop > /cache/neva/props.txt; sleep 2; done",
                "while true; do /system/bin/getprop > /cache/neva/props.txt; /system/bin/sleep 2 || break; done",
            )

        with open(main_init_rc, "w", encoding="utf-8") as f:
            f.write(init_text)
        logger.success("  [-] Patched init.rc (keystore.module_hash.sent, odsign non-blocking, and /cache/neva/boot.log service)")

    # =========================================================================
    # 5. Tethering Ringbuf Shim for Linux 5.4 Kernel
    # =========================================================================
    (sys_root / "system/etc/init/neva_connectivity.rc").unlink(missing_ok=True)
    (sys_root / "system/lib64/libservice-connectivity.so").unlink(missing_ok=True)
    tethering_capex = sys_root / "system/apex/com.google.android.tethering.apex"
    if not tethering_capex.exists():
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

    # Ensure Samsung Fold 3 SAR rootfs mountpoints exist as real directories
    rootfs_mountpoints = [
        "cache", "efs", "sec_efs", "spu", "keyrefuge",
        "carrier", "prism", "optics", "omr", "persist",
    ]
    created_mps = []
    for mp_name in rootfs_mountpoints:
        mp = sys_root / mp_name
        if mp.is_symlink():
            mp.unlink()
        if not mp.exists():
            mp.mkdir(parents=True, exist_ok=True)
            mp.chmod(0o755)
            created_mps.append(f"/{mp_name}")
    if created_mps:
        logger.success(f"  [-] Created SAR rootfs mountpoint directories: {', '.join(created_mps)}")

    # Resolve duplicate context definitions between Android 17 and Android 15 vendor
    extra_rootfs_contexts = [
        ("/cache(/.*)?", "u:object_r:cache_file:s0"),
        ("/efs(/.*)?", "u:object_r:efs_file:s0"),
        ("/sec_efs(/.*)?", "u:object_r:efs_file:s0"),
        ("/spu(/.*)?", "u:object_r:rootfs:s0"),
        ("/keyrefuge(/.*)?", "u:object_r:rootfs:s0"),
        ("/carrier(/.*)?", "u:object_r:rootfs:s0"),
        ("/prism(/.*)?", "u:object_r:rootfs:s0"),
        ("/optics(/.*)?", "u:object_r:rootfs:s0"),
        ("/omr(/.*)?", "u:object_r:rootfs:s0"),
        ("/persist(/.*)?", "u:object_r:mnt_vendor_file:s0"),
    ]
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
            if "plat_file_contexts" in plat_fc.name:
                for pat, ctx in extra_rootfs_contexts:
                    if not re.search(rf"^{re.escape(pat)}\s+", fc_data, flags=re.MULTILINE):
                        fc_data += f"\n{pat} {ctx}\n"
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
    # 7b. Sanitize <package> tags in vendor/odm mac_permissions.xml for Android 17
    # =========================================================================
    # Android 17 SELinuxMMAC enables ignore_mac_permissions_package, causing <signer>
    # stanzas that only contain <package><seinfo .../></package> to throw:
    # IllegalStateException: Only seinfo tag XOR package tags are allowed within a signer stanza.
    import xml.etree.ElementTree as ET
    for mac_xml in [
        vendor_root / "etc/selinux/vendor_mac_permissions.xml",
        odm_root / "etc/selinux/odm_mac_permissions.xml",
    ]:
        if not mac_xml.exists():
            continue
        try:
            tree = ET.parse(mac_xml)
            root = tree.getroot()
            fixed_signers = 0
            for signer in list(root.findall("signer")):
                pkgs = signer.findall("package")
                if not pkgs:
                    continue
                if not signer.findall("seinfo"):
                    promoted = None
                    for pkg in pkgs:
                        se = pkg.find("seinfo")
                        if se is not None and se.get("value"):
                            promoted = se.get("value")
                            break
                    if promoted:
                        signer.append(ET.Element("seinfo", {"value": promoted}))
                for pkg in pkgs:
                    signer.remove(pkg)
                if not signer.findall("seinfo"):
                    root.remove(signer)
                fixed_signers += 1
            if fixed_signers > 0:
                tree.write(mac_xml, encoding="utf-8", xml_declaration=True)
                logger.success(f"  [-] Normalized {fixed_signers} <package> signer stanza(s) in {mac_xml.name} for Android 17 SELinuxMMAC")
        except Exception as e:
            logger.warn(f"  [!] Failed to normalize {mac_xml}: {e}")

    # =========================================================================
    # 7c. Ensure all android.app.admin.metadata.*Policies are in preloaded-classes
    # =========================================================================
    # Without a precompiled boot-framework.art, Zygote only initializes classes
    # listed in /system/etc/preloaded-classes; missing policy grouping classes
    # crash DevicePolicyManagerService with "Policy identifier ... could not be found".
    preloaded_file = sys_root / "system/etc/preloaded-classes"
    if preloaded_file.exists():
        preloaded_lines = preloaded_file.read_text(encoding="utf-8", errors="ignore").splitlines()
        existing_classes = set(preloaded_lines)
        required_policy_classes = [
            "android.app.admin.metadata.AdvancedSecurityOverridesPolicies$$ExternalSyntheticLambda0",
            "android.app.admin.metadata.AdvancedSecurityOverridesPolicies",
            "android.app.admin.metadata.CrossDevicePolicies$$ExternalSyntheticLambda0",
            "android.app.admin.metadata.CrossDevicePolicies",
        ]
        missing_classes = [c for c in required_policy_classes if c not in existing_classes]
        if missing_classes:
            anchor = "android.app.admin.metadata.GeneratedPolicyMetadata"
            if anchor in preloaded_lines:
                idx = preloaded_lines.index(anchor) + 1
                preloaded_lines[idx:idx] = missing_classes
            else:
                preloaded_lines.extend(missing_classes)
            preloaded_file.write_text("\n".join(preloaded_lines) + "\n", encoding="utf-8")
            logger.success(f"  [-] Added {len(missing_classes)} missing DevicePolicy metadata classes to preloaded-classes")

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
    lpg_setup = sys_root / "system/lib64/libprocessgroup_setup.so"
    if lpg_setup.exists():
        lpg_data = bytearray(lpg_setup.read_bytes())
        target_opt = b"memory_recursiveprot\x00"
        if target_opt in lpg_data:
            lpg_data = lpg_data.replace(target_opt, b"\x00" * len(target_opt))
            lpg_setup.write_bytes(lpg_data)
            logger.success("  [-] Stripped unsupported 'memory_recursiveprot' cgroup2 mount option from libprocessgroup_setup.so")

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

        # Remove reboot_on_failure from boringssl self test in init.rc and dedicated boringssl .rc files
        init_text = re.sub(
            r'^[ \t]*reboot_on_failure[ \t]+reboot,boringssl-self-check-failed',
            r'    # reboot_on_failure reboot,boringssl-self-check-failed',
            init_text,
            flags=re.MULTILINE
        )
        for rc_root in [sys_root / "system/etc/init", sys_root / "system_ext/etc/init", vendor_root / "etc/init"]:
            if rc_root.exists():
                for b_rc in rc_root.glob("**/boringssl_self_test*.rc"):
                    patch_file_content(
                        b_rc,
                        r'^[ \t]*reboot_on_failure[ \t]+reboot,boringssl-self-check-failed',
                        r'    # reboot_on_failure reboot,boringssl-self-check-failed',
                    )
                    logger.success(f"  [-] Disabled reboot_on_failure in {b_rc.name}")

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
    compat_lib_src = base_dir / "assets" / "zygote_cap_compat" / "libzygote_cap_compat.so"
    compat_lib_dst = sys_root / "system/lib64" / "libzygote_cap_compat.so"
    for zn_name in ("zygote_next64.rc", "zygote_next.rc"):
        zygote_next_rc = sys_root / "system/etc/init" / zn_name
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
                logger.success(f"  [-] Installed {zn_name} kernel capability compat shim")

    # =========================================================================
    # 11. macOS Artifact Sanitization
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
