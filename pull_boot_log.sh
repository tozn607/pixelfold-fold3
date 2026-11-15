#!/usr/bin/env bash
# NEVA Boot Log Puller & Filter
# Run this while in TWRP (or during boot if ADB is online) to extract a tiny, token-efficient boot log!

OUT_DIR="."
OUT_FILE="${OUT_DIR}/neva_filtered_log.txt"

echo "=== NEVA BOOT DIAGNOSTIC REPORT ($(date)) ===" > "$OUT_FILE"

echo "[*] Checking ADB connection..."
if adb get-state >/dev/null 2>&1 || adb shell true >/dev/null 2>&1; then
    echo "[+] Device connected via ADB!"

    # Mount /cache in TWRP if not already mounted
    adb shell "mount /cache 2>/dev/null || true"

    if adb shell "test -f /cache/neva/boot.log" 2>/dev/null; then
        echo "[+] Found persistent /cache/neva/boot.log! Pulling via fast USB..."
        adb pull /cache/neva/boot.log "${OUT_DIR}/boot.log" >/dev/null 2>&1 || true
        adb pull /cache/neva/props.txt "${OUT_DIR}/props.txt" >/dev/null 2>&1 || true
        for f in shim-cmp.txt mountinfo.txt apex-lib-after-mount.so; do
            adb pull "/cache/neva/$f" "${OUT_DIR}/$f" >/dev/null 2>&1 || true
        done
        
        echo -e "\n--- 1. SYSTEM PROPERTIES SNAPSHOT (/cache/neva/props.txt) ---" >> "$OUT_FILE"
        if [ -f "${OUT_DIR}/props.txt" ]; then
            grep -E 'init\.svc\.|ro\.boot\.|vold\.|apexd\.|keystore\.|odsign\.|sys\.boot|ro\.crypto' "${OUT_DIR}/props.txt" 2>/dev/null | head -n 120 >> "$OUT_FILE"
        fi

        echo -e "\n--- 1b. RINGBUF SHIM MOUNT VERIFICATION ---" >> "$OUT_FILE"
        if [ -f "${OUT_DIR}/shim-cmp.txt" ]; then
            echo "cmp result (0 = shim mounted over APEX lib): $(cat "${OUT_DIR}/shim-cmp.txt")" >> "$OUT_FILE"
        else
            echo "shim-cmp.txt missing (mount/exec did not run)" >> "$OUT_FILE"
        fi
        if [ -f "${OUT_DIR}/mountinfo.txt" ]; then
            grep -E 'libservice-connectivity|libneva-ringbuf' "${OUT_DIR}/mountinfo.txt" >> "$OUT_FILE" 2>/dev/null || echo "no shim mount entry in mountinfo" >> "$OUT_FILE"
        else
            echo "mountinfo.txt missing" >> "$OUT_FILE"
        fi
        if [ -f "${OUT_DIR}/apex-lib-after-mount.so" ]; then
            echo "apex-lib-after-mount.so: $(wc -c < "${OUT_DIR}/apex-lib-after-mount.so") bytes, sha256 $(shasum -a 256 "${OUT_DIR}/apex-lib-after-mount.so" | cut -c1-32)" >> "$OUT_FILE"
        else
            echo "apex-lib-after-mount.so missing" >> "$OUT_FILE"
        fi

        echo -e "\n--- 2. FATAL CRASHES & ERRORS IN boot.log ---" >> "$OUT_FILE"
        if [ -f "${OUT_DIR}/boot.log" ]; then
            LC_ALL=C tr -cd '\11\12\15\40-\176' < "${OUT_DIR}/boot.log" \
                | grep -a -i -E ' E | F |Fatal|CRASH|avc:  denied|init: |vold|keystore|apexd|SurfaceFlinger|Zygote|AndroidRuntime|FATAL EXCEPTION' \
                | tail -n 250 >> "$OUT_FILE" || true
            
            echo -e "\n--- 3. LAST 100 LINES OF boot.log ---" >> "$OUT_FILE"
            LC_ALL=C tr -cd '\11\12\15\40-\176' < "${OUT_DIR}/boot.log" \
                | tail -n 100 >> "$OUT_FILE" || true
        fi
    else
        echo "[!] /cache/neva/boot.log not found yet."
    fi

    if adb shell "ls /sys/fs/pstore/* >/dev/null 2>&1" 2>/dev/null; then
        echo "[+] Pulling /sys/fs/pstore/* ..."
        PSTORE_DIR=$(mktemp -d)
        adb pull /sys/fs/pstore/. "${PSTORE_DIR}/" >/dev/null 2>&1 || true
        if [ -f "${PSTORE_DIR}/console-ramoops-0" ]; then
            echo "[+] Found console-ramoops-0! Extracting critical kernel boot/crash events..."
            echo -e "\n--- 4. PSTORE CONSOLE-RAMOOPS CRITICAL EVENTS ---" >> "$OUT_FILE"
            LC_ALL=C tr -cd '\11\12\15\40-\176' < "${PSTORE_DIR}/console-ramoops-0" \
                | grep -a -i -E 'init: |Restarting system|Kernel panic|Fatal|apexd|vold|libprocessgroup|cgroup|keystore|linkerconfig|erofs|netd' \
                | tail -n 120 >> "$OUT_FILE" || true
            echo -e "\n--- 5. LAST 50 LINES OF PSTORE CONSOLE-RAMOOPS ---" >> "$OUT_FILE"
            LC_ALL=C tr -cd '\11\12\15\40-\176' < "${PSTORE_DIR}/console-ramoops-0" \
                | tail -n 50 >> "$OUT_FILE" || true
        fi
        rm -rf "${PSTORE_DIR}"
    fi

    if adb shell "ls /proc/last_kmsg >/dev/null 2>&1" 2>/dev/null; then
        echo "[+] Pulling /proc/last_kmsg -> ${OUT_DIR}/last_kmsg.txt ..."
        adb pull /proc/last_kmsg "${OUT_DIR}/last_kmsg.txt" >/dev/null 2>&1 || true
        if [ -f "${OUT_DIR}/last_kmsg.txt" ]; then
            echo -e "\n--- 6. LAST KERNEL INIT LOGS (/proc/last_kmsg) ---" >> "$OUT_FILE"
            LC_ALL=C tr -cd '\11\12\15\40-\176' < "${OUT_DIR}/last_kmsg.txt" \
                | grep -a -i -E 'init: [a-zA-Z0-9]|Restarting system|Kernel panic|Fatal|avc:  denied|apexd|vold|keystore|linkerconfig|erofs|netd' \
                | tail -n 160 >> "$OUT_FILE" || true
        fi
    fi
