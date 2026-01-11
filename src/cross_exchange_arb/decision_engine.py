"""
DECISION ENGINE - Karar Mekanizması
Düşük slipaj, düşük komisyon, düşük transfer süresi ve düşük transfer maliyeti 
kriterleriyle en uygun coin'i belirler
"""

import logging
from typing import Dict, List, Any, Optional
from decimal import Decimal
from datetime import datetime

logger = logging.getLogger(__name__)

class DecisionEngine:
    """
    Arbitraj Karar Mekanizması
    
    Kriterler (öncelik sırasıyla):
    1. Net kâr (en yüksek)
    2. Düşük slipaj
    3. Düşük komisyon
    4. Düşük transfer süresi
    5. Düşük transfer maliyeti
    """
    
    def __init__(self, config: Dict[str, Any]):
        self.config = config
        
        # Karar ağırlıkları
        self.weights = {
            'net_profit': 0.40,      # %40 - En önemli
            'low_slippage': 0.20,    # %20
            'low_commission': 0.15,  # %15
            'fast_transfer': 0.15,   # %15
            'low_transfer_cost': 0.10  # %10
        }
        
        # Öncelikli coinler (hızlı ve ucuz)
        self.priority_coins = {
            'XLM': {'priority': 10, 'transfer_time': 1, 'transfer_fee': 0.0001},
            'XRP': {'priority': 10, 'transfer_time': 1, 'transfer_fee': 0.1},
            'SOL': {'priority': 10, 'transfer_time': 1, 'transfer_fee': 0.01},
            'TRX': {'priority': 9, 'transfer_time': 2, 'transfer_fee': 0.1},
            'AVAX': {'priority': 8, 'transfer_time': 2, 'transfer_fee': 0.1},
            'LTC': {'priority': 7, 'transfer_time': 3, 'transfer_fee': 0.2},
            'DOGE': {'priority': 6, 'transfer_time': 3, 'transfer_fee': 0.3},
            'ADA': {'priority': 6, 'transfer_time': 5, 'transfer_fee': 1.0},
            'DOT': {'priority': 6, 'transfer_time': 3, 'transfer_fee': 0.1},
            'ATOM': {'priority': 6, 'transfer_time': 2, 'transfer_fee': 0.01}
        }
        
        # Excluded coinler (yüksek maliyet) - Test için boş
        self.excluded_coins = []  # Test modunda tüm coinler izin veriliyor
        
        logger.info("[DecisionEngine] Karar mekanizması hazır")
    
    def make_decision(self, opportunities: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
        """
        Karar mekanizması - En uygun fırsatı seç
        
        Süreç:
        1. Her fırsatı değerlendir
        2. Kriterlere göre skor hesapla
        3. En yüksek skorlu fırsatı seç
        
        Args:
            opportunities: Fırsat listesi
        
        Returns:
            En uygun fırsat veya None
        """
        try:
            if not opportunities:
                logger.info("[Decision] Fırsat yok")
                return None
            
            logger.info(f"[Decision] {len(opportunities)} fırsat değerlendiriliyor...")
            
            # Her fırsatı değerlendir ve skorla
            evaluated_opportunities = []
            
            for opp in opportunities:
                evaluation = self._evaluate_opportunity(opp)
                
                if evaluation['is_suitable']:
                    evaluated_opportunities.append({
                        **opp,
                        'evaluation': evaluation,
                        'decision_score': evaluation['total_score']
                    })
            
            if not evaluated_opportunities:
                logger.info("[Decision] Uygun fırsat bulunamadı (kriterler geçilmedi)")
                return None
            
            # En yüksek skora göre sırala
            evaluated_opportunities.sort(key=lambda x: x['decision_score'], reverse=True)
            
            # En iyi fırsatı seç
            best = evaluated_opportunities[0]
            
            logger.info(f"[Decision] ✅ KARAR VERİLDİ!")
            logger.info(f"  Coin: {best['symbol']}")
            logger.info(f"  Route: {best['buy_exchange']} → {best['sell_exchange']}")
            logger.info(f"  Net Kâr: ${best['net_profit_usdt']:.2f} ({best['net_profit_pct']:.3f}%)")
            logger.info(f"  Decision Score: {best['decision_score']:.4f}")
            logger.info(f"  Evaluation:")
            logger.info(f"    • Net Profit Score: {best['evaluation']['net_profit_score']:.4f}")
            logger.info(f"    • Low Slippage Score: {best['evaluation']['slippage_score']:.4f}")
            logger.info(f"    • Low Commission Score: {best['evaluation']['commission_score']:.4f}")
            logger.info(f"    • Fast Transfer Score: {best['evaluation']['transfer_speed_score']:.4f}")
            logger.info(f"    • Low Transfer Cost Score: {best['evaluation']['transfer_cost_score']:.4f}")
            
            return best
            
        except Exception as e:
            logger.error(f"[Decision] Karar hatası: {e}")
            return None
    
    def _evaluate_opportunity(self, opportunity: Dict[str, Any]) -> Dict[str, Any]:
        """
        Fırsatı değerlendir
        
        Kriterler:
        1. Net kâr (yüksek = iyi)
        2. Slipaj (düşük = iyi)
        3. Komisyon (düşük = iyi)
        4. Transfer süresi (kısa = iyi)
        5. Transfer maliyeti (düşük = iyi)
        """
        try:
            symbol = opportunity['symbol']
            base_coin = symbol.replace('USDT', '')
            
            # 1. NET PROFIT SCORE (0-100)
            net_profit_usdt = opportunity.get('net_profit_usdt', 0)
            net_profit_pct = opportunity.get('net_profit_pct', 0)
            
            # Normalize (0-1 range)
            # $0.1 = 0, $5 = 1
            net_profit_normalized = min(max(net_profit_usdt - 0.1, 0) / 5, 1.0)
            net_profit_score = net_profit_normalized * 100
            
            # 2. SLIPPAGE SCORE (düşük = yüksek skor)
            slippage_cost = opportunity.get('slippage_cost_usdt', 0)
            # $0 = 100, $1 = 0
            slippage_score = max(100 - (slippage_cost * 100), 0)
            
            # 3. COMMISSION SCORE (düşük = yüksek skor)
            fees_usdt = opportunity.get('fees_usdt', 0)
            # $0 = 100, $1 = 0
            commission_score = max(100 - (fees_usdt * 100), 0)
            
            # 4. TRANSFER SPEED SCORE (hızlı = yüksek skor)
            coin_info = self.priority_coins.get(base_coin, {'transfer_time': 10, 'transfer_fee': 1.0})
            transfer_time = coin_info['transfer_time']
            # 1 min = 100, 10 min = 0
            transfer_speed_score = max(100 - (transfer_time * 10), 0)
            
            # Priority coin bonus
            if base_coin in self.priority_coins:
                transfer_speed_score += 20
            
            # 5. TRANSFER COST SCORE (düşük = yüksek skor)
            transfer_cost = opportunity.get('transfer_cost_usdt', 0)
            transfer_fee = coin_info['transfer_fee']
            # $0 = 100, $2 = 0
            transfer_cost_score = max(100 - (transfer_cost * 50), 0)
            
            # TOTAL WEIGHTED SCORE
            total_score = (
                net_profit_score * self.weights['net_profit'] +
                slippage_score * self.weights['low_slippage'] +
                commission_score * self.weights['low_commission'] +
                transfer_speed_score * self.weights['fast_transfer'] +
                transfer_cost_score * self.weights['low_transfer_cost']
            )
            
            # Excluded coin penalty
            if base_coin in self.excluded_coins:
                total_score *= 0.1  # %90 penalty
            
            # Uygunluk kontrolü
            is_suitable = (
                net_profit_usdt > 0.05 and  # Test için düşük
                base_coin not in self.excluded_coins and
                total_score > 10  # Test için düşük threshold
            )
            
            return {
                'net_profit_score': round(net_profit_score, 2),
                'slippage_score': round(slippage_score, 2),
                'commission_score': round(commission_score, 2),
                'transfer_speed_score': round(transfer_speed_score, 2),
                'transfer_cost_score': round(transfer_cost_score, 2),
                'total_score': round(total_score, 2),
                'is_suitable': is_suitable,
                'coin_priority': coin_info.get('priority', 0),
                'transfer_time_minutes': transfer_time,
                'transfer_fee_usdt': transfer_fee
            }
            
        except Exception as e:
            logger.error(f"[Evaluate] Değerlendirme hatası: {e}")
            return {
                'total_score': 0.0,
                'is_suitable': False
            }
    
    def explain_decision(self, opportunity: Dict[str, Any]) -> str:
        """
        Karar açıklaması - Neden bu fırsat seçildi?
        """
        try:
            evaluation = opportunity.get('evaluation', {})
            
            explanation = f"""
╔══════════════════════════════════════════════════════════════╗
║                  KARAR AÇIKLAMASI                            ║
╚══════════════════════════════════════════════════════════════╝

🎯 Seçilen Fırsat: {opportunity['symbol']}
   Route: {opportunity['buy_exchange']} → {opportunity['sell_exchange']}

📊 Finansal Metrikler:
   • Net Kâr: ${opportunity['net_profit_usdt']:.2f} ({opportunity['net_profit_pct']:.3f}%)
   • Gross Kâr: ${opportunity['gross_profit_usdt']:.2f}
   • Komisyon: ${opportunity['fees_usdt']:.2f}
   • Slipaj: ${opportunity['slippage_cost_usdt']:.2f}
   • Transfer: ${opportunity['transfer_cost_usdt']:.2f}

🎯 Karar Skorları:
   • Net Kâr Skoru: {evaluation.get('net_profit_score', 0):.1f}/100
   • Düşük Slipaj: {evaluation.get('slippage_score', 0):.1f}/100
   • Düşük Komisyon: {evaluation.get('commission_score', 0):.1f}/100
   • Hızlı Transfer: {evaluation.get('transfer_speed_score', 0):.1f}/100
   • Düşük Transfer Maliyeti: {evaluation.get('transfer_cost_score', 0):.1f}/100
   
   📈 TOPLAM SKOR: {evaluation.get('total_score', 0):.2f}/100

⚡ Transfer Bilgileri:
   • Süre: {evaluation.get('transfer_time_minutes', 0)} dakika
   • Maliyet: ${evaluation.get('transfer_fee_usdt', 0):.4f}
   • Öncelik: {evaluation.get('coin_priority', 0)}/10

✅ KARAR: Bu fırsat en yüksek skora sahip ve tüm kriterleri geçiyor!
"""
            return explanation
            
        except Exception as e:
            return f"Açıklama oluşturulamadı: {e}"
    
    def get_decision_summary(self, opportunities: List[Dict[str, Any]]) -> Dict[str, Any]:
        """Karar özeti"""
        try:
            if not opportunities:
                return {
                    'total_opportunities': 0,
                    'suitable_opportunities': 0,
                    'best_opportunity': None,
                    'decision_made': False
                }
            
            # Uygun fırsatları say
            evaluated = [self._evaluate_opportunity(opp) for opp in opportunities]
            suitable = [e for e in evaluated if e['is_suitable']]
            
            # En iyi fırsatı bul
            best = self.make_decision(opportunities)
            
            return {
                'total_opportunities': len(opportunities),
                'suitable_opportunities': len(suitable),
                'best_opportunity': best['symbol'] if best else None,
                'decision_made': best is not None,
                'best_score': best.get('decision_score', 0) if best else 0,
                'timestamp': datetime.now().isoformat()
            }
            
        except Exception as e:
            logger.error(f"[DecisionSummary] Hata: {e}")
            return {}

# Global instance
decision_engine = None

