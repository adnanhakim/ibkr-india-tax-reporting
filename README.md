# IBKR India Tax Reporter

Converts Interactive Brokers (IBKR) Flex Query & Activity Statement CSVs and SBI TT Buy Reference Rates into Indian Income Tax schedules (`Schedule FA`, `Schedule CG`, `Schedule FSI`, `Schedule TR`, `Form 67 / Form 44`) in a single multi-sheet `.xlsx` workbook with full audit trails.

## Features

- **Zero hardcoded ticker/country tables**:
  - Uses `IssuerCountryCode` directly from IBKR reports (e.g., `MELI` → `UY`, `ASML` → `NL`).
  - Enriches company legal name, business address, and ZIP code via the **SEC EDGAR API** (`company_tickers.json` + `submissions/CIK*.json`), cached in a single local JSON file (`.cache/ibkr_tax_report/sec_entities.json`).
  - Maps ISO-2 country codes to official **Indian ITR Country Codes & Names** (`src/ibkr_tax_report/data/itr_country_codes.json`, e.g., `2-UNITED STATES OF AMERICA`, `31-NETHERLANDS`, `598-URUGUAY`).
  - Defaults broker details to Interactive Brokers LLC if `prior_year_activity_csv` is omitted (e.g., for accounts opened in the current calendar year).
- **Schedule FA Table A2 & A3**:
  - Starts with the exact 12 official ITR columns (rounded to nearest integer INR using `ROUND_HALF_UP`) followed by audit columns.
  - Computes Daily Total Account NAV (Cash + Equities) for Table A2 and session-level holding periods with stock-split (`FS`/`RS`) adjustments for Table A3.
- **Rule 115 / Rule 128 FX**: Uses exact/preceding SBI TTBR for Schedule FA and preceding-month-end SBI TTBR for Schedule CG, Schedule FSI, and Form 67.

---

## Step 1: Export the IBKR Flex Reports

Log in to the **IBKR Client Portal** → **Performance & Reports** → **Flex Queries**.

### 1. `FA - Historical Transactions`
Click **+** to create a new **Activity Flex Query**:
- **Query Name**: `FA - Historical Transactions`
- **Sections**:
  - **Cash Transactions** → Select all columns
  - **Corporate Actions** → Choose **Detailed** → Select all columns
  - **Trades** → Choose **Execution** & **Closed Lots** → Select all columns
  - **Transfers** → Choose **Transfer** → Select all columns
- **Delivery Configuration**:
  - **Format**: `CSV`
  - **Period**: `Year to Date` (for mid-year checks) or **Custom Date Range** `01-Jan-2026` to `31-Mar-2027` (for final FY 2026-27 filing)
  - **Date Format**: `dd-MM-yyyy` (or `yyyy-MM-dd`)
- Click **Save Changes**.

### 2. `FA - Daily Valuations`
Click **+** to create a new **Activity Flex Query**:
- **Query Name**: `FA - Daily Valuations`
- **Sections**:
  - **Cash Report** → Select all columns
  - **Open Positions** → Choose **Lot** → Select all columns
  - **Prior Period Positions** → Select all columns
- **Delivery Configuration**:
  - **Format**: `CSV`
  - **Period**: `Year to Date` (for mid-year checks) or **Last Calendar Year** / **Custom Date Range** `01-Jan-2026` to `31-Dec-2026` (for final CY 2026 Schedule FA)
  - **Date Format**: `dd-MM-yyyy` (or `yyyy-MM-dd`)
- Click **Save Changes**.

### Which Date Range Does Each Report Need? (Example: CY 2026 / FY 2026-27 / AY 2027-28)
- **`FA - Daily Valuations` → `01-Jan-2026` to `31-Dec-2026` (Calendar Year)**  
  Schedule FA (Table A2 & A3) is strictly for the **Calendar Year**. `Open Positions (Lot)` and `EndingCash` are point-in-time snapshots as of `ToDate`, so `ToDate` must be `31-Dec-2026` (not `31-Mar-2027`).
- **`FA - Historical Transactions` → `01-Jan-2026` to `31-Mar-2027` (15 months)**  
  Schedule FA needs Jan–Dec 2026 transactions/dividends, while **Schedule CG, Schedule FSI, Schedule TR, and Form 67** follow the Indian Financial Year (`01-Apr-2026` to `31-Mar-2027`). Exporting `01-Jan-2026` to `31-Mar-2027` lets the script filter both windows accurately from one file.
- **`prior_year_activity_csv` (Optional)**  
  If your account was open in 2025, download the `31-Dec-2025` Activity Statement CSV to cross-verify `StartingCash`. If you opened your account in 2026, set `"prior_year_activity_csv": null` in your config JSON.

---

## Step 1B: Export Zerodha Reports (Optional)

Log in to **Zerodha Console** → **Reports** → **Tax P&L** and **Dividends**:

