#!/usr/bin/env python3
"""
Balanced Mod - Arbitraj Tarama Scripti
Yeni işlem akışı: Coin listeleri, bakiyeler, fiyat farkları, net kar hesaplama
"""

import asyncio
import logging
import sys
import os
import uuid
from pathlib import Path
from datetime import datetime
from typing import Dict, List, Any, Tuple
from decimal import Decimal

# Windows SSL sorunları için
os.environ['PYTHONHTTPSVERIFY'] = '0'
os.environ['CURL_CA_BUNDLE'] = ''
os.environ['REQUESTS_CA_BUNDLE'] = ''

# Proje kök dizinini path'e ekle
project_root = Path(__file__).parent
sys.path.insert(0, str(project_root))

# Logging konfigürasyonu
logging.basicConfig(
    level=logging.WARNING,
    format='%(asctime)s - %(levelname)s - %(message)s',
    handlers=[logging.StreamHandler(sys.stdout)]
)
logger = logging.getLogger(__name__)

# Connector'ların log seviyesini yükselt
logging.getLogger('src.connectors').setLevel(logging.WARNING)
logging.getLogger('src.core').setLevel(logging.WARNING)

# Balanced mod konfigürasyonu
BALANCED_CONFIG = {
    "mode": "balanced",
    "min_24h_volume": 5000000,
    "min_orderbook_top5_usd": 50000,
    "default_position_pct": 0.05,
    "max_position_pct": 0.10,
    "micro_fill_pct": 0.01,
    "micro_fill_slippage_max": 0.35,
    "max_estimated_slippage": 0.25,
    "min_net_spread_by_pair": {
        "binance_kucoin": 0.00,  # Test için çok gevşetildi (sadece pozitif olmalı)
        "binance_bybit": 0.00,   # Test için çok gevşetildi
        "kucoin_bybit": 0.00     # Test için çok gevşetildi
    },
    "min_net_profit_usdt": 0.0,  # Minimum kar kontrolü (test için)
    "transfer_allowed_chains": ["TRC20"],
    "transfer_premium": 0.25,
    "top_n_raw_spreads": 10,
    "top_n_final": 3,
    "prefunded_mode": True  # True = transfer gerekmiyor (test için)
}

async def fetch_exchange_info(config, connectors: Dict[str, Any]) -> Dict[str, Dict]:
    """
    Aşama 1: Exchange'lerden coin listeleri ve bakiyeler çek
    
    Returns:
        {
            'binance': {'pairs': [...], 'balances': {...}},
            'kucoin': {'pairs': [...], 'balances': {...}},
            'bybit': {'pairs': [...], 'balances': {...}}
        }
    """
    print("\n" + "="*80)
    print("ASAMA 1: EXCHANGE BILGILERI CEKILIYOR")
    print("="*80)
    
    exchange_info = {}
    
    for exchange_name, connector in connectors.items():
        try:
            print(f"\n[*] {exchange_name.upper()} bilgileri cekiliyor...")
            
            # Coin listesi çek
            pairs = await connector.get_symbols()
            
            # Bakiyeler çek (USDT ve major coinler)
            # Not: API key yoksa bakiye çekilemez, bu normal
            balances = {}
            assets_to_check = ['USDT', 'BTC', 'ETH', 'BNB', 'SOL']
            
            # API key kontrolü
            api_keys_config = config.get('api_keys', {}).get(exchange_name, {})
            has_api_key = bool(api_keys_config.get('api_key') or api_keys_config.get('secret_key'))
            
            if has_api_key:
                for asset in assets_to_check:
                    try:
                        balance = await connector.get_balance(asset)
                        if isinstance(balance, Decimal):
                            balance = float(balance)
                        elif isinstance(balance, (int, float)):
                            balance = float(balance)
                        else:
                            balance = 0.0
                        
                        if balance > 0:
                            balances[asset] = balance
                    except Exception as e:
                        # Bakiye çekilemezse sessizce devam et (API key olmayabilir)
                        logger.debug(f"[{exchange_name}] {asset} bakiye alınamadı: {e}")
            else:
                print(f"  [INFO] {exchange_name} API key yok - bakiye cekilemiyor (normal)")
            
            exchange_info[exchange_name] = {
                'pairs': pairs,
                'balances': balances
            }
            
            print(f"  [OK] {len(pairs)} pair bulundu")
            print(f"  [OK] {len(balances)} asset bakiyesi alindi: {list(balances.keys())}")
            
        except Exception as e:
            logger.error(f"  [ERROR] {exchange_name} bilgi cekme hatasi: {e}")
            exchange_info[exchange_name] = {'pairs': [], 'balances': {}}
    
    return exchange_info

