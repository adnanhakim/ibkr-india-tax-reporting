# IBKR India Tax Reporter

Converts Interactive Brokers (IBKR) Flex Query & Activity Statement CSVs and SBI TT Buy Reference Rates into Indian Income Tax schedules (`Schedule FA`, `Schedule CG`, `Schedule FSI`, `Schedule TR`, `Form 67 / Form 44`) in a single multi-sheet `.xlsx` workbook with full audit trails.

## Features

- **Zero hardcoded ticker/country tables**:
  - Uses `IssuerCountryCode` directly from IBKR reports (e.g., `MELI` -> `UY`, `ASML` -> `NL`).
  - Enriches company legal name, business address, and ZIP code via the **SEC EDGAR API** (`company_tickers.json` + `submissions/CIK*.json`), with local disk caching and rate limiting.
  - Resolves ISO-2 country codes to country names and ISD dialing codes via the **REST Countries API**, with local disk caching.
  - Extracts broker name, address, ZIP code, and country from the IBKR Activity Statement.
- **Schedule FA Table A3**: Groups lots into continuous holding sessions per symbol (splitting when a position drops to 0 and is later re-entered).
- **Rule 115 / Rule 128 FX**: Uses exact/preceding SBI TTBR for Schedule FA and preceding-month-end SBI TTBR for Schedule CG, Schedule FSI, and Form 67.

## Setup

```bash
python -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
```

Copy `config.example.json` to `config.json` and update your PAN, account opening date, and file paths:

```bash
cp config.example.json config.json
```

> **Note:** SEC EDGAR requires a descriptive `User-Agent` header (`Name email@domain.com`). Set `api.sec_edgar_user_agent` in `config.json` or the `SEC_EDGAR_USER_AGENT` environment variable.

## Usage

```bash
# Run with ./config.json (or defaults)
ibkr-tax-report

# Or via python -m
python -m ibkr_tax_report --config config.json --output IBKR_India_Tax_Report.xlsx

# Offline mode (uses cached API data or IBKR-only fallback)
ibkr-tax-report --no-api

# Refresh cached SEC EDGAR / country metadata
ibkr-tax-report --refresh-cache
```

## Running Tests

```bash
pytest
```
