#!/usr/bin/env bash
# ==============================================================================
# NEVA Custom ROM Builder & Android 16 Porting Tool
# Target: Samsung Galaxy Z Fold 3 (SM-F926B)
# Donor : Samsung Galaxy Z Fold 5 (SM-F946B) - Android 16 / One UI 8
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
 Android 16 Porting Engine: Fold 5 -> Fold 3 (SM-F926B)
 One UI 8 Port Builder with Debloat & Knox Bypass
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

show_status() {
    echo -e "\n[*] Checkpoint Status:"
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
    echo "  --format <FMT>    Output format: 'img' (default), 'tar' (Odin TAR only), 'both' (images + TAR)"
    echo "  --img             Build only .img files (super.img & vendor_boot.img for TWRP/fastboot) (Default)"
    echo "  --tar             Build Odin .tar package (AP slot flashable)"
    echo "  --both            Build both .img files and Odin .tar package"
    echo "  --step <STAGE>    Force execution of a specific stage"
    echo "                    (extract_target | extract_donor | unpack_fs | patch | repack | build_super | patch_vb)"
    echo "  --raw             Generate raw unsparse super.img (default is sparse)"
    echo "  --help, -h        Display this help message"
    echo ""
}

# Main Execution
show_banner
check_dependencies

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
        --img|--no-tar)
            ARGS+=("--format" "img")
            FORMAT_SELECTED="img"
            shift
            ;;
        --tar)
            ARGS+=("--format" "tar")
            FORMAT_SELECTED="tar"
            shift
            ;;
        --both)
            ARGS+=("--format" "both")
            FORMAT_SELECTED="both"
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
    echo "  1) Only flashable .img files (super.img & vendor_boot.img for TWRP/Fastboot) (Default)"
    echo "  2) Only Odin-flashable .tar (for Samsung Odin AP flash)"
    echo "  3) Both .img and Odin .tar (covers Odin, TWRP & Fastboot)"
    read -rp "Enter choice [1-3, default=1]: " fmt_choice
    case "$fmt_choice" in
        2)
            ARGS+=("--format" "tar")
            ;;
        3)
            ARGS+=("--format" "both")
            ;;
        *)
            ARGS+=("--format" "img")
            ;;
    esac
fi

# Run engine
python3 "${SCRIPT_DIR}/port_engine.py" "${ARGS[@]}"
