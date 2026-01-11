"""
Config Loader Utility
Environment variables ve config.yaml dosyasını yükler ve birleştirir.
API key'ler önce environment variables'dan okunur, yoksa config.yaml'dan.
"""

import os
import yaml
import logging
from pathlib import Path
from typing import Dict, Any, Optional, List
from dotenv import load_dotenv

logger = logging.getLogger(__name__)

def load_config(config_path: str = 'config.yaml') -> Dict[str, Any]:
    """
    Konfigürasyon dosyasını yükle ve environment variables ile birleştir.
    
    Öncelik sırası:
    1. Environment variables (en yüksek öncelik)
    2. config.yaml dosyası
    
    Args:
        config_path: Config YAML dosyasının yolu
        
    Returns:
        Birleştirilmiş konfigürasyon sözlüğü
    """
    # .env dosyasını yükle (proje kök dizininde)
    root_dir = Path(__file__).parent.parent.parent
    env_path = root_dir / '.env'
    
    if env_path.exists():
        load_dotenv(env_path)
        logger.info(f"[ConfigLoader] .env dosyası yüklendi: {env_path}")
    else:
        # Mevcut dizinde de kontrol et
        load_dotenv()  # python-dotenv otomatik olarak mevcut dizinde .env arar
        logger.warning("[ConfigLoader] .env dosyası bulunamadı, sadece config.yaml kullanılacak")
    
    # Config YAML dosyasını yükle
    config = {}
    config_file = Path(config_path)
    
    if not config_file.is_absolute():
        # Relative path ise, proje kök dizininden başlat
        config_file = Path(__file__).parent.parent.parent / config_path
    
    if config_file.exists():
        try:
            with open(config_file, 'r', encoding='utf-8') as f:
                config = yaml.safe_load(f) or {}
            logger.info(f"[ConfigLoader] Config YAML yüklendi: {config_file}")
        except Exception as e:
            logger.error(f"[ConfigLoader] Config YAML yükleme hatası: {e}")
            config = {}
    else:
        logger.warning(f"[ConfigLoader] Config dosyası bulunamadı: {config_file}")
        config = {}
    
    # Environment variables'dan API key'leri al
    api_keys_from_env = _load_api_keys_from_env()
    
    # Config'i environment variables ile birleştir
    if api_keys_from_env:
        if 'api_keys' not in config:
            config['api_keys'] = {}
        
        # Environment variables'daki değerler config.yaml'dakileri override eder
        for exchange, keys in api_keys_from_env.items():
            if exchange not in config['api_keys']:
                config['api_keys'][exchange] = {}
            
            # Mevcut değerleri koru, sadece env'de varsa değiştir
            for key, value in keys.items():
                if value:  # Sadece değer varsa
                    config['api_keys'][exchange][key] = value
                    logger.info(f"[ConfigLoader] {exchange} API {key} environment variable'dan yüklendi")
        
        # exchanges bölümünü de güncelle (backward compatibility için)
        if 'exchanges' in config and isinstance(config['exchanges'], list):
            exchange_mapping = {
                'binance': ('api_key', 'secret_key'),
                'kucoin': ('api_key', 'secret_key', 'passphrase'),
                'bybit': ('api_key', 'api_secret')
            }
            
            for exchange_config in config['exchanges']:
                exchange_name = exchange_config.get('name', '').lower()
                if exchange_name in api_keys_from_env:
                    env_keys = api_keys_from_env[exchange_name]
                    mapping = exchange_mapping.get(exchange_name, ())
                    
                    for key in mapping:
                        if key in env_keys and env_keys[key]:
                            if key == 'secret_key' and 'api_secret' not in exchange_config:
                                exchange_config['api_secret'] = env_keys[key]
                            elif key == 'api_secret':
                                exchange_config['api_secret'] = env_keys[key]
                            else:
                                exchange_config[key] = env_keys[key]
    
    # Config validation
    validation_errors = validate_config(config)
    if validation_errors:
        logger.warning(f"[ConfigLoader] Config validation uyarıları: {len(validation_errors)} adet")
        for error in validation_errors[:10]:  # İlk 10 hatayı göster
            logger.warning(f"[ConfigLoader] ⚠️  {error}")
        if len(validation_errors) > 10:
            logger.warning(f"[ConfigLoader] ... ve {len(validation_errors) - 10} adet daha uyarı var")
    else:
        logger.info("[ConfigLoader] ✅ Config validation başarılı")
    
    return config


