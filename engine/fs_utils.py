#!/usr/bin/env python3
"""
Neva Filesystem Utilities
Handles EROFS/EXT4 image unpacking, fs_config/file_contexts generation, EROFS packing, and verification.
"""

import os
import re
import shutil
import subprocess
from pathlib import Path
from engine.logger import Logger


def patch_file_content(filepath, pattern, replacement):
    filepath = Path(filepath)
    if not filepath.exists():
        return False
    try:
        with open(filepath, "r", encoding="utf-8", errors="ignore") as f:
            content = f.read()
        new_content, count = re.subn(pattern, replacement, content, flags=re.MULTILINE)
        if count > 0:
            with open(filepath, "w", encoding="utf-8") as f:
                f.write(new_content)
            return True
    except Exception as e:
        Logger.warn(f"Failed to patch {filepath.name}: {e}")
    return False


def copy_tree_merge(src_dir, dst_dir, overwrite=True):
    src_dir = Path(src_dir)
    dst_dir = Path(dst_dir)
    if not src_dir.exists():
        return 0
    dst_dir.mkdir(parents=True, exist_ok=True)
    count = 0
    for root, dirs, files in os.walk(src_dir):
        rel = Path(root).relative_to(src_dir)
        target_root = dst_dir / rel
        target_root.mkdir(parents=True, exist_ok=True)
        for d in dirs:
            (target_root / d).mkdir(parents=True, exist_ok=True)
        for f in files:
            src_file = Path(root) / f
            dst_file = target_root / f
            if not dst_file.exists() or overwrite:
                try:
                    if dst_file.is_symlink() or dst_file.exists():
                        dst_file.unlink(missing_ok=True)
                    shutil.copy2(src_file, dst_file, follow_symlinks=False)
                    count += 1
                except Exception:
                    pass
    return count


def inject_xml_feature(filepath, tag, value):
    filepath = Path(filepath)
    if not filepath.exists():
        return False
    try:
        with open(filepath, "r", encoding="utf-8", errors="ignore") as f:
            content = f.read()
        if f'<{tag}>' in content:
            new_content = re.sub(rf'<{tag}>.*?</{tag}>', f'<{tag}>{value}</{tag}>', content)
        else:
            closing_tags = ["</SecFloatingFeatureSet>", "</SamsungMobileFeature>", "</FeatureSet>"]
            injected = False
            for ct in closing_tags:
                if ct in content:
                    new_content = content.replace(ct, f'    <{tag}>{value}</{tag}>\n{ct}')
                    injected = True
                    break
            if not injected:
                return False
        with open(filepath, "w", encoding="utf-8") as f:
            f.write(new_content)
        return True
    except Exception as e:
        Logger.warn(f"Failed to inject XML feature into {filepath.name}: {e}")
    return False


