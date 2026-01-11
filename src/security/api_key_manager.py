"""
API Key Manager
- Secure storage
- Encryption/Decryption
- Key rotation
"""

import logging
from typing import Dict, Any, Optional
import base64
import os
from cryptography.fernet import Fernet
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC
import json

logger = logging.getLogger(__name__)

class APIKeyManager:
    """API key güvenli yönetim sistemi"""
    
    def __init__(self, master_password: Optional[str] = None):
        # Master password (environment variable'dan al)
        self.master_password = master_password or os.getenv('MASTER_PASSWORD', 'default_password_change_me')
        
        # Encryption key oluştur
        self.encryption_key = self._derive_key(self.master_password)
        self.cipher = Fernet(self.encryption_key)
        
        # Encrypted keys storage
        self.encrypted_keys = {}
        
        logger.info("[APIKeyManager] Initialized")
        logger.warning("[APIKeyManager] ⚠️  Master password should be set via environment variable!")
    
    def _derive_key(self, password: str) -> bytes:
        """Password'dan encryption key türet"""
        # Salt (production'da güvenli bir yerde saklanmalı)
        salt = b'arbitrage_bot_salt_v1'
        
        kdf = PBKDF2HMAC(
            algorithm=hashes.SHA256(),
            length=32,
            salt=salt,
            iterations=100000,
        )
        
        key = base64.urlsafe_b64encode(kdf.derive(password.encode()))
        return key
    
    def encrypt_api_key(self, api_key: str) -> str:
        """API key'i şifrele"""
        try:
            encrypted = self.cipher.encrypt(api_key.encode())
            return base64.urlsafe_b64encode(encrypted).decode()
        except Exception as e:
            logger.error(f"[APIKeyManager] Encryption error: {e}")
            raise
    
    def decrypt_api_key(self, encrypted_key: str) -> str:
        """API key'i çöz"""
        try:
            encrypted_bytes = base64.urlsafe_b64decode(encrypted_key.encode())
            decrypted = self.cipher.decrypt(encrypted_bytes)
            return decrypted.decode()
        except Exception as e:
            logger.error(f"[APIKeyManager] Decryption error: {e}")
            raise
    
    def store_api_key(self, exchange: str, api_key: str, api_secret: str):
        """API key ve secret'ı güvenli şekilde sakla"""
        encrypted_key = self.encrypt_api_key(api_key)
        encrypted_secret = self.encrypt_api_key(api_secret)
        
        self.encrypted_keys[exchange] = {
            'api_key': encrypted_key,
            'api_secret': encrypted_secret,
            'created_at': datetime.now().isoformat()
        }
        
        logger.info(f"[APIKeyManager] API keys stored for {exchange}")
    
    def get_api_credentials(self, exchange: str) -> Optional[Dict[str, str]]:
        """Exchange için API credentials al"""
        if exchange not in self.encrypted_keys:
            logger.warning(f"[APIKeyManager] No credentials found for {exchange}")
            return None
        
        try:
            encrypted_data = self.encrypted_keys[exchange]
            
            return {
                'api_key': self.decrypt_api_key(encrypted_data['api_key']),
                'api_secret': self.decrypt_api_key(encrypted_data['api_secret'])
            }
        except Exception as e:
            logger.error(f"[APIKeyManager] Error retrieving credentials for {exchange}: {e}")
            return None
    
    def delete_api_key(self, exchange: str):
        """API key'i sil"""
        if exchange in self.encrypted_keys:
            del self.encrypted_keys[exchange]
            logger.info(f"[APIKeyManager] API keys deleted for {exchange}")
    
    def rotate_encryption_key(self, new_master_password: str):
        """Encryption key'i rotate et (tüm key'leri yeniden şifrele)"""
        logger.info("[APIKeyManager] Starting key rotation...")
        
        # Mevcut key'leri çöz
        decrypted_keys = {}
        for exchange, encrypted_data in self.encrypted_keys.items():
            decrypted_keys[exchange] = {
                'api_key': self.decrypt_api_key(encrypted_data['api_key']),
                'api_secret': self.decrypt_api_key(encrypted_data['api_secret'])
            }
        
        # Yeni encryption key oluştur
        self.master_password = new_master_password
        self.encryption_key = self._derive_key(new_master_password)
        self.cipher = Fernet(self.encryption_key)
        
        # Key'leri yeni key ile şifrele
        self.encrypted_keys = {}
        for exchange, credentials in decrypted_keys.items():
            self.store_api_key(
                exchange,
                credentials['api_key'],
                credentials['api_secret']
            )
        
        logger.info("[APIKeyManager] Key rotation completed")
    
    def export_encrypted_keys(self, filepath: str):
        """Şifrelenmiş key'leri dosyaya export et"""
        try:
            with open(filepath, 'w') as f:
                json.dump(self.encrypted_keys, f, indent=2)
            logger.info(f"[APIKeyManager] Keys exported to {filepath}")
        except Exception as e:
            logger.error(f"[APIKeyManager] Export error: {e}")
    
    def import_encrypted_keys(self, filepath: str):
        """Şifrelenmiş key'leri dosyadan import et"""
        try:
            with open(filepath, 'r') as f:
                self.encrypted_keys = json.load(f)
            logger.info(f"[APIKeyManager] Keys imported from {filepath}")
        except Exception as e:
            logger.error(f"[APIKeyManager] Import error: {e}")
    
    def get_stats(self) -> Dict[str, Any]:
        """Key manager istatistikleri"""
        return {
            'total_exchanges': len(self.encrypted_keys),
            'exchanges': list(self.encrypted_keys.keys()),
            'encryption_enabled': True
        }

# Import datetime
from datetime import datetime