def validate_config(config: Dict[str, Any]) -> List[str]:
    """
    Config dosyasını doğrula ve hataları döndür.
    
    Args:
        config: Yüklenmiş config sözlüğü
        
    Returns:
        Hata mesajları listesi (boş ise config geçerli)
    """
    errors = []
    
    # 1. Zorunlu bölümler kontrolü
    required_sections = ['execution', 'risk_management', 'security']
    for section in required_sections:
        if section not in config:
            errors.append(f"Eksik bölüm: '{section}'")
    
    # 2. Execution bölümü kontrolü
    if 'execution' in config:
        exec_config = config['execution']
        
        # Paper trade kontrolü (opsiyonel ama önerilir)
        if 'paper_trade' not in exec_config:
            errors.append("'execution.paper_trade' tanımlı değil (varsayılan: true)")
        
        # Zorunlu alanlar
        required_exec_fields = ['default_trade_amount', 'max_notional', 'scan_interval_ms']
        for field in required_exec_fields:
            if field not in exec_config:
                errors.append(f"Eksik alan: 'execution.{field}'")
            elif exec_config[field] is None:
                errors.append(f"Boş değer: 'execution.{field}'")
        
        # Değer aralığı kontrolleri
        if 'default_trade_amount' in exec_config:
            try:
                amount = float(exec_config['default_trade_amount'])
                if amount <= 0 or amount > 1000:
                    errors.append(f"'execution.default_trade_amount' geçersiz aralık: {amount} (0-1000 arası olmalı)")
            except (ValueError, TypeError):
                errors.append(f"'execution.default_trade_amount' geçersiz tip: {type(exec_config['default_trade_amount'])}")
        
        if 'scan_interval_ms' in exec_config:
            try:
                interval = int(exec_config['scan_interval_ms'])
                if interval < 100 or interval > 60000:
                    errors.append(f"'execution.scan_interval_ms' geçersiz aralık: {interval} (100-60000 arası olmalı)")
            except (ValueError, TypeError):
                errors.append(f"'execution.scan_interval_ms' geçersiz tip: {type(exec_config['scan_interval_ms'])}")
    
    # 3. Risk management kontrolü
    if 'risk_management' in config:
        risk_config = config['risk_management']
        
        required_risk_fields = ['max_daily_loss_usdt', 'max_position_size_usdt', 'stop_loss_pct']
        for field in required_risk_fields:
            if field not in risk_config:
                errors.append(f"Eksik alan: 'risk_management.{field}'")
            else:
                try:
                    value = float(risk_config[field])
                    if value < 0:
                        errors.append(f"'risk_management.{field}' negatif olamaz: {value}")
                except (ValueError, TypeError):
                    errors.append(f"'risk_management.{field}' geçersiz tip: {type(risk_config[field])}")
    
    # 4. Security kontrolü
    if 'security' in config:
        sec_config = config['security']
        
        required_sec_fields = ['max_daily_trades', 'max_concurrent_trades', 'max_slippage_pct']
        for field in required_sec_fields:
            if field not in sec_config:
                errors.append(f"Eksik alan: 'security.{field}'")
            else:
                try:
                    value = float(sec_config[field])
                    if value < 0:
                        errors.append(f"'security.{field}' negatif olamaz: {value}")
                except (ValueError, TypeError):
                    errors.append(f"'security.{field}' geçersiz tip: {type(sec_config[field])}")
    
    # 5. API Keys kontrolü (uyarı seviyesinde)
    if 'api_keys' in config:
        api_keys = config['api_keys']
        missing_keys = []
        
        # En az bir exchange'in API key'i olmalı
        exchanges_with_keys = []
        for exchange in ['binance', 'kucoin', 'bybit']:
            if exchange in api_keys:
                exchange_config = api_keys[exchange]
                # API key veya secret key varsa say
                if exchange_config.get('api_key') or exchange_config.get('secret_key') or exchange_config.get('api_secret'):
                    exchanges_with_keys.append(exchange)
        
        if not exchanges_with_keys:
            errors.append("⚠️  Hiçbir exchange için API key tanımlı değil (environment variables kontrol edin)")
        else:
            logger.info(f"[ConfigLoader] API key'ler bulundu: {', '.join(exchanges_with_keys)}")
    
    # 6. Monitoring kontrolü
    if 'monitoring' in config:
        mon_config = config['monitoring']
        if 'prometheus_port' in mon_config:
            try:
                port = int(mon_config['prometheus_port'])
                if port < 1024 or port > 65535:
                    errors.append(f"'monitoring.prometheus_port' geçersiz port: {port} (1024-65535 arası olmalı)")
            except (ValueError, TypeError):
                errors.append(f"'monitoring.prometheus_port' geçersiz tip: {type(mon_config['prometheus_port'])}")
    
    return errors