def find_common_coins(exchange_info: Dict[str, Dict]) -> List[str]:
    """
    Aşama 2: Ortak coinleri bul (intersection)
    
    Returns:
        List[str]: Ortak coin kodları (örn: ['BTC', 'ETH', 'SOL'])
    """
    print("\n" + "="*80)
    print("ASAMA 2: ORTAK COINLER BULUNUYOR")
    print("="*80)
    
    # Her exchange'in pairs listesinden coin kodlarını çıkar (XUSDT -> X)
    coin_sets = {}
    
    for exchange_name, info in exchange_info.items():
        pairs = info.get('pairs', [])
        coins = set()
        
        for pair in pairs:
            if pair.endswith('USDT'):
                coin = pair[:-4]  # 'BTCUSDT' -> 'BTC'
                coins.add(coin)
        
        coin_sets[exchange_name] = coins
        print(f"  {exchange_name.upper()}: {len(coins)} coin")
    
    # Intersection
    if not coin_sets:
        return []
    
    common_coins = set.intersection(*coin_sets.values())
    common_coins_list = sorted(list(common_coins))
    
    print(f"\n  ORTAK COIN SAYISI: {len(common_coins_list)}")
    if len(common_coins_list) > 0:
        print(f"  Ornek: {', '.join(common_coins_list[:10])}")
    
    return common_coins_list

async def fetch_prices_with_orderbook(connectors: Dict[str, Any], common_coins: List[str], 
                                     scanner, config) -> Dict[str, Dict[str, Any]]:
    """
    Aşama 3: Ortak coinlerde fiyat toplama (orderbook dahil)
    
    Returns:
        {
            'BTC': {
                'binance': {'bid': 43500, 'ask': 43501, 'orderbook': {...}, ...},
                'kucoin': {...},
                'bybit': {...}
            },
            ...
        }
    """
    print("\n" + "="*80)
    print("ASAMA 3: FIYATLAR TOPLANIYOR (ORDERBOOK DAHIL)")
    print("="*80)
    
    print(f"\n[*] {len(common_coins)} coin icin fiyatlar cekiliyor...")
    
    # Coin listesini USDT pair'lerine çevir
    symbols = [f"{coin}USDT" for coin in common_coins]
    
    # Scanner'a sembolleri set et
    scanner.common_symbols = set(symbols)
    
    # Fiyatları çek
    import time
    start_time = time.time()
    
    prices = await scanner.get_prices(symbols)
    
    elapsed = time.time() - start_time
    print(f"  [OK] {len(prices)} coin icin veri alindi ({elapsed:.2f} saniye)")
    
    # Formatı değiştir: BTCUSDT -> BTC
    formatted_prices = {}
    
    for symbol, exchange_prices in prices.items():
        if symbol.endswith('USDT'):
            coin = symbol[:-4]
            formatted_prices[coin] = exchange_prices
    
    return formatted_prices

