#!/usr/bin/env python3
"""
NevaOS Bluetooth Module
Patches libbluetooth_jni.so inside com.android.bt.apex to bypass VaultKeeper.
Re-signs payload with AVB and signs the APEX with AOSP platform certificate.
"""

import hashlib
import shutil
import subprocess
import tempfile
import zipfile
from pathlib import Path


def apply(context):
    fs_dir = context["fs_dir"]
    base_dir = context["base_dir"]
    logger = context["logger"]

    logger.info("Applying Bluetooth Knox VaultKeeper bypass patch...")

    bt_candidates = [
        fs_dir / "system" / "system" / "system" / "apex" / "com.android.bt.apex",
        fs_dir / "system" / "system" / "apex" / "com.android.bt.apex",
    ]
    bt_apex = None
    for c in bt_candidates:
        if c.exists():
            bt_apex = c
            break

    if not bt_apex:
        logger.warn("com.android.bt.apex not found in system partition, skipping.")
        return False

    with tempfile.TemporaryDirectory() as td:
        tdp = Path(td)
        with zipfile.ZipFile(bt_apex) as z:
            z.extractall(tdp / "apex_extracted")

        payload_img = tdp / "apex_extracted" / "apex_payload.img"
        if not payload_img.exists():
            logger.warn("apex_payload.img not found in com.android.bt.apex")
            return False

        payload_size = payload_img.stat().st_size
        unpack_dir = tdp / "unpack"
        unpack_dir.mkdir()

        imgkit_bin = base_dir / "bin" / "imgkit"
        res = subprocess.run([str(imgkit_bin), "unpack", "-i", str(payload_img), "-o", str(unpack_dir)], capture_output=True, text=True)
        if res.returncode != 0:
            logger.warn(f"Failed to unpack apex_payload.img: {res.stderr}")
            return False

        jni_so = unpack_dir / "apex_payload" / "lib64" / "libbluetooth_jni.so"
        if not jni_so.exists():
            logger.warn(f"libbluetooth_jni.so not found at {jni_so}")
            return False

        data = bytearray(jni_so.read_bytes())

        # Patterns for VaultKeeper branch:
        # One UI 9 / Android 17:
        # 7ac324: 68 52 52 39 (ldrb w8, [x19, #0x494])
        # 7ac328: 08 53 00 37 (tbnz w8, #0, 0x7acd88)
        # Replaced with:
        # 7ac328: 98 02 00 14 (b 0x7acd88)
        p_a17 = bytes.fromhex("6852523908530037")
        r_a17 = bytes.fromhex("6852523998020014")

        # Fallback pattern (Android 15 / 16 UN1CA):
        p_legacy = bytes.fromhex("28f7773948050037")
        r_legacy = bytes.fromhex("28f777392a000014")

        patched = False
        pos = data.find(p_a17)
        if pos != -1:
            data[pos:pos + len(p_a17)] = r_a17
            patched = True
            logger.success(f"  [-] Patched libbluetooth_jni.so at 0x{pos:x} (Android 17 VaultKeeper bypass)")
        else:
            pos_leg = data.find(p_legacy)
            if pos_leg != -1:
                data[pos_leg:pos_leg + len(p_legacy)] = r_legacy
                patched = True
                logger.success(f"  [-] Patched libbluetooth_jni.so at 0x{pos_leg:x} (Legacy VaultKeeper bypass)")
            elif r_a17 in data or r_legacy in data:
                logger.info("  [-] libbluetooth_jni.so already patched")
                patched = True

        if not patched:
            logger.warn("  [!] VaultKeeper pattern not matched in libbluetooth_jni.so")
            return False

        jni_so.write_bytes(data)

        # Repack apex_payload.img with headroom
        fs_cfg = unpack_dir / "config" / "apex_payload_fs_config"
        fc = unpack_dir / "config" / "apex_payload_file_contexts"
        repacked_payload = tdp / "repacked_payload.img"
        target_size = (payload_size + 4 * 1024 * 1024 + 4095) // 4096 * 4096

        cmd_pack = [
            str(imgkit_bin), "pack",
            "--type", "ext4",
            "-s", str(unpack_dir / "apex_payload"),
            "-o", str(repacked_payload),
            "-z", str(target_size),
            "--fs-config", str(fs_cfg),
            "--file-contexts", str(fc),
            "-m", "/"
        ]
        res_pack = subprocess.run(cmd_pack, capture_output=True, text=True)
        if res_pack.returncode != 0:
            logger.warn(f"Failed to repack apex_payload.img: {res_pack.stderr}")
            return False

        # Compute salt from apex_manifest.pb
        manifest_pb = tdp / "apex_extracted" / "apex_manifest.pb"
        salt = hashlib.sha256(manifest_pb.read_bytes()).hexdigest()

        # Add AVB hashtree footer
        avbtool_bin = base_dir / "bin" / "avbtool"
        avb_key = base_dir / "security" / "avb" / "testkey_rsa4096.pem"
        cmd_avb = [
            "python3", str(avbtool_bin),
            "add_hashtree_footer",
            "--do_not_generate_fec",
            "--algorithm", "SHA256_RSA4096",
            "--hash_algorithm", "sha256",
            "--key", str(avb_key),
            "--prop", "apex.key:com.android.bt",
            "--salt", salt,
            "--image", str(repacked_payload)
        ]
        res_avb = subprocess.run(cmd_avb, capture_output=True, text=True)
        if res_avb.returncode != 0:
            logger.warn(f"avbtool add_hashtree_footer failed: {res_avb.stderr}")
            return False

        # Extract public key
        pubkey = tdp / "apex_extracted" / "apex_pubkey"
        subprocess.run([
            "python3", str(avbtool_bin),
            "extract_public_key",
            "--key", str(avb_key),
            "--output", str(pubkey)
        ], check=True)

        # Replace payload in extracted directory
        shutil.copy2(repacked_payload, payload_img)

        # Build unsigned APEX archive (STORED payload, DEFLATED rest)
        unsigned_apex = tdp / "com.android.bt.apex.unsigned"
        with zipfile.ZipFile(unsigned_apex, "w") as zout:
            for item in (tdp / "apex_extracted").rglob("*"):
                if item.is_file():
                    arcname = item.relative_to(tdp / "apex_extracted").as_posix()
                    if arcname.startswith("META-INF/"):
                        continue
                    compress = zipfile.ZIP_STORED if arcname == "apex_payload.img" else zipfile.ZIP_DEFLATED
                    zout.write(item, arcname, compress_type=compress)

        # Sign APEX
        signed_apex = tdp / "com.android.bt.apex.signed"
        signapk_jar = base_dir / "bin" / "signapk.jar"
        platform_pem = base_dir / "security" / "aosp_platform.x509.pem"
        platform_pk8 = base_dir / "security" / "aosp_platform.pk8"
        cmd_sign = [
            "/opt/homebrew/opt/openjdk/bin/java", "-jar", str(signapk_jar),
            "-a", "4096", "--align-file-size",
            str(platform_pem), str(platform_pk8),
            str(unsigned_apex), str(signed_apex)
        ]
        res_sign = subprocess.run(cmd_sign, capture_output=True, text=True)
        if res_sign.returncode != 0:
            logger.warn(f"signapk failed: {res_sign.stderr}")
            return False

        shutil.copy2(signed_apex, bt_apex)
        logger.success(f"Bluetooth APEX patched and signed successfully at {bt_apex.relative_to(fs_dir)}")

    return True
