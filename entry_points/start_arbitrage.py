"""
Arbitrage System Starter
Terminal'den arbitraj fırsatlarını tarar ve gerçek zamanlı gösterir
"""

import asyncio
import yaml
import logging
from datetime import datetime
import aiohttp
import ssl

# Setup logging for terminal
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

async def main():
    """Ana arbitraj tarama döngüsü"""
    
    print("\n" + "="*70)
    print("ARBITRAJ FIRSAT TARAMA SISTEMI")
    print("="*70)
    print(f"Baslangic: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    print("="*70)
    
    # Load config (environment variables ile birlikte)
    from src.utils.config_loader import load_config
    config = load_config('config.yaml')
    
    print("\n[*] Moduller yukleniyor...")
    
    from src.data_fetcher import ExchangeDataFetcher
    from src.cross_exchange_arb.simplified_opportunity_finder import SimplifiedOpportunityFinder
    from src.core.prediction_module import PredictionModule
    from src.core.profit_calculator import ProfitCalculator
    from src.balances.balance_manager import BalanceManager
    from src.security.arbitrage_security_manager import ArbitrageSecurityManager
    from src.risk_management.advanced_risk_manager import AdvancedRiskManager
    from src.cross_exchange_arb.order_executor import CrossExchangeOrderExecutor
    from src.utils.rate_limiter import rate_limiter
    from src.utils.behavior_monitor import behavior_monitor

    print("  [OK] Data Fetcher")
    print("  [OK] Opportunity Finder")
    print("  [OK] AI Prediction")
    print("  [OK] Profit Calculator")
    print("  [OK] Balance Manager")
    print("  [OK] Security Manager")
    print("  [OK] Risk Manager")
    print("  [OK] Order Executor")
    print("  [OK] Rate Limiter")
    print("  [OK] Behavior Monitor")

    # Initialize modules
    fetcher = ExchangeDataFetcher(test_mode=False, config=config)
    finder = SimplifiedOpportunityFinder(config)
    predictor = PredictionModule(config)
    profit_calc = ProfitCalculator(config)
    balance_mgr = BalanceManager(config=config)
    security_mgr = ArbitrageSecurityManager(config)
    risk_mgr = AdvancedRiskManager(config)

    # Order executor - gerçek işlemler için
    order_executor = CrossExchangeOrderExecutor(
        max_daily_trades=config.get('security', {}).get('max_daily_trades', 50),
        max_daily_loss=config.get('security', {}).get('max_daily_loss_usdt', 5.0),
        rate_limit_delay=config.get('execution', {}).get('rate_limit_delay', 0.5),
        test_mode=False  # GERCEK ISLEM MODU AKTIF
    )

    print("\n[*] Baslangic bakiyeleri kontrol ediliyor...")
    balances = await balance_mgr.get_all_balances()

    total = 0
    for exchange, coins in balances.items():
        usdt = coins.get('USDT', 0)
        total += float(usdt)
        print(f"  {exchange:10s}: {usdt:>10.2f} USDT")
    print(f"  {'TOPLAM':10s}: {total:>10.2f} USDT")
    print("")

    # SSL context for API calls
    ssl_context = ssl.create_default_context()
    ssl_context.check_hostname = False
    ssl_context.verify_mode = ssl.CERT_NONE

    print("="*70)
    print("CONNECTOR TESTLERI BASLIYOR...")
    print("="*70)
    
    # Connector testleri
    await fetcher.test_connectors()
    
    print("="*70)
    print("ARBITRAJ FIRSAT TARAMASI BASLIYOR...")
    print("="*70)
    print("  - Tarama araligi: Her 500ms")
    print("  - AI tahmin: Aktif")
    print("  - Network optimization: Aktif")
    print("  - Guvenlik kontrolleri: 15 kontrol aktif")
    print("="*70)
    print("\n[!] Durdurmak icin: Ctrl+C")
    print("")

    scan_count = 0
    opportunities_found = 0

    try:
        while True:
            scan_count += 1
            
            print(f"\n{'-'*70}")
            print(f"[SCAN] TARAMA #{scan_count} - {datetime.now().strftime('%H:%M:%S')}")
            print(f"{'-'*70}")
            
            # Check daily limits
            if not security_mgr.check_daily_limits():
                print("[WARNING] GUNLUK LIMIT ASILDI - Sistem durduruluyor")
                break
            
            # Fetch data from exchanges
            async with aiohttp.ClientSession(connector=aiohttp.TCPConnector(ssl=ssl_context)) as session:
                print("  [*] Veri cekiliyor...")
                
                exchange_data = {}
                
                binance_data = await fetcher.fetch_binance_data(session)
                if binance_data:
                    exchange_data['binance'] = binance_data
                    print(f"    [OK] Binance: {len(binance_data.get('data', {}))} coin")
                
                kucoin_data = await fetcher.fetch_kucoin_data(session)
                if kucoin_data:
                    exchange_data['kucoin'] = kucoin_data
                    print(f"    [OK] KuCoin: {len(kucoin_data.get('data', {}))} coin")
                
                bybit_data = await fetcher.fetch_bybit_data(session)
                if bybit_data:
                    exchange_data['bybit'] = bybit_data
                    print(f"    [OK] Bybit: {len(bybit_data.get('data', {}))} coin")
            
            # Find opportunities
            print("\n  [*] Firsatlar aranıyor...")
            opportunities = finder.find_opportunities(exchange_data)
            
            if opportunities:
                opportunities_found += len(opportunities)
                print(f"\n  [FOUND] {len(opportunities)} FIRSAT BULUNDU!")
                print(f"  {'-'*68}")
                
                # Fırsat alternatifi sistemi - Tüm fırsatları dene
                trade_successful = False
                for i, opp in enumerate(opportunities[:3]):  # En iyi 3 fırsatı dene
                    symbol = opp.get('symbol', 'N/A')
                    buy_ex = opp.get('buy_exchange', 'N/A')
                    sell_ex = opp.get('sell_exchange', 'N/A')
                    buy_price = opp.get('buy_price', 0)
                    sell_price = opp.get('sell_price', 0)
                    net_profit = opp.get('net_profit_usdt', 0)
                    net_profit_pct = opp.get('net_profit_pct', 0)
                    
                    print(f"\n  #{i+1}: {symbol}")
                    print(f"      Buy:  {buy_ex:10s} @ ${buy_price:.4f}")
                    print(f"      Sell: {sell_ex:10s} @ ${sell_price:.4f}")
                    print(f"      Kar:  ${net_profit:.2f} ({net_profit_pct:.2f}%)")
                    
                    # AI Prediction
                    ai_opp = {
                        'symbol': symbol,
                        'buy_exchange': buy_ex,
                        'sell_exchange': sell_ex,
                        'buy_price': buy_price,
                        'sell_price': sell_price,
                        'amount_usdt': 40.0,  # Gerçekçi miktar
                        'net_profit': net_profit,
                        'net_profit_pct': net_profit_pct,
                        'spread_pct': net_profit_pct,
                        'liquidity_score': 0.9
                    }
                    
                    prediction = predictor.predict_opportunity(ai_opp)
                    ai_icon = "[OK]" if prediction['should_execute'] else "[SKIP]"
                    print(f"      [AI] {ai_icon} Confidence={prediction['confidence']:.0%}")
                    
                    # Network analysis
                    net_comp = profit_calc.compare_networks(
                        buy_ex, sell_ex, buy_price, sell_price, 40.0
                    )
                    print(f"      [NET] Network: {net_comp['best_network']} (${net_comp['best_profit']:.2f})")
                    
                    # Security check
                    if await security_mgr.comprehensive_security_check({}, ai_opp):
                        print(f"      [SEC] Security: PASS")
                        
                        # GERCEK ISLEM YAPMA ZAMANI!
                        print(f"      [EXEC] Islem baslat iliyor...")
                        
                        # İşlem için gerekli verileri hazırla
                        # Coin miktarını hesapla (40 USDT / fiyat)
                        coin_amount = 40.0 / buy_price
                        
                        trade_opportunity = {
                            'symbol': symbol,
                            'buy_exchange': buy_ex,
                            'sell_exchange': sell_ex,
                            'buy_price': buy_price,
                            'sell_price': sell_price,
                            'amount': coin_amount,  # Coin miktarı
                            'trade_amount': 40.0,   # USDT miktarı
                            'net_profit': net_profit,
                            'net_profit_usdt': net_profit,
                            'net_profit_pct': net_profit_pct
                        }
                        
                        # Exchange connector'ları al
                        exchanges = {
                            'binance': fetcher.binance_connector,
                            'kucoin': fetcher.kucoin_connector,
                            'bybit': fetcher.bybit_connector
                        }
                        
                        
                        # Gerçek işlemi yap
                        try:
                            # Behavior monitor - işlem kaydı
                            behavior_monitor.record_trade(
                                buy_ex, symbol, 40.0, 'buy'
                            )
                            behavior_monitor.record_trade(
                                sell_ex, symbol, 40.0, 'sell'
                            )
                            
                            trade_result = await order_executor.execute_arbitrage(
                                trade_opportunity, exchanges
                            )
                            
                            if trade_result.get('success'):
                                print(f"      [OK] Islem basarili! Kar: ${trade_result.get('net_profit_usdt', 0):.2f}")
                                print(f"      [INFO] Trade ID: {trade_result.get('trade_id', 'N/A')}")
                                
                                # Balance güncelleme
                                print(f"      [BALANCE] Balance guncelleniyor...")
                                try:
                                    # İşlem sonrası balance'ları çek
                                    new_balances = await balance_mgr.get_all_balances()
                                    total_new = 0
                                    for exchange, coins in new_balances.items():
                                        usdt = coins.get('USDT', 0)
                                        total_new += float(usdt)
                                    
                                    print(f"      [BALANCE] Yeni toplam: ${total_new:.2f} USDT")
                                    print(f"      [BALANCE] Kar: ${total_new - total:.2f} USDT")
                                    
                                    # Total'ı güncelle
                                    total = total_new
                                    
                                except Exception as balance_error:
                                    print(f"      [BALANCE] Guncelleme hatasi: {balance_error}")
                                
                                trade_successful = True
                                break  # Başarılı işlem yapıldı, diğer fırsatları deneme
                            else:
                                print(f"      [FAIL] Islem basarisiz: {trade_result.get('error', 'Bilinmeyen hata')}")
                                if i < len(opportunities) - 1:
                                    print(f"      [ALT] Sonraki firsat deneniyor...")
                                    
                        except Exception as e:
                            print(f"      [ERROR] Islem hatasi: {e}")
                            if i < len(opportunities) - 1:
                                print(f"      [ALT] Sonraki firsat deneniyor...")
                                
                    else:
                        print(f"      [SEC] Security: FAIL")
                        if i < len(opportunities) - 1:
                            print(f"      [ALT] Sonraki firsat deneniyor...")
                    
                    print(f"  {'-'*68}")
                
                if not trade_successful:
                    print(f"  [INFO] Tum firsatlar basarisiz, yeni tarama basliyor...")
            else:
                print("  [INFO] Henuz firsat bulunamadi")
            
            # Statistics - Balance güncelleme
            if scan_count % 5 == 0:  # Her 5 taramada bir balance güncelle
                balances = await balance_mgr.get_all_balances()
                total = 0
                for exchange, coins in balances.items():
                    usdt = coins.get('USDT', 0)
                    total += float(usdt)
            
            print(f"\n  [STATS] Istatistikler:")
            print(f"    Toplam Tarama: {scan_count}")
            print(f"    Bulunan Firsat: {opportunities_found}")
            print(f"    Bakiye: {total:.2f} USDT")
            
            # Balance detayları (her 10 taramada bir)
            if scan_count % 10 == 0:
                print(f"\n  [BALANCE] Detayli Bakiye:")
                balances = await balance_mgr.get_all_balances()
                for exchange, coins in balances.items():
                    usdt = coins.get('USDT', 0)
                    print(f"    {exchange.upper()}: {float(usdt):.2f} USDT")
            
            # Rate limit ve behavior istatistikleri
            if scan_count % 10 == 0:  # Her 10 taramada bir göster
                print(f"\n  [RATE] Rate Limit Durumu:")
                for exchange in ['binance', 'kucoin', 'bybit']:
                    stats = rate_limiter.get_usage_stats(exchange)
                    if stats:
                        print(f"    {exchange.upper()}: {stats['calls_per_minute']}/{stats['minute_limit']} "
                              f"({stats['minute_usage_pct']:.1f}%) | "
                              f"{stats['calls_per_second']}/{stats['second_limit']} "
                              f"({stats['second_usage_pct']:.1f}%)")
                
                # Behavior monitor istatistikleri
                behavior_stats = behavior_monitor.get_behavior_stats()
                if behavior_stats:
                    print(f"\n  [BEHAVIOR] Monitor:")
                    print(f"    Mod: {behavior_stats['current_mode'].upper()}")
                    print(f"    Islem/Dakika: {behavior_stats['trades_per_minute']}")
                    print(f"    Islem/10s: {behavior_stats['trades_per_10s']}")
                    print(f"    Patlama Sayisi: {behavior_stats['burst_count']}")
                    if behavior_stats['in_cooldown']:
                        print(f"    Soguma: {behavior_stats['cooldown_remaining']:.1f}s kaldi")
            
            # Wait before next scan
            scan_interval = config.get('execution', {}).get('scan_interval_ms', 500) / 1000.0
            await asyncio.sleep(scan_interval)
    
    except KeyboardInterrupt:
        print("\n\n[STOP] Kullanici tarafindan durduruldu")
    except Exception as e:
        print(f"\n\n[ERROR] Hata: {e}")
        import traceback
        traceback.print_exc()
    finally:
        print("\n" + "="*70)
        print("FINAL ISTATISTIKLER")
        print("="*70)
        print(f"  Toplam Tarama: {scan_count}")
        print(f"  Bulunan Firsat: {opportunities_found}")
        print(f"  Baslangic Bakiye: {total:.2f} USDT")
        print("="*70)
        print("[OK] Sistem kapatildi")
        print("")

if __name__ == "__main__":
    asyncio.run(main())

