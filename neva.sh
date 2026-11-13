#!/usr/bin/env bash
# ==============================================================================
# NEVA Custom ROM Builder & Android 17 Porting Tool
# Target: Samsung Galaxy Z Fold 3 (SM-F926B)
# Donor : Samsung Galaxy Z Fold 5 (SM-F946B) - Android 17 / One UI 9
# ==============================================================================

set -e

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
export PATH="${SCRIPT_DIR}/bin:${PATH}"

show_banner() {
    cat << "EOF"
  _   _ ________      __       
 | \ | |  ____\ \    / /\      
 |  \| | |__   \ \  / /  \     
 | . ` |  __|   \ \/ / /\ \    
 | |\  | |____   \  / ____ \   
 |_| \_|______|   \/_/    \_\  
==========================================================
 Android 17 Porting Engine: Fold 5 -> Fold 3 (SM-F926B)
 One UI 9 Port Builder with Debloat & Knox Bypass
==========================================================
EOF
}

check_dependencies() {
    local missing=0
    for cmd in python3 lz4 tar; do
        if ! command -v "$cmd" &>/dev/null; then
            echo "[-] Error: required command '$cmd' is not installed."
            missing=1
        fi
    done

    for bin in imgkit lpmake; do
        if [ ! -x "${SCRIPT_DIR}/bin/${bin}" ]; then
            echo "[-] Error: binary '${bin}' missing or not executable in ${SCRIPT_DIR}/bin/"
            missing=1
        fi
    done

    if [ "$missing" -eq 1 ]; then
        exit 1
    fi
}

auto_update_build_date() {
    local today
    today="$(date +"%Y%m%d")"
    python3 -c "
import json
from pathlib import Path
info_path = Path('${SCRIPT_DIR}/neva_info.json')
if info_path.exists():
    try:
        with open(info_path, 'r', encoding='utf-8') as f:
            d = json.load(f)
    except Exception:
        d = {}
    if d.get('build_date') != '${today}':
        d['build_date'] = '${today}'
        d.pop('rom_codename', None)
        with open(info_path, 'w', encoding='utf-8') as f:
            json.dump(d, f, indent=2)
            f.write('\n')
" 2>/dev/null || true
}

show_status() {
    if [ -f "${SCRIPT_DIR}/neva_info.json" ]; then
        python3 -c "
import json
with open('${SCRIPT_DIR}/neva_info.json') as f:
    d = json.load(f)
print(f'\n[*] ROM Target: NevaOS v{d.get(\"rom_version\", \"?\")} ({d.get(\"build_type\", \"?\")}) | Build Date: {d.get(\"build_date\", \"?\")}')
" 2>/dev/null || true
    fi
    echo -e "[*] Checkpoint Status:"
    if [ -f "${SCRIPT_DIR}/.neva_checkpoint.json" ]; then
        python3 -c "
import json
with open('${SCRIPT_DIR}/.neva_checkpoint.json') as f:
    d = json.load(f)
for k, v in d.items():
    status = 'DONE' if v.get('completed') else 'PENDING'
    print(f'  - {k:<25}: {status}')
"
    else
        echo "  No previous run found. Ready for fresh build."
    fi
    echo ""
}

show_help() {
    echo "Usage: ./neva.sh [OPTIONS]"
    echo ""
    echo "Options:"
    echo "  --resume          Resume where previous run left off (default behavior)"
    echo "  --clean           Wipe intermediate workspace and restart from scratch"
    echo "  --status          Show current build & checkpoint status"
    echo "  --format <FMT>    Packaging format: 'zip' (default), 'package', or 'img'"
    echo "  --zip             Option 1: TWRP 1-Click Flashable ZIP archive (Default - for testing)"
    echo "  --package, --tar  Option 2: Odin TAR and TWRP/Fastboot 1-Click Flashable ZIP archive"
    echo "  --release         Alias for --package (Option 2)"
    echo "  --img             Option 3: Only flashable .img files (Manual flashing via Fastboot/TWRP)"
    echo "  --step <STAGE>    Force execution of a specific stage"
    echo "                    (extract_target | extract_donor | unpack_fs | patch | repack | build_super | patch_vb | package | updater)"
    echo "  --raw             Generate raw unsparse super.img (default is sparse)"
    echo "  --help, -h        Display this help message"
    echo ""
}

# Main Execution
show_banner
check_dependencies
auto_update_build_date

ARGS=()
FORMAT_SELECTED=""

while [[ $# -gt 0 ]]; do
    case "$1" in
        --clean)
            ARGS+=("--clean")
            shift
            ;;
        --resume)
            # Default behavior
            shift
            ;;
        --status)
            show_status
            exit 0
            ;;
        --format)
            ARGS+=("--format" "$2")
            FORMAT_SELECTED="$2"
            shift 2
            ;;
        --zip|--no-tar)
            ARGS+=("--format" "zip")
            FORMAT_SELECTED="zip"
            shift
            ;;
        --img)
            ARGS+=("--format" "img")
            FORMAT_SELECTED="img"
            shift
            ;;
        --package|--release|--tar|--both)
            ARGS+=("--format" "package")
            FORMAT_SELECTED="package"
            shift
            ;;
        --step)
            ARGS+=("--step" "$2")
            shift 2
            ;;
        --raw)
            ARGS+=("--raw")
            shift
            ;;
        --help|-h)
            show_help
            exit 0
            ;;
        *)
            echo "[-] Unknown option: $1"
            show_help
            exit 1
            ;;
    esac
done

# If no arguments provided in interactive terminal, prompt user
if [ ${#ARGS[@]} -eq 0 ] && [ -t 0 ]; then
    show_status
    echo "Select an action:"
    echo "  1) Start / Resume Porting (Recommended)"
    echo "  2) Clean and Rebuild from Scratch"
    echo "  3) Show Status"
    echo "  4) Exit"
    read -rp "Enter choice [1-4, default=1]: " action_choice
    case "$action_choice" in
        2)
            ARGS+=("--clean")
            current_info=$(python3 -c "
import json
from pathlib import Path
info_file = Path('${SCRIPT_DIR}/neva_info.json')
b_type = 'Stable'
r_ver = '1.0'
if info_file.exists():
    try:
        with open(info_file, 'r', encoding='utf-8') as f:
            d = json.load(f)
            b_type = d.get('build_type', 'Stable')
            r_ver = d.get('rom_version', '1.0')
    except Exception:
        pass
print(f'{b_type}|{r_ver}')
" 2>/dev/null || echo "Stable|1.0")

            current_build_type="${current_info%%|*}"
            current_rom_ver="${current_info##*|}"

            echo ""
            echo "Configure build details for Clean Rebuild:"
            
            cur_type_lower=$(echo "$current_build_type" | tr '[:upper:]' '[:lower:]')
            default_bt_choice=1
            if [ "$cur_type_lower" = "beta" ]; then
                default_bt_choice=2
            fi

            echo "Select build type (current: ${current_build_type}):"
            echo "  1) Stable"
            echo "  2) Beta"
            read -rp "Enter choice [1-2, default=${default_bt_choice}]: " bt_choice
            [ -z "$bt_choice" ] && bt_choice="$default_bt_choice"
            if [ "$bt_choice" = "2" ]; then
                selected_build_type="Beta"
            else
                selected_build_type="Stable"
            fi

            echo ""
            read -rp "Enter ROM version (current: ${current_rom_ver}) [default: ${current_rom_ver}]: " ver_choice
            [ -z "$ver_choice" ] && ver_choice="$current_rom_ver"

            today_str="$(date +"%Y%m%d")"
            python3 -c "
import json
from pathlib import Path
info_file = Path('${SCRIPT_DIR}/neva_info.json')
data = {}
if info_file.exists():
    try:
        with open(info_file, 'r', encoding='utf-8') as f:
            data = json.load(f)
    except Exception:
        data = {}
data['build_type'] = '${selected_build_type}'
data['rom_version'] = '${ver_choice}'
data['build_date'] = '${today_str}'
data.pop('rom_codename', None)
with open(info_file, 'w', encoding='utf-8') as f:
    json.dump(data, f, indent=2)
    f.write('\n')
" 2>/dev/null || true
            echo "[+] Build configured: NevaOS v${ver_choice} (${selected_build_type}, ${today_str})"
            ;;
        3)
            show_status
            exit 0
            ;;
        4)
            echo "Exiting."
            exit 0
            ;;
        *)
            ;;
    esac

    echo ""
    echo "Select output packaging format:"
    echo "  1) TWRP 1-Click Flashable ZIP (Default - for testing)"
    echo "  2) Odin TAR & TWRP/Fastboot 1-Click Flashable ZIP (for Samsung Odin AP flash & TWRP recovery releases)"
    echo "  3) Only flashable .img files (Manual flashing via Fastboot/TWRP)"
    read -rp "Enter choice [1-3, default=1]: " fmt_choice
    case "$fmt_choice" in
        2)
            ARGS+=("--format" "package")
            ;;
        3)
            ARGS+=("--format" "img")
            ;;
        *)
            ARGS+=("--format" "zip")
            ;;
    esac
fi

# Run engine
python3 "${SCRIPT_DIR}/port_engine.py" "${ARGS[@]}"
