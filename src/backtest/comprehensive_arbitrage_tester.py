"""
🧠 ARBITRAJ TEST MODÜLÜ (Tam Sistem)
===================================

Bu modül transfer süreleri, zaman cezası, risk düzeltmeleri, 
komisyonlar, slipaj, ağ bazlı süre farkları dahil tam kapsamlı 
backtest + analiz yapar.

Tüm değişkenler, metrikler ve çıktılar açıklamalıdır.
"""

import random
import time
import statistics
import json
from datetime import datetime
from typing import Dict, List, Tuple
import logging

logger = logging.getLogger(__name__)

# ==============================
# ⚙️ AĞ TEMELLİ TRANSFER SÜRELERİ
# ==============================
NETWORK_TRANSFER_TIMES = {
    "TRC20": (20, 40),     # saniye - Tron (USDT)
    "ERC20": (120, 300),   # Ethereum - Yüksek gas fee
    "BEP20": (15, 35),     # Binance Smart Chain
    "BTC": (600, 1800),    # Bitcoin - Çok yavaş
    "SOL": (5, 15),        # Solana - En hızlı
    "MATIC": (10, 25),     # Polygon - Hızlı ve ucuz
    "AVAX": (15, 30),      # Avalanche
    "ARBITRUM": (20, 45),  # Arbitrum One
    "OPTIMISM": (15, 35),  # Optimism
    "BASE": (12, 28),      # Base (Coinbase)
}

# ==============================
# ⚙️ GLOBAL PARAMETRELER
# ==============================
BASE_TRADE_AMOUNT = 350.0      # USDT (optimize edilmiş)
BASE_FEES = 0.001              # %0.1 işlem ücreti (Binance/KuCoin/OKX ortalama)
TIME_PENALTY_PER_10S = 0.0005  # %0.05 zaman riski her 10 saniye için
SLIPPAGE_RATE = 0.0007         # %0.07 slipaj riski
TRANSFER_FEE = 1.0             # 1 USDT ortalama ağ ücreti
MAX_LATENCY = 2.0              # max API gecikmesi

# ==============================
# ⏱️ SÜRE SİMÜLASYONLARI
# ==============================
def simulate_transfer_time(network: str = "TRC20") -> float:
    """
    Ağ bazlı transfer süresi simülasyonu
    
    Args:
        network: Transfer ağı (TRC20, ERC20, BEP20, etc.)
        
    Returns:
        Transfer süresi (saniye)
    """
    low, high = NETWORK_TRANSFER_TIMES.get(network, (60, 120))
    return random.uniform(low, high)

def simulate_order_time() -> float:
    """İşlem emri süresi simülasyonu"""
    return random.uniform(0.5, 3.0)

def simulate_latency() -> float:
    """API gecikmesi simülasyonu"""
    return random.uniform(0.2, MAX_LATENCY)

