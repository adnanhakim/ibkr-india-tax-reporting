"""Root launcher for running IBKR India Tax Reporter directly with `.venv/bin/python main.py`."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))

from ibkr_tax_report.cli import main

if __name__ == "__main__":
    raise SystemExit(main())
