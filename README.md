# NevaOS Fold 3

Android 16 (One UI 8) ROM porting engine for Samsung Galaxy Z Fold 3 (`SM-F926B`, `q2q`, Linux kernel 5.4) ported from Samsung Galaxy Z Fold 5 (`SM-F946B`, `q5q`).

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
