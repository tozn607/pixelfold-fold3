#!/usr/bin/env python3
"""
NEVA Android 17 ROM Porting Engine
Target: Samsung Galaxy Z Fold 3 (SM-F926B)
Donor : Samsung Galaxy Z Fold 5 (SM-F946B) - Android 17 / One UI 9

Author: Neva Team
Features:
- Stream-based extraction from input ZIP without massive disk temporary files
- Checkpointing & resume support (never redo what is already done)
- Aggressive disk space cleanup of intermediate files (protects SSD wear & space)
- Preserves original input archives (NEVER deletes input files)
- Full debloat (Knox, Telemetry, Google, Carrier, Samsung bloat)
- Fstab AVB/Encryption disablement for seamless booting
- Floating feature and CSC feature mods (native call recording, app lock)
- lpmake super partition packing with exact Fold 3 geometry
"""

import os
import sys
import json
import time
import shutil
import glob
import re
import struct
import hashlib
import zlib
import subprocess
import zipfile
import tarfile
import tempfile
from pathlib import Path

# Paths
BASE_DIR = Path(__file__).resolve().parent
BIN_DIR = BASE_DIR / "bin"
INPUT_DIR = BASE_DIR / "input"
WORK_DIR = BASE_DIR / "work"
OUTPUT_DIR = BASE_DIR / "output"
CONFIG_FILE = BASE_DIR / "config.json"
CHECKPOINT_FILE = BASE_DIR / ".neva_checkpoint.json"

# Tool binaries
IMGKIT_BIN = BIN_DIR / "imgkit"
LPMAKE_BIN = BIN_DIR / "lpmake"
MKFS_EROFS_BIN = BIN_DIR / "mkfs.erofs"
FSCK_EROFS_BIN = shutil.which("fsck.erofs")
EXTRACT_EROFS_BIN = BIN_DIR / "extract.erofs"
SIMG2IMG_BIN = BIN_DIR / "simg2img"
IMG2SIMG_BIN = BIN_DIR / "img2simg"
LZ4_BIN = shutil.which("lz4") or BIN_DIR / "lz4"
SEVENZIP_BIN = shutil.which("7z") or shutil.which("7zz") or shutil.which("7za")


def elf_build_id(source):
    """Return the GNU build-id (lowercase hex) of an ELF64 little-endian file/bytes, or None."""
    if isinstance(source, (bytes, bytearray)):
        data = bytes(source)
    else:
        try:
            with open(source, "rb") as f:
                data = f.read()
        except OSError:
            return None
    if len(data) < 0x40 or data[:4] != b"\x7fELF" or data[4] != 2 or data[5] != 1:
        return None
    try:
        e_phoff = struct.unpack_from("<Q", data, 0x20)[0]
        e_phentsize = struct.unpack_from("<H", data, 0x36)[0]
        e_phnum = struct.unpack_from("<H", data, 0x38)[0]
        for i in range(e_phnum):
            off = e_phoff + i * e_phentsize
            if struct.unpack_from("<I", data, off)[0] != 4:  # PT_NOTE
                continue
            p_offset = struct.unpack_from("<Q", data, off + 8)[0]
            p_filesz = struct.unpack_from("<Q", data, off + 32)[0]
            pos, end = p_offset, p_offset + p_filesz
            while pos + 12 <= end:
                namesz, descsz, ntype = struct.unpack_from("<III", data, pos)
                desc_off = pos + 12 + ((namesz + 3) & ~3)
                if ntype == 3:  # NT_GNU_BUILD_ID
                    return data[desc_off:desc_off + descsz].hex()
                pos = desc_off + ((descsz + 3) & ~3)
    except (struct.error, IndexError):
        return None
    return None


class Logger:
    HEADER = '\033[95m'
    BLUE = '\033[94m'
    CYAN = '\033[96m'
    GREEN = '\033[92m'
    WARNING = '\033[93m'
    FAIL = '\033[91m'
    ENDC = '\033[0m'
    BOLD = '\033[1m'

    @staticmethod
    def info(msg):
        print(f"{Logger.CYAN}[*]{Logger.ENDC} {msg}")

    @staticmethod
    def success(msg):
        print(f"{Logger.GREEN}[+]{Logger.ENDC} {msg}")

    @staticmethod
    def warn(msg):
        print(f"{Logger.WARNING}[!]{Logger.ENDC} {msg}")

    @staticmethod
    def error(msg):
        print(f"{Logger.FAIL}[-]{Logger.ENDC} {msg}")

    @staticmethod
    def header(title):
        line = "=" * 62
        print(f"\n{Logger.HEADER}{Logger.BOLD}{line}")
        print(f" {title}")
        print(f"{line}{Logger.ENDC}")

class CheckpointManager:
    def __init__(self, filepath=CHECKPOINT_FILE):
        self.filepath = filepath
        self.state = self.load()

    def load(self):
        if self.filepath.exists():
            try:
                with open(self.filepath, "r", encoding="utf-8") as f:
                    return json.load(f)
            except Exception as e:
                Logger.warn(f"Failed to read checkpoint: {e}. Starting fresh.")
        return {}

    def is_done(self, stage_name):
        return self.state.get(stage_name, {}).get("completed", False)

    def mark_done(self, stage_name, details=None):
        if stage_name not in self.state:
            self.state[stage_name] = {}
        self.state[stage_name]["completed"] = True
        self.state[stage_name]["timestamp"] = time.time()
        if details:
            self.state[stage_name]["details"] = details
        self.save()

    def save(self):
        with open(self.filepath, "w", encoding="utf-8") as f:
            json.dump(self.state, f, indent=2)

    def reset(self):
        self.state = {}
        if self.filepath.exists():
            self.filepath.unlink()

