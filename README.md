# NevaOS Fold 3
![andr](https://img.shields.io/badge/android-16-orange)
![one](https://img.shields.io/badge/OneUI-8.5-blue)
![boot](https://img.shields.io/badge/status-booting-brightgreen)

Android 16 (One UI 8) ROM porting engine for Samsung Galaxy Z Fold 3 (`SM-F926B`, `q2q`, Linux kernel 5.4) ported from Samsung Galaxy Z Fold 5 (`SM-F946B`, `q5q`). 


## Why?
Well, starting from OneUI 8, Samsung has removed the ability to enable OEM unlocking, which essentially kills Bootloader Unlocking on Samsung devices that run it. Fortunately, Z Fold 3 is the newest Fold to NOT be updated to OneUI 8 officially, which opens the door for countless possibilities for ported OneUI ROMs in the future.

## Requirements

- macOS (Apple Silicon arm64 recommended)
- Python 3.10+
- Stock Fold 3 firmware in `input/`
- Stock Fold 5 firmware in `input/`

## Quick Start

```bash
# Run the port engine
./neva.sh

# Or build images directly with python
python3 port_engine.py --format img --step build_super
```