def calculate_raw_spreads(prices: Dict[str, Dict[str, Any]]) -> List[Dict[str, Any]]:
    """
    Aşama 4: Ham spread hesabı ve ilk sıralama
    
    Returns:
        List[Dict]: En yüksek spread'e göre sıralanmış fırsatlar
    """
    print("\n" + "="*80)
    print("ASAMA 4: HAM SPREAD HESABI VE SIRALAMA")
    print("="*80)
    
    opportunities = []
    
    print(f"[DEBUG] Prices dict icinde {len(prices)} coin var")
    
    for coin, exchange_prices in prices.items():
        if not exchange_prices:
            continue
        
        exchanges = list(exchange_prices.keys())
        
        if len(exchanges) < 2:
            continue
        
        # Tüm exchange çiftleri için spread hesapla
        for i, buy_ex in enumerate(exchanges):
            for sell_ex in exchanges[i+1:]:
                if buy_ex == sell_ex:
                    continue
                
                buy_data = exchange_prices.get(buy_ex, {})
                sell_data = exchange_prices.get(sell_ex, {})
                
                if not buy_data or not sell_data:
                    continue
                
                buy_price = float(buy_data.get('ask', 0))
                sell_price = float(sell_data.get('bid', 0))
                
                if buy_price == 0 or sell_price == 0:
                    continue
                
                if sell_price > buy_price:
                    spread_pct = ((sell_price - buy_price) / buy_price) * 100
                    
                    opportunities.append({
                        'coin': coin,
                        'symbol': f"{coin}USDT",
                        'buy_exchange': buy_ex,
                        'sell_exchange': sell_ex,
                        'buy_price': buy_price,
                        'sell_price': sell_price,
                        'spread_pct': spread_pct,
                        'buy_volume': float(buy_data.get('volume', 0)),
                        'sell_volume': float(sell_data.get('volume', 0)),
                        'buy_orderbook_depth': buy_data.get('orderbook_depth_usdt'),
                        'sell_orderbook_depth': sell_data.get('orderbook_depth_usdt'),
                        # Price impact bilgilerini de ekle
                        'buy_price_impact_05_pct': buy_data.get('price_impact_05_pct'),
                        'sell_price_impact_05_pct': sell_data.get('price_impact_05_pct')
                    })
    
    # Spread'e göre sırala
    opportunities.sort(key=lambda x: x['spread_pct'], reverse=True)
    
    print(f"\n[*] Toplam {len(opportunities)} firsat bulundu")
    print(f"[*] En yuksek 10 spread:")
    
    top_n = BALANCED_CONFIG['top_n_raw_spreads']
    top_opportunities = opportunities[:top_n]
    
    for i, opp in enumerate(top_opportunities, 1):
        print(f"  {i}) {opp['coin']:6s}  {opp['buy_exchange']:8s}({opp['buy_price']:>8.4f})  "
              f"{opp['sell_exchange']:8s}({opp['sell_price']:>8.4f})  spread={opp['spread_pct']:.2f}%")
    
    return top_opportunities

