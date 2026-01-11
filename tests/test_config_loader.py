"""
Config Loader Tests
Config yükleme ve validation testleri
"""
import pytest
import yaml
import tempfile
import os
from pathlib import Path
from src.utils.config_loader import load_config, validate_config


def test_load_config_valid():
    """Geçerli config yükleme testi"""
    # Geçici config dosyası oluştur
    config_data = {
        'execution': {
            'default_trade_amount': 40.0,
            'max_notional': 40,
            'scan_interval_ms': 500,
            'paper_trade': True
        },
        'risk_management': {
            'max_daily_loss_usdt': 5.0,
            'max_position_size_usdt': 40.0,
            'stop_loss_pct': 3.0
        },
        'security': {
            'max_daily_trades': 50,
            'max_concurrent_trades': 2,
            'max_slippage_pct': 0.002
        },
        'api_keys': {
            'binance': {
                'api_key': 'test_key',
                'secret_key': 'test_secret'
            }
        }
    }
    
    with tempfile.NamedTemporaryFile(mode='w', suffix='.yaml', delete=False) as f:
        yaml.dump(config_data, f)
        temp_path = f.name
    
    try:
        config = load_config(temp_path)
        assert config is not None
        assert 'execution' in config
        assert 'risk_management' in config
        assert 'security' in config
    finally:
        os.unlink(temp_path)


def test_validate_config_valid():
    """Geçerli config validation testi"""
    config = {
        'execution': {
            'default_trade_amount': 40.0,
            'max_notional': 40,
            'scan_interval_ms': 500,
            'paper_trade': True
        },
        'risk_management': {
            'max_daily_loss_usdt': 5.0,
            'max_position_size_usdt': 40.0,
            'stop_loss_pct': 3.0
        },
        'security': {
            'max_daily_trades': 50,
            'max_concurrent_trades': 2,
            'max_slippage_pct': 0.002
        },
        'api_keys': {
            'binance': {
                'api_key': 'test_key',
                'secret_key': 'test_secret'
            }
        }
    }
    
    errors = validate_config(config)
    assert len(errors) == 0, f"Validation errors: {errors}"


def test_validate_config_missing_section():
    """Eksik bölüm validation testi"""
    config = {
        'execution': {
            'default_trade_amount': 40.0
        }
        # risk_management ve security eksik
    }
    
    errors = validate_config(config)
    assert len(errors) > 0
    assert any('risk_management' in error for error in errors)
    assert any('security' in error for error in errors)


def test_validate_config_invalid_values():
    """Geçersiz değer validation testi"""
    config = {
        'execution': {
            'default_trade_amount': -10.0,  # Negatif değer
            'max_notional': 40,
            'scan_interval_ms': 50,  # Çok küçük
            'paper_trade': True
        },
        'risk_management': {
            'max_daily_loss_usdt': -5.0,  # Negatif
            'max_position_size_usdt': 40.0,
            'stop_loss_pct': 3.0
        },
        'security': {
            'max_daily_trades': 50,
            'max_concurrent_trades': 2,
            'max_slippage_pct': 0.002
        }
    }
    
    errors = validate_config(config)
    assert len(errors) > 0
    assert any('default_trade_amount' in error or 'scan_interval_ms' in error or 'max_daily_loss_usdt' in error for error in errors)


def test_validate_config_missing_api_keys():
    """API key eksikliği validation testi"""
    config = {
        'execution': {
            'default_trade_amount': 40.0,
            'max_notional': 40,
            'scan_interval_ms': 500,
            'paper_trade': True
        },
        'risk_management': {
            'max_daily_loss_usdt': 5.0,
            'max_position_size_usdt': 40.0,
            'stop_loss_pct': 3.0
        },
        'security': {
            'max_daily_trades': 50,
            'max_concurrent_trades': 2,
            'max_slippage_pct': 0.002
        },
        'api_keys': {}  # Boş API keys
    }
    
    errors = validate_config(config)
    # API key uyarısı olmalı (ama hata değil, sadece uyarı)
    assert any('API key' in error for error in errors)


def test_load_config_with_env_vars(monkeypatch):
    """Environment variables ile config yükleme testi"""
    # Environment variables set et
    monkeypatch.setenv('BINANCE_API_KEY', 'env_test_key')
    monkeypatch.setenv('BINANCE_SECRET_KEY', 'env_test_secret')
    
    config_data = {
        'execution': {
            'default_trade_amount': 40.0,
            'max_notional': 40,
            'scan_interval_ms': 500,
            'paper_trade': True
        },
        'risk_management': {
            'max_daily_loss_usdt': 5.0,
            'max_position_size_usdt': 40.0,
            'stop_loss_pct': 3.0
        },
        'security': {
            'max_daily_trades': 50,
            'max_concurrent_trades': 2,
            'max_slippage_pct': 0.002
        },
        'api_keys': {
            'binance': {
                'api_key': '',  # Boş - env'den yüklenecek
                'secret_key': ''
            }
        }
    }
    
    with tempfile.NamedTemporaryFile(mode='w', suffix='.yaml', delete=False) as f:
        yaml.dump(config_data, f)
        temp_path = f.name
    
    try:
        config = load_config(temp_path)
        # Environment variables'dan yüklenmiş olmalı
        assert config['api_keys']['binance']['api_key'] == 'env_test_key'
        assert config['api_keys']['binance']['secret_key'] == 'env_test_secret'
    finally:
        os.unlink(temp_path)

