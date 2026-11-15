#!/usr/bin/env python3
"""
Android 17 Pixel ROM Porting Engine
Target: Samsung Galaxy Z Fold 3 (SM-F926B / q2q)
Donor : Google Pixel Fold (felix) - Android 17

Features:
- Stream-based extraction from input ZIP without massive disk temporary files
- Checkpointing & resume support (never redo what is already done)
- Aggressive disk space cleanup of intermediate files (protects SSD wear & space)
- Preserves original input archives (NEVER deletes input files)
- Full debloat (Tensor hardware services & unnecessary Google apps)
- Fstab AVB/Encryption disablement for seamless booting
- lpmake super partition packing with exact Fold 3 geometry
"""

import os
import sys
import io
import json
import time
import datetime
import shutil
import glob
import re
import struct
import mmap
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


def resolve_macos_alias(path: Path) -> Path:
    """Resolve macOS Finder alias bookmarks (starting with 'book\\x00\\x00\\x00\\x00') to their real target Path."""
    try:
        if not path.is_file() or path.stat().st_size > 1024 * 1024:
            return path
        with open(path, "rb") as f:
            magic = f.read(8)
        if magic != b"book\x00\x00\x00\x00":
            return path
    except OSError:
        return path

    try:
        res = subprocess.run(
            [
                "osascript",
                "-e", "on run argv",
                "-e", 'tell application "Finder" to get POSIX path of (original item of (POSIX file (item 1 of argv) as alias) as alias)',
                "-e", "end run",
                str(path),
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=10,
        )
        if res.returncode == 0:
            resolved = Path(res.stdout.strip())
            if resolved.exists():
                return resolved
    except Exception:
        pass

    fallback = Path("/Volumes/AndroidKitchen/neva-working/input") / path.name
    if fallback.exists():
        return fallback

    return path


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
            self.update_build_date()
        else:
            self.update_build_date()

        # Ensure required directories exist
        WORK_DIR.mkdir(parents=True, exist_ok=True)
        OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    def update_build_date(self):
        """
        Generates/updates build date in neva_info.json in format of YYYYMMDD
        automatically on each script run.
        """
        import datetime
        today_str = datetime.datetime.now().strftime("%Y%m%d")
        neva_info_path = BASE_DIR / "neva_info.json"
        info = {}
        if neva_info_path.exists():
            try:
                with open(neva_info_path, "r", encoding="utf-8") as f:
                    info = json.load(f)
            except Exception:
                info = {}
        if info.get("build_date") != today_str or "rom_codename" in info:
            info["build_date"] = today_str
            info.pop("rom_codename", None)
            try:
                with open(neva_info_path, "w", encoding="utf-8") as f:
                    json.dump(info, f, indent=2)
                    f.write("\n")
                Logger.info(f"Updated build date: {today_str} in neva_info.json")
            except Exception as e:
                Logger.warn(f"Failed to update build_date in neva_info.json: {e}")

    def ensure_build_date(self):
        self.update_build_date()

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
        zip_files = sorted(INPUT_DIR.glob("*.zip"))
        if not zip_files:
            Logger.error(f"No .zip firmware files found in {INPUT_DIR}")
            sys.exit(1)

        target_zip = None
        donor_zip = None

        target_model = self.config["target_device"]["model"]
        donor_name = self.config["donor_device"].get("name", "Pixel")
        donor_model = self.config["donor_device"]["model"]
        donor_codename = self.config["donor_device"].get("codename", donor_model)
        donor_fallback = None

        for z in zip_files:
            z_str = z.name.upper()
            resolved = resolve_macos_alias(z)
            if target_model.replace("-", "").upper() in z_str or "F926" in z_str:
                target_zip = resolved
            elif (
                donor_model.replace("-", "").upper() in z_str
                or donor_codename.upper() in z_str
            ):
                donor_zip = resolved
            elif "CP4A" in z_str or "FACTORY" in z_str:
                donor_fallback = resolved

        if not donor_zip:
            donor_zip = donor_fallback

        if not target_zip:
            Logger.error(f"Target firmware ({target_model}) not found in {INPUT_DIR}")
            sys.exit(1)
        if not donor_zip:
            Logger.error(f"Donor firmware ({donor_model}) not found in {INPUT_DIR}")
            sys.exit(1)

        Logger.success(f"Target Firmware (Fold 3): {target_zip} ({target_zip.stat().st_size / (1024**3):.2f} GB)")
        Logger.success(f"Donor  Firmware ({donor_name}): {donor_zip} ({donor_zip.stat().st_size / (1024**3):.2f} GB)")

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

    def _has_fold3_preserve(self):
        preserve_dir = self.target_part_dir / "fold3_preserve"
        required = [
            preserve_dir / "system_ext/apex/com.android.vndk.v30.apex",
            preserve_dir / "system/etc/selinux/mapping/30.0.cil",
            preserve_dir / "lib32_runtime/system/bin/bootstrap/linker",
        ]
        return all(p.exists() or p.is_symlink() for p in required)

    @staticmethod
    def _copy_entry(src: Path, dst: Path):
        """Copy file, symlink, or directory cleanly to dst, preserving symlinks."""
        dst.parent.mkdir(parents=True, exist_ok=True)
        if src.is_symlink():
            if dst.exists() or dst.is_symlink():
                dst.unlink()
            os.symlink(os.readlink(src), dst)
        elif src.is_dir():
            if dst.exists():
                shutil.rmtree(dst)
            shutil.copytree(src, dst, symlinks=True)
        else:
            if dst.exists() or dst.is_symlink():
                dst.unlink()
            shutil.copy2(src, dst)

    def preserve_fold3_hardware_files(self, sys_img, prod_img):
        preserve_dir = self.target_part_dir / "fold3_preserve"
        if self._has_fold3_preserve():
            Logger.info("Fold 3 hardware, VNDK v30, and 32-bit runtime files already preserved.")
            return

        Logger.info("Extracting essential Fold 3 hardware & 32-bit runtime files (VNDK v30, RRO, Camera, HAL libs, linker32)...")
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
            self._copy_entry(vndk30, dst)
            Logger.success(f"Preserved Fold 3 VNDK v30 APEX ({dst.stat().st_size / (1024**2):.1f} MB)")

        # 2. Fold 3 Product Hardware Overlay (display cutout, brightness curves, hinge sensors)
        rro = f3_prod / "overlay/framework-res__q2qxxx__auto_generated_rro_product.apk"
        if rro.exists():
            dst = preserve_dir / "product/overlay" / rro.name
            self._copy_entry(rro, dst)
            Logger.success(f"Preserved Fold 3 RRO overlay: {rro.name}")

        # 3. Fold 3 Camera Feature XML, UDC (Under Display Camera) & Portrait data
        for item in ["cameradata/camera-feature.xml", "cameradata/aremoji-feature.xml", "cameradata/udc_data", "cameradata/portrait_data"]:
            src = f3_sys / item
            if src.exists():
                self._copy_entry(src, preserve_dir / "system" / item)

        # 4. Fold 3 Boot Animation (.qmg files for main and cover display)
        media_src = f3_sys / "media"
        if media_src.exists():
            media_dst = preserve_dir / "system/media"
            media_dst.mkdir(parents=True, exist_ok=True)
            for qmg in media_src.glob("*.qmg"):
                self._copy_entry(qmg, media_dst / qmg.name)
                Logger.success(f"Preserved Fold 3 boot animation: {qmg.name}")

        # 5. Snapdragon 888 (SM8350) Adreno 660 GameDriver
        gd = f3_sys / "priv-app/GameDriver-SM8350"
        if gd.exists():
            self._copy_entry(gd, preserve_dir / "system/priv-app/GameDriver-SM8350")

        # 6. Fold 3 Hardware/HIDL/UDC/NFC/Sensor Shared Libraries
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
                        self._copy_entry(f, preserve_dir / "system" / sub / f.name)
            se_dir = f3_sys / "system_ext" / sub
            if se_dir.exists():
                for f in se_dir.iterdir():
                    if f.name.endswith(".so") and f.name.startswith(lib_prefixes):
                        self._copy_entry(f, preserve_dir / "system_ext" / sub / f.name)

        # 7. Treble 30.0 SELinux Mapping Files (Android 17 dropped 30.0; required for Fold 3 vendor)
        for sub_part, src_base in [("system", f3_sys), ("system_ext", f3_sys / "system_ext"), ("product", f3_prod)]:
            mapping_dir = src_base / "etc/selinux/mapping"
            if mapping_dir.exists():
                for cil_f in mapping_dir.glob("30.0*.cil"):
                    self._copy_entry(cil_f, preserve_dir / sub_part / "etc/selinux/mapping" / cil_f.name)
                    Logger.success(f"Preserved Fold 3 Treble mapping: {sub_part}/etc/selinux/mapping/{cil_f.name}")

        # 8. Fold 3 32-bit Runtime (for 32-bit vendor HAL daemons on 64-bit-only Pixel donor) & Foldable/Display Configs
        lib32_root = preserve_dir / "lib32_runtime"
        for rel in [
            "bin/bootstrap/linker",
            "bin/bootstrap/linker_asan",
            "bin/netd",
            "bin/bpfloader",
            "etc/init/netd.rc",
            "etc/init/bpfloader.rc",
            "etc/device_state_configuration.xml",
            "etc/display_settings.xml",
            "etc/displayconfig",
        ]:
            src = f3_sys / rel
            if src.exists() or src.is_symlink():
                self._copy_entry(src, lib32_root / "system" / rel)

        lib32_count = 0
        for rel_lib_dir in ["lib", "lib/bootstrap"]:
            src_lib_dir = f3_sys / rel_lib_dir
            if src_lib_dir.exists():
                for f in src_lib_dir.iterdir():
                    if ".so" in f.name:
                        self._copy_entry(f, lib32_root / "system" / rel_lib_dir / f.name)
                        lib32_count += 1
        Logger.success(f"Preserved Fold 3 32-bit runtime ({lib32_count} .so entries + bootstrap linker)")

        shutil.rmtree(tmp_f3, ignore_errors=True)

    def stage_extract_target(self):
        Logger.header("STAGE 2: EXTRACT TARGET HARDWARE PARTITIONS (FOLD 3)")
        has_vendor = (self.target_part_dir / "vendor.img").exists() or (self.fs_dir / "vendor").exists() or (self.repacked_dir / "vendor.img").exists()
        has_odm = (self.target_part_dir / "odm.img").exists() or (self.fs_dir / "odm").exists() or (self.repacked_dir / "odm.img").exists()
        has_preserve = self._has_fold3_preserve()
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
        Logger.info("Removing intermediate target super.img to reclaim disk space...")
        temp_super.unlink(missing_ok=True)

        # Preserve essential Fold 3 hardware files & 32-bit runtime before deleting system/product
        self.preserve_fold3_hardware_files(
            self.target_part_dir / "system.img",
            self.target_part_dir / "product.img"
        )

        # Clean up unneeded target partitions (Fold 3's system & product will be replaced by Pixel donor)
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

    def _extract_pixel_factory_partitions(self, zip_path):
        """Extract system.img, system_ext.img, product.img from a Google Pixel factory zip (image-*.zip)."""
        t0 = time.time()
        needed = {"system.img", "system_ext.img", "product.img"}

        def _extract_from_inner_zip(iz):
            names = set(iz.namelist())
            for part_img in sorted(needed & names):
                out_path = self.donor_part_dir / part_img
                info = iz.getinfo(part_img)
                Logger.info(f"Extracting {part_img} ({info.file_size / (1024**3):.2f} GB) from inner Pixel image zip...")
                with iz.open(info) as src_f, open(out_path, "wb") as dst_f:
                    shutil.copyfileobj(src_f, dst_f, length=4 * 1024 * 1024)
                # Decompress if Android sparse image magic (0xed26ff3a little-endian)
                with open(out_path, "rb") as chk:
                    if chk.read(4) == b"\x3a\xff\x26\xed" and SIMG2IMG_BIN.exists():
                        raw_tmp = out_path.with_suffix(".raw.img")
                        Logger.info(f"Converting sparse {part_img} -> raw...")
                        res = subprocess.run([str(SIMG2IMG_BIN), str(out_path), str(raw_tmp)],
                                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
                        if res.returncode != 0:
                            raise RuntimeError(f"simg2img failed on {part_img}: {res.stderr or res.stdout}")
                        raw_tmp.replace(out_path)

        with zipfile.ZipFile(zip_path, "r") as z:
            inner_candidates = [
                i for i in z.infolist()
                if i.filename.endswith(".zip") and "image-" in Path(i.filename).name
            ]
            if not inner_candidates:
                return False

            inner_info = inner_candidates[0]
            Logger.info(f"Streaming Pixel image archive: {inner_info.filename} ({inner_info.file_size / (1024**3):.2f} GB)...")
            if inner_info.compress_type == zipfile.ZIP_STORED:
                try:
                    with z.open(inner_info) as inner_stream:
                        with zipfile.ZipFile(inner_stream, "r") as iz:
                            _extract_from_inner_zip(iz)
                    Logger.success(f"Extracted Pixel OS partitions in {time.time() - t0:.1f}s")
                    return True
                except (io.UnsupportedOperation, NotImplementedError, zipfile.BadZipFile):
                    pass

            # Fallback if nested zip is compressed (deflate): spill inner zip temporarily
            tmp_inner = WORK_DIR / "tmp_pixel_images.zip"
            with z.open(inner_info) as src_f, open(tmp_inner, "wb") as dst_f:
                shutil.copyfileobj(src_f, dst_f, length=4 * 1024 * 1024)
            try:
                with zipfile.ZipFile(tmp_inner, "r") as iz:
                    _extract_from_inner_zip(iz)
            finally:
                tmp_inner.unlink(missing_ok=True)

            Logger.success(f"Extracted Pixel OS partitions in {time.time() - t0:.1f}s")
            return True

    def stage_extract_donor(self):
        Logger.header("STAGE 3: EXTRACT DONOR OS PARTITIONS (PIXEL 9 PRO FOLD - Android 17)")
        has_system = (self.donor_part_dir / "system.img").exists() or (self.fs_dir / "system").exists() or (self.repacked_dir / "system.img").exists()
        has_product = (self.donor_part_dir / "product.img").exists() or (self.fs_dir / "product").exists() or (self.repacked_dir / "product.img").exists()
        if self.checkpoint.is_done("stage_extract_donor") and has_system and has_product and not self.force_step == "extract_donor":
            Logger.info("Donor partitions already extracted. Skipping stage.")
            return

        self.donor_part_dir.mkdir(parents=True, exist_ok=True)

        if not self._extract_pixel_factory_partitions(self.donor_zip):
            temp_super = WORK_DIR / "donor_super.img"
            self.stream_extract_super(self.donor_zip, temp_super)

            Logger.info("Unpacking logical partitions from donor super.img using imgkit...")
            cmd = [str(IMGKIT_BIN), "unpack", "-i", str(temp_super), "-o", str(self.donor_part_dir), "-c"]
            res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            if res.returncode != 0:
                Logger.error(f"imgkit unpack failed: {res.stderr or res.stdout}")
                sys.exit(1)

            Logger.info("Removing intermediate donor super.img to reclaim disk space...")
            temp_super.unlink(missing_ok=True)

            for p in ["vendor.img", "odm.img", "vendor_dlkm.img", "system_dlkm.img"]:
                p_file = self.donor_part_dir / p
                if p_file.exists():
                    Logger.info(f"Removing donor hardware partition {p} ({p_file.stat().st_size / (1024**2):.1f} MB)...")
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

    def stage_patch_and_debloat(self):
        Logger.header("STAGE 5: EXECUTE MODULAR PATCH ENGINE")
        if self.checkpoint.is_done("stage_patch_and_debloat") and not self.force_step == "patch":
            Logger.info("ROM already patched and debloated. Skipping stage.")
            return

        context = {
            "base_dir": BASE_DIR,
            "work_dir": WORK_DIR,
            "fs_dir": self.fs_dir,
            "target_part_dir": self.target_part_dir,
            "config": self.config,
            "logger": Logger,
        }

        from engine.module_manager import ModuleManager
        mm = ModuleManager(BASE_DIR / "modules", context)
        mm.run_all()

        self.checkpoint.mark_done("stage_patch_and_debloat")
        # Invalidate downstream repack, super, and vendor_boot builds so filesystem changes are always rebuilt
        self.checkpoint.state.setdefault("stage_repack_partitions", {})["completed"] = False
        self.checkpoint.state.setdefault("stage_build_super", {})["completed"] = False
        self.checkpoint.state.setdefault("stage_patch_vendor_boot", {})["completed"] = False
        self.checkpoint.save()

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
            "-b", "4096",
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
                self.fix_erofs_cross_block_symlinks(out_img)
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

    @staticmethod
    def _erofs_crc32c(data):
        crc = 0xFFFFFFFF
        for b in data:
            crc ^= b
            for _ in range(8):
                crc = (crc >> 1) ^ (0x82F63B78 if (crc & 1) else 0)
        return crc

    def fix_erofs_cross_block_symlinks(self, img_path):
        """
        Convert EROFS_INODE_FLAT_INLINE symlinks whose inline data crosses a 4KB block boundary
        from the start of their inode into EROFS_INODE_FLAT_PLAIN symlinks with dedicated data
        blocks. Linux 5.4's erofs_fill_symlink() rejects inline symlinks whenever
        (inode_offset % 4096) + inode_isize + xattr_isize + i_size > 4096.
        """
        EROFS_SUPER_MAGIC_V1 = 0xE0F5E1E2
        EROFS_FEATURE_COMPAT_SB_CHKSUM = 0x1
        EROFS_INODE_FLAT_PLAIN = 0
        EROFS_INODE_FLAT_INLINE = 2
        S_IFLNK = 0o120000
        S_IFDIR = 0o040000
        BLKSZ = 4096

        bad_symlinks = []
        with open(img_path, "r+b") as f:
            file_size = f.seek(0, os.SEEK_END)
            if file_size < BLKSZ:
                return 0

            with mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as mm:
                magic = struct.unpack_from("<I", mm, 0x400)[0]
                if magic != EROFS_SUPER_MAGIC_V1:
                    return 0

                feature_compat = struct.unpack_from("<I", mm, 0x408)[0]
                blkszbits = mm[0x40C]
                if (1 << blkszbits) != BLKSZ:
                    return 0

                root_nid = struct.unpack_from("<H", mm, 0x40E)[0]
                meta_blkaddr = struct.unpack_from("<I", mm, 0x428)[0]
                meta_base = meta_blkaddr * BLKSZ

                visited = set()
                stack = [(root_nid, "")]
                while stack:
                    nid, path = stack.pop()
                    if nid in visited:
                        continue
                    visited.add(nid)

                    off = meta_base + nid * 32
                    if off < 0 or off + 32 > file_size:
                        Logger.warn(f"EROFS walk hit out-of-bounds inode nid={nid} in {img_path.name}; skipping fixup.")
                        return 0

                    i_format, i_xattr_icount, i_mode = struct.unpack_from("<HHH", mm, off)
                    ver = i_format & 1
                    datalayout = (i_format >> 1) & 0x7
                    isize = 64 if ver == 1 else 32
                    if off + isize > file_size:
                        Logger.warn(f"EROFS walk hit truncated extended inode nid={nid} in {img_path.name}; skipping fixup.")
                        return 0

                    xattr_isize = 0 if i_xattr_icount == 0 else 12 + (i_xattr_icount - 1) * 4
                    i_size = struct.unpack_from("<Q" if ver == 1 else "<I", mm, off + 8)[0]
                    i_u = struct.unpack_from("<I", mm, off + 16)[0]
                    ftype = i_mode & 0o170000

                    if ftype == S_IFLNK and datalayout == EROFS_INODE_FLAT_INLINE:
                        if (off % BLKSZ) + isize + xattr_isize + i_size > BLKSZ:
                            t_off = off + isize + xattr_isize
                            if 0 < i_size < BLKSZ and t_off + i_size <= file_size:
                                target = bytes(mm[t_off : t_off + i_size])
                                bad_symlinks.append((nid, path or "/", off, isize, xattr_isize, i_format, i_size, target))
                    elif ftype == S_IFDIR and datalayout in (EROFS_INODE_FLAT_PLAIN, EROFS_INODE_FLAT_INLINE):
                        dir_data = bytearray()
                        full_blks = i_size // BLKSZ
                        rem = i_size % BLKSZ
                        for b in range(full_blks):
                            b_off = (i_u + b) * BLKSZ
                            if b_off + BLKSZ > file_size:
                                return 0
                            dir_data.extend(mm[b_off : b_off + BLKSZ])
                        if rem > 0:
                            t_off = (off + isize + xattr_isize) if datalayout == EROFS_INODE_FLAT_INLINE else ((i_u + full_blks) * BLKSZ)
                            if t_off + rem > file_size:
                                return 0
                            dir_data.extend(mm[t_off : t_off + rem])

                        pos = 0
                        while pos < len(dir_data):
                            blk = dir_data[pos : min(pos + BLKSZ, len(dir_data))]
                            pos += BLKSZ
                            if len(blk) < 12:
                                break
                            first_nameoff = struct.unpack_from("<H", blk, 8)[0]
                            n_ents = first_nameoff // 12
                            if n_ents == 0 or first_nameoff > len(blk):
                                continue
                            for idx in range(n_ents):
                                e_nid, e_nameoff, _ = struct.unpack_from("<QHB", blk, idx * 12)
                                end_nameoff = struct.unpack_from("<H", blk, (idx + 1) * 12 + 8)[0] if idx + 1 < n_ents else len(blk)
                                if e_nameoff > end_nameoff or end_nameoff > len(blk):
                                    continue
                                name = blk[e_nameoff:end_nameoff].rstrip(b"\x00").decode("utf-8", "replace")
                                if name and name not in (".", "..") and e_nid not in visited:
                                    stack.append((e_nid, f"{path}/{name}"))

            if not bad_symlinks:
                return 0

            cur_size = f.seek(0, os.SEEK_END)
            if cur_size % BLKSZ != 0:
                pad = BLKSZ - (cur_size % BLKSZ)
                f.write(b"\x00" * pad)
                cur_size += pad

            for nid, path, off, isize, xattr_isize, i_format, i_size, target_bytes in bad_symlinks:
                new_blkaddr = cur_size // BLKSZ
                f.seek(cur_size)
                f.write(target_bytes + b"\x00" * (BLKSZ - len(target_bytes)))
                cur_size += BLKSZ

                new_i_format = (i_format & ~(0x7 << 1)) | (EROFS_INODE_FLAT_PLAIN << 1)
                f.seek(off)
                f.write(struct.pack("<H", new_i_format))
                f.seek(off + 16)
                f.write(struct.pack("<I", new_blkaddr))
                f.seek(off + isize + xattr_isize)
                f.write(b"\x00" * i_size)

            f.flush()
            new_total_blocks = f.seek(0, os.SEEK_END) // BLKSZ
            f.seek(0)
            blk0 = bytearray(f.read(BLKSZ))
            struct.pack_into("<I", blk0, 0x424, new_total_blocks)
            if feature_compat & EROFS_FEATURE_COMPAT_SB_CHKSUM:
                struct.pack_into("<I", blk0, 0x404, 0)
                sb_crc = PortEngine._erofs_crc32c(blk0[0x400:BLKSZ])
                struct.pack_into("<I", blk0, 0x404, sb_crc)
            f.seek(0)
            f.write(blk0)
            f.flush()

        Logger.info(
            f"  [-] Converted {len(bad_symlinks)} cross-block inline symlink(s) to flat-plain "
            f"in {img_path.name} (Linux 5.4 compat)"
        )
        for nid, path, _, _, _, _, _, target_bytes in bad_symlinks:
            Logger.info(f"      nid={nid} {path} -> {target_bytes.decode('utf-8', 'replace')}")
        return len(bad_symlinks)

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

        # Fix AVB footer: Re-sign the repacked vendor_boot with valid hash footer and flags=3 (disable verity/verification)
        # so Samsung ABL does not detect an invalid stock signature/hash mismatch and reboot at splash screen
        avbtool_bin = BASE_DIR / "bin" / "avbtool"
        avb_key = BASE_DIR / "security" / "avb" / "testkey_rsa4096.pem"
        subprocess.run(["python3", str(avbtool_bin), "erase_footer", "--image", str(out_vb)], capture_output=True)
        res_avb = subprocess.run([
            "python3", str(avbtool_bin), "add_hash_footer",
            "--image", str(out_vb),
            "--partition_name", "vendor_boot",
            "--partition_size", "100663296",
            "--key", str(avb_key),
            "--algorithm", "SHA256_RSA4096",
            "--flags", "3"
        ], capture_output=True, text=True)
        if res_avb.returncode == 0:
            Logger.success("  [-] Signed vendor_boot.img with AVB hash footer (flags=3, verity disabled)")
        else:
            Logger.warn(f"  [!] Failed to sign vendor_boot.img with avbtool: {res_avb.stderr}")

        # Also generate blank disabled vbmeta images for users experiencing ABL verification reboot
        vb_disabled = OUTPUT_DIR / "vbmeta_disabled.img"
        subprocess.run([
            "python3", str(avbtool_bin), "make_vbmeta_image",
            "--flags", "3",
            "--output", str(vb_disabled)
        ], capture_output=True)

        Logger.success(f"Patched vendor_boot.img created at {out_vb} ({out_vb.stat().st_size / (1024**2):.1f} MB)")
        self.checkpoint.mark_done("stage_patch_vendor_boot")
        return out_vb

    def get_release_name(self):
        neva_info_path = BASE_DIR / "neva_info.json"
        info = {}
        if neva_info_path.exists():
            try:
                with open(neva_info_path, "r", encoding="utf-8") as f:
                    info = json.load(f)
            except Exception:
                info = {}
        target_cfg = self.config.get("target_device", {})
        codename = info.get("device_codename") or target_cfg.get("codename", "q2q")
        build_type = (info.get("build_type") or "beta").lower()
        version = info.get("rom_version") or "1.0"
        build_date = info.get("build_date") or datetime.datetime.now().strftime("%Y%m%d")
        return f"nevaos-{codename}-{build_type}-{version}-{build_date}"

    def compile_update_binary(self, output_path=None):
        """
        Compiles native freestanding AArch64 update-binary from modules/core_boot/src/updater.c.
        Returns Path to the newly built binary if successful, or None on failure.
        """
        updater_src = BASE_DIR / "modules/core_boot/src/updater.c"
        if not updater_src.exists():
            Logger.warn(f"Source file {updater_src} does not exist.")
            return None

        out_bin = Path(output_path) if output_path else (BIN_DIR / "update-binary")
        out_bin.parent.mkdir(parents=True, exist_ok=True)

        lld_candidates = [
            shutil.which("ld.lld"),
            "/opt/homebrew/bin/ld.lld",
            "/usr/local/bin/ld.lld",
            "/opt/homebrew/opt/llvm/bin/ld.lld"
        ]
        lld_bin = next((c for c in lld_candidates if c and Path(c).exists()), None)
        clang_bin = shutil.which("clang") or "/usr/bin/clang"

        if not clang_bin or not Path(clang_bin).exists() or not lld_bin:
            Logger.warn(f"Cannot compile update-binary: clang ({clang_bin}) or ld.lld ({lld_bin}) missing.")
            return None

        Logger.info("Compiling native AArch64 update-binary from source...")
        cmd_cc = [
            str(clang_bin), "-target", "aarch64-linux-gnu",
            f"--ld-path={lld_bin}", "-static", "-nostdlib", "-O2",
            str(updater_src), "-o", str(out_bin)
        ]

        strip_candidates = [
            shutil.which("llvm-strip"),
            shutil.which("gstrip"),
            shutil.which("aarch64-linux-gnu-strip"),
            "/opt/homebrew/opt/llvm/bin/llvm-strip",
            "/opt/homebrew/opt/binutils/bin/gstrip"
        ]
        strip_bin = next((s for s in strip_candidates if s and Path(s).exists()), None)

        try:
            res = subprocess.run(cmd_cc, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
            if res.returncode != 0:
                # Fallback with -fuse-ld in case clang version does not support --ld-path
                cmd_cc_legacy = [
                    str(clang_bin), "-target", "aarch64-linux-gnu",
                    f"-fuse-ld={lld_bin}", "-static", "-nostdlib", "-O2",
                    str(updater_src), "-o", str(out_bin)
                ]
                res2 = subprocess.run(cmd_cc_legacy, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
                if res2.returncode != 0:
                    Logger.warn(f"Compilation failed:\n{res.stderr}\n{res2.stderr}")
                    return None
            if strip_bin:
                subprocess.run([str(strip_bin), str(out_bin)], check=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            out_bin.chmod(0o755)
            Logger.success(f"Built fresh update-binary: {out_bin} ({out_bin.stat().st_size} bytes)")
            return out_bin
        except Exception as e:
            Logger.warn(f"Failed to auto-compile update-binary: {e}")
            return None

    def build_twrp_meta_inf(self, target_dir):
        """
        Constructs TWRP flashable structure under target_dir / "META-INF":
        - META-INF/com/google/android/updater-script: #MAGISK
        - META-INF/com/google/android/update-binary: Native freestanding AArch64 ELF installer
        - META-INF/com/google/android/simg2raw: Streaming unsparser helper
        """
        meta_dir = target_dir / "META-INF/com/google/android"
        meta_dir.mkdir(parents=True, exist_ok=True)

        updater_script = meta_dir / "updater-script"
        updater_script.write_text("#MAGISK\n", encoding="utf-8")

        target_update_bin = meta_dir / "update-binary"
        target_simg2raw = meta_dir / "simg2raw"
        prebuilt_update_bin = BIN_DIR / "update-binary"
        prebuilt_simg2raw = BIN_DIR / "simg2raw"

        # Generate fresh update-binary on each run from source instead of using prebuilt in bin
        built_bin = self.compile_update_binary(output_path=target_update_bin)

        if built_bin and target_update_bin.exists():
            target_update_bin.chmod(0o755)
            # Create simg2raw from the freshly compiled binary
            shutil.copy2(target_update_bin, target_simg2raw)
            target_simg2raw.chmod(0o755)

            # Keep bin/ directory in sync with fresh build
            try:
                shutil.copy2(target_update_bin, prebuilt_update_bin)
                prebuilt_update_bin.chmod(0o755)
                shutil.copy2(target_update_bin, prebuilt_simg2raw)
                prebuilt_simg2raw.chmod(0o755)
            except Exception as e:
                Logger.warn(f"Could not update bin/ cache: {e}")
        else:
            Logger.warn("Could not compile fresh update-binary; falling back to prebuilt in bin/...")
            if prebuilt_update_bin.exists():
                shutil.copy2(prebuilt_update_bin, target_update_bin)
                target_update_bin.chmod(0o755)
                Logger.info("Using prebuilt bin/update-binary as fallback.")
            else:
                Logger.warn("bin/update-binary not found; TWRP package might not be bootable from recovery!")

            if prebuilt_simg2raw.exists():
                shutil.copy2(prebuilt_simg2raw, target_simg2raw)
                target_simg2raw.chmod(0o755)
            elif target_update_bin.exists():
                shutil.copy2(target_update_bin, target_simg2raw)
                target_simg2raw.chmod(0o755)

        return meta_dir

    def stage_package(self, super_img, vendor_boot_img=None, format_choice="zip"):
        """
        Packaging options:
        1. TWRP 1-Click Flashable ZIP (Default - for testing)
        2. Odin TAR & TWRP 1-Click Flashable ZIP (Full release)
        3. Only flashable .img files (super.img & vendor_boot.img for TWRP/Fastboot)
        """
        build_tar = format_choice in ["package", "release", "tar", "both"]
        build_zip = format_choice in ["zip", "package", "release", "tar", "both"]

        if build_tar or build_zip:
            release_prefix = self.get_release_name()
            odin_tar = OUTPUT_DIR / f"{release_prefix}-ODIN.tar" if build_tar else None
            zip_file = OUTPUT_DIR / f"{release_prefix}-ZIP.zip" if build_zip else None

            tar_files = ["super.img"]
            if (vendor_boot_img and vendor_boot_img.exists()) or (OUTPUT_DIR / "vendor_boot.img").exists():
                tar_files.append("vendor_boot.img")

            # 1. Build Odin-flashable TAR (with LZ4-compressed .img.lz4 entries)
            if build_tar:
                Logger.header("STAGE 8: GENERATE ODIN TAR ARCHIVE")
                if (vendor_boot_img and vendor_boot_img.exists()) or (OUTPUT_DIR / "vendor_boot.img").exists():
                    Logger.info("Including patched vendor_boot.img in Odin TAR (enables EROFS & disables AVB)...")
                lz4_files = []
                try:
                    for img_name in tar_files:
                        src_img = OUTPUT_DIR / img_name
                        lz4_img = OUTPUT_DIR / f"{img_name}.lz4"
                        Logger.info(f"Compressing {img_name} -> {lz4_img.name} for Odin (lz4 -B6 --content-size)...")
                        subprocess.run(
                            [str(LZ4_BIN), "-B6", "--content-size", "-f", str(src_img), str(lz4_img)],
                            check=True,
                        )
                        lz4_files.append(lz4_img)

                    Logger.info(f"Creating Odin flashable archive: {odin_tar.name}...")
                    odin_tar.unlink(missing_ok=True)
                    with tarfile.open(odin_tar, "w", format=tarfile.GNU_FORMAT) as tf:
                        for lz4_img in lz4_files:
                            tf.add(lz4_img, arcname=lz4_img.name)
                finally:
                    for lz4_img in lz4_files:
                        lz4_img.unlink(missing_ok=True)

                Logger.success(f"Odin flashable TAR created: {odin_tar} ({odin_tar.stat().st_size / (1024**3):.2f} GB)")

            # 2. Build ZIP of flashable .img files (with TWRP 1-click installer)
            if build_zip:
                Logger.header("STAGE 8: GENERATE TWRP 1-CLICK FLASHABLE ZIP ARCHIVE")
                Logger.info(f"Creating Fastboot/TWRP ZIP archive: {zip_file.name}...")
                zip_files = list(tar_files)
                vb_disabled = OUTPUT_DIR / "vbmeta_disabled.img"
                if vb_disabled.exists():
                    zip_files.append("vbmeta_disabled.img")

                # Prepare META-INF installer structure
                meta_inf_tmp = WORK_DIR / "twrp_meta"
                if meta_inf_tmp.exists():
                    shutil.rmtree(meta_inf_tmp, ignore_errors=True)
                self.build_twrp_meta_inf(meta_inf_tmp)

                out_meta_inf = OUTPUT_DIR / "META-INF"
                if out_meta_inf.exists():
                    shutil.rmtree(out_meta_inf, ignore_errors=True)
                shutil.copytree(meta_inf_tmp / "META-INF", out_meta_inf)

                try:
                    sevenzip_bin = shutil.which("7z") or shutil.which("7za") or shutil.which("7zz")
                    if sevenzip_bin:
                        zip_file.unlink(missing_ok=True)
                        cmd_7z = [str(sevenzip_bin), "a", "-tzip", "-mx=0", str(zip_file)] + zip_files + ["META-INF"]
                        subprocess.run(cmd_7z, cwd=str(OUTPUT_DIR), check=True, stdout=subprocess.DEVNULL)
                    else:
                        import zipfile
                        with zipfile.ZipFile(zip_file, "w", compression=zipfile.ZIP_STORED) as zf:
                            for fn in zip_files:
                                fp = OUTPUT_DIR / fn
                                if fp.exists():
                                    zf.write(fp, arcname=fn)
                            for root, _, files in os.walk(out_meta_inf):
                                for f in files:
                                    fpath = Path(root) / f
                                    rel_name = fpath.relative_to(OUTPUT_DIR)
                                    zf.write(fpath, arcname=str(rel_name))
                finally:
                    shutil.rmtree(out_meta_inf, ignore_errors=True)
                    shutil.rmtree(meta_inf_tmp, ignore_errors=True)

                Logger.success(f"Fastboot/TWRP ZIP created: {zip_file} ({zip_file.stat().st_size / (1024**3):.2f} GB)")

            return odin_tar, zip_file

        Logger.header("STAGE 8: PACKAGING (OPTION 3: STANDALONE IMAGES ONLY)")
        Logger.info("Option 3 active: Retaining flashable .img files in output/ (no tar/zip packaging)")
        return None, None

    def run(self, format_choice="img", sparse=True):
        t_start = time.time()
        if self.force_step in ["updater", "update_binary", "update-binary"]:
            Logger.header("GENERATE UPDATE-BINARY")
            bin_path = self.compile_update_binary(output_path=BIN_DIR / "update-binary")
            if bin_path:
                shutil.copy2(bin_path, BIN_DIR / "simg2raw")
                (BIN_DIR / "simg2raw").chmod(0o755)
                Logger.success(f"Generated new update-binary and simg2raw in {BIN_DIR}")
            return
        self.check_disk_space()
        self.find_firmwares()
        if self.force_step == "find":
            return
        self.stage_extract_target()
        if self.force_step == "extract_target":
            return
        self.stage_extract_donor()
        if self.force_step == "extract_donor":
            return
        self.stage_unpack_filesystems()
        if self.force_step == "unpack_fs":
            return
        self.stage_patch_and_debloat()
        if self.force_step == "patch":
            Logger.success("Patch stage completed successfully (--step patch specified). Stopping pipeline.")
            return
        self.stage_repack_partitions()
        super_img = self.stage_build_super(sparse=sparse)
        vendor_boot_img = self.stage_patch_vendor_boot()

        odin_tar, zip_file = self.stage_package(super_img, vendor_boot_img=vendor_boot_img, format_choice=format_choice)

        elapsed = time.time() - t_start
        Logger.header("PORTING COMPLETE SUCCESSFULLY!")
        print(f"Elapsed Time: {elapsed // 60:.0f}m {elapsed % 60:.0f}s")
        if odin_tar and zip_file:
            print("Packaging: Option 2 (Odin TAR + Fastboot/TWRP ZIP)")
            print(f"  Odin Flashable TAR:        {odin_tar}")
            print(f"  Fastboot/TWRP ZIP:         {zip_file}")
            print(f"  Flashable super.img:       {OUTPUT_DIR / 'super.img'}")
            if vendor_boot_img and vendor_boot_img.exists():
                print(f"  Flashable vendor_boot.img: {OUTPUT_DIR / 'vendor_boot.img'}")
            print("\nFlashing Instructions for Galaxy Z Fold 3:")
            print("  Option A (Samsung Odin - Recommended):")
            print(f"    Flash {odin_tar.name} in the AP slot.")
            print("    (Contains super.img.lz4 and patched vendor_boot.img.lz4 for 1-click install!)")
            print("  Option B (TWRP Recovery - 1-Click Flashable):")
            print(f"    Flash {zip_file.name} directly in TWRP (or: adb sideload {zip_file.name})")
            print("    (Automatically flashes vendor_boot, vbmeta, and streams super without temp space!)")
            print("  Option C (Fastboot):")
            print("    fastboot flash vendor_boot output/vendor_boot.img")
            print("    fastboot flash super output/super.img")
        elif zip_file:
            print("Packaging: Option 1 (TWRP 1-Click Flashable ZIP - Default for testing)")
            print(f"  Fastboot/TWRP ZIP:         {zip_file}")
            print(f"  Flashable super.img:       {OUTPUT_DIR / 'super.img'}")
            if vendor_boot_img and vendor_boot_img.exists():
                print(f"  Flashable vendor_boot.img: {OUTPUT_DIR / 'vendor_boot.img'}")
            print("\nFlashing Instructions for Galaxy Z Fold 3:")
            print("  TWRP Recovery (1-Click Flashable):")
            print(f"    Flash {zip_file.name} directly in TWRP (or: adb sideload {zip_file.name})")
            print("    (Automatically flashes vendor_boot, vbmeta, and streams super without temp space!)")
            print("  Fastboot:")
            print("    fastboot flash vendor_boot output/vendor_boot.img")
            print("    fastboot flash super output/super.img")
        else:
            print("Packaging: Option 3 (Only flashable .img files)")
            print(f"  Flashable super.img:       {OUTPUT_DIR / 'super.img'}")
            if vendor_boot_img and vendor_boot_img.exists():
                print(f"  Flashable vendor_boot.img: {OUTPUT_DIR / 'vendor_boot.img'}")
            print("\nFlashing Instructions for Galaxy Z Fold 3:")
            print("  TWRP / Fastboot:")
            print("    fastboot flash vendor_boot output/vendor_boot.img")
            print("    fastboot flash super output/super.img")
            print("\n  To generate 1-Click TWRP ZIP, run with: --zip (or default ./neva.sh option 1)")
            print("  To generate Odin TAR and Fastboot ZIP, run with: --package (or --format package)")
        print("=" * 62 + "\n")

if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="Android 17 Pixel ROM Porting Engine for Galaxy Z Fold 3")
    parser.add_argument("--clean", action="store_true", help="Clean workspace and start fresh from scratch")
    parser.add_argument("--step", choices=["find", "extract_target", "extract_donor", "unpack_fs", "patch", "repack", "build_super", "patch_vb", "package", "updater", "update_binary", "update-binary"], help="Force specific step execution")
    parser.add_argument("--format", choices=["zip", "package", "release", "tar", "both", "img", "all"], default="img", help="Packaging option: 'img' (standalone .img files, default for testing), 'zip' (TWRP flashable zip), or 'package'/'all' (Odin TAR + TWRP ZIP)")
    parser.add_argument("--zip", action="store_true", help="Build TWRP/Fastboot 1-Click Flashable .zip archive")
    parser.add_argument("--package", "--release", "--tar", dest="package", action="store_true", help="Build Odin-flashable .tar and Fastboot/TWRP .zip archives")
    parser.add_argument("--no-tar", dest="no_tar", action="store_true", help="Build TWRP flashable zip without Odin TAR")
    parser.add_argument("--img", dest="only_img", action="store_true", help="Only flashable .img files (default)")
    parser.add_argument("--raw", action="store_true", help="Output raw (non-sparse) super.img instead of sparse")

    args = parser.parse_args()
    if args.package or args.step == "package" or args.format in ["package", "release", "tar", "both", "all"]:
        fmt = "package"
    elif args.zip or args.no_tar or args.format == "zip":
        fmt = "zip"
    else:
        fmt = "img"
    engine = PortEngine(clean=args.clean, force_step=args.step)
    engine.run(format_choice=fmt, sparse=not args.raw)
