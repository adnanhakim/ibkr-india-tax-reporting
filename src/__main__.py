"""Module entry point for `python -m ibkr_tax_report`."""

from .cli import main

if __name__ == "__main__":
    raise SystemExit(main())
