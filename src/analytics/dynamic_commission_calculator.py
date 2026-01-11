"""
Dynamic Commission Calculator
============================

Gerçek zamanlı komisyon oranlarını hesaplayan sistem
Mock data'dan real-time calculation'a geçiş
"""

import logging
from datetime import datetime, timedelta
from typing import Dict, List, Optional, Tuple
import statistics

logger = logging.getLogger(__name__)

class DynamicCommissionCalculator:
    """Dinamik komisyon hesaplayıcı"""
    
    def __init__(self):
        self.commission_history = {}
        self.volume_tiers = {}
        self.vip_levels = {}
        self.exchange_rates = {}
        self.last_update = {}
        
        # Gerçekçi komisyon oranları (borsa bazlı)
        self.base_commissions = {
            "binance": {
                "maker": 0.001,  # %0.1
                "taker": 0.001,  # %0.1
                "volume_tiers": {
                    0: {"maker": 0.001, "taker": 0.001},
                    50000: {"maker": 0.0008, "taker": 0.0008},
                    150000: {"maker": 0.0006, "taker": 0.0006},
                    500000: {"maker": 0.0004, "taker": 0.0004},
                    1000000: {"maker": 0.0002, "taker": 0.0002}
                }
            },
            "kucoin": {
                "maker": 0.001,  # %0.1
                "taker": 0.001,  # %0.1
                "volume_tiers": {
                    0: {"maker": 0.001, "taker": 0.001},
                    30000: {"maker": 0.0008, "taker": 0.0008},
                    100000: {"maker": 0.0006, "taker": 0.0006},
                    300000: {"maker": 0.0004, "taker": 0.0004},
                    1000000: {"maker": 0.0002, "taker": 0.0002}
                }
            },
            "okx": {
                "maker": 0.0008,  # %0.08
                "taker": 0.001,   # %0.1
                "volume_tiers": {
                    0: {"maker": 0.0008, "taker": 0.001},
                    10000: {"maker": 0.0006, "taker": 0.0008},
                    50000: {"maker": 0.0004, "taker": 0.0006},
                    200000: {"maker": 0.0002, "taker": 0.0004},
                    500000: {"maker": 0.0001, "taker": 0.0002}
                }
            }
        }
        
        # VIP seviyeleri
        self.vip_benefits = {
            "bronze": {"discount": 0.0, "min_volume": 0},
            "silver": {"discount": 0.05, "min_volume": 100000},
            "gold": {"discount": 0.10, "min_volume": 500000},
            "platinum": {"discount": 0.15, "min_volume": 2000000},
            "diamond": {"discount": 0.20, "min_volume": 10000000}
        }

    def calculate_commission(self, exchange: str, symbol: str, volume_usdt: float, 
                           is_maker: bool = True, user_vip: str = "bronze") -> Dict:
        """
        Dinamik komisyon hesaplama
        
        Args:
            exchange: Borsa adı
            symbol: Trading pair
            volume_usdt: İşlem hacmi (USDT)
            is_maker: Maker order mi (True) taker order mi (False)
            user_vip: Kullanıcı VIP seviyesi
            
        Returns:
            Detaylı komisyon bilgileri
        """
        try:
            # Base komisyon oranını al
            base_rates = self.base_commissions.get(exchange, self.base_commissions["binance"])
            
            # Volume tier'a göre komisyon oranını belirle
            tier_rate = self._get_volume_tier_rate(base_rates, volume_usdt, is_maker)
            
            # VIP indirimini uygula
            vip_benefit = self.vip_benefits.get(user_vip, self.vip_benefits["bronze"])
            final_rate = tier_rate * (1 - vip_benefit["discount"])
            
            # Komisyon miktarını hesapla
            commission_usdt = volume_usdt * final_rate
            
            # Detaylı bilgi döndür
            result = {
                "exchange": exchange,
                "symbol": symbol,
                "volume_usdt": volume_usdt,
                "order_type": "maker" if is_maker else "taker",
                "base_rate": base_rates["maker"] if is_maker else base_rates["taker"],
                "tier_rate": tier_rate,
                "vip_discount": vip_benefit["discount"],
                "final_rate": final_rate,
                "commission_usdt": commission_usdt,
                "commission_percentage": final_rate * 100,
                "user_vip": user_vip,
                "timestamp": datetime.now().isoformat()
            }
            
            # Geçmişe kaydet
            self._save_commission_history(result)
            
            return result
            
        except Exception as e:
            logger.error(f"Komisyon hesaplama hatası: {e}")
            return self._get_fallback_commission(exchange, volume_usdt, is_maker)

    def _get_volume_tier_rate(self, base_rates: Dict, volume_usdt: float, is_maker: bool) -> float:
        """Volume tier'a göre komisyon oranını belirle"""
        tiers = base_rates.get("volume_tiers", {})
        
        # En uygun tier'ı bul
        applicable_tier = 0
        for tier_volume in sorted(tiers.keys(), reverse=True):
            if volume_usdt >= tier_volume:
                applicable_tier = tier_volume
                break
        
        # Komisyon oranını al
        tier_rates = tiers[applicable_tier]
        return tier_rates["maker"] if is_maker else tier_rates["taker"]

    def _save_commission_history(self, commission_data: Dict):
        """Komisyon geçmişini kaydet"""
        exchange = commission_data["exchange"]
        if exchange not in self.commission_history:
            self.commission_history[exchange] = []
        
        # Son 1000 kaydı tut
        self.commission_history[exchange].append(commission_data)
        if len(self.commission_history[exchange]) > 1000:
            self.commission_history[exchange] = self.commission_history[exchange][-1000:]

    def _get_fallback_commission(self, exchange: str, volume_usdt: float, is_maker: bool) -> Dict:
        """Fallback komisyon hesaplama"""
        base_rate = 0.001  # %0.1 default
        commission_usdt = volume_usdt * base_rate
        
        return {
            "exchange": exchange,
            "volume_usdt": volume_usdt,
            "order_type": "maker" if is_maker else "taker",
            "final_rate": base_rate,
            "commission_usdt": commission_usdt,
            "commission_percentage": base_rate * 100,
            "error": "Fallback calculation used"
        }

    def get_commission_statistics(self, exchange: str, hours: int = 24) -> Dict:
        """Komisyon istatistikleri"""
        if exchange not in self.commission_history:
            return {"error": "No data available"}
        
        cutoff_time = datetime.now() - timedelta(hours=hours)
        recent_commissions = [
            c for c in self.commission_history[exchange]
            if datetime.fromisoformat(c["timestamp"]) > cutoff_time
        ]
        
        if not recent_commissions:
            return {"error": "No recent data"}
        
        rates = [c["final_rate"] for c in recent_commissions]
        volumes = [c["volume_usdt"] for c in recent_commissions]
        commissions = [c["commission_usdt"] for c in recent_commissions]
        
        return {
            "exchange": exchange,
            "period_hours": hours,
            "total_transactions": len(recent_commissions),
            "avg_commission_rate": statistics.mean(rates) * 100,
            "min_commission_rate": min(rates) * 100,
            "max_commission_rate": max(rates) * 100,
            "total_volume_usdt": sum(volumes),
            "total_commissions_usdt": sum(commissions),
            "avg_volume_per_trade": statistics.mean(volumes),
            "commission_efficiency": (sum(commissions) / sum(volumes)) * 100
        }

    def calculate_optimal_strategy(self, exchanges: List[str], volume_usdt: float) -> Dict:
        """En optimal komisyon stratejisini hesapla"""
        strategies = []
        
        for exchange in exchanges:
            # Maker ve taker için hesapla
            maker_result = self.calculate_commission(exchange, "USDT", volume_usdt, True)
            taker_result = self.calculate_commission(exchange, "USDT", volume_usdt, False)
            
            strategies.append({
                "exchange": exchange,
                "maker": maker_result,
                "taker": taker_result,
                "best_rate": min(maker_result["final_rate"], taker_result["final_rate"]),
                "best_type": "maker" if maker_result["final_rate"] < taker_result["final_rate"] else "taker",
                "volume_usdt": volume_usdt
            })
        
        # En iyi stratejiyi bul
        best_strategy = min(strategies, key=lambda x: x["best_rate"])
        
        return {
            "volume_usdt": volume_usdt,
            "best_exchange": best_strategy["exchange"],
            "best_order_type": best_strategy["best_type"],
            "best_rate": best_strategy["best_rate"],
            "best_commission_usdt": volume_usdt * best_strategy["best_rate"],
            "all_strategies": strategies,
            "savings_vs_worst": self._calculate_savings(strategies, best_strategy),
            "timestamp": datetime.now().isoformat()
        }

    def _calculate_savings(self, strategies: List[Dict], best_strategy: Dict) -> Dict:
        """En iyi stratejiye göre tasarruf hesapla"""
        worst_strategy = max(strategies, key=lambda x: x["best_rate"])
        
        best_commission = best_strategy.get("volume_usdt", 350) * best_strategy["best_rate"]
        worst_commission = worst_strategy.get("volume_usdt", 350) * worst_strategy["best_rate"]
        savings_usdt = worst_commission - best_commission
        savings_percentage = (savings_usdt / worst_commission) * 100
        
        return {
            "savings_usdt": savings_usdt,
            "savings_percentage": savings_percentage,
            "worst_exchange": worst_strategy["exchange"],
            "worst_rate": worst_strategy["best_rate"]
        }

    def get_vip_recommendations(self, current_volume: float) -> List[Dict]:
        """VIP seviye önerileri"""
        recommendations = []
        
        for vip_level, benefits in self.vip_benefits.items():
            if vip_level == "bronze":
                continue
                
            if current_volume >= benefits["min_volume"]:
                # Mevcut seviye için hesapla
                current_commission = current_volume * 0.001  # Base rate
                vip_commission = current_volume * 0.001 * (1 - benefits["discount"])
                savings = current_commission - vip_commission
                
                recommendations.append({
                    "vip_level": vip_level,
                    "min_volume": benefits["min_volume"],
                    "discount": benefits["discount"] * 100,
                    "monthly_savings": savings * 30,  # 30 günlük tahmin
                    "annual_savings": savings * 365,
                    "volume_required": benefits["min_volume"] - current_volume,
                    "qualifies": current_volume >= benefits["min_volume"]
                })
        
        return sorted(recommendations, key=lambda x: x["annual_savings"], reverse=True)

# Global instance
commission_calculator = DynamicCommissionCalculator()