def _load_api_keys_from_env() -> Dict[str, Dict[str, str]]:
    """
    Environment variables'dan API key'leri yükle.
    
    Beklenen format:
    - BINANCE_API_KEY, BINANCE_SECRET_KEY
    - KUCOIN_API_KEY, KUCOIN_SECRET_KEY, KUCOIN_PASSPHRASE
    - BYBIT_API_KEY, BYBIT_API_SECRET
    
    Returns:
        API key'leri içeren sözlük
    """
    api_keys = {}
    
    # Binance
    binance_key = os.getenv('BINANCE_API_KEY')
    binance_secret = os.getenv('BINANCE_SECRET_KEY')
    binance_testnet = os.getenv('BINANCE_TESTNET', 'false').lower() == 'true'
    
    if binance_key or binance_secret:
        api_keys['binance'] = {}
        if binance_key:
            api_keys['binance']['api_key'] = binance_key
        if binance_secret:
            api_keys['binance']['secret_key'] = binance_secret
        api_keys['binance']['testnet'] = binance_testnet
    
    # KuCoin
    kucoin_key = os.getenv('KUCOIN_API_KEY')
    kucoin_secret = os.getenv('KUCOIN_SECRET_KEY')
    kucoin_passphrase = os.getenv('KUCOIN_PASSPHRASE')
    kucoin_sandbox = os.getenv('KUCOIN_SANDBOX', 'false').lower() == 'true'
    kucoin_enabled = os.getenv('KUCOIN_ENABLED', 'true').lower() == 'true'
    
    if kucoin_key or kucoin_secret:
        api_keys['kucoin'] = {}
        if kucoin_key:
            api_keys['kucoin']['api_key'] = kucoin_key
        if kucoin_secret:
            api_keys['kucoin']['secret_key'] = kucoin_secret
        if kucoin_passphrase:
            api_keys['kucoin']['passphrase'] = kucoin_passphrase
        api_keys['kucoin']['sandbox'] = kucoin_sandbox
        api_keys['kucoin']['enabled'] = kucoin_enabled
    
    # Bybit
    bybit_key = os.getenv('BYBIT_API_KEY')
    bybit_secret = os.getenv('BYBIT_API_SECRET')
    bybit_testnet = os.getenv('BYBIT_TESTNET', 'false').lower() == 'true'
    bybit_enabled = os.getenv('BYBIT_ENABLED', 'true').lower() == 'true'
    
    if bybit_key or bybit_secret:
        api_keys['bybit'] = {}
        if bybit_key:
            api_keys['bybit']['api_key'] = bybit_key
        if bybit_secret:
            api_keys['bybit']['api_secret'] = bybit_secret
        api_keys['bybit']['testnet'] = bybit_testnet
        api_keys['bybit']['enabled'] = bybit_enabled
    
    return api_keys


def get_config_with_env(config_path: str = 'config.yaml') -> Dict[str, Any]:
    """
    Config'i yükle (load_config ile aynı, alias olarak).
    
    Args:
        config_path: Config YAML dosyasının yolu
        
    Returns:
        Birleştirilmiş konfigürasyon sözlüğü
    """
    return load_config(config_path)

