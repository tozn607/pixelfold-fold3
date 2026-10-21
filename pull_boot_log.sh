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
            grep -E ' E | F |Fatal|CRASH|avc:  denied|init: |vold|keystore|apexd|SurfaceFlinger|Zygote|AndroidRuntime|FATAL EXCEPTION' "${OUT_DIR}/boot.log" 2>/dev/null | tail -n 250 >> "$OUT_FILE"
            
            echo -e "\n--- 3. LAST 100 LINES OF boot.log ---" >> "$OUT_FILE"
            tail -n 100 "${OUT_DIR}/boot.log" 2>/dev/null >> "$OUT_FILE"
        fi
    else
        echo "[!] /cache/neva/boot.log not found yet."
    fi

    if adb shell "test -f /sys/fs/pstore/console-ramoops-0" 2>/dev/null; then
        echo "[+] Found /sys/fs/pstore/console-ramoops-0! Extracting critical kernel boot/crash events..."
        echo -e "\n--- 4. PSTORE CONSOLE-RAMOOPS CRITICAL EVENTS ---" >> "$OUT_FILE"
        adb shell "grep -a -E 'init: |Restarting system|Kernel panic|Fatal|apexd|vold|libprocessgroup|cgroup' /sys/fs/pstore/console-ramoops-0 2>/dev/null | tail -n 120" >> "$OUT_FILE"
        echo -e "\n--- 5. LAST 50 LINES OF PSTORE CONSOLE-RAMOOPS ---" >> "$OUT_FILE"
        adb shell "tail -n 50 /sys/fs/pstore/console-ramoops-0 2>/dev/null" >> "$OUT_FILE"
    fi

    if adb shell "test -f /proc/last_kmsg" 2>/dev/null; then
        echo "[+] Extracting concise summary from /proc/last_kmsg..."
        echo -e "\n--- 6. LAST KERNEL INIT LOGS (/proc/last_kmsg) ---" >> "$OUT_FILE"
        adb shell "grep -a -E 'init: [a-zA-Z0-9]|Restarting system|Kernel panic|Fatal|avc:  denied' /proc/last_kmsg 2>/dev/null | tail -n 120" >> "$OUT_FILE"
    fi
elif [ -f "/Volumes/AndroidKitchen/last_kmsg.txt" ]; then
    echo "[*] No ADB device online; filtering existing /Volumes/AndroidKitchen/last_kmsg.txt..."
    echo -e "\n--- 1. INIT / SELINUX / KERNEL ERRORS ---" >> "$OUT_FILE"
    grep -E "init: [a-zA-Z0-9]|selinux:|secilc|avc:|Kernel panic|Fatal|vold|apexd|erofs|Restarting system" "/Volumes/AndroidKitchen/last_kmsg.txt" | tail -n 180 >> "$OUT_FILE"
fi

echo "[+] Done! Saved compact log ($(wc -l < "$OUT_FILE") lines) to: $OUT_FILE"