elif [ -f "${OUT_DIR}/last_kmsg.txt" ] || [ -f "/Volumes/AndroidKitchen/last_kmsg.txt" ]; then
    SRC_KMSG="${OUT_DIR}/last_kmsg.txt"
    [ -f "$SRC_KMSG" ] || SRC_KMSG="/Volumes/AndroidKitchen/last_kmsg.txt"
    echo "[*] No ADB device online; filtering existing ${SRC_KMSG}..."
    echo -e "\n--- 1. INIT / SELINUX / KERNEL ERRORS ---" >> "$OUT_FILE"
    LC_ALL=C tr -cd '\11\12\15\40-\176' < "$SRC_KMSG" \
        | grep -a -i -E "init: [a-zA-Z0-9]|selinux:|secilc|avc:|Kernel panic|Fatal|vold|apexd|keystore|linkerconfig|erofs|netd|Restarting system" \
        | tail -n 180 >> "$OUT_FILE" || true
fi

# Sanitize entire output report so binary pstore bytes never corrupt text tools
TMP_CLEAN="${OUT_FILE}.clean"
LC_ALL=C tr -cd '\11\12\15\40-\176' < "$OUT_FILE" > "$TMP_CLEAN" && mv "$TMP_CLEAN" "$OUT_FILE"

echo "[+] Done! Saved compact log ($(wc -l < "$OUT_FILE") lines) to: $OUT_FILE"