1. **Tax P&L Report** (`tax_pnl_csv`, `.xlsx` or `.csv`):
   - Select Financial Year **2026-27** (`01-Apr-2026` to `31-Mar-2027`) and download as `.xlsx`.
   - Covers `Equity - Short Term` (Section **111A**), `Equity - Long Term` (Section **112A**), `Mutual Funds`, and `Equity Dividends`.
2. **Equity Dividends Report** (`dividend_csv`, optional `.xlsx` or `.csv`):
   - Download for FY **2026-27** if you want to supply dividends separately (otherwise the `Equity Dividends` section inside the Tax P&L file is used).

Add the `"zerodha"` block to your `config.json`:

```json
  "zerodha": {
    "files": {
      "tax_pnl_csv": "zerodha-taxpnl-2026.xlsx",
      "dividend_csv": "zerodha-dividends-2026.xlsx",
      "output_excel_xlsx": "Zerodha_India_Tax_Report_2026.xlsx"
    }
  }
```

Generated sheets include `Table_F_5_Periods` (5 Advance Tax windows), `CG_Summary_111A_112A`, `Schedule_CG_111A_STCG`, `Schedule_CG_112A_LTCG`, `Mutual_Funds_CG`, and `Dividends_Other_Sources`.

---

## Step 2: Add CSV Files to the Project

Place your downloaded IBKR CSV files in the project root folder (or a subfolder such as `data/`):

1. `FA_-_Daily_Valuations.csv` (from `FA - Daily Valuations` Flex Query)
2. `FA_-_Historical_Transactions.csv` (from `FA - Historical Transactions` Flex Query)
3. *(Optional)* `prior_year_activity.csv` (prior-year Activity Statement CSV for `31-Dec-2025`)

### SBI TT Buy Reference Rates (`SBI_REFERENCE_RATES_USD.csv`)
You do **not** need to download this manually—by default the script automatically downloads and caches `SBI_REFERENCE_RATES_USD.csv` from [sahilgupta/sbi-fx-ratekeeper](https://github.com/sahilgupta/sbi-fx-ratekeeper/blob/main/csv_files/SBI_REFERENCE_RATES_USD.csv) into `.cache/ibkr_tax_report/SBI_REFERENCE_RATES_USD.csv`.

If you prefer to use your own local copy, download it from that repository and set `"sbi_tt_rates_csv": "SBI_REFERENCE_RATES_USD.csv"` in your config JSON.

---

## Step 3: Create & Rename Your Config JSON

Copy `config.example.json` to `config.json` (or create a separate file per person/year, such as `config-<name>.json`):

**macOS (zsh):**
```zsh
cp config.example.json config.json
# or for a separate profile:
cp config.example.json config-<name>.json
```

**Windows (PowerShell):**
```powershell
Copy-Item config.example.json config.json
# or for a separate profile:
Copy-Item config.example.json config-<name>.json
```

Edit `config.json` (or `config-<name>.json`) and update:
- `calendar_year`: `2026`
- `financial_year_start` / `financial_year_end`: `"2026-04-01"` / `"2027-03-31"`
- `account_open_date`: your IBKR account opening date (`"YYYY-MM-DD"`)
- `taxpayer_tin_or_pan`: your PAN
- `files`: exact filenames/paths of your CSVs and desired `output_excel_xlsx`
- `api.sec_edgar_user_agent`: your name/email (required by SEC EDGAR, e.g. `"MyTaxReport/1.0 (you@example.com)"`)

---

## Step 4: Set Up Python Virtual Environment & Run (`main.py`)

### macOS (zsh)

```zsh
cd /path/to/ibkr-tax-reporting

# 1. Create and activate venv (first time only)
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

# 2. Run using ./config.json
.venv/bin/python main.py

# 3. Run using a specific config file (e.g. config-<name>.json)
.venv/bin/python main.py --config config-<name>.json
```

### Windows (PowerShell)

```powershell
cd C:\path\to\ibkr-tax-reporting

# 1. Create and activate venv (first time only)
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt

# 2. Run using .\config.json
.\.venv\Scripts\python.exe main.py

# 3. Run using a specific config file (e.g. config-<name>.json)
.\.venv\Scripts\python.exe main.py --config config-<name>.json
```

*(If PowerShell blocks `Activate.ps1`, you can skip activating and run `.\.venv\Scripts\python.exe main.py` directly.)*

### Optional CLI Flags

- `--config <path>` — path to a custom config JSON (defaults to `./config.json` if present)
- `--output <path>` — override output `.xlsx` file path
- `--no-api` — run fully offline using `.cache/ibkr_tax_report/sec_entities.json` and IBKR data only
- `--refresh-cache` — bypass local disk cache and re-fetch SEC EDGAR / country metadata
- `-v` — enable verbose debug logging

---

## Running Tests

**macOS (zsh):**
```zsh
PYTHONPATH=src .venv/bin/pytest
```

**Windows (PowerShell):**
```powershell
$env:PYTHONPATH="src"; .\.venv\Scripts\python.exe -m pytest
```
