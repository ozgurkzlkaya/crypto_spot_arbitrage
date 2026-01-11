# Arbitrage (USDT Spot, Cross-Exchange)

Cross-exchange spot arbitrage scanner for Binance, Bybit, and KuCoin.
Inventory/prefunded mode only; no live execution in this repo.

## What it does
- Scans common USDT pairs across all three exchanges
- Ranks gross spreads, then computes net profit after costs
- Outputs top candidates with breakdowns and flags

## Setup
```bash
python -m venv .venv
.venv\\Scripts\\activate
pip install -r requirements.txt
```

## Run
```bash
python -m app.cli scan --preset MEDIUM --quote USDT --notional 50 --top-gross 100 --top-net 20 --debug
```

## No secrets in repo
- Copy `config.example.yaml` to `config.yaml` locally if needed.
- API keys must be provided via `.env` or environment variables.
- `config.yaml` and `.env` are gitignored by default.
