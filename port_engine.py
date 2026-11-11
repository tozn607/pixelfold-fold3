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
import datetime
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

        self.extract_donor_preload_assets()
        self.checkpoint.mark_done("stage_extract_donor")

    def extract_donor_preload_assets(self):
        """
        Extracts One UI 9 core utility apps from Fold 5's userdata.img.lz4 (pdp_bkup)
        and Thom Browne theme / font / wallpaper assets from Fold 5's prism.img.lz4
        into WORK_DIR / donor_preload, keeping the git repository lightweight.
        """
        preload_dir = WORK_DIR / "donor_preload"
        apps_dir = preload_dir / "apps"
        theme_dir = preload_dir / "theme"

        needed_apps = ["ClockPackage", "SecCalculator_R", "SamsungCalendar", "VoiceNote_5.0", "SmartReminder"]
        needed_theme = ["COS_Q5_Thom_Browne_Edition_Theme", "thom_browne_1.1_33_20210707.133-release", "ArialNarrowProRegular"]

        apps_present = all((apps_dir / a / f"{a}.apk").exists() for a in needed_apps)
        theme_present = all((theme_dir / t / f"{t}.apk").exists() for t in needed_theme) and (theme_dir / "wallpaper").exists()

        if apps_present and theme_present:
            Logger.info("Fold 5 preload utilities and prism theme assets already extracted.")
            return

        preload_dir.mkdir(parents=True, exist_ok=True)
        apps_dir.mkdir(parents=True, exist_ok=True)
        theme_dir.mkdir(parents=True, exist_ok=True)

        if not hasattr(self, "donor_zip") or not self.donor_zip or not self.donor_zip.exists():
            self.find_firmwares()

        Logger.header("EXTRACTING PRELOAD APPS & THEME ASSETS FROM DONOR FIRMWARE")
        t0 = time.time()

        # 1. Extract core utility APKs from userdata.img.lz4 in AP tar
        if not apps_present:
            Logger.info("Extracting core utility APKs from Fold 5 userdata.img.lz4...")
            tmp_user_dir = WORK_DIR / "tmp_userdata_extract"
            tmp_user_dir.mkdir(parents=True, exist_ok=True)
            tmp_user_img = WORK_DIR / "tmp_userdata.img"
            try:
                found_user = False
                with zipfile.ZipFile(self.donor_zip, "r") as z:
                    for info in z.infolist():
                        if info.filename.startswith("AP_"):
                            with z.open(info) as ap_stream:
                                with tarfile.open(fileobj=ap_stream, mode="r|*") as tar:
                                    for member in tar:
                                        if member.name == "userdata.img.lz4":
                                            found_user = True
                                            Logger.info(f"Streaming userdata.img.lz4 ({member.size / (1024**3):.2f} GB)...")
                                            fin = tar.extractfile(member)
                                            with open(tmp_user_img, "wb") as fout:
                                                p = subprocess.Popen([str(LZ4_BIN), "-d", "-q", "-c"],
                                                                     stdin=subprocess.PIPE, stdout=fout)
                                                while True:
                                                    chunk = fin.read(4 * 1024 * 1024)
                                                    if not chunk:
                                                        break
                                                    p.stdin.write(chunk)
                                                p.stdin.close()
                                                p.wait()
                                                if p.returncode != 0:
                                                    raise RuntimeError(f"LZ4 decompression of userdata.img failed with code {p.returncode}")
                                            break
                            break

                if not found_user:
                    Logger.warn("userdata.img.lz4 not found in donor AP; skipping userdata preload extraction.")
                else:
                    Logger.info("Unpacking userdata filesystem with imgkit...")
                    res = subprocess.run([str(IMGKIT_BIN), "unpack", "-i", str(tmp_user_img), "-o", str(tmp_user_dir), "-c", "-l", "1"],
                                         stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
                    if res.returncode != 0:
                        Logger.warn(f"imgkit unpack userdata.img failed: {res.stderr}")
                    else:
                        pdp_apks = next(tmp_user_dir.glob("**/apps_apks.zip"), None)
                        if pdp_apks and pdp_apks.exists():
                            with zipfile.ZipFile(pdp_apks, "r") as z_pdp:
                                for app in needed_apps:
                                    target_apk_name = f"{app}/{app}.apk"
                                    try:
                                        apk_data = z_pdp.read(target_apk_name)
                                        dst_folder = apps_dir / app
                                        dst_folder.mkdir(parents=True, exist_ok=True)
                                        (dst_folder / f"{app}.apk").write_bytes(apk_data)
                                        Logger.success(f"Extracted {app}.apk ({len(apk_data) / (1024**2):.1f} MB)")
                                    except KeyError:
                                        Logger.warn(f"Could not find {target_apk_name} in apps_apks.zip")
                        else:
                            Logger.warn("apps_apks.zip not found in unpacked userdata!")
            finally:
                tmp_user_img.unlink(missing_ok=True)
                shutil.rmtree(tmp_user_dir, ignore_errors=True)

        # 2. Extract theme, font & wallpapers from prism.img.lz4 in CSC tar
        if not theme_present:
            Logger.info("Extracting Thom Browne theme, font & wallpapers from Fold 5 prism.img.lz4...")
            tmp_prism_dir = WORK_DIR / "tmp_prism_extract"
            tmp_prism_dir.mkdir(parents=True, exist_ok=True)
            tmp_prism_img = WORK_DIR / "tmp_prism.img"
            try:
                found_prism = False
                with zipfile.ZipFile(self.donor_zip, "r") as z:
                    for info in z.infolist():
                        if info.filename.startswith("CSC_"):
                            with z.open(info) as csc_stream:
                                with tarfile.open(fileobj=csc_stream, mode="r|*") as tar:
                                    for member in tar:
                                        if member.name == "prism.img.lz4":
                                            found_prism = True
                                            Logger.info(f"Streaming prism.img.lz4 ({member.size / (1024**2):.1f} MB)...")
                                            fin = tar.extractfile(member)
                                            with open(tmp_prism_img, "wb") as fout:
                                                p = subprocess.Popen([str(LZ4_BIN), "-d", "-q", "-c"],
                                                                     stdin=subprocess.PIPE, stdout=fout)
                                                while True:
                                                    chunk = fin.read(2 * 1024 * 1024)
                                                    if not chunk:
                                                        break
                                                    p.stdin.write(chunk)
                                                p.stdin.close()
                                                p.wait()
                                                if p.returncode != 0:
                                                    raise RuntimeError(f"LZ4 decompression of prism.img failed with code {p.returncode}")
                                            break
                            break

                if not found_prism:
                    Logger.warn("prism.img.lz4 not found in donor CSC; skipping prism asset extraction.")
                else:
                    Logger.info("Unpacking prism filesystem with imgkit...")
                    res = subprocess.run([str(IMGKIT_BIN), "unpack", "-i", str(tmp_prism_img), "-o", str(tmp_prism_dir), "-c", "-l", "1"],
                                         stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
                    if res.returncode != 0:
                        Logger.warn(f"imgkit unpack prism.img failed: {res.stderr}")
                    else:
                        for t in needed_theme:
                            src_t = next(tmp_prism_dir.glob(f"**/{t}.apk"), None)
                            if src_t and src_t.exists():
                                dst_t = theme_dir / t
                                dst_t.mkdir(parents=True, exist_ok=True)
                                shutil.copy2(src_t, dst_t / f"{t}.apk")
                                Logger.success(f"Extracted {t}.apk ({src_t.stat().st_size / (1024**2):.1f} MB)")
                            else:
                                Logger.warn(f"Could not find {t}.apk in unpacked prism")

                        wp_src = next(tmp_prism_dir.glob("**/etc/common/wallpaper"), None)
                        if not wp_src:
                            wp_src = next(tmp_prism_dir.glob("**/wallpaper"), None)
                        if wp_src and wp_src.exists():
                            dst_wp = theme_dir / "wallpaper"
                            if dst_wp.exists():
                                shutil.rmtree(dst_wp)
                            shutil.copytree(wp_src, dst_wp)
                            Logger.success("Extracted Thom Browne wallpapers from prism.img")
                        else:
                            Logger.warn("Could not find wallpaper folder in unpacked prism")
            finally:
                tmp_prism_img.unlink(missing_ok=True)
                shutil.rmtree(tmp_prism_dir, ignore_errors=True)

        Logger.success(f"Extracted preload apps and theme assets in {time.time() - t0:.1f}s")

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
                if insns[4:11] == original or insns[4:4 + len(old_broken)] == old_broken:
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
        if count == 1:
            offset = data.find(self.BPF_STUB_R1)
            data[offset:offset + len(self.BPF_STUB_R1)] = self.BPF_STUB_R0
        elif data.count(self.BPF_STUB_R0) < 1:
            Logger.warn(
                f"  [!] Expected BPF stub template in {path.name}, found {count}; "
                "cellular data may still be rejected by netd's bw_penalty_box"
            )
            return False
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
    RINGBUF_CLAT_SPAWN_OFFSET = 0xD2A8
    RINGBUF_CLAT_SPAWN_ORIG = bytes.fromhex("01288052")
    RINGBUF_CLAT_SPAWN_PATCH = bytes.fromhex("01088052")
    RINGBUF_CLAT_ABORT_OFFSET = 0xBE58
    RINGBUF_CLAT_ABORT_ORIG = bytes.fromhex("000a0054")
    RINGBUF_CLAT_ABORT_PATCH = bytes.fromhex("1f2003d5")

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
        if lib[off:off + len(self.RINGBUF_SHIM_ORIG)] not in (self.RINGBUF_SHIM_ORIG, self.RINGBUF_SHIM_PATCH):
            Logger.warn("  [!] Ringbuf shim: unexpected bytes at patch offset; skipping")
            return None
        patched = bytearray(lib)
        patched[off:off + len(self.RINGBUF_SHIM_PATCH)] = self.RINGBUF_SHIM_PATCH

        extra_patches = (
            (self.RINGBUF_LOOPBACK_BRANCH_OFFSET, self.RINGBUF_LOOPBACK_BRANCH_ORIG,
             self.RINGBUF_LOOPBACK_BRANCH_PATCH, "loopback error branch"),
            (self.RINGBUF_LOOPBACK_START_OFFSET, self.RINGBUF_LOOPBACK_START_ORIG,
             self.RINGBUF_LOOPBACK_START_PATCH, "loopback Start()"),
            (self.RINGBUF_CLAT_SPAWN_OFFSET, self.RINGBUF_CLAT_SPAWN_ORIG,
             self.RINGBUF_CLAT_SPAWN_PATCH, "ClatCoordinator posix_spawnattr_setflags"),
            (self.RINGBUF_CLAT_ABORT_OFFSET, self.RINGBUF_CLAT_ABORT_ORIG,
             self.RINGBUF_CLAT_ABORT_PATCH, "ClatCoordinator mode check abort branch"),
        )
        for eoff, eorig, epatch, label in extra_patches:
            if patched[eoff:eoff + len(eorig)] not in (eorig, epatch):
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
        Logger.header("STAGE 5: EXECUTE MODULAR PATCH ENGINE")
        if self.checkpoint.is_done("stage_patch_and_debloat") and not self.force_step == "patch":
            Logger.info("ROM already patched and debloated. Skipping stage.")
            return

        # Ensure donor preload utilities and theme assets are extracted
        self.extract_donor_preload_assets()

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
        elif part_name == "vendor":
            if not any("init.q5q.rc" in l for l in fc_lines):
                fc_lines.append("/vendor/etc/init/hw/init\\.q5q\\.rc u:object_r:vendor_configs_file:s0\n")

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

    def build_twrp_meta_inf(self, target_dir):
        """
        Constructs TWRP flashable structure under target_dir / "META-INF":
        - META-INF/com/google/android/updater-script
        - META-INF/com/google/android/update-binary (shell installer)
        - META-INF/com/google/android/simg2raw (aarch64 streaming sparse-to-raw writer)
        """
        meta_dir = target_dir / "META-INF/com/google/android"
        meta_dir.mkdir(parents=True, exist_ok=True)

        updater_script = meta_dir / "updater-script"
        updater_script.write_text("#MAGISK\n", encoding="utf-8")

        simg2raw_bin = BIN_DIR / "simg2raw"
        if not simg2raw_bin.exists():
            Logger.warn("bin/simg2raw not found; TWRP stream unsparser will be omitted")
        else:
            shutil.copy2(simg2raw_bin, meta_dir / "simg2raw")
            (meta_dir / "simg2raw").chmod(0o755)

        info_path = BASE_DIR / "neva_info.json"
        rom_ver = "1.0"
        build_date = datetime.datetime.now().strftime("%Y%m%d")
        maintainer = "Anh Vinh (@ping2109official)"
        if info_path.exists():
            try:
                with open(info_path, "r", encoding="utf-8") as f:
                    inf = json.load(f)
                    rom_ver = inf.get("rom_version", rom_ver)
                    build_date = inf.get("build_date", build_date)
                    maintainer = inf.get("maintainer", maintainer)
            except Exception:
                pass

        update_bin = meta_dir / "update-binary"
        script_content = f"""#!/sbin/sh
# NevaOS TWRP Installer Script for Samsung Galaxy Z Fold 3 (SM-F926B)
# Auto-generated by Neva Port Engine

OUTFD="/proc/self/fd/$2"
ZIPFILE="$3"

ui_print() {{
    echo -e "ui_print $1\\nui_print" > "$OUTFD"
}}

set_progress() {{
    echo "set_progress $1" > "$OUTFD"
}}

ui_print " "
ui_print "=================================================="
ui_print "       _   _ ________      __       "
ui_print "      | \\\\ | |  ____\\\\ \\\\    / /\\\\      "
ui_print "      |  \\\\| | |__   \\\\ \\\\  / /  \\\\     "
ui_print "      | . \\\\` |  __|   \\\\ \\\\/ / /\\ \\\\    "
ui_print "      | |\\\\  | |____   \\\\  / ____ \\\\   "
ui_print "      |_| \\\\_|______|   \\\\/_/    \\\\_\\\\  "
ui_print "=================================================="
ui_print " NevaOS Ported One UI 9 (Android 17)"
ui_print " Version:    {rom_ver} ({build_date})"
ui_print " Target:     Samsung Galaxy Z Fold 3 (SM-F926B)"
ui_print " Maintainer: {maintainer}"
ui_print "=================================================="
ui_print " "

# 1. Device verification
DEVICE=$(getprop ro.product.device)
MODEL=$(getprop ro.product.model)
[ -z "$DEVICE" ] && DEVICE=$(getprop ro.build.product)

ui_print "[*] Target device detected: $DEVICE ($MODEL)"

case "$DEVICE" in
    q2q*|*F926*|q5q*|*F946*)
        ui_print "[+] Device compatibility verified."
        ;;
    *)
        case "$MODEL" in
            *F926*|*F946*)
                ui_print "[+] Device model verified."
                ;;
            *)
                ui_print "[!] Warning: Unexpected device identifier ($DEVICE / $MODEL)."
                ui_print "[!] Proceeding with Galaxy Z Fold 3 installation..."
                ;;
        esac
        ;;
esac

# 2. Block device lookup
SUPER_DEV=""
for dev in /dev/block/by-name/super /dev/block/bootdevice/by-name/super /dev/block/platform/soc/*/by-name/super; do
    if [ -b "$dev" ]; then
        SUPER_DEV="$dev"
        break
    fi
done

VENDOR_BOOT_DEV=""
for dev in /dev/block/by-name/vendor_boot /dev/block/bootdevice/by-name/vendor_boot /dev/block/platform/soc/*/by-name/vendor_boot; do
    if [ -b "$dev" ]; then
        VENDOR_BOOT_DEV="$dev"
        break
    fi
done

VBMETA_DEV=""
for dev in /dev/block/by-name/vbmeta /dev/block/bootdevice/by-name/vbmeta /dev/block/platform/soc/*/by-name/vbmeta; do
    if [ -b "$dev" ]; then
        VBMETA_DEV="$dev"
        break
    fi
done

if [ -z "$SUPER_DEV" ]; then
    ui_print "[-] ERROR: super partition block device not found!"
    exit 1
fi

ui_print "[*] Super partition:       $SUPER_DEV"
[ -n "$VENDOR_BOOT_DEV" ] && ui_print "[*] Vendor Boot partition: $VENDOR_BOOT_DEV"
[ -n "$VBMETA_DEV" ] && ui_print "[*] VBMeta partition:      $VBMETA_DEV"

# 3. Unmount dynamic partitions & set RW
ui_print "[*] Unmounting active dynamic partitions..."
for part in system system_root vendor product odm system_ext; do
    umount -f "/$part" 2>/dev/null
done
blockdev --setrw "$SUPER_DEV" 2>/dev/null

# 4. Extract simg2raw stream unsparser
TMPDIR="/tmp/neva_install"
rm -rf "$TMPDIR"
mkdir -p "$TMPDIR"

SIMG2RAW="$TMPDIR/simg2raw"
unzip -p "$ZIPFILE" "META-INF/com/google/android/simg2raw" > "$SIMG2RAW" 2>/dev/null
chmod 755 "$SIMG2RAW"

if [ ! -x "$SIMG2RAW" ]; then
    ui_print "[-] ERROR: Failed to extract installer helper binary."
    exit 1
fi

# 5. Flash vendor_boot
if [ -n "$VENDOR_BOOT_DEV" ]; then
    ui_print "[*] Flashing vendor_boot (EROFS + AVB Disabled)..."
    set_progress 0.1
    unzip -p "$ZIPFILE" vendor_boot.img | "$SIMG2RAW" "$VENDOR_BOOT_DEV"
    if [ $? -ne 0 ]; then
        ui_print "[-] Warning: vendor_boot flashing returned non-zero code."
    else
        ui_print "[+] vendor_boot flashed successfully."
    fi
fi

# 6. Flash vbmeta
if [ -n "$VBMETA_DEV" ]; then
    ui_print "[*] Flashing blank vbmeta (AVB verification disabled)..."
    set_progress 0.15
    unzip -p "$ZIPFILE" vbmeta_disabled.img | "$SIMG2RAW" "$VBMETA_DEV"
    if [ $? -ne 0 ]; then
        ui_print "[-] Warning: vbmeta flashing returned non-zero code."
    else
        ui_print "[+] vbmeta flashed successfully."
    fi
fi

# 7. Stream flash super partition
ui_print "[*] Flashing super partition (One UI 9 / Android 17)..."
ui_print "    Streaming 12.2 GB uncompressed partition image without temp space..."
ui_print "    This takes ~2-4 minutes. Please do NOT power off your device!"
set_progress 0.25

unzip -p "$ZIPFILE" super.img | "$SIMG2RAW" "$SUPER_DEV"
RET=$?

if [ $RET -ne 0 ]; then
    ui_print "[-] ERROR: super partition flashing failed with code $RET!"
    rm -rf "$TMPDIR"
    exit $RET
fi

ui_print "[+] super partition flashed successfully."
set_progress 0.95

# 8. Clean up and sync
rm -rf "$TMPDIR"
ui_print "[*] Syncing filesystems..."
sync
set_progress 1.0

ui_print " "
ui_print "=================================================="
ui_print " [!] INSTALLATION SUCCESSFUL!"
ui_print "=================================================="
ui_print " Next Steps in TWRP:"
ui_print "  1. If doing a clean install: Wipe -> Format Data ('yes')."
ui_print "  2. Wipe Cache & Dalvik / ART Cache."
ui_print "  3. Reboot System."
ui_print "=================================================="
ui_print " "

exit 0
"""
        update_bin.write_text(script_content, encoding="utf-8")
        update_bin.chmod(0o755)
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
                        cmd_7z = [str(sevenzip_bin), "a", "-tzip", "-mx=1", str(zip_file)] + zip_files + ["META-INF"]
                        subprocess.run(cmd_7z, cwd=str(OUTPUT_DIR), check=True, stdout=subprocess.DEVNULL)
                    else:
                        import zipfile
                        with zipfile.ZipFile(zip_file, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=1) as zf:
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
    parser = argparse.ArgumentParser(description="NEVA Android 17 Porting Engine for Galaxy Z Fold 3")
    parser.add_argument("--clean", action="store_true", help="Clean workspace and start fresh from scratch")
    parser.add_argument("--step", choices=["find", "extract_target", "extract_donor", "unpack_fs", "patch", "repack", "build_super", "patch_vb", "package"], help="Force specific step execution")
    parser.add_argument("--format", choices=["zip", "package", "release", "tar", "both", "img"], default="zip", help="Packaging option: 'zip' (Option 1: TWRP flashable zip, default for testing), 'package' (Option 2: Odin TAR + TWRP ZIP), or 'img' (Option 3: only raw/sparse .img files)")
    parser.add_argument("--zip", action="store_true", help="Packaging Option 1: Build TWRP/Fastboot 1-Click Flashable .zip archive (Default - for testing)")
    parser.add_argument("--package", "--release", "--tar", dest="package", action="store_true", help="Packaging Option 2: Build Odin-flashable .tar and Fastboot/TWRP .zip archives")
    parser.add_argument("--no-tar", dest="no_tar", action="store_true", help="Build TWRP flashable zip without Odin TAR")
    parser.add_argument("--img", dest="only_img", action="store_true", help="Packaging Option 3: Only flashable .img files")
    parser.add_argument("--raw", action="store_true", help="Output raw (non-sparse) super.img instead of sparse")

    args = parser.parse_args()
    if args.package or args.step == "package":
        fmt = "package"
    elif args.only_img or args.format == "img":
        fmt = "img"
    elif args.zip or args.no_tar or args.format == "zip":
        fmt = "zip"
    elif args.format in ["package", "release", "tar", "both"]:
        fmt = "package"
    else:
        fmt = "zip"
    engine = PortEngine(clean=args.clean, force_step=args.step)
    engine.run(format_choice=fmt, sparse=not args.raw)
