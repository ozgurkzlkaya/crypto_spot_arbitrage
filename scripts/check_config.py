from src.config.loader import load_config
cfg = load_config('config/config.yaml')
required=["MIN_GROSS_SPREAD","MIN_NET_PROFIT","SLEEP_MIN_SECONDS","SLEEP_MAX_SECONDS","TRADE_DEFAULT_SIZE_USD","MAX_TRANSFER_FEE_USD"]
miss=[k for k in required if k not in cfg]
print('missing_keys=', miss)
print('SLEEP_MIN_SECONDS=', cfg.get('SLEEP_MIN_SECONDS'))
