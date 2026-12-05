"""Command-line interface for IBKR India Tax Reporter."""

from __future__ import annotations

import argparse
import logging
from typing import Optional, Sequence

from .config import load_config
from .pipeline import generate_tax_report


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="ibkr-tax-report",
        description="Convert IBKR Flex & Activity CSVs into Indian Income Tax schedules (.xlsx).",
    )
    parser.add_argument(
        "-c",
        "--config",
        help="Path to JSON configuration file (defaults to ./config.json if present).",
    )
    parser.add_argument(
        "-o",
        "--output",
        help="Override output Excel (.xlsx) file path.",
    )
    parser.add_argument(
        "--no-api",
        action="store_true",
        help="Disable live SEC EDGAR and REST Countries API calls (use cache/IBKR only).",
    )
    parser.add_argument(
        "--refresh-cache",
        action="store_true",
        help="Bypass local API disk cache and fetch fresh responses.",
    )
    parser.add_argument(
        "-v",
        "--verbose",
        action="store_true",
        help="Enable debug logging.",
    )
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(levelname)s: %(message)s",
    )

    config = load_config(args.config)
    if args.output:
        config.ibkr.files.output_excel_xlsx = args.output
    if args.no_api:
        config.api.enabled = False
    if args.refresh_cache:
        config.api.refresh_cache = True

    sheets = generate_tax_report(config)
    print(f"Successfully generated: {config.ibkr.files.output_excel_xlsx}")
    for name, data in sheets:
        print(f"  - {name:<25}: {len(data)} rows")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