class FsManager:
    def __init__(self, base_dir, work_dir, bin_dir, config):
        self.base_dir = Path(base_dir)
        self.work_dir = Path(work_dir)
        self.bin_dir = Path(bin_dir)
        self.fs_dir = self.work_dir / "fs"
        self.config = config

        self.imgkit_bin = self.bin_dir / "imgkit"
        self.lpmake_bin = self.bin_dir / "lpmake"
        self.mkfs_erofs_bin = self.bin_dir / "mkfs.erofs"
        self.img2simg_bin = self.bin_dir / "img2simg"

    def find_partition_subfolder(self, part_name):
        base_part = self.fs_dir / part_name
        sub_folder = base_part / part_name
        if sub_folder.exists() and sub_folder.is_dir():
            return sub_folder
        return base_part

    def build_complete_erofs_configs(self, part_name, src_dir):
        config_dir = self.fs_dir / part_name / "config"
        config_dir.mkdir(parents=True, exist_ok=True)
        final_fs_config = config_dir / f"{part_name}_fs_config"
        final_file_contexts = config_dir / f"{part_name}_file_contexts"

        # Determine partition mount point
        mount_prefix = f"/{part_name}" if part_name != "system" else ""

        # Build fs_config & file_contexts map from directory tree
        fs_entries = {}
        fc_entries = {}

        # 1. Read existing config files if available from extraction
        for ext in [f"{part_name}_fs_config", "fs_config"]:
            cand = config_dir / ext
            if cand.exists() and cand != final_fs_config:
                with open(cand, "r", encoding="utf-8", errors="ignore") as f:
                    for line in f:
                        parts = line.strip().split()
                        if len(parts) >= 4:
                            fs_entries[parts[0]] = line.strip()

        for ext in [f"{part_name}_file_contexts", "file_contexts"]:
            cand = config_dir / ext
            if cand.exists() and cand != final_file_contexts:
                with open(cand, "r", encoding="utf-8", errors="ignore") as f:
                    for line in f:
                        parts = line.strip().split()
                        if len(parts) >= 2:
                            fc_entries[parts[0]] = line.strip()

        # 2. Walk directory tree to ensure all files have valid entries
        for root, dirs, files in os.walk(src_dir):
            rel = Path(root).relative_to(src_dir)
            rel_str = str(rel).replace("\\", "/")
            if rel_str == ".":
                path_key = mount_prefix if mount_prefix else "/"
            else:
                path_key = f"{mount_prefix}/{rel_str}"

            if path_key not in fs_entries:
                fs_entries[path_key] = f"{path_key} 0 0 0755 capabilities=0x0"
            if path_key not in fc_entries:
                fc_entries[path_key] = f"{path_key} u:object_r:system_file:s0"

            for item in dirs + files:
                item_path = Path(root) / item
                if rel_str == ".":
                    item_key = f"{mount_prefix}/{item}"
                else:
                    item_key = f"{mount_prefix}/{rel_str}/{item}"

                if item_key not in fs_entries:
                    mode = "0755" if item_path.is_dir() or os.access(item_path, os.X_OK) else "0644"
                    fs_entries[item_key] = f"{item_key} 0 0 {mode} capabilities=0x0"

                if item_key not in fc_entries:
                    if "/bin/" in item_key or "/xbin/" in item_key:
                        ctx = "u:object_r:system_file:s0"
                    elif "/lib" in item_key:
                        ctx = "u:object_r:system_lib_file:s0"
                    elif "/etc/" in item_key:
                        ctx = "u:object_r:system_file:s0"
                    else:
                        ctx = "u:object_r:system_file:s0"
                    fc_entries[item_key] = f"{item_key} {ctx}"

        # Write out sorted configs
        with open(final_fs_config, "w", encoding="utf-8") as f:
            for k in sorted(fs_entries.keys()):
                f.write(fs_entries[k] + "\n")

        with open(final_file_contexts, "w", encoding="utf-8") as f:
            for k in sorted(fc_entries.keys()):
                f.write(fc_entries[k] + "\n")

        return final_fs_config, final_file_contexts

    def pack_partition_image(self, part_name, out_img):
        src_dir = self.find_partition_subfolder(part_name)
        fs_cfg, fc = self.build_complete_erofs_configs(part_name, src_dir)

        # Mount point for erofs
        mount_pt = "/" if part_name == "system" else f"/{part_name}"

        cmd = [
            str(self.mkfs_erofs_bin),
            "-z", "lz4hc,9",
            "--mount-point", mount_pt,
            "--fs-config-file", str(fs_cfg),
            "--file-contexts", str(fc),
            "-T", "1230768000",
            str(out_img),
            str(src_dir)
        ]
        res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        if res.returncode != 0:
            raise RuntimeError(f"mkfs.erofs failed for {part_name}: {res.stderr}")
        return out_img

    def verify_erofs_image(self, img_path):
        img_path = Path(img_path)
        if not img_path.exists() or img_path.stat().st_size < 4096:
            return False
        with open(img_path, "rb") as f:
            head = f.read(2048)
        # EROFS magic at offset 1024 is 0xe0f5e1e2 (little-endian: e2 e1 f5 e0)
        if len(head) >= 1028 and head[1024:1028] == bytes.fromhex("e2e1f5e0"):
            return True
        return False