async def calculate_net_profit_detailed(
    opportunities: List[Dict[str, Any]],
    connectors: Dict[str, Any],
    fee_manager,
    profit_calc,
    exchange_info: Dict[str, Dict],
    config,
    prices: Dict[str, Dict[str, Any]] = None  # Price data için eklendi
) -> List[Dict[str, Any]]:
    """
    Aşama 5: Ayrıntılı net kar hesabı (10 coin için)
    
    Her fırsat için:
    - Intended size hesapla
    - Slippage hesapla
    - Fees hesapla
    - Network fee hesapla
    - Net profit hesapla
    """
    print("\n" + "="*80)
    print("ASAMA 5: NET KAR HESABI (DETAYLI)")
    print("="*80)
    
    # Portfolio toplam bakiye hesapla
    total_portfolio_usdt = 0.0
    for exchange_name, info in exchange_info.items():
        balances = info.get('balances', {})
        total_portfolio_usdt += balances.get('USDT', 0.0)
    
    if total_portfolio_usdt > 0:
        print(f"\n[*] Toplam portfolio: ${total_portfolio_usdt:,.2f} USDT")
    else:
        print(f"\n[*] Portfolio bilgisi yok - varsayilan degerler kullanilacak ($1000 test limiti)")
        total_portfolio_usdt = 10000.0  # Test için varsayılan portfolio
    
    detailed_opportunities = []
    
    for opp in opportunities:
        coin = opp['coin']
        symbol = opp['symbol']
        buy_ex = opp['buy_exchange']
        sell_ex = opp['sell_exchange']
        buy_price = opp['buy_price']
        sell_price = opp['sell_price']
        
        # 1. Intended size hesapla
        buy_depth = opp.get('buy_orderbook_depth', 0) or 0
        sell_depth = opp.get('sell_orderbook_depth', 0) or 0
        liquidity_limit = min(buy_depth, sell_depth) if buy_depth > 0 and sell_depth > 0 else 0
        
        # Portfolio limit hesapla (eğer bakiye bilgisi yoksa varsayılan kullan)
        if total_portfolio_usdt > 0:
            portfolio_limit = total_portfolio_usdt * BALANCED_CONFIG['default_position_pct']
            max_portfolio_limit = total_portfolio_usdt * BALANCED_CONFIG['max_position_pct']
        else:
            # Bakiye bilgisi yoksa varsayılan değerler kullan (test için)
            portfolio_limit = 1000.0  # $1000 varsayılan
            max_portfolio_limit = 2000.0  # $2000 maksimum
        
        # Intended size: liquidity varsa onu kullan, yoksa varsayılan
        if liquidity_limit > 0:
            intended_size_usdt = min(liquidity_limit, portfolio_limit, max_portfolio_limit)
        else:
            # Orderbook depth bilgisi yoksa varsayılan kullan
            intended_size_usdt = portfolio_limit
        
        if intended_size_usdt < 100:  # Minimum $100
            continue
        
        # 2. Fees hesapla
        try:
            taker_fee_buy = await fee_manager.get_taker_fee(buy_ex, symbol)
            taker_fee_sell = await fee_manager.get_taker_fee(sell_ex, symbol)
            taker_fees_total_pct = (taker_fee_buy + taker_fee_sell) * 100
        except:
            taker_fees_total_pct = 0.2  # Varsayılan %0.2
        
        # 3. Slippage tahmini (price impact'ten)
        # Price impact verisi varsa kullan
        buy_impact = 0
        sell_impact = 0
        
        if prices:
            buy_price_data = prices.get(coin, {}).get(buy_ex, {})
            sell_price_data = prices.get(coin, {}).get(sell_ex, {})
            buy_impact = buy_price_data.get('price_impact_05_pct', 0) or 0
            sell_impact = sell_price_data.get('price_impact_05_pct', 0) or 0
        
        # Price impact yoksa varsayılan slippage kullan (balanced mod için düşük)
        if buy_impact == 0 and sell_impact == 0:
            estimated_slippage_pct = 0.10  # Varsayılan %0.10 slippage (balanced)
        else:
            estimated_slippage_pct = min(buy_impact + sell_impact, BALANCED_CONFIG['max_estimated_slippage'])
        
        # 4. Network fee (transfer gerekliyse)
        transfer_required = not BALANCED_CONFIG.get('prefunded_mode', False)
        network_fee_pct = 0.0
        
        if transfer_required:
            try:
                withdraw_fee = fee_manager.get_withdrawal_fee(buy_ex, coin, 'TRC20')
                network_fee_pct = (withdraw_fee / intended_size_usdt) * 100
            except:
                network_fee_pct = BALANCED_CONFIG.get('transfer_premium', 0.25)
        
        # 5. Net spread ve net profit
        net_spread_pct = (opp['spread_pct'] - taker_fees_total_pct - 
                         estimated_slippage_pct - network_fee_pct)
        net_profit_usdt = intended_size_usdt * net_spread_pct / 100
        
        # 6. Minimum net spread kontrolü
        pair_key = f"{buy_ex}_{sell_ex}"
        min_net_spread = BALANCED_CONFIG['min_net_spread_by_pair'].get(
            pair_key, 0.50
        )
        
        # Debug: İlk 3 fırsat için detaylı bilgi göster
        if len(detailed_opportunities) < 3:
            print(f"\n  [DEBUG] {coin} ({buy_ex}->{sell_ex}):")
            print(f"    Ham spread: %{opp['spread_pct']:.4f}")
            print(f"    Fees: %{taker_fees_total_pct:.4f}")
            print(f"    Slippage: %{estimated_slippage_pct:.4f}")
            print(f"    Network fee: %{network_fee_pct:.4f}")
            print(f"    NET SPREAD: %{net_spread_pct:.4f} (Eşik: %{min_net_spread:.2f})")
            print(f"    Net profit: ${net_profit_usdt:.2f}")
        
        # Minimum net profit kontrolü (test için gevşetildi)
        min_net_profit = BALANCED_CONFIG.get('min_net_profit_usdt', 0.0)
        
        # Eşik kontrolü: Net spread pozitif olmalı ve minimum eşiği geçmeli
        if net_spread_pct < min_net_spread or net_profit_usdt < min_net_profit:
            continue  # Bu fırsatı atla
        
        detailed_opp = {
            **opp,
            'intended_size_usdt': intended_size_usdt,
            'taker_fees_total_pct': taker_fees_total_pct,
            'estimated_slippage_pct': estimated_slippage_pct,
            'network_fee_pct': network_fee_pct,
            'net_spread_pct': net_spread_pct,
            'net_profit_usdt': net_profit_usdt,
            'transfer_required': transfer_required
        }
        
        detailed_opportunities.append(detailed_opp)
    
    # Net profit'e göre sırala
    detailed_opportunities.sort(key=lambda x: x['net_profit_usdt'], reverse=True)
    
    print(f"\n[*] Net kar hesaplandi: {len(detailed_opportunities)} viable firsat")
    
    return detailed_opportunities