# ==============================
# 📊 ANA TEST FONKSİYONU
# ==============================
def run_arbitrage_test(buy_price: float, sell_price: float, network: str = "TRC20") -> Dict:
    """
    Tek arbitraj işlemi için tam analiz
    
    Args:
        buy_price: Alış fiyatı
        sell_price: Satış fiyatı
        network: Transfer ağı
        
    Returns:
        Detaylı analiz sonuçları
    """
    amount = BASE_TRADE_AMOUNT

    # --- 1️⃣ İşlem Süreleri
    t_buy = simulate_order_time()
    t_withdraw = simulate_transfer_time(network)
    t_deposit = simulate_transfer_time(network)
    t_sell = simulate_order_time()
    t_latency = simulate_latency()

    total_time = t_buy + t_withdraw + t_deposit + t_sell + t_latency

    # --- 2️⃣ Fiyat Farkı ve Brüt Kâr
    gross_profit = (sell_price - buy_price) * (amount / buy_price)

    # --- 3️⃣ Komisyon + Slipaj + Transfer Ücretleri
    total_fees = (amount * BASE_FEES * 2) + TRANSFER_FEE  # alış + satış
    slippage_loss = gross_profit * SLIPPAGE_RATE

    # --- 4️⃣ Zaman Riski Hesabı
    time_penalty = (total_time / 10) * TIME_PENALTY_PER_10S
    adjusted_profit = (gross_profit - slippage_loss - total_fees) * (1 - time_penalty)

    # --- 5️⃣ ROI Hesapları
    roi_raw = (gross_profit - total_fees) / amount * 100
    roi_adj = adjusted_profit / amount * 100

    # --- 6️⃣ JSON TARZINDA GERİ DÖNÜŞ
    return {
        "timestamp": datetime.now().strftime("%H:%M:%S"),
        "network": network,
        "buy_price": round(buy_price, 4),
        "sell_price": round(sell_price, 4),
        "amount": amount,
        "gross_profit": round(gross_profit, 4),
        "slippage_loss": round(slippage_loss, 4),
        "total_fees": round(total_fees, 4),
        "adjusted_profit": round(adjusted_profit, 4),
        "roi_raw_%": round(roi_raw, 3),
        "roi_adj_%": round(roi_adj, 3),
        "total_time_s": round(total_time, 2),
        "time_penalty_%": round(time_penalty * 100, 3),
        "details": {
            "order_buy_s": round(t_buy, 2),
            "withdraw_s": round(t_withdraw, 2),
            "deposit_s": round(t_deposit, 2),
            "order_sell_s": round(t_sell, 2),
            "latency_s": round(t_latency, 2)
        }
    }