class PortEngine:
    def __init__(self, clean=False, force_step=None):
        self.clean = clean
        self.force_step = force_step
        self.checkpoint = CheckpointManager()
        self.config = self.load_config()

        # Work directories
        self.target_part_dir = WORK_DIR / "target_partitions"
        self.donor_part_dir = WORK_DIR / "donor_partitions"
        self.fs_dir = WORK_DIR / "fs"
        self.repacked_dir = WORK_DIR / "repacked"

        if clean:
            Logger.warn("Clean flag specified. Resetting workspace and checkpoints.")
            self.checkpoint.reset()
            if WORK_DIR.exists():
                shutil.rmtree(WORK_DIR, ignore_errors=True)
            if OUTPUT_DIR.exists():
                shutil.rmtree(OUTPUT_DIR, ignore_errors=True)

        # Ensure required directories exist
        WORK_DIR.mkdir(parents=True, exist_ok=True)
        OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    def load_config(self):
        if not CONFIG_FILE.exists():
            Logger.error(f"Config file not found: {CONFIG_FILE}")
            sys.exit(1)
        with open(CONFIG_FILE, "r", encoding="utf-8") as f:
            return json.load(f)

    def check_case_sensitivity(self):
        test_lower = WORK_DIR / ".case_test"
        test_upper = WORK_DIR / ".CASE_TEST"
        try:
            test_lower.touch()
            test_upper.touch()
            # If case-sensitive, both files exist as distinct entries
            entries = list(WORK_DIR.glob(".[cC][aA][sS][eE]_[tT][eE][sS][tT]"))
            is_case_sensitive = len(entries) == 2
        except Exception:
            is_case_sensitive = False
        finally:
            test_lower.unlink(missing_ok=True)
            test_upper.unlink(missing_ok=True)

        if is_case_sensitive:
            Logger.success("Filesystem is Case-Sensitive (APFS Case-sensitive). Case-collision hazards (e.g. libpsi.so vs libPSI.so) are fully supported.")
        else:
            Logger.warn("Underlying filesystem is CASE-INSENSITIVE!")
            Logger.warn("Android files like libpsi.so and libPSI.so will collide unless running on a case-sensitive volume.")
            Logger.warn("Recommended: create a case-sensitive APFS sparse volume or run on a case-sensitive drive.")
        return is_case_sensitive

    def check_disk_space(self, required_gb=15):
        stat = os.statvfs(BASE_DIR)
        free_gb = (stat.f_bavail * stat.f_frsize) / (1024 ** 3)
        Logger.info(f"Available disk space: {free_gb:.2f} GB (minimum recommended: {required_gb} GB)")
        if free_gb < required_gb:
            Logger.warn(f"Low disk space detected (<{required_gb} GB). Aggressive cleanup will run.")
        self.check_case_sensitivity()

    def find_firmwares(self):
        Logger.header("STAGE 1: LOCATING INPUT FIRMWARES")
        zip_files = list(INPUT_DIR.glob("*.zip"))
        if not zip_files:
            Logger.error(f"No .zip firmware files found in {INPUT_DIR}")
            sys.exit(1)

        target_zip = None
        donor_zip = None

        target_model = self.config["target_device"]["model"]
        donor_model = self.config["donor_device"]["model"]

        for z in zip_files:
            z_str = z.name.upper()
            if target_model.replace("-", "") in z_str or "F926" in z_str:
                target_zip = z
            elif donor_model.replace("-", "") in z_str or "F946" in z_str:
                donor_zip = z

        if not target_zip:
            Logger.error(f"Target firmware ({target_model}) not found in {INPUT_DIR}")
            sys.exit(1)
        if not donor_zip:
            Logger.error(f"Donor firmware ({donor_model}) not found in {INPUT_DIR}")
            sys.exit(1)

        Logger.success(f"Target Firmware (Fold 3): {target_zip.name} ({target_zip.stat().st_size / (1024**3):.2f} GB)")
        Logger.success(f"Donor  Firmware (Fold 5): {donor_zip.name} ({donor_zip.stat().st_size / (1024**3):.2f} GB)")

        self.target_zip = target_zip
        self.donor_zip = donor_zip
        return target_zip, donor_zip

    def stream_extract_super(self, zip_path, out_super_path):
        """
        Streams super.img.lz4 out of the nested AP tarball inside the zip archive,
        decompresses via lz4 directly into out_super_path, avoiding writing a 10-18 GB AP tar to disk!
        """
        Logger.info(f"Extracting and decompressing super.img from {zip_path.name}...")
        t0 = time.time()
        found = False

        with zipfile.ZipFile(zip_path, "r") as z:
            for info in z.infolist():
                if info.filename.startswith("AP_"):
                    Logger.info(f"Reading AP container: {info.filename} ({info.file_size / (1024**3):.2f} GB)...")
                    with z.open(info) as ap_stream:
                        with tarfile.open(fileobj=ap_stream, mode="r|*") as tar:
                            for member in tar:
                                if member.name == "super.img.lz4":
                                    found = True
                                    Logger.info(f"Found super.img.lz4 ({member.size / (1024**3):.2f} GB). Decompressing on the fly...")
                                    f_in = tar.extractfile(member)
                                    with open(out_super_path, "wb") as f_out:
                                        p = subprocess.Popen([str(LZ4_BIN), "-d", "-q", "-c"],
                                                             stdin=subprocess.PIPE,
                                                             stdout=f_out)
                                        while True:
                                            chunk = f_in.read(2 * 1024 * 1024) # 2MB buffer
                                            if not chunk:
                                                break
                                            p.stdin.write(chunk)
                                        p.stdin.close()
                                        p.wait()
                                        if p.returncode != 0:
                                            raise RuntimeError(f"LZ4 decompression failed with code {p.returncode}")
                                    break
                    break

        if not found:
            raise FileNotFoundError(f"super.img.lz4 not found inside {zip_path.name}")

        sz_gb = out_super_path.stat().st_size / (1024**3)
        Logger.success(f"Extracted {out_super_path.name} ({sz_gb:.2f} GB) in {time.time() - t0:.1f}s")

    def preserve_fold3_hardware_files(self, sys_img, prod_img):
        preserve_dir = self.target_part_dir / "fold3_preserve"
        if (preserve_dir / "system_ext/apex/com.android.vndk.v30.apex").exists() and (preserve_dir / "system/etc/selinux/mapping/30.0.cil").exists():
            Logger.info("Fold 3 hardware & VNDK v30 files already preserved.")
            return

        Logger.info("Extracting essential Fold 3 hardware files (VNDK v30 APEX, RRO overlay, Camera data, HAL libs)...")
        tmp_f3 = WORK_DIR / "tmp_fold3_extract"
        if tmp_f3.exists():
            shutil.rmtree(tmp_f3, ignore_errors=True)
        tmp_f3.mkdir(parents=True, exist_ok=True)

        if sys_img.exists():
            self.unpack_single_img(sys_img, tmp_f3 / "system")
        if prod_img.exists():
            self.unpack_single_img(prod_img, tmp_f3 / "product")

        f3_sys = tmp_f3 / "system/system/system"
        f3_prod = tmp_f3 / "product/product"
        preserve_dir.mkdir(parents=True, exist_ok=True)

        # 1. VNDK v30 APEX (Critical for Fold 3 vendor HALs expecting ro.vndk.version=30)
        vndk30 = f3_sys / "system_ext/apex/com.android.vndk.v30.apex"
        if vndk30.exists():
            dst = preserve_dir / "system_ext/apex/com.android.vndk.v30.apex"
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(vndk30, dst)
            Logger.success(f"Preserved Fold 3 VNDK v30 APEX ({dst.stat().st_size / (1024**2):.1f} MB)")

        # 2. Fold 3 Product Hardware Overlay (display cutout, brightness curves, hinge sensors)
        rro = f3_prod / "overlay/framework-res__q2qxxx__auto_generated_rro_product.apk"
        if rro.exists():
            dst = preserve_dir / "product/overlay" / rro.name
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(rro, dst)
            Logger.success(f"Preserved Fold 3 RRO overlay: {rro.name}")

        # 3. Fold 3 Camera Feature XML, UDC (Under Display Camera) & Portrait data
        for item in ["cameradata/camera-feature.xml", "cameradata/aremoji-feature.xml", "cameradata/udc_data", "cameradata/portrait_data"]:
            src = f3_sys / item
            if src.exists():
                dst = preserve_dir / "system" / item
                dst.parent.mkdir(parents=True, exist_ok=True)
                if src.is_dir():
                    if dst.exists():
                        shutil.rmtree(dst)
                    shutil.copytree(src, dst, symlinks=True)
                else:
                    shutil.copy2(src, dst)

        # 4. Fold 3 Boot Animation (.qmg files for main and cover display)
        media_src = f3_sys / "media"
        if media_src.exists():
            media_dst = preserve_dir / "system/media"
            media_dst.mkdir(parents=True, exist_ok=True)
            for qmg in media_src.glob("*.qmg"):
                shutil.copy2(qmg, media_dst / qmg.name)
                Logger.success(f"Preserved Fold 3 boot animation: {qmg.name}")

        # 5. Snapdragon 888 (SM8350) Adreno 660 GameDriver
        gd = f3_sys / "priv-app/GameDriver-SM8350"
        if gd.exists():
            dst = preserve_dir / "system/priv-app/GameDriver-SM8350"
            if dst.exists():
                shutil.rmtree(dst)
            shutil.copytree(gd, dst, symlinks=True)

        # 5. Fold 3 Hardware/HIDL/UDC/NFC/Sensor Shared Libraries
        lib_prefixes = (
            "libUnderDisplayCamera",
            "libnfc_nxpsn",
            "android.frameworks.schedulerservice",
            "libschedulerservicehidl",
            "android.hardware.biometrics.fingerprint",
            "vendor.samsung.hardware.biometrics.fingerprint",
            "vendor.samsung.hardware.nfc",
            "vendor.samsung.hardware.wifi",
            "vendor.samsung.hardware.gnss",
            "vendor.samsung.hardware.light",
            "vendor.samsung.hardware.vibrator",
            "vendor.samsung.hardware.sysinput",
            "vendor.samsung.hardware.miscpower",
            "vendor.samsung.hardware.security",
            "vendor.qti.",
            "com.qualcomm.",
            "liboemaids",
            "libsec_sem",
            "libremosaic",
        )
        for sub in ["lib64", "lib"]:
            s_dir = f3_sys / sub
            if s_dir.exists():
                for f in s_dir.iterdir():
                    if f.name.endswith(".so") and f.name.startswith(lib_prefixes):
                        dst = preserve_dir / "system" / sub / f.name
                        dst.parent.mkdir(parents=True, exist_ok=True)
                        shutil.copy2(f, dst, follow_symlinks=False)
            se_dir = f3_sys / "system_ext" / sub
            if se_dir.exists():
                for f in se_dir.iterdir():
                    if f.name.endswith(".so") and f.name.startswith(lib_prefixes):
                        dst = preserve_dir / "system_ext" / sub / f.name
                        dst.parent.mkdir(parents=True, exist_ok=True)
                        shutil.copy2(f, dst, follow_symlinks=False)

        # 6. Treble 30.0 SELinux Mapping Files (Android 17 dropped 30.0; required for Fold 3 vendor)
        for sub_part, src_base in [("system", f3_sys), ("system_ext", f3_sys / "system_ext"), ("product", f3_prod)]:
            mapping_dir = src_base / "etc/selinux/mapping"
            if mapping_dir.exists():
                for cil_f in mapping_dir.glob("30.0*.cil"):
                    dst = preserve_dir / sub_part / "etc/selinux/mapping" / cil_f.name
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(cil_f, dst)
                    Logger.success(f"Preserved Fold 3 Treble mapping: {sub_part}/etc/selinux/mapping/{cil_f.name}")

        shutil.rmtree(tmp_f3, ignore_errors=True)

    def stage_extract_target(self):
        Logger.header("STAGE 2: EXTRACT TARGET HARDWARE PARTITIONS (FOLD 3)")
        has_vendor = (self.target_part_dir / "vendor.img").exists() or (self.fs_dir / "vendor").exists() or (self.repacked_dir / "vendor.img").exists()
        has_odm = (self.target_part_dir / "odm.img").exists() or (self.fs_dir / "odm").exists() or (self.repacked_dir / "odm.img").exists()
        has_preserve = (self.target_part_dir / "fold3_preserve/system_ext/apex/com.android.vndk.v30.apex").exists() and (self.target_part_dir / "fold3_preserve/system/etc/selinux/mapping/30.0.cil").exists()
        if self.checkpoint.is_done("stage_extract_target") and has_vendor and has_odm and has_preserve and not self.force_step == "extract_target":
            Logger.info("Target partitions and preserved hardware files already extracted. Skipping stage.")
            return

        self.target_part_dir.mkdir(parents=True, exist_ok=True)
        temp_super = WORK_DIR / "target_super.img"

        # Stream extract Fold 3 super.img
        self.stream_extract_super(self.target_zip, temp_super)

        # Unpack partitions using imgkit
        Logger.info("Unpacking logical partitions from Fold 3 super.img using imgkit...")
        cmd = [str(IMGKIT_BIN), "unpack", "-i", str(temp_super), "-o", str(self.target_part_dir), "-c"]
        res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        if res.returncode != 0:
            Logger.error(f"imgkit unpack failed: {res.stderr or res.stdout}")
            sys.exit(1)

        # Immediate cleanup of temporary super.img to free ~8-12 GB
        Logger.info(f"Removing intermediate target super.img to reclaim disk space...")
        temp_super.unlink(missing_ok=True)

        # Preserve essential Fold 3 hardware files (VNDK v30 APEX, RRO overlay, Camera, HAL libs) before deleting system/product
        self.preserve_fold3_hardware_files(
            self.target_part_dir / "system.img",
            self.target_part_dir / "product.img"
        )

        # Clean up unneeded target partitions (Fold 3's system & product will be replaced by Fold 5)
        for p in ["system.img", "product.img", "system_ext.img"]:
            p_file = self.target_part_dir / p
            if p_file.exists():
                Logger.info(f"Removing unneeded target {p} ({p_file.stat().st_size / (1024**3):.2f} GB)...")
                p_file.unlink()

        # Verify essential hardware partitions exist
        for req in ["vendor.img", "odm.img"]:
            if not (self.target_part_dir / req).exists():
                Logger.error(f"Required target partition {req} missing in {self.target_part_dir}")
                sys.exit(1)
            sz = (self.target_part_dir / req).stat().st_size / (1024**2)
            Logger.success(f"Retained target hardware partition: {req} ({sz:.1f} MB)")

        self.checkpoint.mark_done("stage_extract_target")

    def stage_extract_donor(self):
        Logger.header("STAGE 3: EXTRACT DONOR OS PARTITIONS (FOLD 5 - Android 17)")
        has_system = (self.donor_part_dir / "system.img").exists() or (self.fs_dir / "system").exists() or (self.repacked_dir / "system.img").exists()
        has_product = (self.donor_part_dir / "product.img").exists() or (self.fs_dir / "product").exists() or (self.repacked_dir / "product.img").exists()
        if self.checkpoint.is_done("stage_extract_donor") and has_system and has_product and not self.force_step == "extract_donor":
            Logger.info("Donor partitions already extracted. Skipping stage.")
            return

        self.donor_part_dir.mkdir(parents=True, exist_ok=True)
        temp_super = WORK_DIR / "donor_super.img"

        # Stream extract Fold 5 super.img
        self.stream_extract_super(self.donor_zip, temp_super)

        # Unpack partitions using imgkit
        Logger.info("Unpacking logical partitions from Fold 5 super.img using imgkit...")
        cmd = [str(IMGKIT_BIN), "unpack", "-i", str(temp_super), "-o", str(self.donor_part_dir), "-c"]
        res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        if res.returncode != 0:
            Logger.error(f"imgkit unpack failed: {res.stderr or res.stdout}")
            sys.exit(1)

        # Immediate cleanup of temporary super.img to free ~10-14 GB
        Logger.info("Removing intermediate donor super.img to reclaim disk space...")
        temp_super.unlink(missing_ok=True)

        # Clean up Fold 5 hardware partitions (Incompatible with Fold 3 Snapdragon 888 SoC)
        for p in ["vendor.img", "odm.img", "vendor_dlkm.img", "system_dlkm.img"]:
            p_file = self.donor_part_dir / p
            if p_file.exists():
                Logger.info(f"Removing Fold 5 hardware partition {p} ({p_file.stat().st_size / (1024**2):.1f} MB)...")
                p_file.unlink()

        # Verify donor OS partitions
        for req in ["system.img", "product.img"]:
            if not (self.donor_part_dir / req).exists():
                Logger.error(f"Required donor partition {req} missing in {self.donor_part_dir}")
                sys.exit(1)
            sz = (self.donor_part_dir / req).stat().st_size / (1024**3)
            Logger.success(f"Retained donor OS partition: {req} ({sz:.2f} GB)")

        if (self.donor_part_dir / "system_ext.img").exists():
            sz = (self.donor_part_dir / "system_ext.img").stat().st_size / (1024**2)
            Logger.success(f"Retained donor OS partition: system_ext.img ({sz:.1f} MB)")

        self.checkpoint.mark_done("stage_extract_donor")

    def unpack_single_img(self, img_path, out_dir):
        out_dir.mkdir(parents=True, exist_ok=True)
        Logger.info(f"Unpacking filesystem from {img_path.name} into {out_dir.name}...")
        cmd = [str(IMGKIT_BIN), "unpack", "-i", str(img_path), "-o", str(out_dir), "-c", "-l", "1"]
        res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        if res.returncode != 0:
            Logger.error(f"Failed to unpack {img_path.name}: {res.stderr or res.stdout}")
            sys.exit(1)

    def stage_unpack_filesystems(self):
        Logger.header("STAGE 4: UNPACK FILESYSTEMS FOR PATCHING & DEBLOATING")
        if self.checkpoint.is_done("stage_unpack_fs") and not self.force_step == "unpack_fs":
            Logger.info("Filesystems already unpacked. Skipping stage.")
            return

        self.fs_dir.mkdir(parents=True, exist_ok=True)

        # Unpack Donor System & Product
        system_out = self.fs_dir / "system"
        if not (system_out / "system").exists():
            self.unpack_single_img(self.donor_part_dir / "system.img", system_out)

        product_out = self.fs_dir / "product"
        if not (product_out / "product").exists() and not (product_out / "app").exists():
            self.unpack_single_img(self.donor_part_dir / "product.img", product_out)

        # Unpack System_ext if present
        if (self.donor_part_dir / "system_ext.img").exists():
            sys_ext_out = self.fs_dir / "system_ext"
            if not sys_ext_out.exists():
                self.unpack_single_img(self.donor_part_dir / "system_ext.img", sys_ext_out)

        # Unpack Target Vendor & ODM
        vendor_out = self.fs_dir / "vendor"
        if not (vendor_out / "vendor").exists() and not (vendor_out / "etc").exists():
            self.unpack_single_img(self.target_part_dir / "vendor.img", vendor_out)

        odm_out = self.fs_dir / "odm"
        if not (odm_out / "odm").exists() and not (odm_out / "etc").exists():
            self.unpack_single_img(self.target_part_dir / "odm.img", odm_out)

        # Reclaim disk space by deleting the raw partition images since they are now unpacked
        Logger.info("Reclaiming disk space from raw partition images...")
        for p in self.donor_part_dir.glob("*.img"):
            p.unlink()

        self.checkpoint.mark_done("stage_unpack_fs")

    # --- DEX bytecode helpers ----------------------------------------------
    # Android 17's Rust zygote aborts when it cannot apply the memory/freezer
    # task profiles to a Chromium AppZygote child, and system_server then blocks
    # in waitForConnectionToZygote until the watchdog soft-reboots the device.
    # AppZygote is only a Chromium preload optimisation, so force
    # ProcessList.startProcess() onto the normal zygote path by turning the
    # `if-eqz v18, :cond_normal` guard into an unconditional `goto/16`.

    @staticmethod
    def _dex_uleb128(data, off):
        result = 0
        shift = 0
        while True:
            if off >= len(data):
                raise ValueError("truncated uleb128")
            b = data[off]
            off += 1
            result |= (b & 0x7F) << shift
            if not (b & 0x80):
                return result, off
            shift += 7
            if shift > 35:
                raise ValueError("invalid uleb128")

    @staticmethod
    def _dex_read_strings(data, header_off=0):
        count, off = struct.unpack_from("<II", data, header_off + 56)
        strings = []
        for i in range(count):
            s_off, = struct.unpack_from("<I", data, off + 4 * i)
            _, p = PortEngine._dex_uleb128(data, s_off)
            end = data.index(b"\x00", p)
            strings.append(data[p:end].decode("utf-8", "replace"))
        return strings

    @staticmethod
    def _dex_container_headers(data):
        """Return [(header_off, file_size)] for every dex image in the file.

        Android 15+ (DEX 041) packs several dex images into one `classes.dex`
        entry: header_size is 0x78, container_size/header_offset live at
        0x70/0x74 and all images share a single string-id table. Each image
        keeps its own header, and its checksum/signature only covers
        [header_off, header_off + file_size) -- *not* the whole entry.
        A plain dex is a degenerate container of one image at offset 0.
        """
        headers = []
        off = 0
        total = len(data)
        while off + 0x70 <= total and bytes(data[off:off + 4]) == b"dex\n":
            file_size, = struct.unpack_from("<I", data, off + 0x20)
            header_size, = struct.unpack_from("<I", data, off + 0x24)
            if header_size < 0x70 or file_size < header_size or off + file_size > total:
                break
            headers.append((off, file_size))
            nxt = off + file_size
            if nxt <= off:
                break
            off = nxt
        return headers

    def _dex_find_code_items(self, data, header_off, target_class, target_method):
        """Yield (method_name, code_off) for target_method in target_class."""
        strings = self._dex_read_strings(data, header_off)
        type_count, type_off = struct.unpack_from("<II", data, header_off + 64)
        types = []
        for i in range(type_count):
            idx, = struct.unpack_from("<I", data, type_off + 4 * i)
            types.append(strings[idx])

        method_count, method_off = struct.unpack_from("<II", data, header_off + 88)
        methods = []
        for i in range(method_count):
            cls_idx, _, name_idx = struct.unpack_from("<HHI", data, method_off + 8 * i)
            methods.append((types[cls_idx], strings[name_idx]))

        class_count, class_off = struct.unpack_from("<II", data, header_off + 96)
        for i in range(class_count):
            class_idx, _, _, _, _, _, class_data_off, _ = struct.unpack_from(
                "<IIIIIIII", data, class_off + 32 * i
            )
            if types[class_idx] != target_class or class_data_off == 0:
                continue
            p = class_data_off
            static_fields, p = self._dex_uleb128(data, p)
            instance_fields, p = self._dex_uleb128(data, p)
            direct_methods, p = self._dex_uleb128(data, p)
            virtual_methods, p = self._dex_uleb128(data, p)
            for _ in range(static_fields + instance_fields):
                _, p = self._dex_uleb128(data, p)
                _, p = self._dex_uleb128(data, p)
            for count in (direct_methods, virtual_methods):
                # method_idx_diff restarts at zero for each of the two lists.
                method_idx = 0
                for _ in range(count):
                    diff, p = self._dex_uleb128(data, p)
                    _, p = self._dex_uleb128(data, p)     # access flags
                    code_off, p = self._dex_uleb128(data, p)
                    method_idx += diff
                    if method_idx >= len(methods):
                        continue
                    cls, name = methods[method_idx]
                    if cls == target_class and name == target_method and code_off:
                        yield name, code_off

    def _dex_bypass_app_zygote(self, dex):
        """Patch ProcessList.startProcess() to always use the normal zygote.

        Works on plain dex files and on DEX 041 containers (several dex images
        sharing one classes.dex). Returns (patched_bytes, sites, already_patched).
        """
        data = bytearray(dex)
        headers = self._dex_container_headers(data)
        if not headers:
            return bytes(dex), 0, False

        sites = 0
        already = 0
        for header_off, _file_size in headers:
            for _, code_off in self._dex_find_code_items(
                data, header_off,
                "Lcom/android/server/am/ProcessList;", "startProcess"
            ):
                registers, ins, outs, tries, debug_off, insns_size = struct.unpack_from(
                    "<HHHHII", data, code_off
                )
                base = code_off + 16
                insns = list(struct.unpack_from(f"<{insns_size}H", data, base))
                for i, unit in enumerate(insns):
                    offset = struct.unpack("<h", struct.pack("<H", insns[i + 1]))[0] if i + 1 < insns_size else 0
                    target = i + offset
                    if unit == 0x1238 and 0 <= target < insns_size - 1:
                        # if-eqz v18, :target  (vAA=18)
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

        # Refresh every dex image's signature (SHA-1) then checksum (Adler-32).
        # In a DEX 041 container each image owns only [header_off, header_off +
        # file_size); using the whole entry here produces "Bad checksum" and
        # zygote can no longer load com.android.server.SystemServer.
        # Always rewriting also heals jars patched by older engine versions.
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

    def patch_services_app_zygote_bypass(self, sys_root):
        """Rewrite services.jar so Chromium apps never use AppZygote."""
        services_jar = sys_root / "system/framework/services.jar"
        if not services_jar.exists():
            Logger.warn("  [!] services.jar not found; skipping AppZygote bypass")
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
            new_dex, sites, already = self._dex_bypass_app_zygote(entries[name])
            if not (sites or already):
                continue
            if new_dex != entries[name]:
                entries[name] = new_dex
                changed = True
            patched_dex = name
            if sites:
                Logger.success(
                    f"  [-] Patched {name} in services.jar: ProcessList.startProcess() now "
                    f"bypasses AppZygote ({sites} site{'s' if sites != 1 else ''})"
                )
            else:
                Logger.info(
                    "  [-] services.jar already bypasses AppZygote"
                    + (" (refreshed DEX checksums)" if changed else "")
                )
            break

        if not patched_dex:
            Logger.warn("  [!] Could not locate ProcessList.startProcess() AppZygote guard in services.jar")
            return

        if changed:
            tmp_jar = WORK_DIR / "services.jar.patched"
            with zipfile.ZipFile(tmp_jar, "w") as zout:
                for info in infos:
                    zout.writestr(info, entries[info.filename])
            try:
                os.replace(tmp_jar, services_jar)
            except OSError:
                shutil.copyfile(tmp_jar, services_jar)
                tmp_jar.unlink(missing_ok=True)
            Logger.success("  [-] Rewrote services.jar with refreshed DEX checksum/signature")

        # The precompiled boot image records the old DEX checksum. Remove the
        # stale artifacts so ART verifies/JITs the patched jar instead of
        # rejecting it.
        oat_dir = sys_root / "system/framework/oat"
        removed = 0
        for oat in oat_dir.glob("*/services.*"):
            if oat.suffix in (".odex", ".vdex", ".art"):
                oat.unlink(missing_ok=True)
                removed += 1
        if removed:
            Logger.success(f"  [-] Removed {removed} stale services.* oat/vdex/art artifact(s)")

    def _dex_patch_cover_display_metrics(self, dex):
        """Lower the hardcoded 840px cover-display floor to 832px.

        One UI 9's DisplayContent.updateBaseDisplayMetrics() computes
        max(320dp * density / 160, 840) and upscales the cover display to that
        width. The Fold 3 cover is 832px wide, so at 420dpi it was always
        upscaled to 840x2289. With ro.sf.lcd_density=416 (832px == 320dp) and a
        832px floor the upscale disappears. Returns (bytes, sites, already).
        """
        data = bytearray(dex)
        headers = self._dex_container_headers(data)
        if not headers:
            return bytes(dex), 0, False

        sites = 0
        already = 0
        for header_off, _file_size in headers:
            for _, code_off in self._dex_find_code_items(
                data, header_off,
                "Lcom/android/server/wm/DisplayContent;", "updateBaseDisplayMetrics"
            ):
                _, _, _, _, _, insns_size = struct.unpack_from(
                    "<HHHHII", data, code_off
                )
                base = code_off + 16
                insns = list(struct.unpack_from(f"<{insns_size}H", data, base))
                for i in range(1, insns_size - 1):
                    # float-to-int v0, v0 / const/16 v1, #840 / if-ge v0, v1
                    if (insns[i] == 0x0113 and (insns[i - 1] & 0xFF) == 0x87):
                        if insns[i + 1] == 0x0348:
                            insns[i + 1] = 0x0340  # 840 -> 832
                            sites += 1
                        elif insns[i + 1] == 0x0340:
                            already += 1
                if sites:
                    struct.pack_into(f"<{insns_size}H", data, base, *insns)

        if not (sites or already):
            return bytes(dex), 0, False

        # Refresh every image's signature (SHA-1) then checksum (Adler-32).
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

    def _dex_allow_sub_backlight(self, dex):
        """Let LightsService expose the Samsung SUB_BACKLIGHT light type.

        LocalDisplayAdapter requests ``LightsManager.getLight(9)`` for the
        secondary internal panel.  One UI 9's ``LightImpl.isSystemLight()``
        only whitelists types 0..7 and 11, so type 9 (SUB_BACKLIGHT) never
        reaches ``mLightsByType`` and the cover display gets a null backlight:
        its brightness writes are silently dropped.  The vendor light HAL
        already advertises type 9 (``/sys/class/backlight/panel1-backlight``),
        so whitelist type 9 as well.  Returns (bytes, sites, already).
        """
        data = bytearray(dex)
        headers = self._dex_container_headers(data)
        if not headers:
            return bytes(dex), 0, False

        # Original body, after the two iget instructions:
        #   const/16 v0, 0xb / if-eq v1, v0, :true
        #   packed-switch v1, {0..7 -> :true}
        original = [0x0013, 0x000B, 0x0132, 0x0007, 0x012B, 0x0008, 0x0000]
        # Replacement: 11 -> true, <= 7 -> true, 9 -> true, everything else
        # (8, 10, 12+) -> false.  Same instruction count budget as the
        # original packed switch, padded with nops.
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
        for header_off, _file_size in headers:
            for _, code_off in self._dex_find_code_items(
                data, header_off,
                "Lcom/android/server/lights/LightsService$LightImpl;",
                "-$$Nest$misSystemLight",
            ):
                registers, ins, _outs, _tries, _dbg, insns_size = struct.unpack_from(
                    "<HHHHII", data, code_off
                )
                # p0 is v1 in this synthetic static wrapper.
                if registers < 2 or ins != 1 or insns_size < 36:
                    continue
                base = code_off + 16
                insns = list(struct.unpack_from(f"<{insns_size}H", data, base))
                if insns[4:11] == original:
                    insns[4:4 + len(replacement)] = replacement
                    for i in range(4 + len(replacement), insns_size):
                        insns[i] = 0x0000
                    struct.pack_into(f"<{insns_size}H", data, base, *insns)
                    sites += 1
                elif insns[4:4 + len(replacement)] == replacement:
                    already += 1

        if not (sites or already):
            return bytes(dex), 0, False

        # Refresh every dex image's signature (SHA-1) then checksum (Adler-32).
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

    def patch_services_sub_backlight(self, sys_root):
        """Patch services.jar so the cover display's SUB_BACKLIGHT is exposed."""
        services_jar = sys_root / "system/framework/services.jar"
        if not services_jar.exists():
            Logger.warn("  [!] services.jar not found; skipping cover backlight patch")
            return

        with zipfile.ZipFile(services_jar, "r") as zin:
            infos = zin.infolist()
            entries = {info.filename: zin.read(info.filename) for info in infos}

        changed = False
        patched = False
        for name in sorted(n for n in entries if re.fullmatch(r"classes\d*\.dex", n)):
            new_dex, sites, already = self._dex_allow_sub_backlight(entries[name])
            if not (sites or already):
                continue
            patched = True
            if new_dex != entries[name]:
                entries[name] = new_dex
                changed = True
            if sites:
                Logger.success(
                    f"  [-] Patched {name} in services.jar: SUB_BACKLIGHT light type is exposed"
                )
            else:
                Logger.info("  [-] services.jar already exposes SUB_BACKLIGHT")
            break

        if not patched:
            Logger.warn("  [!] Could not locate LightsService$LightImpl.isSystemLight in services.jar")
            return

        if changed:
            tmp_jar = WORK_DIR / "services.jar.backlight.patched"
            with zipfile.ZipFile(tmp_jar, "w") as zout:
                for info in infos:
                    zout.writestr(info, entries[info.filename])
            try:
                os.replace(tmp_jar, services_jar)
            except OSError:
                shutil.copyfile(tmp_jar, services_jar)
                tmp_jar.unlink(missing_ok=True)
            Logger.success("  [-] Rewrote services.jar with refreshed DEX checksum/signature")

        # Drop stale boot-image artifacts so ART re-verifies the patched jar.
        oat_dir = sys_root / "system/framework/oat"
        for oat in oat_dir.glob("*/services.*"):
            if oat.suffix in (".odex", ".vdex", ".art"):
                oat.unlink(missing_ok=True)

    def patch_services_cover_display_metrics(self, sys_root):
        """Patch services.jar so the Fold 3 cover display is not upscaled."""
        services_jar = sys_root / "system/framework/services.jar"
        if not services_jar.exists():
            Logger.warn("  [!] services.jar not found; skipping cover display metrics patch")
            return

        with zipfile.ZipFile(services_jar, "r") as zin:
            infos = zin.infolist()
            entries = {info.filename: zin.read(info.filename) for info in infos}

        changed = False
        patched = False
        for name in sorted(n for n in entries if re.fullmatch(r"classes\d*\.dex", n)):
            new_dex, sites, already = self._dex_patch_cover_display_metrics(entries[name])
            if not (sites or already):
                continue
            patched = True
            if new_dex != entries[name]:
                entries[name] = new_dex
                changed = True
            if sites:
                Logger.success(
                    f"  [-] Patched {name} in services.jar: cover display floor 840px -> 832px"
                )
            else:
                Logger.info("  [-] services.jar already has the 832px cover display floor")
            break

        if not patched:
            Logger.warn("  [!] Could not locate DisplayContent.updateBaseDisplayMetrics in services.jar")
            return

        if changed:
            tmp_jar = WORK_DIR / "services.jar.display.patched"
            with zipfile.ZipFile(tmp_jar, "w") as zout:
                for info in infos:
                    zout.writestr(info, entries[info.filename])
            try:
                os.replace(tmp_jar, services_jar)
            except OSError:
                shutil.copyfile(tmp_jar, services_jar)
                tmp_jar.unlink(missing_ok=True)
            Logger.success("  [-] Rewrote services.jar with refreshed DEX checksum/signature")

        # Drop stale boot-image artifacts so ART re-verifies the patched jar.
        oat_dir = sys_root / "system/framework/oat"
        for oat in oat_dir.glob("*/services.*"):
            if oat.suffix in (".odex", ".vdex", ".art"):
                oat.unlink(missing_ok=True)

    def apply_fold5_identity_fixes(self, sys_root, vendor_root):
        """Fold 5 identity and display fixes for the Fold 3 hardware port."""
        vendor_prop = vendor_root / "build.prop"

        # 1. Setup wizard: NoticeActivity builds "notice_text_<device>" from
        #    ro.product.vendor.device. The donor only ships the Fold 5 arrays
        #    (b5q/q5q/q7q), so reporting q2q made the final "Taking care of
        #    your phone" list empty. Report q5q instead and keep the vendor init
        #    rules by cloning init.q2q.rc to init.q5q.rc (init.target.rc imports
        #    init.${ro.product.vendor.device}.rc).
        if self.patch_file_content(
            vendor_prop, r'^ro\.product\.vendor\.device=.*$',
            'ro.product.vendor.device=q5q'
        ):
            Logger.success("  [-] Set ro.product.vendor.device=q5q (setup wizard notice arrays)")
        src_rc = vendor_root / "etc/init/hw/init.q2q.rc"
        dst_rc = vendor_root / "etc/init/hw/init.q5q.rc"
        if src_rc.exists() and not dst_rc.exists():
            shutil.copy2(src_rc, dst_rc)
            Logger.success("  [-] Cloned vendor init.q2q.rc to init.q5q.rc")

        # 2. About phone device image: Settings asks SCPM for the render that
        #    matches ril.product_code. The RIL reports the Fold 3 code from EFS,
        #    so re-assert a Fold 5 code at boot and whenever the RIL updates it.
        icon_rc = sys_root / "system/etc/init/neva_fold5.rc"
        icon_rc.parent.mkdir(parents=True, exist_ok=True)
        icon_rc.write_text(
            "# NevaOS: make Settings download the Galaxy Z Fold 5 device render.\n"
            "# The RIL derives ril.product_code from the Fold 3 EFS; override it\n"
            "# so SCPM/DeviceImageManager requests the SM-F946B image.\n"
            "on boot\n"
            "    setprop ril.product_code SM-F946BZKDXXV\n"
            "\n"
            "on property:sys.boot_completed=1\n"
            "    setprop ril.product_code SM-F946BZKDXXV\n",
            # NOTE: do NOT add "on property:ril.product_code=*" here.
            # setprop() notifies the property service even when the new value
            # equals the old one, so that trigger would re-fire on its own
            # setprop forever: init processed ~350k actions/min, which floods
            # logd and rotates every other log buffer away. init has no "!="
            # operator either (action_parser.cpp only splits on '='), so the
            # only safe option is to omit the trigger. "on boot" and
            # boot_completed already run after the RIL has published the code
            # read from the Fold 3 EFS.
            encoding="utf-8",
        )
        Logger.success("  [-] Added system/etc/init/neva_fold5.rc (Fold 5 About-phone image)")

        # 3. Brightness: LocalDisplayAdapter drives the cover panel through
        #    LightsManager.getLight(9) (SUB_BACKLIGHT), but One UI 9's
        #    LightsService only whitelists light types 0..7 and 11, so type 9
        #    is dropped and the cover display ends up with a null backlight.
        #    Whitelist type 9 in services.jar; the Fold 3 vendor light HAL
        #    already exposes panel1-backlight as SUB_BACKLIGHT.
        #    Older builds wrote per-port canSetBrightnessViaHwc quirks, which
        #    this Samsung DisplayDeviceConfig never reads -- drop them.
        display_cfg_dir = vendor_root / "etc/displayconfig"
        for port in (130, 131):
            stale = display_cfg_dir / f"display_port_{port}.xml"
            if stale.exists():
                stale.unlink()
        self.patch_services_sub_backlight(sys_root)

        # 4. Cover display scaling: One UI 9 enforces a 320dp minimum cover
        #    width (840px at 420dpi). The Fold 3 cover is 832px, so it was
        #    upscaled to 840x2289. At 416dpi 832px is exactly 320dp; also lower
        #    the hardcoded 840px floor to 832px in services.jar.
        if self.patch_file_content(
            vendor_prop, r'^ro\.sf\.lcd_density=.*$', 'ro.sf.lcd_density=416'
        ):
            Logger.success("  [-] Set ro.sf.lcd_density=416 (832px cover == 320dp)")
        self.patch_services_cover_display_metrics(sys_root)

    def patch_file_content(self, filepath, pattern, replacement):
        if not filepath.exists():
            return False
        try:
            with open(filepath, "r", encoding="utf-8", errors="ignore") as f:
                content = f.read()
            new_content = re.sub(pattern, replacement, content, flags=re.MULTILINE)
            if new_content != content:
                with open(filepath, "w", encoding="utf-8") as f:
                    f.write(new_content)
                return True
        except Exception as e:
            Logger.warn(f"Error patching {filepath}: {e}")
        return False

    # --- Android 17 fake BPF loader stub fix -------------------------------
    # bpffake pins every netd/tethering program from a single 16-byte
    # template: "mov r0, 1; exit".  iptables' `-m bpf` treats a non-zero
    # return value as a match, so the pinned denylist program in netd's
    # bw_penalty_box chain matches *every* packet and the following
    # "-j REJECT --reject-with icmp-port-unreachable" rule kills all
    # cellular traffic on rmnet_data0 (mobile data connects and gets an IP
    # but nothing can leave the device; Wi-Fi is unaffected because that
    # chain only matches rmnet_data0).  Returning 0 turns these xt_bpf
    # matches into harmless no-matches.  The cgroup hooks are never
    # attached because libnetd_updatable_init is no-op'd, so 0 is safe.
    BPF_STUB_R1 = bytes.fromhex("b7000000010000009500000000000000")  # mov r0, 1; exit
    BPF_STUB_R0 = bytes.fromhex("b7000000000000009500000000000000")  # mov r0, 0; exit

    def patch_bpfloader_stubs(self, bpfloader_path):
        """Rewrite the fake loader's shared BPF stub template to return 0."""
        path = Path(bpfloader_path)
        if not path.exists():
            Logger.warn(f"  [!] {path} not found; skipping BPF stub patch")
            return False
        data = bytearray(path.read_bytes())
        count = data.count(self.BPF_STUB_R1)
        if count != 1:
            Logger.warn(
                f"  [!] Expected exactly one BPF stub template in {path.name}, found {count}; "
                "cellular data may still be rejected by netd's bw_penalty_box"
            )
            return False
        offset = data.find(self.BPF_STUB_R1)
        data[offset:offset + len(self.BPF_STUB_R1)] = self.BPF_STUB_R0
        tmp = path.with_name(path.name + ".tmp")
        with open(tmp, "wb") as f:
            f.write(data)
        os.chmod(tmp, 0o755)
        os.replace(tmp, path)
        Logger.success(
            "  [-] Patched fake BPF stubs to return 0 (no-match); "
            "netd bw_penalty_box will no longer REJECT cellular traffic"
        )
        return True

    # --- Android 17 tethering ringbuf shim ---------------------------------
    # The Android 17 tethering module calls nativeGetLocalNetAccessRingbufFd()
    # during ConnectivityService init. That routine expects the pinned map
    # /sys/fs/bpf/netd_shared/map_netd_local_net_note_op_ringbuf, which the 5.4
    # kernel cannot create (BPF_MAP_TYPE_RINGBUF landed in 5.8). On failure the
    # module LOG(FATAL)s, killing system_server. Replace the GetRingbuf/fcntl
    # prologue with eventfd(0, 0): an idle fd that is never readable, so no
    # ringbuf code ever runs while Java still receives a valid FileDescriptor.
    RINGBUF_SHIM_BUILD_ID = "ca9e5f8016202a5e6a8a149f066d4930"
    RINGBUF_SHIM_OFFSET = 0xDF18
    RINGBUF_SHIM_ORIG = bytes.fromhex("f21b0094001840b9c1808052e2031f2af21b0094")
    RINGBUF_SHIM_PATCH = bytes.fromhex("0000805201008052841c00941f2003d51f2003d5")
    # Second ringbuf path: LoopbackEventHandler::GetPoller() LOG(FATAL)s when
    # map_netd_loopback_access_ringbuf cannot be created. Skip its error branch
    # and make Start() return true immediately so no poller thread is spawned.
    RINGBUF_LOOPBACK_BRANCH_OFFSET = 0x11F8C
    RINGBUF_LOOPBACK_BRANCH_ORIG = bytes.fromhex("680a0035")
    RINGBUF_LOOPBACK_BRANCH_PATCH = bytes.fromhex("1f2003d5")
    RINGBUF_LOOPBACK_START_OFFSET = 0x12110
    RINGBUF_LOOPBACK_START_ORIG = bytes.fromhex("3f2303d5ff4301d1")
    RINGBUF_LOOPBACK_START_PATCH = bytes.fromhex("20008052c0035fd6")

    def _build_ringbuf_shim_lib(self, capex):
        """Extract, verify and patch libservice-connectivity.so. Returns bytes or None."""
        lib = None
        if capex.exists() and SEVENZIP_BIN:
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
                    [str(SEVENZIP_BIN), "x", "-y", str(payload_path),
                     "lib64/libservice-connectivity.so", f"-o{outdir}"],
                    stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
                cand = outdir / "lib64" / "libservice-connectivity.so"
                if res.returncode in (0, 1) and cand.exists():
                    lib = cand.read_bytes()
            except Exception as e:
                Logger.warn(f"  [!] Could not extract libservice-connectivity.so from APEX: {e}")
            finally:
                shutil.rmtree(tmpdir, ignore_errors=True)

        if lib is None:
            fallback = BIN_DIR / "tethering_libs" / "libservice-connectivity.so"
            if fallback.exists():
                lib = fallback.read_bytes()
        if lib is None:
            Logger.warn("  [!] Ringbuf shim: libservice-connectivity.so unavailable; skipping")
            return None

        build_id = elf_build_id(lib)
        if build_id != self.RINGBUF_SHIM_BUILD_ID:
            Logger.warn(f"  [!] Ringbuf shim: unexpected BuildId {build_id} "
                        f"(expected {self.RINGBUF_SHIM_BUILD_ID}); skipping")
            return None
        off = self.RINGBUF_SHIM_OFFSET
        if lib[off:off + len(self.RINGBUF_SHIM_ORIG)] != self.RINGBUF_SHIM_ORIG:
            Logger.warn("  [!] Ringbuf shim: unexpected bytes at patch offset; skipping")
            return None
        patched = bytearray(lib)
        patched[off:off + len(self.RINGBUF_SHIM_PATCH)] = self.RINGBUF_SHIM_PATCH

        extra_patches = (
            (self.RINGBUF_LOOPBACK_BRANCH_OFFSET, self.RINGBUF_LOOPBACK_BRANCH_ORIG,
             self.RINGBUF_LOOPBACK_BRANCH_PATCH, "loopback error branch"),
            (self.RINGBUF_LOOPBACK_START_OFFSET, self.RINGBUF_LOOPBACK_START_ORIG,
             self.RINGBUF_LOOPBACK_START_PATCH, "loopback Start()"),
        )
        for eoff, eorig, epatch, label in extra_patches:
            if patched[eoff:eoff + len(eorig)] != eorig:
                Logger.warn(f"  [!] Ringbuf shim: unexpected bytes at {label}; skipping")
                return None
            patched[eoff:eoff + len(epatch)] = epatch
        return bytes(patched)

    def inject_xml_feature(self, filepath, tag, value):
        if not filepath.exists():
            return
        try:
            with open(filepath, "r", encoding="utf-8", errors="ignore") as f:
                content = f.read()
            if f"<{tag}>" in content:
                content = re.sub(f"<{tag}>.*?</{tag}>", f"<{tag}>{value}</{tag}>", content)
            else:
                closing = "</SecFloatingFeatureSet>" if "</SecFloatingFeatureSet>" in content else "</FeatureSet>"
                if closing in content:
                    content = content.replace(closing, f"    <{tag}>{value}</{tag}>\n{closing}")
            with open(filepath, "w", encoding="utf-8") as f:
                f.write(content)
        except Exception as e:
            Logger.warn(f"Error injecting XML feature {tag} in {filepath}: {e}")

    def copy_tree_merge(self, src_dir, dst_dir, overwrite=True):
        if not src_dir.exists():
            return 0
        count = 0
        for root, dirs, files in os.walk(src_dir, followlinks=False):
            rel = Path(root).relative_to(src_dir)
            target_root = dst_dir / rel
            target_root.mkdir(parents=True, exist_ok=True)
            for f in files:
                if f == ".DS_Store" or f.startswith("._"):
                    continue
                s_file = Path(root) / f
                d_file = target_root / f
                if d_file.exists() or d_file.is_symlink():
                    if not overwrite:
                        continue
                    d_file.unlink(missing_ok=True)
                shutil.copy2(s_file, d_file, follow_symlinks=False)
                count += 1
        return count

    def stage_patch_and_debloat(self):
        Logger.header("STAGE 5: APPLY BOOT PATCHES, HARDWARE ADAPTATION, & DEBLOATING")
        if self.checkpoint.is_done("stage_patch_and_debloat") and not self.force_step == "patch":
            Logger.info("ROM already patched and debloated. Skipping stage.")
            return

        sys_root = self.fs_dir / "system" / "system"
        prod_root = self.fs_dir / "product" / "product"
        vendor_root = self.fs_dir / "vendor" / "vendor"
        odm_root = self.fs_dir / "odm" / "odm"

        # 1. Merge system_ext into system/system/system_ext
        sys_ext_src = self.fs_dir / "system_ext" / "system_ext"
        if not sys_ext_src.exists():
            sys_ext_src = self.fs_dir / "system_ext"

        sys_ext_dest = sys_root / "system_ext"
        if sys_ext_src.exists() and any(sys_ext_src.iterdir()):
            Logger.info("Merging system_ext into system/system/system_ext for Fold 3 compatibility...")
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

        # 2. Debloating (with System-as-Root and Product subfolder resolution)
        Logger.info("Executing comprehensive debloat...")
        purged_count = 0
        debloat_categories = self.config.get("debloat", {})

        for cat, patterns in debloat_categories.items():
            cat_purged = 0
            for pat in patterns:
                candidate_globs = [str(self.fs_dir / pat)]
                if pat.startswith("system/"):
                    candidate_globs.append(str(self.fs_dir / "system" / pat))
                elif pat.startswith("product/"):
                    candidate_globs.append(str(self.fs_dir / "product" / pat))
                matched = []
                for cg in candidate_globs:
                    matched.extend(glob.glob(cg))
                for m in set(matched):
                    m_path = Path(m)
                    if m_path.exists() or m_path.is_symlink():
                        if m_path.is_dir() and not m_path.is_symlink():
                            shutil.rmtree(m_path, ignore_errors=True)
                        else:
                            m_path.unlink(missing_ok=True)
                        purged_count += 1
                        cat_purged += 1
            if cat_purged > 0:
                Logger.info(f"  [-] Debloated {cat_purged} targets from category '{cat}'")

        # Disable incompatible Qualcomm HAL services from Snapdragon 8 Gen 2 / donor system_ext
        for qcc_rc in [
            sys_root / "system_ext/etc/init/vendor.qti.hardware.qccsyshal@1.2-service.rc",
            sys_root / "system_ext/etc/init/vendor.qti.qccsyshal_aidl-service.rc",
            self.fs_dir / "system_ext/system_ext/etc/init/vendor.qti.hardware.qccsyshal@1.2-service.rc",
            self.fs_dir / "system_ext/system_ext/etc/init/vendor.qti.qccsyshal_aidl-service.rc",
        ]:
            if qcc_rc.exists():
                qcc_rc.unlink(missing_ok=True)
                Logger.info(f"  [-] Removed incompatible Qualcomm service init script: {qcc_rc.name}")

        # Remove Fold 5 RRO overlay so Fold 3 RRO overlay takes precedence
        q5q_rro = prod_root / "overlay/framework-res__q5qxxx__auto_generated_rro_product.apk"
        if q5q_rro.exists():
            q5q_rro.unlink()
            Logger.info("  [-] Removed Fold 5 q5q RRO product overlay")

        Logger.success(f"Purged {purged_count} bloatware, telemetry, and Knox items total.")

        # 3. Inject Preserved Fold 3 Hardware Files (VNDK v30 APEX, q2q RRO, Camera data, Hardware .so libs, 30.0 SELinux mappings, Boot animation)
        preserve_dir = self.target_part_dir / "fold3_preserve"
        if preserve_dir.exists():
            Logger.info("Injecting preserved Fold 3 hardware adaptation files...")
            # For camera data, priv-app (GameDriver), and boot animation media, allow overwrite
            for item in ["cameradata", "priv-app", "media"]:
                p_item = preserve_dir / "system" / item
                if p_item.exists():
                    self.copy_tree_merge(p_item, sys_root / "system" / item, overwrite=True)
            # For system libraries and system_ext, ONLY copy missing files (never overwrite Android 17 binaries!)
            c1 = self.copy_tree_merge(preserve_dir / "system", sys_root / "system", overwrite=False)
            c2 = self.copy_tree_merge(preserve_dir / "system_ext", sys_root / "system_ext", overwrite=False)
            c3 = self.copy_tree_merge(preserve_dir / "product", prod_root, overwrite=True)

            # Explicitly copy 30.0 SELinux mapping files so they are always present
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
                        Logger.success(f"  [-] Injected Treble mapping: {part_key}/etc/selinux/mapping/{f.name}")

            Logger.success(f"Injected {c1 + c2 + c3} Fold 3 hardware files (including com.android.vndk.v30.apex & q2q RRO).")
        else:
            Logger.warn(f"Preserved Fold 3 directory not found at {preserve_dir}!")

        # 4. VINTF & VNDK v30 Compatibility Patches
        Logger.info("Patching VINTF manifests and compatibility matrices for VNDK v30 & Android 17...")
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
                Logger.success("  [-] Added <vendor-ndk><version>30</version></vendor-ndk> to system_ext VINTF manifest")

        vendor_matrix = vendor_root / "etc/vintf/compatibility_matrix.xml"
        if vendor_matrix.exists():
            self.patch_file_content(vendor_matrix, r'optional="false"', 'optional="true"')
            Logger.success("  [-] Relaxed vendor VINTF compatibility_matrix.xml requirements")

        # 4a. Allow the Fold 3 vendor manifest sepolicy version (30.0) in the Android 17
        # framework compatibility matrix. The vendor/ODM images still ship 30.0, but the
        # donor FCM only lists 31.0+. VintfObject.verifyBuildAtBoot() therefore fails with
        # "Sepolicy version 30.0 doesn't satisify the requirements" and the framework shows
        # the "There's an internal problem with your device" dialog on every boot.
        # Treble does not require the runtime kernel to match, so only the sepolicy list
        # needs the legacy level; the kernel FCM mismatch is not part of verifyBuildAtBoot().
        for fcm_name in ["compatibility_matrix.device.xml", "compatibility_matrix.xml"]:
            # In the unpacked system image, "etc" is an absolute symlink to /system/etc
            # which cannot be followed on the host, so use the real nested system/etc path.
            fcm_path = sys_root / "system/etc/vintf" / fcm_name
            if not fcm_path.exists():
                continue
            with open(fcm_path, "r", encoding="utf-8", errors="ignore") as f:
                fcm_text = f.read()
            if "<sepolicy-version>30.0</sepolicy-version>" in fcm_text:
                Logger.info(f"  [-] {fcm_name} already accepts sepolicy 30.0")
                continue
            new_fcm, count = re.subn(
                r"(<sepolicy>)",
                r"\1\n        <sepolicy-version>30.0</sepolicy-version>",
                fcm_text,
                count=1,
            )
            if count:
                with open(fcm_path, "w", encoding="utf-8") as f:
                    f.write(new_fcm)
                Logger.success(f"  [-] Added sepolicy 30.0 to {fcm_name} (fixes boot compatibility dialog)")
            else:
                Logger.warn(f"  [!] Could not locate <sepolicy> block in {fcm_name}")

        # 4b. Ensure default /vendor/etc/vintf/manifest.xml exists (Fold 3 Lahaina Snapdragon 888)
        # Qualcomm uses manifest_lahaina.xml and expects init script to set vendor.sku=lahaina;
        # cloning it directly guarantees servicemanager finds the device manifest immediately.
        vintf_dir = vendor_root / "etc/vintf"
        lahaina_manifest = vintf_dir / "manifest_lahaina.xml"
        default_manifest = vintf_dir / "manifest.xml"
        if lahaina_manifest.exists():
            shutil.copy2(lahaina_manifest, default_manifest)
            Logger.success("  [-] Cloned manifest_lahaina.xml to default vendor manifest.xml")

        # 4c. Hardcode Qualcomm SoC properties for Lahaina so VINTF & HALs initialize before scripts run
        vendor_props_to_add = [
            "ro.vendor.qti.soc_name=lahaina",
            "ro.vendor.qti.soc_model=SM8350",
            "ro.boot.product.vendor.sku=lahaina",
        ]
        for prop_f in [vendor_root / "build.prop", vendor_root / "default.prop"]:
            if prop_f.exists():
                with open(prop_f, "r", encoding="utf-8", errors="ignore") as f:
                    p_content = f.read()
                added = []
                for prop_line in vendor_props_to_add:
                    key = prop_line.split("=")[0]
                    if key not in p_content:
                        added.append(prop_line)
                if added:
                    with open(prop_f, "a", encoding="utf-8") as f:
                        f.write("\n" + "\n".join(added) + "\n")
                    Logger.success(f"  [-] Added Lahaina vendor SKU properties to {prop_f.name}")

        # 4d. Force Chromium apps off AppZygote. The Android 17 Rust zygote
        # aborts ("zygote-child" SIGABRT) while applying memory/freezer task
        # profiles on this 5.4 kernel; system_server then blocks in
        # waitForConnectionToZygote until the watchdog soft-reboots. AppZygote
        # is only a preload optimisation, so route startProcess() through the
        # normal zygote instead.
        self.patch_services_app_zygote_bypass(sys_root)

        # 4e. Fold 5 identity fixes: setup-wizard notice panel, About-phone
        #     device render, cover-display brightness and Fold 3 cover scaling.
        self.apply_fold5_identity_fixes(sys_root, vendor_root)

        # Ensure shell scripts in vendor/bin are executable (0755)
        for sh_file in (vendor_root / "bin").glob("*.sh"):
            try:
                sh_file.chmod(0o755)
            except Exception:
                pass

        # 5. SELinux CIL & Contexts Cross-Partition Compatibility Patches
        Logger.info("Applying SELinux CIL & context cross-partition fixes for secilc...")
        cil_30 = sys_root / "system_ext/etc/selinux/mapping/30.0.cil"
        if cil_30.exists():
            with open(cil_30, "r", encoding="utf-8") as f:
                cil_text = f.read()
            if "(typeattribute vendor_smcinvoke_device_30_0)" not in cil_text:
                cil_text = "(typeattribute vendor_smcinvoke_device_30_0)\n" + cil_text
                with open(cil_30, "w", encoding="utf-8") as f:
                    f.write(cil_text)
                Logger.success("  [-] Declared missing typeattribute vendor_smcinvoke_device_30_0 in 30.0.cil")

        # Remove stale precompiled_sepolicy on odm so init compiles fresh policy via secilc
        for precomp in odm_root.glob("etc/selinux/precompiled_sepolicy*"):
            precomp.unlink(missing_ok=True)
            Logger.info(f"  [-] Removed stale {precomp.name} from odm to force clean secilc compilation")

        # Resolve duplicate context definitions between Android 17 system/system_ext and Android 15 vendor
        sysext_prop_ctx = sys_root / "system_ext/etc/selinux/system_ext_property_contexts"
        if sysext_prop_ctx.exists():
            self.patch_file_content(
                sysext_prop_ctx,
                r'^(init\.svc\.vendor\.wvkprov_server_hal\s+.*)$',
                r'# \1'
            )

        for plat_fc in [
            sys_root / "system/etc/selinux/plat_file_contexts",
            self.fs_dir / "system/config/system_file_contexts"
        ]:
            if plat_fc.exists():
                self.patch_file_content(
                    plat_fc,
                    r'^(/data/vendor/gatekeeper\(/\.\*\)\?\s+.*)$',
                    r'# \1'
                )
                self.patch_file_content(
                    plat_fc,
                    r'bpfloader_platform_exec',
                    r'bpfloader_exec'
                )
                with open(plat_fc, "r", encoding="utf-8", errors="ignore") as f:
                    fc_data = f.read()
                if "/dev/ion" not in fc_data:
                    with open(plat_fc, "a", encoding="utf-8") as f:
                        f.write("\n/dev/ion.*		u:object_r:ion_device:s0\n/dev/qseecom.*		u:object_r:tee_device:s0\n")

        # 5b. SELinux & Linker Cleanup
        # Ensure no invalid placeholder ld.config.txt or precompiled_sepolicy files exist
        for bogus in [
            sys_root / "linkerconfig/ld.config.txt",
            sys_root / "system/linkerconfig/ld.config.txt",
            sys_root / "system/etc/selinux/precompiled_sepolicy",
            sys_root / "vendor/etc/selinux/precompiled_sepolicy",
        ]:
            if bogus.exists():
                bogus.unlink(missing_ok=True)
        vendor_mp = sys_root / "vendor"
        if vendor_mp.exists():
            for item in list(vendor_mp.iterdir()):
                if item.is_dir():
                    shutil.rmtree(item, ignore_errors=True)
                else:
                    item.unlink(missing_ok=True)
        else:
            vendor_mp.mkdir(mode=0o755, exist_ok=True)

        # 6. BPF Loader & Early Init Safety Patches for Fold 3 Linux 5.4 Kernel & Keymaster 4.0
        netbpf_rc = sys_root / "system/etc/init/netbpfload.rc"
        if netbpf_rc.exists():
            with open(netbpf_rc, "w", encoding="utf-8") as f:
                f.write(
                    "# 5 4 36 1 0 #\n"
                    "# Patched for Fold 3 Linux 5.4 kernel compatibility\n"
                    "service bpfloader /system/bin/bpfloader\n"
                    "    capabilities CHOWN SYS_ADMIN NET_ADMIN\n"
                    "    group root graphics network_stack net_admin net_bw_acct net_bw_stats net_raw system\n"
                    "    user root\n"
                    "    file /dev/kmsg w\n"
                    "    rlimit memlock 1073741824 1073741824\n"
                    "    seclabel u:r:bpfloader:s0\n"
                    "    oneshot\n"
                    "\n"
                    "on load-bpf-programs\n"
                    "    start bpfloader\n"
                    "    setprop bpf.progs_loaded 1\n"
                    "    start netd\n"
                    "\n"
                    "on property:bpf.progs_loaded=1\n"
                    "    start netd\n"
                )
            Logger.success("  [-] Patched netbpfload.rc: Configured bpfloader with valid header, trigger, and bpf.progs_loaded prop")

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
                    Logger.success(f"  [-] Patched {meminfo_path.name} to bypass netbpf anti-tamper abort check")

                # Patch ReadProcessGpuUsageKb and ReadGpuTotalUsageKb to safely return 0 on Linux 5.4 kernel
                # without aborting on missing/mismatched GPU BPF maps
                if "lib64" in str(meminfo_path):
                    import subprocess
                    try:
                        nm_out = subprocess.check_output(["nm", "-gD", str(meminfo_path)], text=True)
                        syms = {}
                        for line in nm_out.splitlines():
                            parts = line.split()
                            if len(parts) >= 3:
                                syms[parts[2]] = int(parts[0], 16)
                        # ReadProcessGpuUsageKb(pid, gpu_id, out): cbz x2, +8; str xzr, [x2]; mov x0, #0; ret
                        off_proc = syms.get("_ZN7android7meminfo21ReadProcessGpuUsageKbEjjPm")
                        if off_proc and off_proc + 16 <= len(so_bytes):
                            so_bytes[off_proc:off_proc+16] = bytes.fromhex("420000b45f0000f9000080d2c0035fd6")
                        # ReadGpuTotalUsageKb(out): cbz x0, +8; str xzr, [x0]; mov x0, #0; ret
                        off_tot = syms.get("_ZN7android7meminfo19ReadGpuTotalUsageKbEPm")
                        if off_tot and off_tot + 16 <= len(so_bytes):
                            so_bytes[off_tot:off_tot+16] = bytes.fromhex("400000b41f0000f9000080d2c0035fd6")
                        Logger.success(f"  [-] Patched {meminfo_path.name} GPU BPF usage functions to prevent system_server native abort")
                    except Exception as e:
                        Logger.warning(f"  [!] Failed to patch {meminfo_path.name} GPU functions: {e}")

                with open(meminfo_path, "wb") as f:
                    f.write(so_bytes)

        # Disable 'critical' on lmkd and perfmond to prevent fatal init panics
        lmkd_rc = sys_root / "system/etc/init/lmkd.rc"
        if lmkd_rc.exists():
            self.patch_file_content(lmkd_rc, r'^\s*critical\s*$', '# critical (disabled for ROM port stability)')
        perfmond_rc = sys_root / "system/etc/init/perfmond.rc"
        if perfmond_rc.exists():
            self.patch_file_content(perfmond_rc, r'^\s*critical\s*$', '# critical (disabled for ROM port stability)')

        # Restore clean netd binary if corrupted by earlier experimental patches
        netd_bin = sys_root / "system/bin/netd"
        if netd_bin.exists():
            with open(netd_bin, "rb") as f:
                netd_data = bytearray(f.read())

            # 1. Revert 0x95918-0x95920 if corrupted:
            # Original: 24 94 01 14 (b libnetd_updatable_init@plt) 55 03 00 d0 (adrp x21, 0xff000)
            if len(netd_data) > 0x95920 and netd_data[0x95918:0x95920] == bytes.fromhex("00008052c0035fd6"):
                netd_data[0x95918:0x95920] = bytes.fromhex("24940114550300d0")
                Logger.success("  [-] Reverted netd at 0x95918 to clean original branch and adrp instructions")

            # 2. Revert 0x959c0 if corrupted:
            # Original: fa 93 01 94 (bl libnetd_updatable_init@plt)
            if len(netd_data) > 0x959c4 and netd_data[0x959c0:0x959c4] == bytes.fromhex("00008052"):
                netd_data[0x959c0:0x959c4] = bytes.fromhex("fa930194")
                Logger.success("  [-] Reverted netd at 0x959c0 to clean bl libnetd_updatable_init instruction")

            # 3. Revert Controllers::init exit branch overrides if present
            for patch_off, old_b, clean_b in [
                (0xae638, bytes.fromhex("c2ffff17"), bytes.fromhex("20008052")),  # mov w0, #1
                (0xae660, bytes.fromhex("b8ffff17"), bytes.fromhex("40008052")),  # mov w0, #2
                (0xae688, bytes.fromhex("aeffff17"), bytes.fromhex("60008052")),  # mov w0, #3
                (0xae6cc, bytes.fromhex("9dffff17"), bytes.fromhex("80008052")),  # mov w0, #4
            ]:
                if patch_off + 4 <= len(netd_data) and netd_data[patch_off:patch_off+4] == old_b:
                    netd_data[patch_off:patch_off+4] = clean_b
                    Logger.success(f"  [-] Restored clean instruction at 0x{patch_off:x} in netd")

            # Restore original bytes at 0x8d714 if corrupted by legacy patch
            if len(netd_data) > 0x8d71c and netd_data[0x8d714:0x8d71c] == b"\x7b\x7a\x01\x94\x1f\x20\x03\xd5":
                netd_data[0x8d714:0x8d71c] = bytes.fromhex("4a55e1f2ebf301b2")

            # Stub the 8 Samsung controller initMaps() routines. The target 5.4 kernel
            # cannot support the BPF ringbuf/timer maps these controllers require, and
            # bpffake cannot provide the exact map geometries, so sem* controllers abort
            # netd inside BpfMapRO::abortOnMismatch. Each routine uses the sret convention
            # (x8 = &netdutils::Status); return EOPNOTSUPP with a zeroed message so
            # Controllers::init() logs the failure and continues instead of aborting.
            #
            # Stub: stp xzr,xzr,[x8] ; stp xzr,xzr,[x8,#16] ; mov w9,#95 ; str w9,[x8]
            #       mov w0,#95 ; ret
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
            if actual_build_id and actual_build_id != expected_netd_build_id:
                Logger.warning(
                    f"  [!] netd BuildId {actual_build_id} != expected {expected_netd_build_id}; "
                    "skipping Samsung initMaps stubs (offsets are build-specific)"
                )
            elif not actual_build_id:
                Logger.warning("  [!] Could not read netd BuildId; skipping Samsung initMaps stubs")
            else:
                stubbed = 0
                for stub_off, stub_name in samsung_initmaps.items():
                    if stub_off + len(netd_stub) > len(netd_data):
                        Logger.warning(f"  [!] netd stub offset 0x{stub_off:x} out of range, skipping")
                        continue
                    if netd_data[stub_off:stub_off+4] != paciasp and netd_data[stub_off:stub_off+len(netd_stub)] != netd_stub:
                        Logger.warning(f"  [!] netd {stub_name} at 0x{stub_off:x} does not start with paciasp, skipping")
                        continue
                    if netd_data[stub_off:stub_off+len(netd_stub)] == netd_stub:
                        stubbed += 1
                        continue
                    netd_data[stub_off:stub_off+len(netd_stub)] = netd_stub
                    stubbed += 1
                if stubbed:
                    Logger.success(f"  [-] Stubbed {stubbed}/8 Samsung controller initMaps routines in netd (EOPNOTSUPP)")

            with open(netd_bin, "wb") as f:
                f.write(netd_data)

        # Relax mremap in media.c2 seccomp policy to prevent SIGSYS
        c2_pol = vendor_root / "etc/seccomp_policy/samsung.software.media.c2-base-policy"
        if c2_pol.exists():
            self.patch_file_content(c2_pol, r'mremap:\s*arg3\s*==\s*3', 'mremap: 1')
            Logger.success("  [-] Patched samsung.software.media.c2-base-policy: allowed mremap")

        # Patch netd.rc: remove 'onrestart restart zygote', 'updatable', 'reboot_on_failure', and enable service
        netd_rc = sys_root / "system/etc/init/netd.rc"
        if netd_rc.exists():
            self.patch_file_content(netd_rc, r'^\s*onrestart restart zygote.*$', '# onrestart restart zygote (disabled to prevent zygote bootloop)')
            self.patch_file_content(netd_rc, r'^\s*updatable\s*$', '# updatable (disabled to prevent watchdog kill)')
            self.patch_file_content(netd_rc, r'^\s*reboot_on_failure\s+reboot,netd1shot-fail\s*$', '# reboot_on_failure reboot,netd1shot-fail')
            self.patch_file_content(netd_rc, r'service netd /system/bin/netd\n\s+disabled', 'service netd /system/bin/netd\n    # disabled (auto-started with class main)')
            with open(netd_rc, "r", encoding="utf-8") as f:
                nrc_text = f.read()
            if "on property:bpf.progs_loaded=1" not in nrc_text:
                nrc_text += (
                    "\non load-bpf-programs\n"
                    "    start netd\n\n"
                    "on property:bpf.progs_loaded=1\n"
                    "    start netd\n"
                )
                with open(netd_rc, "w", encoding="utf-8") as f:
                    f.write(nrc_text)
            Logger.success("  [-] Patched netd.rc: enabled netd service and added load-bpf-programs triggers")

        # Disable bootchecker to prevent infinite reset rescueparty reboot
        bootchecker_rc = sys_root / "system/etc/init/bootchecker.rc"
        if bootchecker_rc.exists():
            self.patch_file_content(bootchecker_rc, r'service bootchecker /system/bin/bootchecker', 'service bootchecker /system/bin/true')
            self.patch_file_content(bootchecker_rc, r'service bootchecker-bootc /system/bin/bootchecker --writebootc', 'service bootchecker-bootc /system/bin/true')
            self.patch_file_content(bootchecker_rc, r'^\s*restart bootchecker\s*$', '')
            Logger.success("  [-] Neutralized bootchecker.rc: replaced service with /system/bin/true")

        bootchecker_bin = sys_root / "system/bin/bootchecker"
        if bootchecker_bin.exists():
            bootchecker_bin.unlink(missing_ok=True)
            with open(bootchecker_bin, "w", encoding="utf-8") as f:
                f.write("#!/system/bin/sh\nexit 0\n")
            os.chmod(bootchecker_bin, 0o755)
            Logger.success("  [-] Replaced /system/bin/bootchecker with exit-0 stub")

        # Disable reboot_on_failure in vold.rc
        vold_rc = sys_root / "system/etc/init/vold.rc"
        if vold_rc.exists():
            self.patch_file_content(vold_rc, r'^\s*reboot_on_failure\s+reboot,vold-failed\s*$', '# reboot_on_failure reboot,vold-failed')
            Logger.success("  [-] Disabled reboot_on_failure in vold.rc")

        bpfloader_bin = sys_root / "system/bin/bpfloader"
        fake_bpf = BIN_DIR / "bpffake"
        if fake_bpf.exists():
            shutil.copy2(fake_bpf, bpfloader_bin)
            os.chmod(bpfloader_bin, 0o755)
            self.patch_bpfloader_stubs(bpfloader_bin)
            Logger.success("  [-] Installed Neva eBPF loader binary to /system/bin/bpfloader")

        # Inject standalone tethering libraries into system/lib64 so netd can dynamically link without APEX delay
        tethering_dir = BIN_DIR / "tethering_libs"
        if tethering_dir.exists():
            for lib_f in tethering_dir.glob("*.so"):
                dest = sys_root / "system/lib64" / lib_f.name
                shutil.copy2(lib_f, dest)
                os.chmod(dest, 0o644)
                # Patch libnetd_updatable_init in libnetd_updatable.so at 0x13980 to mov w0, #0; ret (00 00 80 52 c0 03 5f d6)
                if lib_f.name == "libnetd_updatable.so":
                    with open(dest, "rb") as f:
                        lnd_data = bytearray(f.read())
                    if len(lnd_data) > 0x13988:
                        lnd_data[0x13980:0x13988] = bytes.fromhex("00008052c0035fd6")
                        with open(dest, "wb") as f:
                            f.write(lnd_data)
                Logger.success(f"  [-] Injected standalone {lib_f.name} into /system/lib64 for netd linkage")

        # 6b. Patch all .rc files for unencrypted /data compatibility (encryption=Require -> encryption=None)
        Logger.info("Patching init .rc scripts for unencrypted /data, Keymaster 4.0 compatibility, and early boot logging...")
        rc_files = list((sys_root / "system/etc/init").glob("**/*.rc")) + \
                   list((sys_root / "system_ext/etc/init").glob("**/*.rc")) + \
                   list((vendor_root / "etc/init").glob("**/*.rc"))
        enc_patched_count = 0
        for rc_f in rc_files:
            p1 = self.patch_file_content(rc_f, r'\bencryption=(?:Require|DeleteIfNecessary|Attempt)\b(?:\s+key=[^\s]+)?', 'encryption=None')
            if p1:
                enc_patched_count += 1
        Logger.success(f"  [-] Normalized encryption=Require/DeleteIfNecessary -> encryption=None in {enc_patched_count} init .rc files")

        # 6c. Patch init.rc for Android 17 keystore.module_hash.sent, odsign, and persistent /cache/neva_boot.log logger
        main_init_rc = sys_root / "system/etc/init/hw/init.rc"
        if main_init_rc.exists():
            with open(main_init_rc, "r", encoding="utf-8", errors="ignore") as f:
                init_text = f.read()

            # Non-blocking vdc keymaster earlyBootEnded so init never deadlocks in post-fs-data
            init_text = init_text.replace(
                "    exec - system system -- /system/bin/vdc keymaster earlyBootEnded",
                "    exec_background - system system -- /system/bin/vdc keymaster earlyBootEnded"
            )
            init_text = init_text.replace(
                "exec - system system -- /system/bin/vdc keymaster earlyBootEnded",
                "exec_background - system system -- /system/bin/vdc keymaster earlyBootEnded"
            )
            # Ensure /dev/ion and /dev/qseecom have proper permissions for Keymaster/QSEECom/Sensors
            if "chmod 0666 /dev/ion" not in init_text:
                init_text = init_text.replace(
                    "on early-init\n",
                    "on early-init\n    chmod 0666 /dev/ion\n    chown system system /dev/ion\n    chmod 0666 /dev/qseecom\n    chown system drmrpc /dev/qseecom\n"
                )

            # Ensure bpf.progs_loaded is set and netd is started
            init_text = init_text.replace(
                "    trigger load-bpf-programs\n",
                "    trigger load-bpf-programs\n    setprop bpf.progs_loaded 1\n    setprop bpf.progs_loaded.netd 1\n    start netd\n"
            )
            # Ensure standalone ADB on boot
            init_text = init_text.replace("setprop persist.sys.usb.config mtp,adb", "setprop persist.sys.usb.config adb")
            init_text = init_text.replace("setprop sys.usb.config mtp,adb", "setprop sys.usb.config adb")
            if "setprop sys.usb.config adb" not in init_text:
                init_text = init_text.replace(
                    "on boot\n",
                    "on boot\n    setprop persist.sys.usb.config adb\n    setprop sys.usb.config adb\n    start netd\n"
                )

            # Pre-set keystore.module_hash.sent true so init never deadlocks waiting for KeyMint AIDL on Keymaster 4.0 vendor.
            # Remove any copies added by earlier runs so repeated patch runs stay idempotent.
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
            # Pre-set odsign properties so Keymaster 4.0 / fs-verity never blocks post-fs-data or zygote-start
            init_text = init_text.replace(
                "    start odsign\n\n    # Wait for odsign to be done with the key.\n    wait_for_prop odsign.key.done 1",
                "    setprop odsign.key.done 1\n    setprop odsign.verification.done 1\n    setprop odsign.verification.success 0\n    # start odsign\n    # wait_for_prop odsign.key.done 1"
            )
            init_text = init_text.replace(
                "    wait_for_prop odsign.verification.done 1",
                "    setprop odsign.verification.done 1"
            )

            # Inject persistent /cache/neva_boot.log logger service (runs in shell domain after /cache is mounted)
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
            Logger.success("  [-] Patched init.rc (keystore.module_hash.sent, odsign non-blocking, and /cache/neva/boot.log service)")

        # 6c2. Ringbuf shim for the Android 17 tethering module.
        # The 5.4 kernel can't create BPF_MAP_TYPE_RINGBUF, so the stock
        # libservice-connectivity.so LOG(FATAL)s in GetRingbuf() and kills
        # system_server. Install a patched copy that returns an idle eventfd
        # from nativeGetLocalNetAccessRingbufFd, then bind-mount it over the
        # dm-verity APEX copy before zygote starts.
        (sys_root / "system/etc/init/neva_connectivity.rc").unlink(missing_ok=True)
        # Never leave a libservice-connectivity.so in /system/lib64: the linker
        # would load it instead of the APEX copy, losing the tethering namespace
        # (libnetworkstats.so and friends live in /apex/com.android.tethering/lib64).
        (sys_root / "system/lib64/libservice-connectivity.so").unlink(missing_ok=True)
        tethering_capex = sys_root / "system/apex/com.google.android.tethering_compressed.apex"
        shim_lib = self._build_ringbuf_shim_lib(tethering_capex)
        if shim_lib is not None:
            shim_src_disk = sys_root / "system/lib64/libneva-ringbuf-shim.so"
            with open(shim_src_disk, "wb") as f:
                f.write(shim_lib)
            os.chmod(shim_src_disk, 0o644)
            shim_src = "/system/lib64/libneva-ringbuf-shim.so"
            shim_target = "/apex/com.android.tethering/lib64/libservice-connectivity.so"
            # Copy the mounted lib + mount table to /cache so the result can be
            # inspected from recovery even when system_server crashes afterwards.
            shim_verify = (
                "    exec - root root -- /system/bin/sh -c \""
                "mkdir -p /cache/neva; "
                f"cp {shim_target} /cache/neva/apex-lib-after-mount.so; "
                "cat /proc/self/mountinfo > /cache/neva/mountinfo.txt; "
                f"cmp -s {shim_src} {shim_target}; echo $? > /cache/neva/shim-cmp.txt\"\n"
            )
            shim_cmd = f"    mount none {shim_src} {shim_target} bind\n" + shim_verify
            # Primary: run immediately after apexd activates the APEXes, which is
            # before late-init triggers zygote-start. Property triggers for the
            # 'activated' transition proved unreliable on this init build.
            main_init_rc = sys_root / "system/etc/init/hw/init.rc"
            if main_init_rc.exists():
                with open(main_init_rc, "r", encoding="utf-8", errors="ignore") as f:
                    init_text = f.read()
                # Drop a previous copy of this block (mount + optional verify exec)
                # so repeated patch runs replace rather than duplicate it.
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
            # Fallback: 'ready' property triggers do fire on this init build. A
            # second bind mount of the same source is harmless if the first worked.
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
            os.chmod(shim_rc, 0o644)
            Logger.success("  [-] Installed libservice-connectivity ringbuf shim + init bind mount")

        # 6c3. Ensure /dev/ion and /dev/qseecom device permissions in system ueventd.rc
        system_ueventd = sys_root / "system/etc/ueventd.rc"
        if system_ueventd.exists():
            with open(system_ueventd, "r", encoding="utf-8", errors="ignore") as f:
                ueventd_text = f.read()
            if "/dev/ion" not in ueventd_text:
                ueventd_text += "\n/dev/ion                  0666   system     system\n/dev/qseecom              0666   system     drmrpc\n"
                with open(system_ueventd, "w", encoding="utf-8") as f:
                    f.write(ueventd_text)
                Logger.success("  [-] Added /dev/ion and /dev/qseecom permissions to system ueventd.rc")

        # 6d. Allow shell to write to /cache/neva in plat_sepolicy.cil so neva_bootlog never gets SELinux denied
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
                with open(plat_cil, "a", encoding="utf-8") as f:
                    f.write(shell_cache_rules)
                Logger.success("  [-] Injected ion_device allow rules and permissive domains into plat_sepolicy.cil")

        # 6d0. Developer Options writes persist.logd.logpersistd* from the Settings app
        # (android.uid.system -> system_app). Without this allow rule the property
        # write throws a RuntimeException and the whole Developer Options screen dies.
        if plat_cil.exists():
            with open(plat_cil, "r", encoding="utf-8", errors="ignore") as f:
                cil_text = f.read()
            if "(allow system_app logpersistd_logging_prop (property_service (set)))" not in cil_text:
                with open(plat_cil, "a", encoding="utf-8") as f:
                    f.write(
                        "\n(allow system_app logpersistd_logging_prop (property_service (set)))\n"
                        "(allow system_app logpersistd_logging_prop (file (read getattr map open)))\n"
                    )
                Logger.success("  [-] Allowed system_app to set logpersistd_logging_prop (Developer Options fix)")

        # 6d1. Allow init to bind-mount the ringbuf shim over the tethering APEX file.
        if plat_cil.exists():
            with open(plat_cil, "r", encoding="utf-8", errors="ignore") as f:
                cil_text = f.read()
            # 'apex_file' is not defined in this policy; the APEX lib is system_lib_file.
            new_cil = cil_text.replace("(allow init apex_file (file (mounton)))\n", "")
            if "(allow init system_lib_file (file (mounton)))" not in new_cil:
                new_cil = new_cil.rstrip("\n") + (
                    "\n\n(allow init system_lib_file (file (mounton)))\n"
                    "(typepermissive init)\n"
                )
            if new_cil != cil_text:
                with open(plat_cil, "w", encoding="utf-8") as f:
                    f.write(new_cil)
                Logger.success("  [-] Allowed init to bind-mount the tethering ringbuf shim")

        # 6d2. Precompile SELinux policy into vendor/etc/selinux/precompiled_sepolicy
        secilc_bin = BASE_DIR / "bin/secilc"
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
                str(self.fs_dir / "product/product/etc/selinux/product_sepolicy.cil"),
                str(self.fs_dir / "product/product/etc/selinux/mapping/30.0.cil"),
                str(self.fs_dir / "product/product/etc/selinux/mapping/30.0.compat.cil"),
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
                Logger.success(f"  [-] Precompiled SELinux policy ({precompiled_out.stat().st_size / (1024**2):.1f} MB) into vendor/etc/selinux/precompiled_sepolicy")
                for src_sha, name in [
                    (sys_root / "system/etc/selinux/plat_sepolicy_and_mapping.sha256", "precompiled_sepolicy.plat_sepolicy_and_mapping.sha256"),
                    (sys_root / "system_ext/etc/selinux/system_ext_sepolicy_and_mapping.sha256", "precompiled_sepolicy.system_ext_sepolicy_and_mapping.sha256"),
                    (self.fs_dir / "product/product/etc/selinux/product_sepolicy_and_mapping.sha256", "precompiled_sepolicy.product_sepolicy_and_mapping.sha256"),
                ]:
                    if src_sha.exists():
                        shutil.copy2(src_sha, vendor_sepolicy_dir / name)
                # Label precompiled_sepolicy in vendor_file_contexts
                v_fc = vendor_sepolicy_dir / "vendor_file_contexts"
                if v_fc.exists():
                    with open(v_fc, "r", encoding="utf-8", errors="ignore") as f:
                        fc_text = f.read()
                    if "precompiled_sepolicy" not in fc_text:
                        with open(v_fc, "a", encoding="utf-8") as f:
                            f.write("\n/(vendor|system/vendor)/etc/selinux/precompiled_sepolicy.* u:object_r:sepolicy_file:s0\n")
            else:
                Logger.warn(f"  [!] secilc precompilation exited with code {res.returncode}: {res.stderr}")

        # 6e. Enable early ADB in vendor init.qcom.usb.rc without waiting for sys.boot_completed=1
        qcom_usb_rc = vendor_root / "etc/init/hw/init.qcom.usb.rc"
        if qcom_usb_rc.exists():
            self.patch_file_content(
                qcom_usb_rc,
                r'^on property:sys\.boot_completed=1 && property:(sys\.usb\..*)$',
                r'on property:\1'
            )
            Logger.success("  [-] Enabled early USB ADB gadget in init.qcom.usb.rc prior to boot_completed")

        # 6f. Android 17 cgroups for the Linux 5.4 kernel.
        # The donor registers both cgroup2 controllers. The Fold 3 kernel has
        # memory available in cgroup2 (hierarchy 0) and freezer files available
        # on every non-root cgroup, so keep the real donor layout. Re-enable
        # controller activation (the donor ships MaxActivationDepth 0, which
        # would leave memory.* missing in the per-uid/per-pid groups and makes
        # libprocessgroup reject MemSoftLimit/MemSwappiness/FreezerState).
        # Without this, Chromium's AppZygote child aborts while applying its
        # task profiles, and system_server blocks in waitForConnectionToZygote
        # until the watchdog soft-reboots.
        Logger.info("Configuring cgroups2 controllers for Linux 5.4 (memory + freezer)...")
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
                    Logger.success("  [-] Restored Cgroups2.Controllers (freezer + memory, activation depth 3)")
                else:
                    Logger.info("  [-] Cgroups2.Controllers already configured")

        # Linux 5.4 has no schedtune controller. The Fold 3 vendor image still
        # ships /vendor/etc/cgroups.json declaring it, and init reads that file
        # in addition to /etc/cgroups.json. The unknown subsystem makes
        # SetupCgroups fail with EINVAL, which aborts controller activation and
        # leaves memory.* missing in every per-uid/per-pid cgroup.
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
                    vendor_cgroups.write_text(
                        json.dumps(vc_data, indent=2) + "\n", encoding="utf-8"
                    )
                    Logger.success(
                        "  [-] Dropped unsupported schedtune controller from /vendor/etc/cgroups.json"
                    )
                else:
                    vendor_cgroups.unlink()
                    Logger.success(
                        "  [-] Removed /vendor/etc/cgroups.json "
                        "(only declared schedtune, absent on Linux 5.4)"
                    )

        apexd_rc = sys_root / "system/etc/init/apexd.rc"
        if apexd_rc.exists():
            self.patch_file_content(apexd_rc, r'^(\s*reboot_on_failure\s+reboot,.*)$', r'    # \1')
            Logger.success("  [-] Patched apexd.rc to remove reboot_on_failure on apexd & apexd-bootstrap")

        # NOTE: libprocessgroup is intentionally left untouched. The previous
        # port stubbed createProcessGroup() to return 0, which prevented
        # /sys/fs/cgroup/{system,apps}/uid_*/pid_* from ever being created.
        # task_profiles then could not apply MemSoftLimit/MemSwappiness and
        # the Android 17 Rust zygote aborted its AppZygote child.

        if main_init_rc.exists():
            with open(main_init_rc, "r", encoding="utf-8", errors="ignore") as f:
                init_text = f.read()

            # Ensure cgroup v2 sys/app isolation directories are created
            # unconditionally in on early-init. Do NOT mount cgroup2 here:
            # libprocessgroup's SetupCgroups action runs before early-init and
            # mounts + activates the controllers (memory). A second mount on
            # top would hide that activation and break task profiles again.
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

            # Ensure /sys/fs/cgroup/system/uid_0 exists right before apexd-bootstrap starts
            apexd_bootstrap_prep = (
                "    mkdir /sys/fs/cgroup/system/uid_0 0750 system system\n"
                "    chown system system /sys/fs/cgroup/system/uid_0\n"
                "    chmod 0750 /sys/fs/cgroup/system/uid_0\n"
                "    exec_start apexd-bootstrap"
            )
            if "mkdir /sys/fs/cgroup/system/uid_0" not in init_text:
                init_text = init_text.replace("    exec_start apexd-bootstrap", apexd_bootstrap_prep, 1)

            # libprocessgroup's activation walk runs before /sys/fs/cgroup/system
            # and /sys/fs/cgroup/apps exist, so memory never reaches the per-uid
            # leaves and task profiles silently lose MemSoftLimit/MemSwappiness.
            # Enable it explicitly once the root hierarchy is mounted; cgroup v2
            # propagates this to already-created and future children.
            if "cgroup.subtree_control +memory" not in init_text:
                uid0_marker = "    chmod 0750 /sys/fs/cgroup/system/uid_0\n"
                subtree_writes = (
                    "    write /sys/fs/cgroup/system/cgroup.subtree_control +memory\n"
                    "    write /sys/fs/cgroup/apps/cgroup.subtree_control +memory\n"
                )
                if uid0_marker in init_text:
                    init_text = init_text.replace(
                        uid0_marker, uid0_marker + subtree_writes, 1
                    )

            # zygote_next (Android 17's native app zygote) uses libcap to walk
            # every capability number known to Android 17 user space (0..40) and
            # aborts the child as soon as prctl(PR_CAPBSET_READ/DROP, cap) fails.
            # Kernels older than 5.9 (Fold3: 5.4, CAP_LAST_CAP=37) reject the
            # CAP_PERFMON/BPF/CHECKPOINT_RESTORE numbers with EINVAL, so every
            # native-service child died with SIGABRT before it could attach:
            #   "Failed to check capability bound: GetCapBoundFailure(EINVAL)"
            # The AOSP C++ zygote tolerates the same EINVAL, so preload a shim
            # that reports capabilities this kernel does not implement as absent
            # and lets the bounding-set drop loop complete.
            zygote_next_rc = sys_root / "system/etc/init/zygote_next.rc"
            compat_lib_src = BASE_DIR / "assets" / "zygote_cap_compat" / "libzygote_cap_compat.so"
            compat_lib_dst = sys_root / "system/lib64/libzygote_cap_compat.so"
            if zygote_next_rc.exists() and compat_lib_src.exists():
                compat_lib_dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(compat_lib_src, compat_lib_dst)
                os.chmod(compat_lib_dst, 0o644)
                rc_text = zygote_next_rc.read_text(encoding="utf-8", errors="ignore")
                if "libzygote_cap_compat.so" not in rc_text:
                    rc_text = rc_text.replace(
                        "    socket zygote_next seqpacket 660 root system\n",
                        "    socket zygote_next seqpacket 660 root system\n"
                        "    setenv LD_PRELOAD /system/lib64/libzygote_cap_compat.so\n",
                        1,
                    )
                    zygote_next_rc.write_text(rc_text, encoding="utf-8")
                    Logger.success("  [-] Installed zygote_next kernel capability compat shim")

            # Remove reboot_on_failure from boringssl self test
            init_text = re.sub(r'^[ \t]*reboot_on_failure[ \t]+reboot,boringssl-self-check-failed', r'    # reboot_on_failure reboot,boringssl-self-check-failed', init_text, flags=re.MULTILINE)

            # Ensure bpfloader execution in on load-bpf-programs to pin ClatCoordinator and netd eBPF maps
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
                    "    chown root system /sys/fs/bpf/netd_shared\n", 1)

            # Ensure on bpf-progs-loaded also sets bpf.progs_loaded property to unblock lmkd
            if "on bpf-progs-loaded\n    setprop bpf.progs_loaded 1" not in init_text:
                init_text = init_text.replace(
                    "on bpf-progs-loaded\n",
                    "on bpf-progs-loaded\n"
                    "    setprop bpf.progs_loaded 1\n", 1)

            # Ensure /dev/freezer root and subdirectories have permissions for system to thaw/unfreeze processes
            init_text = init_text.replace(
                "    chown system system /dev/freezer/cgroup.procs\n",
                "    chown system system /dev/freezer/cgroup.procs\n"
                "    chmod 0664 /dev/freezer/cgroup.procs\n"
                "    chmod 0775 /dev/freezer\n"
            )

            with open(main_init_rc, "w", encoding="utf-8") as f:
                f.write(init_text)
            Logger.success("  [-] Injected cgroup v2 sys/app directories, bpfloader bypass, safe boringssl test, and freezer permissions into init.rc")

        # 6d. Patch vendor hardware init scripts (init.q2q.rc) for cgroup freezer permissions
        for q2q_rc in self.fs_dir.glob("vendor/vendor/etc/init/hw/init*.rc"):
            try:
                with open(q2q_rc, "r", encoding="utf-8", errors="ignore") as f:
                    q2q_text = f.read()
                orig_q2q_text = q2q_text
                # Ensure /dev/freezer/cgroup.procs and thaw permissions
                q2q_text = q2q_text.replace(
                    "    chown system system /dev/freezer\n",
                    "    chown system system /dev/freezer\n"
                    "    chown system system /dev/freezer/cgroup.procs\n"
                    "    chmod 0664 /dev/freezer/cgroup.procs\n"
                    "    chmod 0775 /dev/freezer\n"
                )
                q2q_text = q2q_text.replace(
                    "    chmod 0644 /dev/freezer/thaw/cgroup.procs\n",
                    "    chmod 0664 /dev/freezer/thaw/cgroup.procs\n"
                    "    chmod 0664 /dev/freezer/thaw/tasks\n"
                    "    chmod 0664 /dev/freezer/thaw/freezer.state\n"
                )
                if q2q_text != orig_q2q_text:
                    with open(q2q_rc, "w", encoding="utf-8") as f:
                        f.write(q2q_text)
                    Logger.success(f"  [-] Patched {q2q_rc.relative_to(self.fs_dir)} with freezer thaw permissions")
            except Exception as e:
                Logger.warning(f"  [!] Failed to patch {q2q_rc.name}: {e}")


        # 7. Patch Fstab (Disable Encryption, AVB, Verity, Read-Only - single-line safe!)
        Logger.info("Patching fstab entries to disable AVB, dm-verity, and forced encryption...")
        fstab_files = list(self.fs_dir.glob("**/fstab.*"))
        for fstab in fstab_files:
            Logger.info(f"  [-] Patching {fstab.relative_to(self.fs_dir)}")
            # Remove system_ext mount entry since it is merged into system
            self.patch_file_content(fstab, r'^[ \t]*system_ext[ \t]+[^\r\n]*[\r\n]*', '')
            # Ensure dynamic partitions mount as erofs (single-line character classes only!)
            self.patch_file_content(
                fstab,
                r'^([ \t]*(?:system|vendor|product|odm)[ \t]+/[^ \t\r\n]+[ \t]+)ext4[ \t]+[^ \t\r\n]+',
                r'\1erofs ro'
            )
            self.patch_file_content(fstab, r',?avb_keys=[^, \t\r\n]+', '')
            self.patch_file_content(fstab, r',?avb=[^, \t\r\n]+', '')
            self.patch_file_content(fstab, r',avb,', ',')
            self.patch_file_content(fstab, r',avb(?=[ \t\r\n]|$)', '')
            self.patch_file_content(fstab, r',?fileencryption=[^, \t\r\n]+', '')
            self.patch_file_content(fstab, r',?metadata_encryption=[^, \t\r\n]+', '')
            self.patch_file_content(fstab, r',?inlinecrypt', '')
            self.patch_file_content(fstab, r',?wrappedkey', '')
            self.patch_file_content(fstab, r',?keydirectory=[^, \t\r\n]+', '')
            # Clean duplicate or trailing commas on mount flags
            self.patch_file_content(fstab, r',,+', ',')
            self.patch_file_content(fstab, r',([ \t])', r'\1')

        # 7b. Ensure fstab.qcom and fstab.emmc match fstab.default so mount_all always succeeds
        fstab_default = vendor_root / "etc/fstab.default"
        if fstab_default.exists():
            for fstab_copy_name in ["fstab.qcom", "fstab.emmc"]:
                shutil.copy2(fstab_default, vendor_root / f"etc/{fstab_copy_name}")
                Logger.success(f"  [-] Synced /vendor/etc/{fstab_copy_name} from patched fstab.default")

        # 8. Floating Feature & CSC Feature Injection
        Logger.info("Injecting One UI floating features (Fold 3 hardware matrix, call recording, app lock)...")
        xml_files = list(self.fs_dir.glob("**/floating_feature.xml")) + list(self.fs_dir.glob("**/cscfeature.xml"))
        for xml in xml_files:
            Logger.info(f"  [-] Patching {xml.relative_to(self.fs_dir)}")
            for k, v in self.config.get("floating_features", {}).items():
                self.inject_xml_feature(xml, k, v)

        # 9. Build.prop Tweaks & NEVA Branding
        Logger.info("Injecting build.prop optimizations, Knox bypass, and ADB enablement...")
        prop_files = list(self.fs_dir.glob("**/build.prop")) + list(self.fs_dir.glob("**/default.prop"))
        tweaks_str = "\n" + "\n".join(self.config.get("build_prop_tweaks", [])) + "\n"

        for prop in prop_files:
            Logger.info(f"  [-] Modifying {prop.relative_to(self.fs_dir)}")
            self.patch_file_content(prop, r'^persist\.sys\.usb\.config=.*$', 'persist.sys.usb.config=adb')
            self.patch_file_content(prop, r'^ro\.adb\.secure=.*$', 'ro.adb.secure=0')
            self.patch_file_content(prop, r'^ro\.debuggable=.*$', 'ro.debuggable=1')
            with open(prop, "r", encoding="utf-8", errors="ignore") as f:
                p_text = f.read()
            if " | NevaOS" not in p_text:
                self.patch_file_content(prop, r'^(ro\.build\.display\.id=[^|\r\n]*)(?: \| [^\r\n]*)?', r'\1 | NevaOS')
            if "=== NEVA OPTIMIZATIONS & TWEAKS ===" not in p_text:
                with open(prop, "a", encoding="utf-8") as f:
                    f.write(tweaks_str)

        # 10. Inject custom (iOS) emoji font if present.
        # fonts.xml lists SamsungColorEmoji.ttf as the first und-Zsye family,
        # so overwriting both it and NotoColorEmoji.ttf replaces the stock
        # Android/Samsung emoji set with the custom font.
        emoji_font = BASE_DIR / "assets" / "NotoColorEmoji.ttf"
        if not emoji_font.exists():
            emoji_font = BASE_DIR / "NotoColorEmoji.ttf"  # legacy location
        if not emoji_font.exists():
            Logger.warn("  [!] Custom emoji font not found (assets/NotoColorEmoji.ttf); keeping stock emoji fonts")
        else:
            font_dir = sys_root / "system/fonts"
            if not font_dir.exists():
                Logger.warn(f"  [!] Emoji font directory missing: {font_dir}")
            else:
                try:
                    with open(emoji_font, "rb") as ef:
                        magic = ef.read(4)
                    # TrueType (0x00010000), 'true', 'OTTO' (CFF), 'ttcf' (collection)
                    if magic not in (b"\x00\x01\x00\x00", b"true", b"OTTO", b"ttcf"):
                        raise ValueError(f"invalid font magic {magic!r}")
                    Logger.info(
                        f"Injecting custom emoji font ({emoji_font.name}, "
                        f"{emoji_font.stat().st_size / (1024 ** 2):.1f} MB)..."
                    )
                    for dst_name in ("NotoColorEmoji.ttf", "SamsungColorEmoji.ttf"):
                        dst = font_dir / dst_name
                        # copyfile (not copy2): never propagate the asset's macOS
                        # com.apple.quarantine xattr into the build tree. mkfs.erofs
                        # on macOS segfaults (exit -11) while finalizing the system
                        # image if the injected font carries that xattr.
                        shutil.copyfile(emoji_font, dst)
                        os.chmod(dst, 0o644)
                    Logger.success("Emoji fonts injected successfully (NotoColorEmoji.ttf + SamsungColorEmoji.ttf).")
                except Exception as e:
                    Logger.warn(f"  [!] Emoji font injection failed: {e}")

        # 10b. Add librepods to hidden API whitelist for BluetoothDevice metadata access
        whitelist_xml = sys_root / "system/etc/sysconfig/hiddenapi-package-whitelist.xml"
        if whitelist_xml.exists():
            try:
                with open(whitelist_xml, "r", encoding="utf-8") as f:
                    whitelist_content = f.read()
                if 'me.kavishdevar.librepods' not in whitelist_content:
                    # Insert before closing </config> tag
                    whitelist_content = whitelist_content.replace(
                        '</config>',
                        '  <hidden-api-whitelisted-app package="me.kavishdevar.librepods" />\n</config>'
                    )
                    with open(whitelist_xml, "w", encoding="utf-8") as f:
                        f.write(whitelist_content)
                    Logger.success('  [-] Added librepods to hidden API whitelist for Bluetooth metadata access')
            except Exception as e:
                Logger.warn(f"Failed to patch hidden API whitelist: {e}")

        # 10c. Patch SDHMS (SamsungDeviceHealthManagerService) to silence SSRM warning popup
        sdhms_apk = sys_root / "system/priv-app/SamsungDeviceHealthManagerService/SamsungDeviceHealthManagerService.apk"
        if sdhms_apk.exists():
            try:
                import io, zipfile, zlib, hashlib
                with open(sdhms_apk, "rb") as f:
                    apk_bytes = f.read()
                zin = zipfile.ZipFile(io.BytesIO(apk_bytes))
                dex_bytes = bytearray(zin.read("classes.dex"))
                # Method Lo5/s0;->J showAlert starts at code_off 0x12cf88 (insns at 0x12cf98)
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
                    Logger.success("  [-] Patched SamsungDeviceHealthManagerService.apk: Suppressed SSRM debug dialog popup")
            except Exception as e:
                Logger.warn(f"Failed to patch SDHMS apk: {e}")

        # 10d. Bundle LibrePods APK as privileged system app
        librepods_apk_src = BASE_DIR / "librepods" / "LibrePods-FOSS-v1.0.4-100040301-release.apk"
        if not librepods_apk_src.exists():
            librepods_apk_src = BASE_DIR / ".." / "librepods" / "LibrePods-FOSS-v1.0.4-100040301-release.apk"
        if librepods_apk_src.exists():
            librepods_dir = prod_root / "priv-app" / "LibrePods"
            librepods_dir.mkdir(parents=True, exist_ok=True)
            librepods_apk_dst = librepods_dir / "LibrePods.apk"
            shutil.copyfile(librepods_apk_src, librepods_apk_dst)
            os.chmod(librepods_apk_dst, 0o644)
            Logger.success("  [-] Bundled LibrePods APK in product/priv-app/LibrePods/")

            # Create privapp permissions for LibrePods
            perm_dir = prod_root / "etc" / "permissions"
            perm_dir.mkdir(parents=True, exist_ok=True)
            perm_file = perm_dir / "privapp-permissions-librepods.xml"
            perm_content = '''<?xml version="1.0" encoding="utf-8"?>
<!-- LibrePods privileged permissions -->
<permissions>
    <privapp-permissions package="me.kavishdevar.librepods">
        <permission name="android.permission.BLUETOOTH_PRIVILEGED" />
        <permission name="android.permission.BLUETOOTH_CONNECT" />
        <permission name="android.permission.BLUETOOTH_SCAN" />
        <permission name="android.permission.ACCESS_FINE_LOCATION" />
        <permission name="android.permission.ACCESS_COARSE_LOCATION" />
        <permission name="android.permission.BLUETOOTH_ADVERTISE" />
        <permission name="android.permission.BLUETOOTH_MANAGE" />
    </privapp-permissions>
</permissions>
'''
            perm_file.write_text(perm_content, encoding="utf-8")
            Logger.success("  [-] Created privapp-permissions-librepods.xml")
        else:
            Logger.warn(f"  [!] LibrePods APK not found at {librepods_apk_src}")

        # 11. macOS Artifact Sanitization
        Logger.info("Sanitizing macOS artifacts (.DS_Store, ._*) across filesystem trees...")
        for ds in self.fs_dir.glob("**/.DS_Store"):
            ds.unlink(missing_ok=True)
        for dot_und in self.fs_dir.glob("**/._*"):
            dot_und.unlink(missing_ok=True)

        self.checkpoint.mark_done("stage_patch_and_debloat")
        # Invalidate downstream repack and super builds so filesystem changes are always rebuilt
        self.checkpoint.state.setdefault("stage_repack_partitions", {})["completed"] = False
        self.checkpoint.state.setdefault("stage_build_super", {})["completed"] = False
        self.checkpoint.save()

        Logger.info("  [DEBUG] SELinux policy file processing completed")
    def find_partition_subfolder(self, part_name):
        base_part = self.fs_dir / part_name
        sub_folder = base_part / part_name
        if sub_folder.exists() and sub_folder.is_dir():
            return sub_folder
        return base_part

    def build_complete_erofs_configs(self, part_name, src_dir):
        """
        Builds a 100% complete, deduplicated fs_config and file_contexts for mkfs.erofs.
        - For 'system' (System-as-Root, mounted at /):
          fs_config paths have no partition prefix (e.g. 'system/bin/init', 'init', 'system_ext/bin/hwservicemanager').
          file_contexts combines plat_file_contexts + system_ext_file_contexts.
        - For 'product', 'vendor', 'odm' (mounted at /<part_name>):
          fs_config paths are prefixed with '<part_name>/' (e.g. 'product/app', 'vendor/bin/hw').
          file_contexts uses the partition's file_contexts.
        - Walks src_dir to purge any stray .DS_Store/._* files and auto-populates default
          uid/gid/mode entries for any newly injected files so mkfs.erofs never fails lookup!
        """
        fs_map = {}

        def load_fs_file(fs_file, strip_prefix=None):
            if not fs_file or not fs_file.exists():
                return
            with open(fs_file, "r", encoding="utf-8", errors="ignore") as f:
                for line in f:
                    parts = line.strip().split()
                    if len(parts) < 4:
                        continue
                    p_raw, uid, gid, mode = parts[:4]
                    p_norm = p_raw.strip("/")
                    if strip_prefix and p_norm.startswith(strip_prefix + "/"):
                        p_norm = p_norm[len(strip_prefix) + 1:]
                    elif strip_prefix and p_norm == strip_prefix:
                        p_norm = ""
                    cap = None
                    if len(parts) >= 5 and (parts[4].startswith("0x") or parts[4].startswith("capabilities=") or parts[4].isdigit()):
                        cap = parts[4] if parts[4].startswith("capabilities=") else f"capabilities={parts[4]}"
                    fs_map[p_norm] = (uid, gid, mode, cap)

        base_cfg = self.fs_dir / part_name / "config" / f"{part_name}_fs_config"
        load_fs_file(base_cfg, strip_prefix=part_name)

        if part_name == "system":
            sysext_cfg = self.fs_dir / "system_ext" / "config" / "system_ext_fs_config"
            load_fs_file(sysext_cfg, strip_prefix=None)

        clean_fs_path = WORK_DIR / f"clean_{part_name}_fs_config"
        out_lines = []
        root_uid, root_gid, root_mode, root_cap = fs_map.get("", ("0", "0", "0755", None))
        out_lines.append(f"/ {root_uid} {root_gid} {root_mode}\n")
        if part_name != "system":
            out_lines.append(f"{part_name} {root_uid} {root_gid} {root_mode}\n")

        seen_paths = {"/", part_name if part_name != "system" else ""}

        # Walk src_dir to ensure every single entry on disk has a valid fs_config line
        for root, dirs, files in os.walk(src_dir, followlinks=False):
            # Remove macOS metadata files before mkfs.erofs sees them
            for d in list(dirs):
                if d == ".DS_Store" or d.startswith("._"):
                    shutil.rmtree(Path(root) / d, ignore_errors=True)
                    dirs.remove(d)
            for fn in list(files):
                if fn == ".DS_Store" or fn.startswith("._"):
                    (Path(root) / fn).unlink(missing_ok=True)
                    files.remove(fn)

            rel_root = Path(root).relative_to(src_dir)
            rel_root_str = "" if str(rel_root) == "." else str(rel_root)

            all_items = [(d, True, (Path(root) / d).is_symlink()) for d in dirs] + \
                        [(fn, False, (Path(root) / fn).is_symlink()) for fn in files]

            for name, is_dir, is_sym in all_items:
                rel_p = f"{rel_root_str}/{name}".lstrip("/")
                if rel_p in fs_map:
                    uid, gid, mode, cap = fs_map[rel_p]
                else:
                    in_bin = "/bin/" in f"/{rel_p}/" or "/xbin/" in f"/{rel_p}/"
                    uid = "0"
                    gid = "2000" if (in_bin or is_dir and rel_p.endswith(("/bin", "/xbin"))) else "0"
                    if is_sym:
                        mode = "0777"
                    elif is_dir or in_bin:
                        mode = "0755"
                    else:
                        mode = "0644"
                    cap = None

                cfg_path = rel_p if part_name == "system" else f"{part_name}/{rel_p}"
                if cfg_path not in seen_paths:
                    seen_paths.add(cfg_path)
                    if cap:
                        out_lines.append(f"{cfg_path} {uid} {gid} {mode} {cap}\n")
                    else:
                        out_lines.append(f"{cfg_path} {uid} {gid} {mode}\n")

        # Also include any remaining entries from fs_map in case mkfs.erofs queries them
        for rel_p, (uid, gid, mode, cap) in fs_map.items():
            if not rel_p:
                continue
            cfg_path = rel_p if part_name == "system" else f"{part_name}/{rel_p}"
            if cfg_path not in seen_paths:
                seen_paths.add(cfg_path)
                if cap:
                    out_lines.append(f"{cfg_path} {uid} {gid} {mode} {cap}\n")
                else:
                    out_lines.append(f"{cfg_path} {uid} {gid} {mode}\n")

        with open(clean_fs_path, "w", encoding="utf-8") as f:
            f.writelines(out_lines)

        # Build clean file_contexts
        clean_fc_path = WORK_DIR / f"clean_{part_name}_file_contexts"
        fc_sources = []
        if part_name == "system":
            plat_fc = src_dir / "system/etc/selinux/plat_file_contexts"
            sysext_fc = src_dir / "system_ext/etc/selinux/system_ext_file_contexts"
            if plat_fc.exists():
                fc_sources.append(plat_fc)
            if sysext_fc.exists():
                fc_sources.append(sysext_fc)
        else:
            # Always include plat_file_contexts first for product so base /(product|system/product)(/.*)? rules apply
            if part_name == "product":
                sys_fc = WORK_DIR / "clean_system_file_contexts"
                plat_fc = self.fs_dir / "system/system/system/etc/selinux/plat_file_contexts"
                if sys_fc.exists():
                    fc_sources.append(sys_fc)
                elif plat_fc.exists():
                    fc_sources.append(plat_fc)
            cfg_fc = self.fs_dir / part_name / "config" / f"{part_name}_file_contexts"
            etc_fc = src_dir / f"etc/selinux/{part_name}_file_contexts"
            if cfg_fc.exists():
                fc_sources.append(cfg_fc)
            if etc_fc.exists():
                fc_sources.append(etc_fc)

        fc_lines = []
        seen_fc = set()
        for src_fc in fc_sources:
            with open(src_fc, "r", encoding="utf-8", errors="ignore") as f:
                for line in f:
                    s = line.strip()
                    if not s or s.startswith("#"):
                        continue
                    parts = s.split()
                    if len(parts) >= 2 and parts[-1].startswith("u:object_r:"):
                        if s not in seen_fc:
                            seen_fc.add(s)
                            fc_lines.append(f"{parts[0]} {parts[-1]}\n")

        if part_name == "system":
            fc_lines = [re.sub(r'bpfloader_platform_exec', 'bpfloader_exec', line) for line in fc_lines]

        with open(clean_fc_path, "w", encoding="utf-8") as f:
            f.writelines(fc_lines)

        return clean_fc_path, clean_fs_path

    def pack_partition_image(self, part_name, out_img):
        src_dir = self.find_partition_subfolder(part_name)
        clean_fc, clean_fs = self.build_complete_erofs_configs(part_name, src_dir)

        out_img.unlink(missing_ok=True)
        Logger.info(f"Repacking partition '{part_name}' with mkfs.erofs (with SELinux contexts & fs_config)...")

        # Use standard lz4 compression and single-worker on macOS to prevent mkfs.erofs
        # multi-threaded buffer race conditions / segfaults (exit -11) on large binaries
        comp_algo = "lz4"

        cmd = [
            str(MKFS_EROFS_BIN),
            "--workers=1",
            "-z", comp_algo,
        ]
        # System-as-Root is mounted at '/', whereas product/vendor/odm are mounted at '/<part_name>'
        if part_name != "system":
            cmd.extend(["--mount-point", f"/{part_name}"])

        cmd.extend([
            "--file-contexts", str(clean_fc),
            "--fs-config-file", str(clean_fs),
            str(out_img),
            str(src_dir)
        ])

        t0 = time.time()
        max_attempts = 5

        for attempt in range(1, max_attempts + 1):
            if attempt > 1:
                Logger.info(f"Retrying mkfs.erofs for '{part_name}' (attempt {attempt}/{max_attempts})...")

            res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            # On macOS, mkfs.erofs has known ASLR/heap pointer jitter causing non-deterministic
            # segfaults (-11), or exiting after writing 'Build completed.' before a teardown
            # free() abort (SIGABRT 134 or SIGSEGV -11). Such aborts can leave one or more
            # files with corrupted/truncated compressed clusters, so never trust the exit
            # status alone: validate the resulting image with fsck.erofs before accepting it.
            built = res.returncode == 0 or (
                "Build completed." in (res.stdout or "")
                or "Build completed." in (res.stderr or "")
            )
            if built and out_img.exists() and out_img.stat().st_size > 0:
                if self.verify_erofs_image(out_img):
                    if res.returncode != 0:
                        Logger.warn(
                            f"mkfs.erofs for '{part_name}' exited {res.returncode} after completing; "
                            "fsck.erofs validation passed, accepting image."
                        )
                    break
                Logger.warn(
                    f"mkfs.erofs for '{part_name}' produced an invalid image (exit {res.returncode}); retrying..."
                )
                out_img.unlink(missing_ok=True)

            if attempt < max_attempts:
                time.sleep(1)
            else:
                Logger.error(
                    f"mkfs.erofs failed for '{part_name}' after {max_attempts} attempts "
                    f"(exit {res.returncode}):\n{res.stderr or res.stdout}"
                )
                sys.exit(1)

        sz_mb = out_img.stat().st_size / (1024**2)
        Logger.success(f"Repacked {part_name}.img successfully ({sz_mb:.1f} MB in {time.time() - t0:.1f}s)")

    def verify_erofs_image(self, img_path):
        """Validate an EROFS image with fsck.erofs. Returns True only when it is consistent."""
        if not FSCK_EROFS_BIN:
            Logger.warn("fsck.erofs not found; cannot validate image integrity after mkfs")
            return False
        try:
            res = subprocess.run(
                [FSCK_EROFS_BIN, str(img_path)],
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=600,
            )
        except (OSError, subprocess.TimeoutExpired) as e:
            Logger.warn(f"fsck.erofs validation failed to run: {e}")
            return False
        if res.returncode != 0:
            detail = [l for l in (res.stdout or "").splitlines() if l.strip()][-3:]
            Logger.warn(f"fsck.erofs reports {img_path.name} is invalid (exit {res.returncode})")
            for line in detail:
                Logger.warn(f"    {line}")
            return False
        return True

    def stage_repack_partitions(self):
        Logger.header("STAGE 6: REPACK INDIVIDUAL PARTITIONS")
        if self.checkpoint.is_done("stage_repack_partitions") and not self.force_step == "repack":
            all_exist = all((self.repacked_dir / f"{p}.img").exists() and (self.repacked_dir / f"{p}.img").stat().st_size > 0 for p in ["system", "product", "vendor", "odm"])
            if all_exist:
                Logger.info("All partition images already repacked. Skipping stage.")
                return

        self.repacked_dir.mkdir(parents=True, exist_ok=True)

        partitions = ["system", "product", "vendor", "odm"]
        for p in partitions:
            out_img = self.repacked_dir / f"{p}.img"
            if out_img.exists() and out_img.stat().st_size > 0 and self.checkpoint.is_done("stage_repack_partitions") and not self.force_step == "repack":
                Logger.info(f"{p}.img already exists ({out_img.stat().st_size / (1024**2):.1f} MB). Skipping.")
                continue

            self.pack_partition_image(p, out_img)

            # Preserve unpacked tree for diagnostics unless free disk space is under 10GB
            raw_tree = self.fs_dir / p
            free_gb = shutil.disk_usage(WORK_DIR).free / (1024**3)
            if raw_tree.exists() and free_gb < 10.0:
                Logger.info(f"Reclaiming space (disk < 10GB): removing unpacked tree for {p}...")
                shutil.rmtree(raw_tree, ignore_errors=True)

        self.checkpoint.mark_done("stage_repack_partitions")

    def stage_build_super(self, sparse=True):
        Logger.header("STAGE 7: COMPILE SUPER PARTITION IMAGE (LPMAKE)")
        out_super = OUTPUT_DIR / "super.img"
        if self.checkpoint.is_done("stage_build_super") and out_super.exists() and not self.force_step == "build_super":
            Logger.info(f"{out_super.name} already compiled. Skipping stage.")
            return out_super

        tgt = self.config["target_device"]
        group_name = tgt["group_name"]
        group_max = tgt["group_max_size"]
        super_dev_size = tgt["super_device_size"]
        meta_size = tgt["metadata_size"]
        meta_slots = tgt["metadata_slots"]
        align = tgt["alignment"]

        partitions = ["system", "product", "vendor", "odm"]
        part_images = {}
        total_part_size = 0

        for p in partitions:
            img = self.repacked_dir / f"{p}.img"
            if not img.exists() or img.stat().st_size == 0:
                Logger.error(f"Missing or empty repacked image: {img}")
                sys.exit(1)
            # Size aligned to block size (4096)
            raw_sz = img.stat().st_size
            aligned_sz = (raw_sz + 4095) // 4096 * 4096
            part_images[p] = (img, aligned_sz)
            total_part_size += aligned_sz
            Logger.info(f"  [-] Partition {p}: {aligned_sz / (1024**2):.1f} MB (raw: {raw_sz} B)")

        Logger.info(f"Total partitions size: {total_part_size / (1024**3):.2f} GB / Maximum: {group_max / (1024**3):.2f} GB")
        if total_part_size > group_max:
            Logger.error(f"Partitions exceed group size limit by {(total_part_size - group_max) / (1024**2):.2f} MB!")
            sys.exit(1)

        # Construct lpmake command
        cmd = [
            str(LPMAKE_BIN),
            "-m", str(meta_size),
            "--super-name", "super",
            "-s", str(meta_slots),
            "--device-size", str(super_dev_size),
            "-g", f"{group_name}:{group_max}",
            "--alignment", str(align),
            "-o", str(out_super)
        ]

        if sparse:
            cmd.append("-S")
        else:
            cmd.append("-F")

        for p, (img, sz) in part_images.items():
            cmd.extend([
                "-p", f"{p}:none:{sz}:{group_name}",
                "-i", f"{p}={str(img)}"
            ])

        Logger.info("Executing lpmake...")
        t0 = time.time()
        res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        if res.returncode != 0:
            Logger.error(f"lpmake failed: {res.stderr or res.stdout}")
            sys.exit(1)

        sz_gb = out_super.stat().st_size / (1024**3)
        Logger.success(f"Built super.img ({sz_gb:.2f} GB) in {time.time() - t0:.1f}s at: {out_super}")

        self.checkpoint.mark_done("stage_build_super", {"size": out_super.stat().st_size})
        return out_super

    def stage_patch_vendor_boot(self):
        Logger.header("STAGE 7.5: PATCH VENDOR_BOOT (EROFS & AVB BYPASS)")
        out_vb = OUTPUT_DIR / "vendor_boot.img"
        if self.checkpoint.is_done("stage_patch_vendor_boot") and out_vb.exists() and not self.force_step == "patch_vb":
            Logger.info("vendor_boot.img already patched. Skipping stage.")
            return out_vb

        work_vb = WORK_DIR / "vb_patch"
        if work_vb.exists():
            shutil.rmtree(work_vb, ignore_errors=True)
        work_vb.mkdir(parents=True, exist_ok=True)

        Logger.info("Extracting stock vendor_boot.img from Fold 3 AP archive...")
        found = False
        with zipfile.ZipFile(self.target_zip, "r") as z:
            for info in z.infolist():
                if info.filename.startswith("AP_"):
                    with z.open(info) as ap:
                        with tarfile.open(fileobj=ap, mode="r|*") as tar:
                            for m in tar:
                                if m.name == "vendor_boot.img.lz4":
                                    found = True
                                    f_in = tar.extractfile(m)
                                    with open(work_vb / "vendor_boot.img", "wb") as f_out:
                                        p = subprocess.Popen([str(LZ4_BIN), "-d", "-q", "-c"],
                                                             stdin=subprocess.PIPE, stdout=f_out)
                                        while True:
                                            chunk = f_in.read(1024 * 1024)
                                            if not chunk:
                                                break
                                            p.stdin.write(chunk)
                                        p.stdin.close()
                                        p.wait()
                                    break
                    break

        if not found:
            Logger.warn("vendor_boot.img.lz4 not found in Fold 3 AP. Skipping vendor_boot patch.")
            return None

        Logger.info("Unpacking vendor_boot ramdisk with magiskboot...")
        res = subprocess.run([str(BIN_DIR / "magiskboot"), "unpack", str(work_vb / "vendor_boot.img")],
                             cwd=work_vb, capture_output=True, text=True)
        if res.returncode != 0:
            Logger.warn(f"Failed to unpack vendor_boot.img: {res.stderr}")
            return None

        rd_dir = work_vb / "rd"
        rd_dir.mkdir(parents=True, exist_ok=True)
        subprocess.run([str(BIN_DIR / "cpio"), "-id"],
                       stdin=open(work_vb / "ramdisk.cpio", "rb"), cwd=rd_dir, capture_output=True)

        # Patch fstab.qcom in ramdisk (Single-line safe regexes so vendor line is never merged!)
        fstab_files = list(rd_dir.glob("**/fstab.*"))
        for fstab in fstab_files:
            Logger.info(f"  [-] Patching ramdisk {fstab.relative_to(rd_dir)}")
            with open(fstab, "r", encoding="utf-8", errors="ignore") as f:
                content = f.read()

            # Update dynamic partition filesystems to erofs
            content = re.sub(
                r'^([ \t]*(?:system|vendor|product|odm|system_ext)[ \t]+/[^ \t\r\n]+[ \t]+)ext4[ \t]+[^ \t\r\n]+',
                r'\1erofs ro',
                content,
                flags=re.MULTILINE
            )
            # Remove AVB (strictly excluding \r\n from negated character classes!)
            content = re.sub(r',?avb_keys=[^, \t\r\n]+', '', content)
            content = re.sub(r',?avb=[^, \t\r\n]+', '', content)
            content = re.sub(r',avb,', ',', content)
            content = re.sub(r',avb(?=[ \t\r\n]|$)', '', content)
            # Remove forced encryption
            content = re.sub(r',?fileencryption=[^, \t\r\n]+', '', content)
            content = re.sub(r',?metadata_encryption=[^, \t\r\n]+', '', content)
            content = re.sub(r',?keydirectory=[^, \t\r\n]+', '', content)
            content = re.sub(r',?inlinecrypt', '', content)
            content = re.sub(r',?wrappedkey', '', content)
            content = re.sub(r',,+', ',', content)
            content = re.sub(r',([ \t])', r'\1', content)

            with open(fstab, "w", encoding="utf-8") as f:
                f.write(content)

        # Ensure fstab.default, fstab.qcom, fstab.q2q, fstab.lahaina exist in both /first_stage_ramdisk and /
        # Kernel cmdline explicitly sets androidboot.fstab_suffix=default, so First Stage Init looks for fstab.default!
        fs_ramdisk_dir = rd_dir / "first_stage_ramdisk"
        fs_ramdisk_dir.mkdir(parents=True, exist_ok=True)
        primary_fstab = None
        for cand in rd_dir.glob("**/fstab.*"):
            if cand.is_file():
                primary_fstab = cand
                break

        if primary_fstab:
            for target_dir in [rd_dir, fs_ramdisk_dir]:
                for suffix in ["default", "qcom", "q2q", "lahaina"]:
                    dst = target_dir / f"fstab.{suffix}"
                    if dst != primary_fstab:
                        shutil.copy2(primary_fstab, dst)
                        Logger.info(f"  [-] Created ramdisk {dst.relative_to(rd_dir)}")

        # Repack ramdisk.cpio
        p_find = subprocess.Popen(["find", ".", "-mindepth", "1"], cwd=rd_dir, stdout=subprocess.PIPE)
        p_cpio = subprocess.Popen([str(BIN_DIR / "cpio"), "-H", "newc", "-o"],
                                  stdin=p_find.stdout, stdout=open(work_vb / "ramdisk.cpio", "wb"), cwd=rd_dir)
        p_cpio.wait()

        # Repack vendor_boot
        repack_res = subprocess.run([str(BIN_DIR / "magiskboot"), "repack", str(work_vb / "vendor_boot.img"), str(out_vb)],
                                    cwd=work_vb, capture_output=True, text=True)
        if repack_res.returncode != 0:
            Logger.warn(f"Failed to repack vendor_boot: {repack_res.stderr}")
            return None

        # Clean temporary workspace
        shutil.rmtree(work_vb, ignore_errors=True)

        Logger.success(f"Patched vendor_boot.img created at {out_vb} ({out_vb.stat().st_size / (1024**2):.1f} MB)")
        self.checkpoint.mark_done("stage_patch_vendor_boot")
        return out_vb

    def stage_package_odin(self, super_img, vendor_boot_img=None, format_choice="both"):
        if format_choice in ["tar", "both"]:
            Logger.header("STAGE 8: GENERATE ODIN-FLASHABLE TAR ARCHIVE")
            odin_tar = OUTPUT_DIR / "super.tar"
            Logger.info(f"Creating Odin flashable archive: {odin_tar.name}...")

            tar_files = ["super.img"]
            if vendor_boot_img and vendor_boot_img.exists():
                tar_files.append("vendor_boot.img")
                Logger.info("Including patched vendor_boot.img in Odin TAR (enables EROFS & disables AVB)...")

            cmd = ["tar", "-cf", str(odin_tar), "-C", str(OUTPUT_DIR)] + tar_files
            subprocess.run(cmd, check=True)
            Logger.success(f"Odin flashable TAR created: {odin_tar} ({odin_tar.stat().st_size / (1024**3):.2f} GB)")

        if format_choice == "tar":
            # If user wants ONLY tar, remove standalone .img files to save disk space
            Logger.info("Format option 'tar' selected: removing standalone .img files from output/...")
            super_img.unlink(missing_ok=True)
            if vendor_boot_img:
                vendor_boot_img.unlink(missing_ok=True)

    def run(self, format_choice="both", sparse=True):
        t_start = time.time()
        self.check_disk_space()
        self.find_firmwares()
        self.stage_extract_target()
        self.stage_extract_donor()
        self.stage_unpack_filesystems()
        self.stage_patch_and_debloat()
        self.stage_repack_partitions()
        super_img = self.stage_build_super(sparse=sparse)
        vendor_boot_img = self.stage_patch_vendor_boot()

        self.stage_package_odin(super_img, vendor_boot_img=vendor_boot_img, format_choice=format_choice)

        elapsed = time.time() - t_start
        Logger.header("PORTING COMPLETE SUCCESSFULLY!")
        print(f"Elapsed Time: {elapsed // 60:.0f}m {elapsed % 60:.0f}s")
        if format_choice in ["img", "both"]:
            print(f"Flashable super.img:       {OUTPUT_DIR / 'super.img'}")
            if vendor_boot_img and vendor_boot_img.exists():
                print(f"Flashable vendor_boot.img: {OUTPUT_DIR / 'vendor_boot.img'}")
        if format_choice in ["tar", "both"]:
            print(f"Odin Flashable TAR:        {OUTPUT_DIR / 'super.tar'}")

        print("\nFlashing Instructions for Galaxy Z Fold 3:")
        print("  Option A (Odin - Recommended):")
        print("    Flash output/super.tar in the AP slot.")
        print("    (Contains both super.img and patched vendor_boot.img for 1-click install!)")
        print("  Option B (TWRP / Fastboot):")
        print("    fastboot flash vendor_boot output/vendor_boot.img")
        print("    fastboot flash super output/super.img")
        print("=" * 62 + "\n")

if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="NEVA Android 17 Porting Engine for Galaxy Z Fold 3")
    parser.add_argument("--clean", action="store_true", help="Clean workspace and start fresh from scratch")
    parser.add_argument("--step", choices=["find", "extract_target", "extract_donor", "unpack_fs", "patch", "repack", "build_super", "patch_vb"], help="Force specific step execution")
    parser.add_argument("--format", choices=["img", "tar", "both"], default="img", help="Output format: img only, tar only, or both (default: img)")
    parser.add_argument("--tar", action="store_true", help="Build Odin-flashable .tar archive in addition to images")
    parser.add_argument("--no-tar", action="store_true", help="Alias for --format img")
    parser.add_argument("--raw", action="store_true", help="Output raw (non-sparse) super.img instead of sparse")

    args = parser.parse_args()
    if args.tar:
        fmt = "both" if args.format == "img" else args.format
    elif args.no_tar:
        fmt = "img"
    else:
        fmt = args.format
    engine = PortEngine(clean=args.clean, force_step=args.step)
    engine.run(format_choice=fmt, sparse=not args.raw)
