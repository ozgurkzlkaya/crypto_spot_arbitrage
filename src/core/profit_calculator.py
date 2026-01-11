"""
Profit Calculator - Detaylı Kar Hesaplama Modülü

Bu modül arbitraj işlemlerinde gerçek net karı hesaplar.
Tüm maliyetleri (komisyon, transfer ücreti, slippage) dikkate alır.

Kullanım:
    calc = ProfitCalculator(config)
    profit = calc.calculate_detailed_profit(
        buy_exchange='binance',
        sell_exchange='kucoin',
        buy_price=43000.0,
        sell_price=43050.0,
        amount_usdt=100.0
    )
"""

import logging
from typing import Dict, Any, Optional

logger = logging.getLogger(__name__)

class ProfitCalculator:
    """
    Kar hesaplama sınıfı
    
    Arbitraj işlemlerinde tüm maliyetleri hesaplayarak
    gerçek net karı belirler. Komisyon, transfer ücreti,
    slippage gibi tüm maliyetler dikkate alınır.
    """
    
    def __init__(self, config):
        """
        Profit calculator'ı başlat
        
        Args:
            config: Konfigürasyon dictionary'si (config.yaml içeriği)
                   İçinde 'fees' bölümü olabilir
        
        Özellikler:
            - default_fees: Borsaların varsayılan komisyon oranları
            - network_fees: Blockchain network transfer ücretleri (USDT cinsinden)
        """
        self.config = config
        self.fees = config.get('fees', {})
        
        # Varsayılan komisyon oranları (config'de yoksa bunlar kullanılır)
        # maker: Limit emir komisyonu (genellikle daha düşük)
        # taker: Market emir komisyonu (genellikle daha yüksek)
        self.default_fees = {
            'binance': {'maker': 0.001, 'taker': 0.001},  # %0.1 maker, %0.1 taker
            'kucoin': {'maker': 0.001, 'taker': 0.001},   # %0.1 maker, %0.1 taker
            'bybit': {'maker': 0.0001, 'taker': 0.0006}   # %0.01 maker, %0.06 taker
        }
        
        # Blockchain network transfer ücretleri (USDT cinsinden)
        # Bir borsadan diğerine transfer yaparken ödenen ücretler
        self.network_fees = {
            'TRC20': 1.0,       # Tron network - En ucuz ve hızlı
            'ERC20': 15.0,      # Ethereum - En pahalı ama yaygın
            'BEP20': 0.8,       # Binance Smart Chain - Ucuz ve hızlı
            'BSC': 0.8,         # BEP20 ile aynı
            'ARBITRUM': 3.0,    # Arbitrum One - Düşük fee, hızlı
            'OPTIMISM': 2.0,    # Optimism - Düşük fee, hızlı
            'POLYGON': 0.5,     # Polygon - Çok ucuz ve hızlı
            'SOL': 0.5,         # Solana - Çok hızlı
            'AVAX': 2.0         # Avalanche - Hızlı ve ucuz
        }
    
    def get_trading_fee(self, exchange: str, order_type: str = 'taker') -> float:
        """
        Borsa için trading komisyon oranını al
        
        Her borsa işlem başına komisyon alır. Maker (limit) emirler
        genellikle daha düşük komisyon alırken, taker (market) emirler
        daha yüksek komisyon alır.
        
        Args:
            exchange: Borsa adı (örn: 'binance', 'kucoin', 'bybit')
            order_type: Emir tipi
                       - 'maker': Limit emir (genellikle %0.01-0.1)
                       - 'taker': Market emir (genellikle %0.06-0.1)
        
        Returns:
            float: Komisyon oranı (ondalık format)
                  Örnek: 0.001 = %0.1, 0.0006 = %0.06
        
        Örnek:
            fee = calc.get_trading_fee('binance', 'taker')
            # 0.001 döner (%0.1)
            
            # 100 USDT'lik işlem için komisyon:
            commission = 100 * 0.001  # = 0.1 USDT
        """
        # Önce config'den kontrol et (kullanıcı özel ayarlamış olabilir)
        if exchange in self.fees:
            if isinstance(self.fees[exchange], dict):
                # Dict formatında ise maker/taker ayrı ayrı
                return self.fees[exchange].get(order_type, 0.001)
            else:
                # Tek bir değer ise (maker=taker)
                return self.fees[exchange]
        
        # Config'de yoksa varsayılan değerleri kullan
        if exchange in self.default_fees:
            return self.default_fees[exchange].get(order_type, 0.001)
        
        # Hiçbir şey bulunamazsa güvenli varsayılan değer
        return 0.001  # %0.1
    
    def get_network_fee(self, network: str) -> float:
        """
        Blockchain network transfer ücretini al
        
        Bir borsadan diğerine coin transfer ederken blockchain
        network'ü ücret alır. Bu ücretler network'e göre değişir.
        
        Args:
            network: Blockchain network adı
                    Örnekler: 'TRC20', 'ERC20', 'BEP20', 'POLYGON', vb.
        
        Returns:
            float: Transfer ücreti (USDT cinsinden)
                  Örnek: TRC20 -> 1.0 USDT, ERC20 -> 15.0 USDT
        
        Örnek:
            fee = calc.get_network_fee('TRC20')
            # 1.0 USDT döner
            
            fee = calc.get_network_fee('ERC20')
            # 15.0 USDT döner (çok pahalı!)
        
        Not:
            - Büyük harf/küçük harf duyarsızdır (upper() ile normalize edilir)
            - Bilinmeyen network için varsayılan 1.0 USDT döner
        """
        # Network adını büyük harfe çevir (TRC20, ERC20, vb.)
        # Eğer network bilinmiyorsa varsayılan 1.0 USDT döner
        return self.network_fees.get(network.upper(), 1.0)
    
    def calculate_detailed_profit(
        self,
        buy_exchange: str,
        sell_exchange: str,
        buy_price: float,
        sell_price: float,
        amount_usdt: float,
        network: str = 'TRC20',
        include_transfer: bool = True,
        slippage_pct: float = 0.1
    ) -> Dict[str, Any]:
        """
        Detaylı kar hesaplama - Tüm maliyetleri dikkate alır
        
        Bu fonksiyon bir arbitraj işleminin gerçek net karını hesaplar.
        Sadece fiyat farkını değil, tüm maliyetleri (komisyon, transfer, slippage)
        çıkararak gerçek karı hesaplar.
        
        Hesaplama Adımları:
        1. Coin miktarını hesapla (amount_usdt / buy_price)
        2. Brüt geliri hesapla (coin_amount * sell_price)
        3. Tüm maliyetleri hesapla:
           - Alış komisyonu (buy_exchange)
           - Satış komisyonu (sell_exchange)
           - Transfer ücreti (blockchain network)
           - Slippage maliyeti (fiyat kayması)
        4. Net kar = Brüt kar - Tüm maliyetler
        
        Args:
            buy_exchange: Alış yapılacak borsa (örn: 'binance')
            sell_exchange: Satış yapılacak borsa (örn: 'kucoin')
            buy_price: Alış fiyatı (birim başına USDT)
                      Örnek: BTCUSDT için 43000.0
            sell_price: Satış fiyatı (birim başına USDT)
                       Örnek: BTCUSDT için 43050.0
            amount_usdt: İşlem tutarı (USDT cinsinden)
                        Örnek: 100.0 USDT
            network: Transfer network'ü (default: 'TRC20')
                    Arbitraj için bir borsadan diğerine transfer gerekir
            include_transfer: Transfer ücretini dahil et (default: True)
            slippage_pct: Slippage yüzdesi (default: 0.1 = %0.1)
                         Slippage: Emir verildiğinde fiyatın değişmesi
        
        Returns:
            Dict[str, Any]: Detaylı kar hesaplama sonucu
                {
                    'amount_usdt': 100.0,          # İşlem tutarı
                    'coin_amount': 0.00232558,     # Alınan coin miktarı (BTC)
                    'buy_price': 43000.0,          # Alış fiyatı
                    'sell_price': 43050.0,         # Satış fiyatı
                    'gross_revenue': 100.12,       # Brüt gelir
                    'gross_profit': 0.12,          # Brüt kar (maliyetler öncesi)
                    'gross_profit_pct': 0.12,      # Brüt kar % (%0.12)
                    'costs': {
                        'buy_fee': 0.1,            # Alış komisyonu
                        'sell_fee': 0.1,           # Satış komisyonu
                        'total_trading_fees': 0.2, # Toplam komisyon
                        'transfer_fee': 1.0,       # Transfer ücreti
                        'slippage': 0.2,           # Slippage maliyeti
                        'total': 1.4               # Toplam maliyet
                    },
                    'net_profit': -1.28,           # Net kar (negatif = zarar)
                    'net_profit_pct': -1.28,       # Net kar %
                    'roi': -1.28,                  # Yatırım getirisi %
                    'network': 'TRC20',            # Kullanılan network
                    'viable': False                # İşlem yapılabilir mi? (net_profit > 0)
                }
        
        Örnek:
            # Binance'de 43000$'dan al, KuCoin'de 43100$'dan sat
            profit = calc.calculate_detailed_profit(
                buy_exchange='binance',
                sell_exchange='kucoin',
                buy_price=43000.0,
                sell_price=43100.0,
                amount_usdt=100.0,
                network='TRC20'
            )
            
            if profit['viable']:
                print(f"Net kar: ${profit['net_profit']:.2f}")
            else:
                print("İşlem karlı değil (maliyetler fazla)")
        
        Not:
            - viable=False ise işlem yapılmamalı (zarar edilir)
            - Slippage gerçek piyasa koşullarına göre değişebilir
        """
        # Coin miktarını hesapla: 100 USDT / 43000 BTC fiyatı = 0.00232558 BTC
        coin_amount = amount_usdt / buy_price if buy_price > 0 else 0
        
        # Brüt gelir: Alınan coin miktarı * satış fiyatı
        # Örnek: 0.00232558 BTC * 43050$ = 100.12 USDT
        gross_revenue = coin_amount * sell_price
        
        # Maliyetleri hesapla
        # Alış ve satış komisyon oranlarını al (genellikle taker = market emir)
        buy_fee_rate = self.get_trading_fee(buy_exchange, 'taker')
        sell_fee_rate = self.get_trading_fee(sell_exchange, 'taker')
        
        # Komisyon tutarlarını hesapla
        buy_fee_usdt = amount_usdt * buy_fee_rate          # Alış komisyonu
        sell_fee_usdt = gross_revenue * sell_fee_rate      # Satış komisyonu
        total_trading_fees = buy_fee_usdt + sell_fee_usdt  # Toplam komisyon
        
        # Transfer ücreti (bir borsadan diğerine coin gönderirken)
        transfer_fee_usdt = self.get_network_fee(network) if include_transfer else 0
        
        # Slippage maliyeti: Emir verildiğinde fiyatın değişmesi
        # Gerçek fiyat beklentiden farklı olabilir, bu da maliyettir
        slippage_cost = (amount_usdt + gross_revenue) * (slippage_pct / 100)
        
        # Toplam maliyet: Komisyon + Transfer + Slippage
        total_costs = total_trading_fees + transfer_fee_usdt + slippage_cost
        
        # Net kar hesaplama
        gross_profit = gross_revenue - amount_usdt  # Brüt kar (maliyetler öncesi)
        net_profit = gross_profit - total_costs     # Net kar (maliyetler sonrası)
        
        # Yüzde hesaplamaları
        gross_profit_pct = (gross_profit / amount_usdt * 100) if amount_usdt > 0 else 0
        net_profit_pct = (net_profit / amount_usdt * 100) if amount_usdt > 0 else 0
        
        # ROI (Return on Investment): Yatırım getirisi
        roi = (net_profit / amount_usdt * 100) if amount_usdt > 0 else 0
        
        # Sonuç dictionary'sini oluştur
        return {
            'amount_usdt': amount_usdt,              # İşlem tutarı
            'coin_amount': coin_amount,              # Alınan coin miktarı
            'buy_price': buy_price,                  # Alış fiyatı
            'sell_price': sell_price,                # Satış fiyatı
            'gross_revenue': gross_revenue,          # Brüt gelir
            'gross_profit': gross_profit,            # Brüt kar
            'gross_profit_pct': gross_profit_pct,    # Brüt kar %
            'costs': {                               # Maliyet detayları
                'buy_fee': buy_fee_usdt,             # Alış komisyonu
                'sell_fee': sell_fee_usdt,           # Satış komisyonu
                'total_trading_fees': total_trading_fees,  # Toplam komisyon
                'transfer_fee': transfer_fee_usdt,   # Transfer ücreti
                'slippage': slippage_cost,           # Slippage maliyeti
                'total': total_costs                 # Toplam maliyet
            },
            'net_profit': net_profit,                # Net kar (sonuç)
            'net_profit_pct': net_profit_pct,        # Net kar %
            'roi': roi,                              # Yatırım getirisi %
            'network': network,                      # Kullanılan network
            'viable': net_profit > 0                 # İşlem yapılabilir mi? (net kar > 0)
        }
    
    def compare_networks(
        self,
        buy_exchange: str,
        sell_exchange: str,
        buy_price: float,
        sell_price: float,
        amount_usdt: float,
        networks: list = None
    ) -> Dict[str, Any]:
        """
        Farklı blockchain network'leri karşılaştır ve en iyisini seç
        
        Aynı arbitraj işlemi için farklı network'ler kullanıldığında
        farklı transfer ücretleri ve süreleri olur. Bu fonksiyon tüm
        network'leri karşılaştırarak en karlı olanı bulur.
        
        Args:
            buy_exchange: Alış yapılacak borsa
            sell_exchange: Satış yapılacak borsa
            buy_price: Alış fiyatı
            sell_price: Satış fiyatı
            amount_usdt: İşlem tutarı
            networks: Karşılaştırılacak network listesi
                     (None ise varsayılan network'ler kullanılır)
        
        Returns:
            Dict[str, Any]: Network karşılaştırma sonucu
                {
                    'best_network': 'TRC20',          # En karlı network
                    'best_profit': 0.5,               # En yüksek net kar
                    'comparison': {                   # Her network için detay
                        'TRC20': {
                            'net_profit': 0.5,
                            'costs': {...},
                            ...
                        },
                        'ERC20': {
                            'net_profit': -2.0,       # Zarar (ücret çok yüksek)
                            ...
                        },
                        ...
                    }
                }
        
        Örnek:
            # Hangi network ile en karlı?
            result = calc.compare_networks(
                'binance', 'kucoin',
                43000.0, 43100.0,
                100.0
            )
            print(f"En iyi network: {result['best_network']}")
            print(f"Net kar: ${result['best_profit']:.2f}")
        
        Not:
            - ERC20 genellikle en pahalıdır (15 USDT transfer ücreti)
            - TRC20 genellikle en ucuz ve hızlıdır (1 USDT)
            - Küçük tutarlar için TRC20, büyük tutarlar için ERC20 daha uygun olabilir
        """
        # Varsayılan network listesi (en yaygın olanlar)
        if networks is None:
            networks = ['TRC20', 'BEP20', 'ERC20', 'POLYGON', 'ARBITRUM']
        
        comparison = {}
        best_network = None
        best_profit = float('-inf')  # En düşük değer ile başla
        
        # Her network için kar hesapla
        for network in networks:
            # Bu network ile kar hesapla
            result = self.calculate_detailed_profit(
                buy_exchange, sell_exchange,
                buy_price, sell_price,
                amount_usdt, network
            )
            
            # Sonucu karşılaştırma listesine ekle
            comparison[network] = result
            
            # En yüksek net karı bul
            if result['net_profit'] > best_profit:
                best_profit = result['net_profit']
                best_network = network
        
        return {
            'best_network': best_network,      # En karlı network
            'best_profit': best_profit,        # En yüksek net kar
            'comparison': comparison           # Tüm network'lerin detaylı karşılaştırması
        }
    
    def estimate_breakeven_spread(
        self,
        buy_exchange: str,
        sell_exchange: str,
        amount_usdt: float,
        network: str = 'TRC20'
    ) -> float:
        """
        Başabaş (breakeven) için gereken minimum fiyat farkını hesapla
        
        Bu fonksiyon, bir arbitraj işleminin karlı olabilmesi için
        minimum kaç yüzde fiyat farkı olması gerektiğini hesaplar.
        Yani: "En az %X fiyat farkı olmalı ki zarar etmeyelim"
        
        Hesaplama:
            Breakeven spread = Komisyonlar + Transfer ücreti + Slippage
        
        Args:
            buy_exchange: Alış yapılacak borsa
            sell_exchange: Satış yapılacak borsa
            amount_usdt: İşlem tutarı
            network: Transfer network'ü
        
        Returns:
            float: Minimum spread yüzdesi
                  Örnek: 0.5 = %0.5 fiyat farkı gerekli
        
        Örnek:
            # 100 USDT işlem için minimum spread ne olmalı?
            min_spread = calc.estimate_breakeven_spread(
                'binance', 'kucoin', 100.0, 'TRC20'
            )
            # 0.5 döner = %0.5 fiyat farkı gerekli
            
            # Eğer fiyat farkı %0.3 ise, işlem yapma (zarar edersin)
            if actual_spread < min_spread:
                print("Fiyat farkı yeterli değil, işlem yapma")
        
        Kullanım:
            Bu değer filtreleme için kullanılabilir:
            - Sadece min_spread'den büyük fırsatları göster
            - Düşük spread'li fırsatları otomatik reddet
        """
        # Borsa komisyon oranlarını al
        buy_fee_rate = self.get_trading_fee(buy_exchange, 'taker')
        sell_fee_rate = self.get_trading_fee(sell_exchange, 'taker')
        
        # Toplam komisyon oranı
        total_fee_rate = buy_fee_rate + sell_fee_rate
        
        # Transfer ücretini yüzde olarak hesapla
        # Örnek: 1 USDT transfer ücreti / 100 USDT işlem = %1
        transfer_fee_usdt = self.get_network_fee(network)
        transfer_fee_pct = (transfer_fee_usdt / amount_usdt * 100) if amount_usdt > 0 else 0
        
        # Slippage tahmini (varsayılan %0.1)
        slippage_pct = 0.1
        
        # Başabaş spread = Tüm maliyetlerin toplamı
        # Örnek: %0.2 (komisyon) + %1.0 (transfer) + %0.1 (slippage) = %1.3
        breakeven = (total_fee_rate * 100) + transfer_fee_pct + slippage_pct
        
        return breakeven
    
    def format_profit_report(self, profit_data: Dict[str, Any]) -> str:
        """
        Kar hesaplama sonuçlarını okunabilir rapor formatına dönüştür
        
        Bu fonksiyon calculate_detailed_profit() sonucunu
        güzel formatlanmış bir metin raporuna dönüştürür.
        Loglama veya konsol çıktısı için kullanılır.
        
        Args:
            profit_data: calculate_detailed_profit() fonksiyonunun döndürdüğü dict
        
        Returns:
            str: Formatlanmış rapor metni
        
        Örnek Çıktı:
            ==================================================
            PROFIT CALCULATION REPORT
            ==================================================
            Trade Amount: $100.00 USDT
            Coin Amount: 0.002326
            Buy Price: $43000.0000
            Sell Price: $43100.0000
            Network: TRC20
            
            REVENUE:
              Gross Revenue: $100.12
              Gross Profit: $0.12 (0.12%)
            
            COSTS:
              Buy Fee: $0.10
              Sell Fee: $0.10
              Transfer Fee: $1.00
              Slippage: $0.20
              Total Costs: $1.40
            
            NET RESULT:
              Net Profit: $-1.28
              Net Profit %: -1.28%
              ROI: -1.28%
              Viable: ❌ NO
            ==================================================
        
        Kullanım:
            profit = calc.calculate_detailed_profit(...)
            report = calc.format_profit_report(profit)
            print(report)
            logger.info(f"\n{report}")
        """
        report = []
        
        # Rapor başlığı
        report.append("="*50)
        report.append("PROFIT CALCULATION REPORT")
        report.append("="*50)
        
        # Temel bilgiler
        report.append(f"Trade Amount: ${profit_data['amount_usdt']:.2f} USDT")
        report.append(f"Coin Amount: {profit_data['coin_amount']:.6f}")
        report.append(f"Buy Price: ${profit_data['buy_price']:.4f}")
        report.append(f"Sell Price: ${profit_data['sell_price']:.4f}")
        report.append(f"Network: {profit_data['network']}")
        report.append("")
        
        # Gelir bilgileri
        report.append("REVENUE:")
        report.append(f"  Gross Revenue: ${profit_data['gross_revenue']:.2f}")
        report.append(f"  Gross Profit: ${profit_data['gross_profit']:.2f} ({profit_data['gross_profit_pct']:.2f}%)")
        report.append("")
        
        # Maliyet detayları
        report.append("COSTS:")
        costs = profit_data['costs']
        report.append(f"  Buy Fee: ${costs['buy_fee']:.2f}")
        report.append(f"  Sell Fee: ${costs['sell_fee']:.2f}")
        report.append(f"  Transfer Fee: ${costs['transfer_fee']:.2f}")
        report.append(f"  Slippage: ${costs['slippage']:.2f}")
        report.append(f"  Total Costs: ${costs['total']:.2f}")
        report.append("")
        
        # Net sonuç
        report.append("NET RESULT:")
        report.append(f"  Net Profit: ${profit_data['net_profit']:.2f}")
        report.append(f"  Net Profit %: {profit_data['net_profit_pct']:.2f}%")
        report.append(f"  ROI: {profit_data['roi']:.2f}%")
        # Viable durumu: ✅ veya ❌ emoji ile göster
        report.append(f"  Viable: {'✅ YES' if profit_data['viable'] else '❌ NO'}")
        report.append("="*50)
        
        # Tüm satırları birleştir ve döndür
        return '\n'.join(report)

