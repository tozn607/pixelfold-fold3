# PixelFold-Fold3
![android](https://img.shields.io/badge/android-17-orange)
![pixel](https://img.shields.io/badge/donor-Pixel%209%20Pro%20Fold%20(comet)-blue)
![device](https://img.shields.io/badge/target-Galaxy%20Z%20Fold%203%20(q2q)-green)

Android 17 (Pixel ROM) porting engine for **Samsung Galaxy Z Fold 3** (`SM-F926B`, `q2q`, Snapdragon 888 `lahaina`, Linux kernel 5.4, VNDK v30) ported from **Google Pixel 9 Pro Fold** (`comet`).

## Architecture Overview

- **64-bit Userland + 32-bit Vendor HAL Bridge (`modules/fold3_hardware`, `modules/props`)**: Configures 64-bit-only Zygote (`ro.zygote=zygote64`) for apps while preserving Fold 3's stock 32-bit Bionic runtime (`/system/bin/bootstrap/linker`, `/system/bin/linker`, `/system/lib/*.so`, `/system/lib/bootstrap/*.so`) and injecting `LD_LIBRARY_PATH` into 32-bit vendor HAL `.rc` services.
- **Dynamic Linux 5.4 Kernel Adaptation (`modules/core_boot`)**: Dynamically resolves symbols and instruction offsets (via `llvm-nm` / `llvm-objdump`) to patch `init`, `libc.so` (`prctl`/`close_range`), `netd`, `libmeminfo.so`, and `com.google.android.tethering.apex` (`libservice-connectivity.so`), alongside `zygote_next64.rc` and cgroups v2 configuration.
- **Fold 3 Hardware, DEX v41 & SELinux Alignment (`modules/fold3_hardware`)**: Merges `system_ext`, preserves VNDK v30 APEX and Fold 3 display configs, applies DEX v41 (`services.jar` / `framework.jar`) AppZygote & RemoteDisplay safeguards, installs Treble 17 overlays, prunes unresolved `30.0.cil` mapping entries, and precompiles SELinux policy with `secilc`.
- **Aggressive Debloat (`modules/debloat`)**: Strips Tensor-specific daemons/services, heavy Google bloatware, telemetry, and conflicting `comet` overlays cleanly across partitions.

## Requirements

- macOS (`arm64` Apple Silicon) with Case-Sensitive APFS workspace recommended
- Python 3.10+
- Homebrew LLVM (`llvm-nm`, `llvm-objdump`) and `7z` (`p7zip` / `sevenzip`)
- Stock Fold 3 firmware zip (`SM-F926B`) in `input/`
- Pixel 9 Pro Fold factory zip (`comet`) in `input/`

## Quick Start

```bash
# Run full port pipeline (produces standalone images only)
python3 port_engine.py --clean --format img
```

Outputs are generated in `output/`:
- `output/super.img`
- `output/vendor_boot.img`