# ==============================
# 🚀 TEST ÇALIŞTIRICI
# ==============================
def run_batch_test(samples: int = 10) -> Dict:
    """
    Toplu test çalıştırıcı
    
    Args:
        samples: Test sayısı
        
    Returns:
        Test sonuçları ve istatistikler
    """
    results = []
    
    logger.info(f"🧪 Comprehensive Arbitrage Test başlatılıyor - {samples} örnek")
    
    for i in range(samples):
        # Gerçekçi fiyat farkları
        buy = random.uniform(95, 100)
        sell = buy * random.uniform(1.002, 1.012)  # %0.2–1.2 fark
        network = random.choice(list(NETWORK_TRANSFER_TIMES.keys()))
        
        result = run_arbitrage_test(buy, sell, network)
        results.append(result)
        
        # Progress göster
        if (i + 1) % max(1, samples // 10) == 0:
            logger.info(f"Test progress: {i + 1}/{samples}")

    # İstatistikler
    profits = [r["adjusted_profit"] for r in results]
    times = [r["total_time_s"] for r in results]
    rois = [r["roi_adj_%"] for r in results]
    
    avg_profit = statistics.mean(profits)
    avg_time = statistics.mean(times)
    avg_roi = statistics.mean(rois)
    success_rate = sum(1 for r in results if r["adjusted_profit"] > 0) / samples * 100
    
    # Network analizi
    network_stats = {}
    for result in results:
        net = result["network"]
        if net not in network_stats:
            network_stats[net] = {"count": 0, "total_profit": 0, "avg_time": 0}
        network_stats[net]["count"] += 1
        network_stats[net]["total_profit"] += result["adjusted_profit"]
        network_stats[net]["avg_time"] += result["total_time_s"]
    
    for net in network_stats:
        network_stats[net]["avg_time"] /= network_stats[net]["count"]

    # Sonuçları yazdır
    print("\n📈 ARBITRAJ TEST SONUÇLARI")
    print("=" * 50)
    for r in results:
        status = "✅" if r["adjusted_profit"] > 0 else "❌"
        print(f"{status} [{r['timestamp']}] {r['network']} | "
              f"+{r['adjusted_profit']:.3f} USDT | "
              f"{r['roi_adj_%']:.3f}% | "
              f"Süre: {r['total_time_s']} sn")

    print("\n📊 GENEL METRİKLER")
    print("=" * 25)
    print(f"Ortalama Net Kâr: {avg_profit:.3f} USDT")
    print(f"Ortalama ROI: {avg_roi:.3f}%")
    print(f"Ortalama Döngü Süresi: {avg_time:.1f} sn")
    print(f"Başarı Oranı: {success_rate:.2f}%")
    
    print("\n🌐 AĞ BAZLI ANALİZ")
    print("=" * 20)
    for net, stats in network_stats.items():
        avg_profit_net = stats["total_profit"] / stats["count"]
        print(f"{net}: {stats['count']} işlem | "
              f"Ort. Kar: {avg_profit_net:.3f} USDT | "
              f"Ort. Süre: {stats['avg_time']:.1f} sn")

    # Detaylı sonuç döndür
    return {
        "results": results,
        "summary": {
            "total_tests": samples,
            "avg_profit": avg_profit,
            "avg_time": avg_time,
            "avg_roi": avg_roi,
            "success_rate": success_rate,
            "network_stats": network_stats
        }
    }

# ==============================
# 📊 FRONTEND İÇİN METRİKLER
# ==============================
def get_frontend_metrics(results: List[Dict]) -> Dict:
    """
    Frontend dashboard için metrikleri hazırla
    
    Returns:
        Dashboard için optimize edilmiş metrikler
    """
    if not results:
        return {}
    
    # Temel metrikler
    profits = [r["adjusted_profit"] for r in results]
    times = [r["total_time_s"] for r in results]
    rois = [r["roi_adj_%"] for r in results]
    
    # Network bazlı gruplandırma
    network_data = {}
    for result in results:
        net = result["network"]
        if net not in network_data:
            network_data[net] = {
                "count": 0,
                "total_profit": 0,
                "total_time": 0,
                "success_count": 0
            }
        
        network_data[net]["count"] += 1
        network_data[net]["total_profit"] += result["adjusted_profit"]
        network_data[net]["total_time"] += result["total_time_s"]
        if result["adjusted_profit"] > 0:
            network_data[net]["success_count"] += 1
    
    # Ortalamalar hesapla
    for net in network_data:
        stats = network_data[net]
        stats["avg_profit"] = stats["total_profit"] / stats["count"]
        stats["avg_time"] = stats["total_time"] / stats["count"]
        stats["success_rate"] = stats["success_count"] / stats["count"] * 100
    
    return {
        "overall": {
            "total_tests": len(results),
            "avg_profit": statistics.mean(profits),
            "avg_time": statistics.mean(times),
            "avg_roi": statistics.mean(rois),
            "success_rate": sum(1 for p in profits if p > 0) / len(profits) * 100,
            "total_profit": sum(profits)
        },
        "networks": network_data,
        "profit_distribution": {
            "min": min(profits),
            "max": max(profits),
            "median": statistics.median(profits),
            "std_dev": statistics.stdev(profits) if len(profits) > 1 else 0
        },
        "time_distribution": {
            "min": min(times),
            "max": max(times),
            "median": statistics.median(times),
            "std_dev": statistics.stdev(times) if len(times) > 1 else 0
        }
    }

# ==============================
# 🧪 ÇALIŞTIR
# ==============================
if __name__ == "__main__":
    # Logging ayarla
    logging.basicConfig(
        level=logging.INFO,
        format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
    )
    
    print("🧠 COMPREHENSIVE ARBITRAGE TESTER")
    print("=" * 40)
    print("Transfer süreleri, komisyonlar, slipaj ve zaman riski dahil")
    print("tam kapsamlı arbitraj analizi yapıyor...")
    
    # Test çalıştır
    test_results = run_batch_test(15)
    
    print(f"\n🎯 Test tamamlandı!")
    print(f"Toplam test: {test_results['summary']['total_tests']}")
    print(f"Başarı oranı: {test_results['summary']['success_rate']:.2f}%")
    
    # Frontend metrikleri
    frontend_metrics = get_frontend_metrics(test_results['results'])
    print(f"\n📊 Frontend metrikleri hazır:")
    print(f"  - Ortalama kâr: {frontend_metrics['overall']['avg_profit']:.3f} USDT")
    print(f"  - Ortalama süre: {frontend_metrics['overall']['avg_time']:.1f} sn")
    print(f"  - Toplam kâr: {frontend_metrics['overall']['total_profit']:.3f} USDT")