def select_top3(detailed_opportunities: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """
    Aşama 6: Final sıralama ve Top 3 seçimi
    """
    top_n = BALANCED_CONFIG['top_n_final']
    return detailed_opportunities[:top_n]

async def micro_fill_test(opportunity: Dict[str, Any], connectors: Dict[str, Any]) -> Tuple[bool, float]:
    """
    Aşama 7: Micro-fill test
    
    Returns:
        (test_passed, actual_slippage_pct)
    """
    try:
        micro_fill_pct = BALANCED_CONFIG['micro_fill_pct']
        max_slippage = BALANCED_CONFIG['micro_fill_slippage_max']
        
        intended_size = opportunity['intended_size_usdt']
        micro_size = intended_size * micro_fill_pct
        
        # Basit kontrol: Orderbook depth yeterli mi?
        min_depth = min(
            opportunity.get('buy_orderbook_depth', 0) or 0,
            opportunity.get('sell_orderbook_depth', 0) or 0
        )
        
        if min_depth < intended_size:
            return False, 0.0
        
        # Slippage kontrolü
        estimated_slippage = opportunity.get('estimated_slippage_pct', 0)
        
        if estimated_slippage > max_slippage:
            return False, estimated_slippage
        
        return True, estimated_slippage
        
    except Exception as e:
        logger.debug(f"Micro-fill test hatası: {e}")
        return False, 0.0

def print_terminal_output(scan_id: str, top3: List[Dict[str, Any]], exchange_info: Dict):
    """
    Aşama 8: Terminal çıktısı
    """
    print("\n" + "="*80)
    print("TOP 3 NET KAR ANALIZI")
    print("="*80)
    print(f"[TOP3] SCAN_ID={scan_id}")
    print(f"[TOP3] Timestamp: {datetime.now().isoformat()}")
    
    if not top3:
        print("\n[INFO] Viable firsat bulunamadi (piyasa kosullarina bagli)")
        return
    
    for i, opp in enumerate(top3, 1):
        transfer_info = ""
        if opp.get('transfer_required', False):
            transfer_info = f" | transfer_required=True (TRC20)"
        else:
            transfer_info = " | transfer_required=False"
        
        print(f"\n{i}) {opp['coin']} | "
              f"BUY: {opp['buy_exchange'].upper()} @{opp['buy_price']:.4f} | "
              f"SELL: {opp['sell_exchange'].upper()} @{opp['sell_price']:.4f} | "
              f"spread={opp['spread_pct']:.2f}% | "
              f"slippage={opp['estimated_slippage_pct']:.2f}% | "
              f"fees={opp['taker_fees_total_pct']:.2f}% | "
              f"net={opp['net_spread_pct']:.2f}% | "
              f"size=${opp['intended_size_usdt']:.0f} USDT | "
              f"net_profit=${opp['net_profit_usdt']:.2f} USDT"
              f"{transfer_info}")
    
    print("\n" + "="*80)

async def main():
    """Ana fonksiyon - Balanced mod tarama"""
    scan_id = str(uuid.uuid4())[:8]
    
    print("\n" + "="*80)
    print("BALANCED MOD - ARBITRAJ TARAMA")
    print("="*80)
    print(f"Scan ID: {scan_id}")
    print(f"Baslangic: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n")
    
    try:
        # Config yükle
        from src.utils.config_loader import load_config
        config = load_config('config.yaml')
        
        # Modülleri başlat
        from src.connectors.binance import BinanceConnector
        from src.connectors.kucoin import KuCoinConnector
        from src.connectors.bybit import BybitConnector
        from src.core.scanner import Scanner
        from src.core.fee_manager import FeeManager
        from src.core.profit_calculator import ProfitCalculator
        
        connectors = {}
        api_keys = config.get('api_keys', {})
        
        # Connector'ları başlat
        print("[*] Borsa baglantilari kuruluyor...")
        for name, connector_class in [('binance', BinanceConnector), ('kucoin', KuCoinConnector), 
                                     ('bybit', BybitConnector)]:
            try:
                exchange_config = api_keys.get(name, {})
                if name == 'binance':
                    connector = connector_class(
                        api_key=exchange_config.get('api_key', ''),
                        api_secret=exchange_config.get('secret_key', '')
                    )
                elif name == 'kucoin':
                    connector = connector_class(
                        api_key=exchange_config.get('api_key', ''),
                        api_secret=exchange_config.get('secret_key', ''),
                        passphrase=exchange_config.get('passphrase', '')
                    )
                elif name == 'bybit':
                    connector = connector_class(
                        api_key=exchange_config.get('api_key', ''),
                        api_secret=exchange_config.get('api_secret', ''),
                        testnet=exchange_config.get('testnet', False)
                    )
                
                await connector.connect()
                connectors[name] = connector
                print(f"  [OK] {name.upper()}")
            except Exception as e:
                logger.error(f"  [ERROR] {name}: {e}")
        
        if len(connectors) < 2:
            print("[ERROR] Yeterli borsa baglantisi yok!")
            return
        
        # Core modülleri başlat
        scanner = Scanner(config, connectors)
        fee_manager = FeeManager(config, connectors)
        profit_calc = ProfitCalculator(config)
        
        # Aşama 1: Exchange bilgileri
        print("\n[STEP 1] Exchange bilgileri cekiliyor...")
        exchange_info = await fetch_exchange_info(config, connectors)
        print(f"[STEP 1] Tamamlandi: {len(exchange_info)} exchange")
        
        # Aşama 2: Ortak coinler
        print("\n[STEP 2] Ortak coinler bulunuyor...")
        common_coins = find_common_coins(exchange_info)
        
        if not common_coins:
            print("[ERROR] Ortak coin bulunamadi!")
            print(f"[DEBUG] Exchange info keys: {list(exchange_info.keys())}")
            for name, info in exchange_info.items():
                print(f"[DEBUG] {name}: {len(info.get('pairs', []))} pairs")
            return
        
        print(f"[STEP 2] Tamamlandi: {len(common_coins)} ortak coin bulundu")
        
        # Aşama 3: Fiyatlar
        print("\n[STEP 3] Fiyatlar cekiliyor...")
        print(f"[DEBUG] {len(common_coins)} coin icin fiyat cekilecek")
        
        # İlk 100 coin ile test (daha fazla fırsat bulmak için)
        test_coins = common_coins[:100] if len(common_coins) > 100 else common_coins
        print(f"[DEBUG] Test icin ilk {len(test_coins)} coin kullanilacak")
        
        # Major coin'leri önce dene (daha iyi likidite)
        major_coins = ['BTC', 'ETH', 'BNB', 'SOL', 'XRP', 'ADA', 'DOGE', 'MATIC', 'AVAX', 'LINK']
        prioritized_coins = []
        for major in major_coins:
            if major in test_coins:
                prioritized_coins.append(major)
        for coin in test_coins:
            if coin not in prioritized_coins:
                prioritized_coins.append(coin)
        
        test_coins = prioritized_coins[:100]  # İlk 100'ü al
        print(f"[DEBUG] {len([c for c in test_coins if c in major_coins])} major coin oncelikli")
        
        prices = await fetch_prices_with_orderbook(connectors, test_coins, scanner, config)
        
        if not prices:
            print("[ERROR] Fiyat verisi alinamadi!")
            print(f"[DEBUG] Scanner prices result: {type(prices)}")
            return
        
        print(f"[STEP 3] Tamamlandi: {len(prices)} coin icin fiyat alindi")
        
        # Aşama 4: Ham spread hesabı
        print("\n[STEP 4] Ham spread hesaplaniyor...")
        raw_opportunities = calculate_raw_spreads(prices)
        
        if not raw_opportunities:
            print("[INFO] Firsat bulunamadi (spread yok)")
            print(f"[DEBUG] Prices dict keys: {list(prices.keys())[:10]}")
            return
        
        print(f"[STEP 4] Tamamlandi: {len(raw_opportunities)} firsat bulundu")
        
        # Aşama 5: Net kar hesabı
        print("\n[STEP 5] Net kar hesaplaniyor...")
        detailed_opportunities = await calculate_net_profit_detailed(
            raw_opportunities, connectors, fee_manager, profit_calc, exchange_info, config, prices
        )
        
        print(f"[STEP 5] Tamamlandi: {len(detailed_opportunities)} viable firsat")
        
        # Aşama 6: Top 3
        print("\n[STEP 6] Top 3 seciliyor...")
        top3 = select_top3(detailed_opportunities)
        print(f"[STEP 6] Tamamlandi: {len(top3)} firsat secildi")
        
        # Aşama 7: Micro-fill test (opsiyonel)
        if top3:
            print("\n[STEP 7] Micro-fill test yapiliyor...")
            for i, opp in enumerate(top3, 1):
                passed, slippage = await micro_fill_test(opp, connectors)
                opp['micro_fill_passed'] = passed
                opp['micro_fill_slippage'] = slippage
                print(f"[STEP 7] Firsat #{i} ({opp['coin']}): {'PASS' if passed else 'FAIL'}")
            print("[STEP 7] Tamamlandi")
        
        # Aşama 8: Terminal çıktısı
        print("\n[STEP 8] Sonuclar yazdiriliyor...")
        print_terminal_output(scan_id, top3, exchange_info)
        print("[STEP 8] Tamamlandi")
        
        # Temizlik
        for connector in connectors.values():
            try:
                await connector.disconnect()
            except:
                pass
        
        print("\n[OK] Tarama tamamlandi!")
        
    except Exception as e:
        logger.error(f"[ERROR] Hata: {e}")
        import traceback
        traceback.print_exc()

if __name__ == '__main__':
    asyncio.run(main())

