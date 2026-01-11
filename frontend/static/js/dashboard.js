/**
 * Dashboard Ana JavaScript
 * WebSocket bağlantısı, real-time updates, bot kontrolü
 */

class ArbitrageDashboard {
    constructor() {
        this.ws = null;
        this.reconnectAttempts = 0;
        this.maxReconnectAttempts = 5;
        this.reconnectDelay = 3000;
        this.chart = null;
        this.currentMode = 'triangle';
        this.currentExchange = 'all';
        this.currentTimeframe = '24h';
        this.isRunning = false;
        
        // Fırsat yönetimi
        this.opportunities = new Map(); // ID -> opportunity data
        this.opportunityTimeout = 30000; // 30 saniye
        this.maxOpportunities = 50; // Maksimum 50 fırsat sakla
        
        // Bildirim sistemi
        this.notifications = [];
        this.maxNotifications = 5;
        this.notificationTimeout = 5000; // 5 saniye
        
        // Filtreler
        this.filters = {
            minProfit: 0,
            exchange: 'all',
            symbol: ''
        };
        
        // Balance polling
        this.balancePollingInterval = null;
        this.balancePollingIntervalMs = 5000; // 5 saniye
        
        this.init();
    }
    
    /**
     * Dashboard başlat
     */
    init() {
        console.log('[Dashboard] Başlatılıyor...');
        
        // DOM elementlerini al
        this.initElements();
        
        // Event listener'ları ekle
        this.initEventListeners();
        
        // WebSocket bağlantısı kur
        this.connectWebSocket();
        
        // Chart'ı başlat
        this.initChart();
        
        // İlk verileri yükle
        this.loadInitialData();
        
        // Balance polling başlat
        this.startBalancePolling();
        
        console.log('[Dashboard] Hazır');
    }
    
    /**
     * DOM elementlerini al
     */
    initElements() {
        // Güvenli element erişimi - null kontrolleri ile
        this.statusBadge = document.getElementById('statusBadge');
        this.statusText = this.statusBadge ? this.statusBadge.querySelector('.status-text') : null;
        
        // Mode buttons
        this.triangleBtn = document.getElementById('triangleBtn');
        this.crossBtn = document.getElementById('crossBtn');
        
        // Exchange tabs (sadece ana dashboard'da var)
        this.allTab = document.getElementById('allTab');
        this.binanceTab = document.getElementById('binanceTab');
        this.kucoinTab = document.getElementById('kucoinTab');
        this.okxTab = document.getElementById('okxTab');
        
        // Control buttons
        this.startBtn = document.getElementById('startBtn');
        this.stopBtn = document.getElementById('stopBtn');
        this.backtestBtn = document.getElementById('backtestBtn');
        
        // Stats (ana dashboard'da var)
        this.totalProfitEl = document.getElementById('totalProfit');
        this.totalTradesEl = document.getElementById('totalTrades');
        this.successRateEl = document.getElementById('successRate');
        this.activeOpportunitiesEl = document.getElementById('activeOpportunities');
        this.activePairsEl = document.getElementById('activePairs');
        
        // Exchange-specific stats (exchange dashboard'larında var)
        this.binanceProfit = document.getElementById('binanceProfit');
        this.binanceTrades = document.getElementById('binanceTrades');
        this.binanceBalance = document.getElementById('binanceBalance');
        this.binanceOpportunities = document.getElementById('binanceOpportunities');
        
        this.kucoinProfit = document.getElementById('kucoinProfit');
        this.kucoinTrades = document.getElementById('kucoinTrades');
        this.kucoinBalance = document.getElementById('kucoinBalance');
        this.kucoinOpportunities = document.getElementById('kucoinOpportunities');
        
        this.okxProfit = document.getElementById('okxProfit');
        this.okxTrades = document.getElementById('okxTrades');
        this.okxBalance = document.getElementById('okxBalance');
        this.okxOpportunities = document.getElementById('okxOpportunities');
        
        // Content areas
        this.opportunitiesContent = document.getElementById('opportunitiesContent');
        this.activityLog = document.getElementById('activityLog');
        
        // Chart
        this.chartCanvas = document.getElementById('profitChart');
        this.chartTimeframe = document.getElementById('chartTimeframe');
        this.opportunitiesTitle = document.getElementById('opportunitiesTitle');
        
        // Debug log
        console.log('[Dashboard] Elementler yüklendi:', {
            statusBadge: !!this.statusBadge,
            chartCanvas: !!this.chartCanvas,
            activityLog: !!this.activityLog,
            opportunitiesContent: !!this.opportunitiesContent
        });
    }
    
    /**
     * Event listener'ları ekle
     */
    initEventListeners() {
        // Mode switcher (her zaman var)
        if (this.triangleBtn) {
            this.triangleBtn.addEventListener('click', () => this.switchMode('triangle'));
        }
        if (this.crossBtn) {
            this.crossBtn.addEventListener('click', () => this.switchMode('cross'));
        }
        
        // Exchange tabs (sadece ana dashboard'da var)
        if (this.allTab) {
            this.allTab.addEventListener('click', () => this.switchExchange('all'));
        }
        if (this.binanceTab) {
            this.binanceTab.addEventListener('click', () => this.switchExchange('binance'));
        }
        if (this.kucoinTab) {
            this.kucoinTab.addEventListener('click', () => this.switchExchange('kucoin'));
        }
        if (this.okxTab) {
            // OKX kaldırıldı
        }
        
        // Bot control
        if (this.startBtn) {
            this.startBtn.addEventListener('click', () => this.startBot());
        }
        if (this.stopBtn) {
            this.stopBtn.addEventListener('click', () => this.stopBot());
        }
        if (this.backtestBtn) {
            this.backtestBtn.addEventListener('click', () => this.runComprehensiveTest());
        }
        
        // Refresh button
        document.getElementById('refreshOpportunities')?.addEventListener('click', () => {
            this.loadOpportunities();
        });
        
        // Clear log
        document.getElementById('clearLog')?.addEventListener('click', () => {
            this.clearActivityLog();
        });
        
        // Chart timeframe
        this.chartTimeframe?.addEventListener('change', (e) => {
            this.currentTimeframe = e.target.value;
            this.loadProfitHistory();
        });
    }
    
    /**
     * WebSocket bağlantısı kur
     */
    connectWebSocket() {
        if (this.ws && (this.ws.readyState === WebSocket.OPEN || this.ws.readyState === WebSocket.CONNECTING)) {
            console.log('[WS] Zaten bağlı veya bağlanıyor.');
            return;
        }
        
        const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
        const wsUrl = `${protocol}//${window.location.host}/ws`;
        
        console.log(`[WS] Bağlanılıyor: ${wsUrl}`);
        
        try {
            this.ws = new WebSocket(wsUrl);
            
            this.ws.onopen = () => {
                console.log('[WS] Bağlantı kuruldu');
                this.reconnectAttempts = 0;
                this.updateStatus('connected', 'Bağlı');
                this.addLog('WebSocket bağlantısı kuruldu', 'success');
            };
            
            this.ws.onmessage = (event) => {
                this.handleWebSocketMessage(event);
            };
            
            this.ws.onerror = (error) => {
                console.error('[WS] Hata:', error);
                this.updateStatus('error', 'Bağlantı Hatası');
            };
            
            this.ws.onclose = (event) => {
                console.log('[WS] Bağlantı kapandı:', event.code, event.reason);
                this.updateStatus('disconnected', 'Bağlantı Kesildi');
                this.attemptReconnect();
            };
            
        } catch (error) {
            console.error('[WS] Bağlantı hatası:', error);
            this.updateStatus('error', 'Bağlantı Hatası');
        }
    }
    
    /**
     * WebSocket mesajlarını işle
     */
    handleWebSocketMessage(event) {
        try {
            if (!event || !event.data) {
                console.warn('[WS] Boş mesaj alındı');
                return;
            }
            
            const message = JSON.parse(event.data);
            
            // Mesaj tipi kontrolü
            if (!message || typeof message !== 'object') {
                console.warn('[WS] Geçersiz mesaj formatı');
                return;
            }
            
            switch (message.type) {
                case 'connected':
                    console.log('[WS] Hoş geldiniz mesajı alındı');
                    break;
                    
                case 'status_update':
                    if (message.data) {
                        this.updateDashboardStatus(message.data);
                    }
                    break;
                    
                case 'opportunity_update':
                    if (message.data) {
                        this.updateOpportunities(message.data);
                    }
                    break;
                    
                case 'metrics_update':
                    if (message.data) {
                        this.updateMetrics(message.data);
                    }
                    break;
                    
                case 'trade_executed':
                    if (message.data) {
                        this.handleTradeExecuted(message.data);
                    }
                    break;
                    
                case 'alert':
                    if (message.data && message.data.message) {
                        this.showNotification(message.data.message, message.data.type);
                    }
                    break;
                    
                default:
                    // Genel mesaj işleme (status, opportunities, metrics) - güvenli
                    if (message.status) {
                        this.updateStatus(message.status.status, message.status.message);
                        this.currentMode = message.status.mode;
                        this.isRunning = message.status.status === 'running';
                        this.updateModeButtons();
                        this.updateControlButtons();
                    }
                    if (message.opportunities) {
                        this.updateOpportunities(message.opportunities);
                    }
                    if (message.metrics) {
                        this.updateMetrics(message.metrics);
                    }
                    if (message.summary) {
                        this.updateSummaryCards(message.summary);
                    }
                    
                    // Coin prices güncellemesi
                    if (message.coin_data || message.coins) {
                        this.updateCoinPrices(message);
                    }
                    
                    // Eğer hiçbir tip eşleşmezse, mesajı logla
                    if (!message.status && !message.opportunities && !message.metrics && !message.summary && !message.coin_data && !message.coins) {
                        console.log('[WS] Bilinmeyen mesaj formatı:', message);
                    }
                    break;
            }
        } catch (error) {
            console.error('[WS] Mesaj parse hatası:', error);
        }
    }
    
    /**
     * WebSocket yeniden bağlanma
     */
    attemptReconnect() {
        if (this.reconnectAttempts >= this.maxReconnectAttempts) {
            console.error('[WS] Maksimum yeniden bağlanma denemesi aşıldı');
            this.addLog('WebSocket bağlantısı kurulamadı', 'error');
            return;
        }
        
        this.reconnectAttempts++;
        console.log(`[WS] Yeniden bağlanma denemesi ${this.reconnectAttempts}/${this.maxReconnectAttempts}`);
        
        setTimeout(() => {
            this.connectWebSocket();
        }, this.reconnectDelay);
    }
    
    /**
     * İlk verileri yükle
     */
    async loadInitialData() {
        try {
            // Config yükle
            const configResponse = await fetch('/api/config');
            const config = await configResponse.json();
            this.currentMode = config.mode;
            this.updateModeButtons();
            
            // Status yükle
            const statusResponse = await fetch('/api/status');
            const status = await statusResponse.json();
            this.isRunning = status.status === 'running';
            this.updateControlButtons();
            
            // Metrics yükle
            const metricsResponse = await fetch('/api/metrics');
            const metrics = await metricsResponse.json();
            this.updateMetrics(metrics);
            
            // Opportunities yükle
            await this.loadOpportunities();
            
            // Coin fiyatlarını yükle
            await this.loadCoinPrices('binance');
            
            // Profit history'yi yükle
            await this.loadProfitHistory();
            
            // Exchange tabs ve chart'ı başlat
            this.updateExchangeTabs();
            this.updateOpportunitiesTitle();
            
        } catch (error) {
            console.error('[Dashboard] Veri yükleme hatası:', error);
            this.showNotification('Veri yükleme hatası', 'error');
        }
    }
    
    /**
     * Fırsatları yükle
     */
    async loadOpportunities() {
        try {
            const response = await fetch('/api/opportunities');
            const data = await response.json();
            this.updateOpportunities(data);
        } catch (error) {
            console.error('[Dashboard] Fırsat yükleme hatası:', error);
        }
    }
    
    /**
     * Profit history yükle
     */
    async loadProfitHistory() {
        try {
            const response = await fetch(`/api/profit-history/${this.currentTimeframe}`);
            const data = await response.json();
            
            if (data.data && data.data.length > 0) {
                this.updateChart(data.data);
                console.log(`[Chart] ${data.data.length} profit data point yüklendi (${this.currentTimeframe})`);
            } else {
                this.updateChart(); // Simüle edilmiş veri kullan
            }
        } catch (error) {
            console.error('[Dashboard] Profit history yükleme hatası:', error);
            this.updateChart(); // Fallback to simulated data
        }
    }
    
    /**
     * Coin fiyatlarını yükle
     */
    async loadCoinPrices(exchangeName = 'binance') {
        try {
            const response = await fetch(`/api/coin-prices/${exchangeName}`);
            const data = await response.json();
            this.updateCoinPrices(data);
        } catch (error) {
            console.error('[Dashboard] Coin fiyat yükleme hatası:', error);
            this.showCoinPricesError(exchangeName);
        }
    }
    
    /**
     * Coin fiyatlarını güncelle
     */
    updateCoinPrices(data) {
        try {
            // Farklı container'ları dene
            const coinContainer = document.getElementById('coinPricesContent') || 
                                 document.querySelector('.coin-prices-panel .panel-content') ||
                                 document.querySelector('#coinPricesContent') ||
                                 document.querySelector('.coin-list-container') ||
                                 document.querySelector('.panel-content') ||
                                 document.querySelector('[id*="coin"]') ||
                                 document.querySelector('.coin-grid');
            
            if (!coinContainer) {
                console.warn('[Dashboard] Coin container bulunamadı, farklı selector\'lar deneniyor...');
                // Debug için mevcut elementleri listele
                console.log('[Dashboard] Mevcut elementler:', {
                    coinPricesContent: !!document.getElementById('coinPricesContent'),
                    coinPricesPanel: !!document.querySelector('.coin-prices-panel'),
                    panelContent: !!document.querySelector('.panel-content'),
                    coinGrid: !!document.querySelector('.coin-grid')
                });
                return;
            }
            
            // Gerçek veri kontrolü
            if (!data || (!data.coins && !data.coin_data)) {
                console.warn('[Dashboard] Coin verisi boş:', data);
                coinContainer.innerHTML = `
                    <div class="empty-state">
                        <i class="fas fa-exclamation-triangle"></i>
                        <p>Veri yükleniyor...</p>
                    </div>
                `;
                return;
            }
            
            // Veri formatını kontrol et
            let coins = data.coins || [];
            
            // Eğer coin_data varsa, onu coins formatına çevir
            if (data.coin_data && Object.keys(data.coin_data).length > 0) {
                coins = Object.entries(data.coin_data).map(([symbol, info]) => ({
                    symbol: symbol,
                    price: info.price || 0,
                    change_24h: info.price_change_pct || 0,
                    volume: info.volume || 0
                }));
                console.log(`[Dashboard] ${coins.length} gerçek coin verisi yüklendi`);
            }
            
            if (coins && coins.length > 0) {
                const coinsHTML = coins.map(coin => `
                    <div class="coin-list-item">
                        <div class="coin-symbol">${coin.symbol || 'N/A'}</div>
                        <div class="coin-price">$${(coin.price || 0).toFixed(4)}</div>
                        <div class="coin-change ${(coin.change_24h || 0) >= 0 ? 'positive' : 'negative'}">
                            ${(coin.change_24h || 0) >= 0 ? '+' : ''}${(coin.change_24h || 0).toFixed(2)}%
                        </div>
                        <div class="coin-volume">$${((coin.volume || 0) / 1000000).toFixed(1)}M</div>
                    </div>
                `).join('');
                
                coinContainer.innerHTML = `
                    <div class="coin-list-header">
                        <div class="coin-symbol">Symbol</div>
                        <div class="coin-price">Price</div>
                        <div class="coin-change">24h Change</div>
                        <div class="coin-volume">Volume</div>
                    </div>
                    <div class="coin-list">
                        ${coinsHTML}
                    </div>
                `;
            } else {
                coinContainer.innerHTML = `
                    <div class="empty-state">
                        <i class="fas fa-coins"></i>
                        <p>Gerçek coin fiyatları yükleniyor...</p>
                        <small>API bağlantısı kontrol ediliyor</small>
                    </div>
                `;
            }
        } catch (error) {
            console.error('[Dashboard] Coin prices update hatası:', error);
        }
    }
    
    /**
     * Coin fiyatları hata durumu
     */
    showCoinPricesError(exchangeName) {
        const coinContainer = document.getElementById('coinPricesContent') || 
                             document.querySelector('.coin-prices-panel .panel-content');
        
        if (coinContainer) {
            coinContainer.innerHTML = `
                <div class="empty-state">
                    <i class="fas fa-exclamation-triangle"></i>
                    <p>${exchangeName} coin fiyatları yüklenemedi</p>
                </div>
            `;
        }
    }
    
    /**
     * Bot durumunu kaydet
     */
    async saveBotStatus() {
        try {
            const status = {
                mode: this.currentMode,
                isRunning: this.isRunning,
                currentExchange: this.currentExchange,
                timestamp: new Date().toISOString()
            };
            
            const response = await fetch('/api/bot-status', {
                method: 'POST',
                headers: {
                    'Content-Type': 'application/json'
                },
                body: JSON.stringify(status)
            });
            
            if (!response.ok) {
                console.warn('[Dashboard] Bot status kaydedilemedi:', response.status);
            }
        } catch (error) {
            console.warn('[Dashboard] Bot status kaydetme hatası:', error);
        }
    }

    /**
     * Mod değiştir
     */
    async switchMode(mode) {
        if (mode === this.currentMode) return;
        
        try {
            const response = await fetch(`/api/mode/${mode}`, {
                method: 'POST'
            });
            
            if (response.ok) {
                this.currentMode = mode;
                this.updateModeButtons();
                
                // Database'e mode değişikliğini kaydet
                await this.saveBotStatus();
                
                // Verileri yeniden yükle
                await this.loadInitialData();
                this.addLog(`Mod değiştirildi: ${mode}`, 'info');
                this.showNotification(`${mode.toUpperCase()} moduna geçildi`, 'success');
            } else {
                throw new Error('Mod değiştirme başarısız');
            }
        } catch (error) {
            console.error('[Dashboard] Mod değiştirme hatası:', error);
            this.showNotification('Mod değiştirme hatası', 'error');
        }
    }
    
    /**
     * Exchange değiştir
     */
    switchExchange(exchange) {
        if (exchange === this.currentExchange) return;
        
        this.currentExchange = exchange;
        this.updateExchangeTabs();
        this.updateOpportunitiesTitle();
        this.loadOpportunities();
        this.loadCoinPrices(exchange); // Coin prices'ı da yükle
        this.addLog(`Exchange değiştirildi: ${exchange}`, 'info');
    }
    
    /**
     * Botu başlat
     */
    async startBot() {
        try {
            const response = await fetch('/api/bot/start', {
                method: 'POST'
            });
            
            if (response.ok) {
                this.isRunning = true;
                this.updateControlButtons();
                this.addLog('Bot başlatıldı - fırsatlar aranıyor', 'success');
                this.showNotification('Bot başlatıldı', 'success');
                
                // Fırsatları temizle ve yeniden yükle
                this.clearOpportunities();
                await this.loadOpportunities();
            } else {
                throw new Error('Bot başlatma başarısız');
            }
        } catch (error) {
            console.error('[Dashboard] Bot başlatma hatası:', error);
            this.showNotification('Bot başlatma hatası', 'error');
        }
    }
    
    /**
     * Botu durdur
     */
    async stopBot() {
        try {
            const response = await fetch('/api/bot/stop', {
                method: 'POST'
            });
            
            if (response.ok) {
                this.isRunning = false;
                this.updateControlButtons();
                this.addLog('Bot durduruldu - fırsatlar temizlendi', 'warning');
                this.showNotification('Bot durduruldu', 'warning');
                
                // Fırsatları temizle
                this.clearOpportunities();
            } else {
                throw new Error('Bot durdurma başarısız');
            }
        } catch (error) {
            console.error('[Dashboard] Bot durdurma hatası:', error);
            this.showNotification('Bot durdurma hatası', 'error');
        }
    }
    
    /**
     * Durum güncelle
     */
    updateStatus(status, text) {
        const statusDot = this.statusBadge.querySelector('.status-dot');
        const statusText = this.statusBadge.querySelector('.status-text');
        
        statusDot.className = 'status-dot';
        statusText.textContent = text;
        
        switch (status) {
            case 'connected':
                statusDot.style.background = '#10b981';
                break;
            case 'disconnected':
                statusDot.style.background = '#f59e0b';
                break;
            case 'error':
                statusDot.style.background = '#ef4444';
                break;
        }
    }
    
    /**
     * Mode butonlarını güncelle
     */
    updateModeButtons() {
        if (this.triangleBtn) {
            this.triangleBtn.classList.toggle('active', this.currentMode === 'triangle');
        }
        if (this.crossBtn) {
            this.crossBtn.classList.toggle('active', this.currentMode === 'cross');
        }
    }
    
    /**
     * Exchange sekmelerini güncelle
     */
    updateExchangeTabs() {
        if (this.allTab) {
            this.allTab.classList.toggle('active', this.currentExchange === 'all');
        }
        if (this.binanceTab) {
            this.binanceTab.classList.toggle('active', this.currentExchange === 'binance');
        }
        if (this.kucoinTab) {
            this.kucoinTab.classList.toggle('active', this.currentExchange === 'kucoin');
        }
        if (this.okxTab) {
            // OKX kaldırıldı
        }
    }
    
    /**
     * Fırsatlar başlığını güncelle
     */
    updateOpportunitiesTitle() {
        if (!this.opportunitiesTitle) return;
        
        const titles = {
            'all': 'Canlı Fırsatlar',
            'binance': 'Binance Fırsatları',
            'kucoin': 'KuCoin Fırsatları',
            // OKX kaldırıldı
        };
        this.opportunitiesTitle.textContent = titles[this.currentExchange] || 'Canlı Fırsatlar';
    }
    
    /**
     * Kontrol butonlarını güncelle
     */
    updateControlButtons() {
        if (this.startBtn) {
            this.startBtn.style.display = this.isRunning ? 'none' : 'flex';
        }
        if (this.stopBtn) {
            this.stopBtn.style.display = this.isRunning ? 'flex' : 'none';
        }
    }
    
    /**
     * Dashboard durumunu güncelle
     */
    updateDashboardStatus(data) {
        this.currentMode = data.mode;
        this.isRunning = data.running;
        this.updateModeButtons();
        this.updateControlButtons();
    }
    
    /**
     * Fırsatları yönet (ekle, güncelle, sil)
     */
    manageOpportunities(newOpportunities) {
        const now = Date.now();
        
        // Yeni fırsatları ekle veya güncelle
        newOpportunities.forEach(opp => {
            const oppId = this.generateOpportunityId(opp);
            opp.timestamp = now;
            opp.id = oppId;
            
            // Fırsatı kaydet
            this.opportunities.set(oppId, opp);
            
            // Timeout timer'ı ayarla
            setTimeout(() => {
                this.opportunities.delete(oppId);
                this.refreshOpportunitiesDisplay();
            }, this.opportunityTimeout);
        });
        
        // Eski fırsatları temizle
        this.cleanupOldOpportunities();
        
        // Maksimum limit kontrolü
        if (this.opportunities.size > this.maxOpportunities) {
            const oldestKeys = Array.from(this.opportunities.keys())
                .sort((a, b) => this.opportunities.get(a).timestamp - this.opportunities.get(b).timestamp)
                .slice(0, this.opportunities.size - this.maxOpportunities);
            
            oldestKeys.forEach(key => this.opportunities.delete(key));
        }
        
        this.refreshOpportunitiesDisplay();
    }
    
    /**
     * Fırsat ID'si oluştur
     */
    generateOpportunityId(opportunity) {
        return `${opportunity.symbol}_${opportunity.buy_exchange}_${opportunity.sell_exchange}_${opportunity.profit_pct}`;
    }
    
    /**
     * Eski fırsatları temizle
     */
    cleanupOldOpportunities() {
        const now = Date.now();
        const toDelete = [];
        
        this.opportunities.forEach((opp, id) => {
            if (now - opp.timestamp > this.opportunityTimeout) {
                toDelete.push(id);
            }
        });
        
        toDelete.forEach(id => this.opportunities.delete(id));
    }
    
    /**
     * Fırsatları kar, komisyon ve transfer hızına göre sırala
     */
    rankOpportunities(opportunities) {
        return opportunities.sort((a, b) => {
            // 1. Profit yüzdesi (en yüksek)
            const profitDiff = (b.profit_pct || 0) - (a.profit_pct || 0);
            if (Math.abs(profitDiff) > 0.1) return profitDiff;
            
            // 2. Komisyon oranı (en düşük)
            const feeA = (a.buy_fee || 0) + (a.sell_fee || 0);
            const feeB = (b.buy_fee || 0) + (b.sell_fee || 0);
            const feeDiff = feeA - feeB;
            if (Math.abs(feeDiff) > 0.001) return feeDiff;
            
            // 3. Transfer hızı (en hızlı)
            const speedA = this.getTransferSpeed(a.buy_exchange, a.sell_exchange);
            const speedB = this.getTransferSpeed(b.buy_exchange, b.sell_exchange);
            const speedDiff = speedB - speedA;
            if (Math.abs(speedDiff) > 0.1) return speedDiff;
            
            // 4. Timestamp (en yeni)
            return (b.timestamp || 0) - (a.timestamp || 0);
        });
    }
    
    /**
     * Transfer hızı hesapla (saniye)
     */
    getTransferSpeed(fromExchange, toExchange) {
        const speeds = {
            'binance': { 'binance': 1, 'kucoin': 30 },
            'kucoin': { 'binance': 30, 'kucoin': 1 }
        };
        
        return speeds[fromExchange]?.[toExchange] || 60;
    }
    
    /**
     * Fırsatları güncelle
     */
    updateOpportunities(data) {
        // Bot çalışmıyorsa fırsatları temizle
        if (!this.isRunning) {
            this.clearOpportunities();
            return;
        }
        
        let opportunities = data.opportunities || [];
        
        // Yeni fırsatları yönet
        if (opportunities.length > 0) {
            this.manageOpportunities(opportunities);
        } else {
            this.refreshOpportunitiesDisplay();
        }
    }
    
    /**
     * Fırsatları temizle
     */
    clearOpportunities() {
        this.opportunities.clear();
        this.refreshOpportunitiesDisplay();
    }
    
    /**
     * Fırsat görüntüsünü yenile
     */
    refreshOpportunitiesDisplay() {
        let opportunities = Array.from(this.opportunities.values());
        
        // Exchange'e göre filtrele
        if (this.currentExchange !== 'all') {
            opportunities = opportunities.filter(opp => 
                opp.buy_exchange.toLowerCase() === this.currentExchange || 
                opp.sell_exchange.toLowerCase() === this.currentExchange
            );
        }
        
        // Fırsatları sırala
        opportunities = this.rankOpportunities(opportunities);
        
        // Aktif fırsat sayısını güncelle (sadece ana dashboard'da)
        if (this.activeOpportunitiesEl) {
            this.activeOpportunitiesEl.textContent = opportunities.length;
        }
        
        // Binance dashboard için ayrı element kontrolü
        const binanceOpportunitiesEl = document.getElementById('binanceOpportunities');
        if (binanceOpportunitiesEl) {
            binanceOpportunitiesEl.textContent = opportunities.length;
        }
        
        // KuCoin dashboard'ları için de kontrol et
        const kucoinOpportunitiesEl = document.getElementById('kucoinOpportunities');
        if (kucoinOpportunitiesEl) {
            kucoinOpportunitiesEl.textContent = opportunities.length;
        }
        
        const okxOpportunitiesEl = document.getElementById('okxOpportunities');
        if (okxOpportunitiesEl) {
            okxOpportunitiesEl.textContent = opportunities.length;
        }
        
        if (opportunities.length === 0) {
            const emptyMessage = this.currentExchange === 'all' ? 
                'Fırsat aranıyor...' : 
                `${this.currentExchange.charAt(0).toUpperCase() + this.currentExchange.slice(1)} için fırsat bulunamadı`;
            
            if (this.opportunitiesContent) {
                this.opportunitiesContent.innerHTML = `
                    <div class="empty-state">
                        <i class="fas fa-search"></i>
                        <p>${emptyMessage}</p>
                    </div>
                `;
            }
            return;
        }
        
        // Fırsat kartlarını oluştur
        const opportunitiesHTML = opportunities.map(opp => this.createOpportunityCard(opp)).join('');
        if (this.opportunitiesContent) {
            this.opportunitiesContent.innerHTML = opportunitiesHTML;
        }
    }
    
    /**
     * Fırsat kartı oluştur
     */
    createOpportunityCard(opp) {
        const profitClass = (opp.net_profit_pct || opp.profit_pct || 0) > 0 ? 'positive' : 'negative';
        const scoreColor = this.getScoreColor(this.calculateOpportunityScore(opp));
        
        // Komisyon bilgileri
        const fees = opp.fees || {};
        const totalFees = fees.total_fee_percentage || 0;
        const transferSpeed = fees.transfer_speed || 30;
        const optimalNetwork = fees.optimal_network || 'ERC20';
        
        return `
            <div class="opportunity-card" data-id="${opp.id}">
                <div class="opp-header">
                    <div class="opp-symbol">${opp.symbol}</div>
                    <div class="opp-rank" style="background: ${scoreColor}">
                        ${this.calculateOpportunityScore(opp).toFixed(1)}
                    </div>
                </div>
                <div class="opp-exchanges">
                    <span class="exchange buy">
                        <i class="fas fa-arrow-down"></i>
                        ${opp.buy_exchange.toUpperCase()}
                    </span>
                    <i class="fas fa-arrow-right"></i>
                    <span class="exchange sell">
                        <i class="fas fa-arrow-up"></i>
                        ${opp.sell_exchange.toUpperCase()}
                    </span>
                </div>
                <div class="opp-details">
                    <div class="opp-profit ${profitClass}">
                        <span class="label">Net Kar:</span>
                        ${(opp.net_profit_pct || opp.profit_pct || 0) > 0 ? '+' : ''}${(opp.net_profit_pct || opp.profit_pct || 0).toFixed(2)}%
                    </div>
                    <div class="opp-fees">
                        <span class="label">Toplam Komisyon:</span>
                        ${totalFees.toFixed(3)}%
                    </div>
                    <div class="opp-network">
                        <span class="label">Network:</span>
                        ${optimalNetwork}
                    </div>
                </div>
                <div class="opp-advanced">
                    <div class="opp-fee-breakdown">
                        <span class="label">Alış Komisyon:</span>
                        ${(fees.buy_fee || 0).toFixed(3)}%
                    </div>
                    <div class="opp-fee-breakdown">
                        <span class="label">Satış Komisyon:</span>
                        ${(fees.sell_fee || 0).toFixed(3)}%
                    </div>
                    <div class="opp-fee-breakdown">
                        <span class="label">Transfer Ücreti:</span>
                        ${(fees.transfer_fee || 0).toFixed(2)} USDT
                    </div>
                    <div class="opp-fee-breakdown">
                        <span class="label">Transfer Süresi:</span>
                        ${transferSpeed}s
                    </div>
                </div>
                <div class="opp-time">
                    <i class="fas fa-clock"></i>
                    ${this.formatTime(opp.timestamp)}
                </div>
                <div class="opp-actions">
                    <button class="btn-execute" onclick="executeOpportunity('${opp.id}')" style="display: none;">
                        <i class="fas fa-play"></i> İşlem Yap
                    </button>
                    <div class="auto-execute-indicator">
                        <i class="fas fa-robot"></i> Otomatik İşlem
                    </div>
                </div>
            </div>
        `;
    }
    
    /**
     * Fırsat skoru hesapla
     */
    calculateOpportunityScore(opp) {
        const netProfit = opp.net_profit_pct || opp.profit_pct || 0;
        const fees = opp.fees || {};
        const totalFees = fees.total_fee_percentage || 0;
        const transferSpeed = fees.transfer_speed || 30;
        const transferFee = fees.transfer_fee || 1;
        
        // Skor hesaplama (0-100)
        let score = 0;
        
        // Net profit skoru (0-40 puan)
        score += Math.min(netProfit * 10, 40);
        
        // Komisyon skoru (0-25 puan) - düşük komisyon yüksek skor
        score += Math.max(25 - (totalFees * 5), 0);
        
        // Transfer hızı skoru (0-20 puan) - hızlı transfer yüksek skor
        score += Math.max(20 - (transferSpeed / 2), 0);
        
        // Transfer ücreti skoru (0-15 puan) - düşük ücret yüksek skor
        score += Math.max(15 - (transferFee * 2), 0);
        
        return Math.min(score, 100);
    }
    
    /**
     * Score rengini al
     */
    getScoreColor(score) {
        if (score >= 80) return 'linear-gradient(135deg, #10b981, #059669)';
        if (score >= 60) return 'linear-gradient(135deg, #3b82f6, #2563eb)';
        if (score >= 40) return 'linear-gradient(135deg, #f59e0b, #d97706)';
        return 'linear-gradient(135deg, #ef4444, #dc2626)';
    }
    
    /**
     * Metrikleri güncelle
     */
    updateMetrics(data) {
        // Ana dashboard elementleri
        if (this.totalProfitEl) {
            this.totalProfitEl.textContent = `$${data.total_profit?.toFixed(2) || '0.00'}`;
        }
        if (this.totalTradesEl) {
            this.totalTradesEl.textContent = data.total_trades || 0;
        }
        if (this.successRateEl) {
            this.successRateEl.textContent = `${data.avg_profit_pct?.toFixed(1) || 0}%`;
        }
        if (this.activePairsEl) {
            this.activePairsEl.textContent = data.active_pairs || 28;
        }
        
        // Binance dashboard elementleri
        const binanceProfitEl = document.getElementById('binanceProfit');
        const binanceTradesEl = document.getElementById('binanceTrades');
        const binanceBalanceEl = document.getElementById('binanceBalance');
        
        if (binanceProfitEl) {
            binanceProfitEl.textContent = `$${data.total_profit?.toFixed(2) || '0.00'}`;
        }
        if (binanceTradesEl) {
            binanceTradesEl.textContent = data.total_trades || 0;
        }
        if (binanceBalanceEl) {
            binanceBalanceEl.textContent = `$${data.balance?.USDT?.toFixed(2) || '500.00'}`;
        }
        
        // KuCoin dashboard elementleri
        const kucoinProfitEl = document.getElementById('kucoinProfit');
        const kucoinTradesEl = document.getElementById('kucoinTrades');
        const kucoinBalanceEl = document.getElementById('kucoinBalance');
        
        if (kucoinProfitEl) {
            kucoinProfitEl.textContent = `$${data.total_profit?.toFixed(2) || '0.00'}`;
        }
        if (kucoinTradesEl) {
            kucoinTradesEl.textContent = data.total_trades || 0;
        }
        if (kucoinBalanceEl) {
            kucoinBalanceEl.textContent = `$${data.balance?.USDT?.toFixed(2) || '500.00'}`;
        }
        
        // OKX kaldırıldı
        const okxProfitEl = document.getElementById('okxProfit');
        const okxTradesEl = document.getElementById('okxTrades');
        const okxBalanceEl = document.getElementById('okxBalance');
        
        if (okxProfitEl) {
            okxProfitEl.textContent = `$${data.total_profit?.toFixed(2) || '0.00'}`;
        }
        if (okxTradesEl) {
            okxTradesEl.textContent = data.total_trades || 0;
        }
        if (okxBalanceEl) {
            okxBalanceEl.textContent = `$${data.balance?.USDT?.toFixed(2) || '500.00'}`;
        }
        
        // Chart'ı güncelle (opsiyonel)
        // this.updateChart(data);
    }
    
    /**
     * İşlem gerçekleştirildiğinde
     */
    handleTradeExecuted(data) {
        this.addLog(`İşlem: ${data.symbol} - Kar: ${data.profit}%`, 'success');
        this.showNotification(`İşlem başarılı: ${data.symbol}`, 'success');
    }
    
    /**
     * Aktivite logu ekle
     */
    addLog(message, type = 'info') {
        if (!this.activityLog) {
            console.log(`[LOG] ${message}`);
            return;
        }
        
        const time = new Date().toLocaleTimeString('tr-TR');
        const logEntry = document.createElement('div');
        logEntry.className = `log-entry ${type}`;
        logEntry.innerHTML = `
            <span class="log-time">${time}</span>
            <span class="log-message">${message}</span>
        `;
        
        if (this.activityLog) {
            this.activityLog.insertBefore(logEntry, this.activityLog.firstChild);
            
            // Maksimum 100 log tut
            while (this.activityLog.children.length > 100) {
                this.activityLog.removeChild(this.activityLog.lastChild);
            }
        }
    }
    
    /**
     * Aktivite logunu temizle
     */
    clearActivityLog() {
        this.activityLog.innerHTML = '';
        this.addLog('Log temizlendi', 'info');
    }
    
    /**
     * Bildirim göster
     */
    showNotification(message, type = 'info') {
        const container = document.getElementById('notificationsContainer');
        if (!container) {
            console.log(`[NOTIFICATION] ${message}`);
            return;
        }
        
        const notification = document.createElement('div');
        notification.className = `notification ${type}`;
        notification.innerHTML = `
            <i class="fas fa-${this.getNotificationIcon(type)}"></i>
            <span>${message}</span>
        `;
        
        container.appendChild(notification);
        
        // 5 saniye sonra kaldır
        setTimeout(() => {
            notification.style.animation = 'slideOut 0.3s ease-out';
            setTimeout(() => notification.remove(), 300);
        }, 5000);
    }
    
    /**
     * Bildirim ikonu al
     */
    getNotificationIcon(type) {
        switch (type) {
            case 'success': return 'check-circle';
            case 'error': return 'exclamation-circle';
            case 'warning': return 'exclamation-triangle';
            default: return 'info-circle';
        }
    }
    
    /**
     * Balance polling başlat
     */
    startBalancePolling() {
        console.log('[Balance] Polling başlatılıyor...');
        
        // İlk yükleme
        this.updateBalances();
        
        // Polling interval'ı başlat
        this.balancePollingInterval = setInterval(() => {
            this.updateBalances();
        }, this.balancePollingIntervalMs);
        
        console.log(`[Balance] Polling aktif (${this.balancePollingIntervalMs}ms)`);
    }
    
    /**
     * Balance polling durdur
     */
    stopBalancePolling() {
        if (this.balancePollingInterval) {
            clearInterval(this.balancePollingInterval);
            this.balancePollingInterval = null;
            console.log('[Balance] Polling durduruldu');
        }
    }
    
    /**
     * Balance güncelle
     */
    async updateBalances() {
        try {
            const response = await fetch('/api/balance');
            const data = await response.json();
            
            if (data.error) {
                console.error('[Balance] Güncelleme hatası:', data.error);
                return;
            }
            
            // Balance kartlarını güncelle
            this.updateBalanceCards(data.balances);
            
            console.log('[Balance] Güncellendi:', new Date().toLocaleTimeString());
            
        } catch (error) {
            console.error('[Balance] Fetch hatası:', error);
        }
    }
    
    /**
     * Balance kartlarını güncelle
     */
    updateBalanceCards(balances) {
        const exchanges = ['binance', 'kucoin'];
        
        exchanges.forEach(exchange => {
            const exchangeBalance = balances[exchange] || {};
            const usdtBalance = exchangeBalance.USDT || 0;
            
            // Balance elementi bul ve güncelle (HTML'deki gerçek ID'ler)
            const balanceElement = document.querySelector(`#${exchange}USDT`);
            if (balanceElement) {
                balanceElement.textContent = `$${usdtBalance.toFixed(2)}`;
                console.log(`[Balance] ${exchange} USDT güncellendi: $${usdtBalance.toFixed(2)}`);
            }
            
            // Daily profit elementi bul ve güncelle
            const profitElement = document.querySelector(`#${exchange}Profit`);
            if (profitElement) {
                // Mock profit - gerçek uygulamada trade history'den hesaplanacak
                const dailyProfit = 0; // Placeholder
                profitElement.textContent = `+$${dailyProfit.toFixed(2)}`;
            }
            
            // Transaction count elementi bul ve güncelle
            const transactionElement = document.querySelector(`#${exchange}Trades`);
            if (transactionElement) {
                // Mock transaction count - gerçek uygulamada database'den gelecek
                const transactionCount = 0; // Placeholder
                transactionElement.textContent = transactionCount.toString();
            }
        });
        
        // Toplam balance hesapla ve güncelle
        const totalBalance = exchanges.reduce((total, exchange) => {
            const exchangeBalance = balances[exchange] || {};
            return total + (exchangeBalance.USDT || 0);
        }, 0);
        
        const totalBalanceElement = document.querySelector('#total-balance');
        if (totalBalanceElement) {
            totalBalanceElement.textContent = `$${totalBalance.toFixed(2)}`;
        }
    }

    /**
     * Chart başlat
     */
    initChart() {
        if (!this.chartCanvas) {
            console.log('[Chart] Canvas elementi bulunamadı, chart başlatılmıyor');
            return;
        }

        try {
            const ctx = this.chartCanvas.getContext('2d');
        
        this.chart = new Chart(ctx, {
            type: 'line',
            data: {
                labels: [],
                datasets: [{
                    label: 'Kar (%)',
                    data: [],
                    borderColor: 'rgb(99, 102, 241)',
                    backgroundColor: 'rgba(99, 102, 241, 0.1)',
                    tension: 0.4,
                    fill: true
                }]
            },
            options: {
                responsive: true,
                maintainAspectRatio: false,
                plugins: {
                    legend: {
                        display: false
                    }
                },
                scales: {
                    y: {
                        beginAtZero: true,
                        grid: {
                            color: 'rgba(255, 255, 255, 0.1)'
                        },
                        ticks: {
                            color: 'rgba(255, 255, 255, 0.7)'
                        }
                    },
                    x: {
                        grid: {
                            color: 'rgba(255, 255, 255, 0.1)'
                        },
                        ticks: {
                            color: 'rgba(255, 255, 255, 0.7)'
                        }
                    }
                }
            }
        });
        } catch (error) {
            console.error('[Chart] Chart başlatma hatası:', error);
        }
    }
    
    /**
     * Chart güncelle
     */
    updateChart(profitData = null) {
        if (!this.chart) return;
        
        // Gerçek veri varsa kullan, yoksa simüle edilmiş veri
        let data;
        if (profitData && profitData.length > 0) {
            data = this.processRealProfitData(profitData, this.currentTimeframe);
            console.log('[Chart] Gerçek profit verisi kullanılıyor:', data.values.length, 'data point');
        } else {
            data = this.generateChartData(this.currentTimeframe);
            console.log('[Chart] Simüle edilmiş veri kullanılıyor');
        }
        
        this.chart.data.labels = data.labels;
        this.chart.data.datasets[0].data = data.values;
        this.chart.update();
        
        this.addLog(`Chart güncellendi: ${this.currentTimeframe}`, 'info');
    }
    
    /**
     * Gerçek profit verilerini işle
     */
    processRealProfitData(profitData, timeframe) {
        const now = new Date();
        const labels = [];
        const values = [];
        
        // Timeframe'e göre veriyi filtrele ve grupla
        const filteredData = profitData.filter(item => {
            const itemDate = new Date(item.timestamp);
            const diff = now - itemDate;
            
            switch (timeframe) {
                case '15m':
                    return diff <= 15 * 60 * 1000 * 60; // 15 saat
                case '1h':
                    return diff <= 24 * 60 * 60 * 1000; // 24 saat
                case '4h':
                    return diff <= 7 * 24 * 60 * 60 * 1000; // 7 gün
                case '24h':
                    return diff <= 30 * 24 * 60 * 60 * 1000; // 30 gün
                case '7d':
                    return diff <= 7 * 24 * 60 * 60 * 1000; // 7 gün
                default:
                    return true;
            }
        });
        
        // Veriyi zaman aralıklarına göre grupla
        const groupedData = this.groupProfitDataByTimeframe(filteredData, timeframe);
        
        // Labels ve values oluştur
        Object.entries(groupedData).forEach(([timeLabel, profit]) => {
            labels.push(timeLabel);
            values.push(profit);
        });
        
        return { labels, values };
    }
    
    /**
     * Profit verilerini timeframe'e göre grupla
     */
    groupProfitDataByTimeframe(data, timeframe) {
        const groups = {};
        
        data.forEach(item => {
            const date = new Date(item.timestamp);
            let key;
            
            switch (timeframe) {
                case '15m':
                    key = `${date.getHours()}:${Math.floor(date.getMinutes() / 15) * 15}`;
                    break;
                case '1h':
                    key = `${date.getHours()}:00`;
                    break;
                case '4h':
                    key = `${date.getDate()}/${date.getMonth() + 1} ${Math.floor(date.getHours() / 4) * 4}:00`;
                    break;
                case '24h':
                    key = `${date.getDate()}/${date.getMonth() + 1}`;
                    break;
                case '7d':
                    key = `${date.getDate()}/${date.getMonth() + 1}`;
                    break;
                default:
                    key = date.toISOString();
            }
            
            if (!groups[key]) {
                groups[key] = [];
            }
            groups[key].push(item.profit || 0);
        });
        
        // Her grup için ortalama profit hesapla
        const result = {};
        Object.entries(groups).forEach(([key, profits]) => {
            result[key] = profits.reduce((sum, profit) => sum + profit, 0) / profits.length;
        });
        
        return result;
    }
    
    /**
     * Chart verisi oluştur
     */
    generateChartData(timeframe) {
        const now = new Date();
        const labels = [];
        const values = [];
        
        let interval, count;
        
        switch (timeframe) {
            case '15m':
                interval = 15 * 60 * 1000; // 15 dakika
                count = 60; // 15 saat
                break;
            case '1h':
                interval = 60 * 60 * 1000; // 1 saat
                count = 24; // 24 saat
                break;
            case '4h':
                interval = 4 * 60 * 60 * 1000; // 4 saat
                count = 42; // 7 gün
                break;
            case '24h':
                interval = 24 * 60 * 60 * 1000; // 1 gün
                count = 30; // 30 gün
                break;
            case '7d':
                interval = 7 * 24 * 60 * 60 * 1000; // 7 gün
                count = 52; // 1 yıl
                break;
            default:
                interval = 60 * 60 * 1000;
                count = 24;
        }
        
        for (let i = count; i >= 0; i--) {
            const time = new Date(now.getTime() - (i * interval));
            
            if (timeframe === '15m' || timeframe === '1h') {
                labels.push(time.toLocaleTimeString('tr-TR', { hour: '2-digit', minute: '2-digit' }));
            } else if (timeframe === '4h') {
                labels.push(time.toLocaleDateString('tr-TR', { day: '2-digit', month: '2-digit' }));
            } else {
                labels.push(time.toLocaleDateString('tr-TR', { day: '2-digit', month: '2-digit' }));
            }
            
            // Simulated profit data
            values.push((Math.random() - 0.5) * 2);
        }
        
        return { labels, values };
    }
    
    /**
     * Zamanı formatla
     */
    formatTime(timestamp) {
        const date = new Date(timestamp);
        return date.toLocaleTimeString('tr-TR');
    }
    
    /**
     * Bildirim göster
     */
    showNotification(message, type = 'info', duration = 5000) {
        const notificationsContainer = document.getElementById('notifications-container');
        if (!notificationsContainer) {
            console.warn('[Dashboard] Notifications container bulunamadı');
            return;
        }
        
        const notification = document.createElement('div');
        notification.className = `notification notification-${type}`;
        
        const icon = {
            'success': '✓',
            'error': '✗',
            'warning': '⚠',
            'info': 'ℹ'
        }[type] || 'ℹ';
        
        notification.innerHTML = `
            <span class="notification-icon">${icon}</span>
            <span class="notification-message">${message}</span>
            <button class="notification-close" onclick="this.parentElement.remove()">×</button>
        `;
        
        notificationsContainer.appendChild(notification);
        
        // Auto remove
        setTimeout(() => {
            if (notification.parentElement) {
                notification.classList.add('notification-fade-out');
                setTimeout(() => notification.remove(), 300);
            }
        }, duration);
        
        // Limit notifications
        const notifications = notificationsContainer.querySelectorAll('.notification');
        if (notifications.length > this.maxNotifications) {
            notifications[0].remove();
        }
    }
    
    /**
     * Fırsat bildirimi
     */
    notifyOpportunity(opportunity) {
        const profitPct = opportunity.net_profit_pct || opportunity.profit_pct || 0;
        if (profitPct > 1.0) {
            this.showNotification(
                `Yüksek kârlı fırsat: ${opportunity.symbol} - %${profitPct.toFixed(2)}`,
                'success',
                8000
            );
        }
    }
    
    /**
     * Trade bildirimi
     */
    notifyTrade(trade) {
        const message = `Trade tamamlandı: ${trade.symbol} - ${trade.exchange}`;
        this.showNotification(message, 'success', 6000);
    }
    
    /**
     * Hata bildirimi
     */
    notifyError(error) {
        this.showNotification(`Hata: ${error}`, 'error', 10000);
    }
    
    /**
     * Filtreleri uygula
     */
    applyFilters() {
        const minProfit = parseFloat(document.getElementById('filter-min-profit')?.value || 0);
        const exchange = document.getElementById('filter-exchange')?.value || 'all';
        const symbol = document.getElementById('filter-symbol')?.value || '';
        
        this.filters = { minProfit, exchange, symbol };
        this.refreshOpportunitiesDisplay();
    }
    
    /**
     * Fırsatları filtrele
     */
    filterOpportunities(opportunities) {
        return opportunities.filter(opp => {
            // Min profit filter
            const profitPct = opp.net_profit_pct || opp.profit_pct || 0;
            if (profitPct < this.filters.minProfit) return false;
            
            // Exchange filter
            if (this.filters.exchange !== 'all') {
                if (opp.buy_exchange !== this.filters.exchange && 
                    opp.sell_exchange !== this.filters.exchange) {
                    return false;
                }
            }
            
            // Symbol filter
            if (this.filters.symbol && !opp.symbol.toLowerCase().includes(this.filters.symbol.toLowerCase())) {
                return false;
            }
            
            return true;
        });
    }
    
    /**
     * Manuel trade modal aç
     */
    openManualTradeModal() {
        const modal = document.getElementById('manual-trade-modal');
        if (modal) {
            modal.style.display = 'block';
        }
    }
    
    /**
     * Manuel trade modal kapat
     */
    closeManualTradeModal() {
        const modal = document.getElementById('manual-trade-modal');
        if (modal) {
            modal.style.display = 'none';
        }
    }
    
    /**
     * Manuel trade execute et
     */
    async executeManualTrade() {
        try {
            const symbol = document.getElementById('manual-symbol')?.value;
            const exchange = document.getElementById('manual-exchange')?.value;
            const side = document.getElementById('manual-side')?.value;
            const amount = parseFloat(document.getElementById('manual-amount')?.value || 0);
            
            if (!symbol || !exchange || !side || amount <= 0) {
                this.showNotification('Lütfen tüm alanları doldurun', 'warning');
                return;
            }
            
            const response = await fetch('/api/manual-trade', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ symbol, exchange, side, amount })
            });
            
            const result = await response.json();
            
            if (result.success) {
                this.showNotification('Manuel trade başarıyla gerçekleştirildi', 'success');
                this.closeManualTradeModal();
                this.notifyTrade(result);
            } else {
                this.showNotification(`Trade hatası: ${result.error}`, 'error');
            }
            
        } catch (error) {
            console.error('[Dashboard] Manuel trade hatası:', error);
            this.showNotification(`Trade hatası: ${error.message}`, 'error');
        }
    }
    
    /**
     * Bot kontrolü - pause/resume
     */
    async pauseResumeBot() {
        try {
            const action = this.isRunning ? 'pause' : 'resume';
            
            const response = await fetch('/api/bot-control', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ action })
            });
            
            const result = await response.json();
            
            if (result.success) {
                this.showNotification(result.message, 'info');
            } else {
                this.showNotification(`Kontrol hatası: ${result.error}`, 'error');
            }
            
        } catch (error) {
            console.error('[Dashboard] Bot kontrol hatası:', error);
            this.showNotification(`Kontrol hatası: ${error.message}`, 'error');
        }
    }

    async runComprehensiveTest() {
        try {
            // Test butonunu disable et
            if (this.backtestBtn) {
                this.backtestBtn.disabled = true;
                this.backtestBtn.innerHTML = '<i class="fas fa-spinner fa-spin"></i> Test Çalışıyor...';
            }

            this.showNotification('🧪 Comprehensive backtest başlatılıyor...', 'info');

            // Test parametreleri
            const samples = 15; // Test sayısı
            
            const response = await fetch('/api/backtest/comprehensive', {
                method: 'POST',
                headers: {
                    'Content-Type': 'application/json',
                },
                body: JSON.stringify({ samples })
            });

            const data = await response.json();

            if (data.success) {
                // Sonuçları göster
                this.displayBacktestResults(data);
                this.showNotification('✅ Comprehensive test tamamlandı!', 'success');
            } else {
                throw new Error(data.error || 'Test başarısız');
            }

        } catch (error) {
            console.error('Comprehensive test hatası:', error);
            this.showNotification(`❌ Test hatası: ${error.message}`, 'error');
        } finally {
            // Test butonunu tekrar aktif et
            if (this.backtestBtn) {
                this.backtestBtn.disabled = false;
                this.backtestBtn.innerHTML = '<i class="fas fa-chart-line"></i> <span>Test</span>';
            }
        }
    }

    displayBacktestResults(data) {
        const { test_results, frontend_metrics } = data;
        
        // Modal oluştur
        const modal = document.createElement('div');
        modal.className = 'backtest-modal';
        modal.innerHTML = `
            <div class="backtest-modal-content">
                <div class="backtest-modal-header">
                    <h2>🧪 Comprehensive Backtest Sonuçları</h2>
                    <button class="backtest-modal-close">&times;</button>
                </div>
                <div class="backtest-modal-body">
                    <div class="backtest-summary">
                        <h3>📊 Genel Metrikler</h3>
                        <div class="metrics-grid">
                            <div class="metric-card">
                                <div class="metric-value">${frontend_metrics.overall.total_tests}</div>
                                <div class="metric-label">Toplam Test</div>
                            </div>
                            <div class="metric-card">
                                <div class="metric-value">${frontend_metrics.overall.avg_profit.toFixed(3)} USDT</div>
                                <div class="metric-label">Ortalama Kar</div>
                            </div>
                            <div class="metric-card">
                                <div class="metric-value">${frontend_metrics.overall.avg_roi.toFixed(3)}%</div>
                                <div class="metric-label">Ortalama ROI</div>
                            </div>
                            <div class="metric-card">
                                <div class="metric-value">${frontend_metrics.overall.success_rate.toFixed(1)}%</div>
                                <div class="metric-label">Başarı Oranı</div>
                            </div>
                            <div class="metric-card">
                                <div class="metric-value">${frontend_metrics.overall.avg_time.toFixed(1)} sn</div>
                                <div class="metric-label">Ortalama Süre</div>
                            </div>
                            <div class="metric-card">
                                <div class="metric-value">${frontend_metrics.overall.total_profit.toFixed(3)} USDT</div>
                                <div class="metric-label">Toplam Kar</div>
                            </div>
                        </div>
                    </div>

                    <div class="backtest-networks">
                        <h3>🌐 Ağ Bazlı Analiz</h3>
                        <div class="networks-grid">
                            ${Object.entries(frontend_metrics.networks).map(([network, stats]) => `
                                <div class="network-card">
                                    <div class="network-name">${network}</div>
                                    <div class="network-stats">
                                        <div>İşlem: ${stats.count}</div>
                                        <div>Ort. Kar: ${stats.avg_profit.toFixed(3)} USDT</div>
                                        <div>Ort. Süre: ${stats.avg_time.toFixed(1)} sn</div>
                                        <div>Başarı: ${stats.success_rate.toFixed(1)}%</div>
                                    </div>
                                </div>
                            `).join('')}
                        </div>
                    </div>

                    <div class="backtest-details">
                        <h3>📋 Detaylı Sonuçlar</h3>
                        <div class="results-table">
                            <table>
                                <thead>
                                    <tr>
                                        <th>Zaman</th>
                                        <th>Ağ</th>
                                        <th>Net Kar</th>
                                        <th>ROI</th>
                                        <th>Süre</th>
                                        <th>Durum</th>
                                    </tr>
                                </thead>
                                <tbody>
                                    ${test_results.results.map(result => `
                                        <tr>
                                            <td>${result.timestamp}</td>
                                            <td>${result.network}</td>
                                            <td class="${result.adjusted_profit > 0 ? 'profit' : 'loss'}">
                                                ${(result.adjusted_profit || 0) > 0 ? '+' : ''}${(result.adjusted_profit || 0).toFixed(3)} USDT
                                            </td>
                                            <td>${(result.roi_adj_ || 0).toFixed(3)}%</td>
                                            <td>${result.total_time_s} sn</td>
                                            <td>
                                                <span class="status-badge ${result.adjusted_profit > 0 ? 'success' : 'danger'}">
                                                    ${result.adjusted_profit > 0 ? '✅' : '❌'}
                                                </span>
                                            </td>
                                        </tr>
                                    `).join('')}
                                </tbody>
                            </table>
                        </div>
                    </div>
                </div>
            </div>
        `;

        // Modal'ı sayfaya ekle
        document.body.appendChild(modal);

        // Close button event
        modal.querySelector('.backtest-modal-close').addEventListener('click', () => {
            document.body.removeChild(modal);
        });

        // Modal dışına tıklayınca kapat
        modal.addEventListener('click', (e) => {
            if (e.target === modal) {
                document.body.removeChild(modal);
            }
        });
    }
}

// Dashboard başlat
let dashboard = null;

document.addEventListener('DOMContentLoaded', () => {
    dashboard = new ArbitrageDashboard();
    console.log('[App] Dashboard hazır');
});

// Execute opportunity function (missing function)
window.executeOpportunity = function(opportunityId) {
    console.log('[Dashboard] Executing opportunity:', opportunityId);
    
    // Auto-execute without manual confirmation
    fetch('/api/opportunity/execute', {
        method: 'POST',
        headers: {
            'Content-Type': 'application/json',
        },
        body: JSON.stringify({
            opportunity_id: opportunityId,
            auto_execute: true
        })
    })
    .then(response => response.json())
    .then(data => {
        if (data.success) {
            console.log('[Dashboard] Opportunity executed successfully:', data);
            // Show notification if dashboard is available
            if (window.dashboard && window.dashboard.showNotification) {
                window.dashboard.showNotification('İşlem otomatik olarak gerçekleştirildi!', 'success');
            }
            
            // Balance'ları hemen güncelle
            if (window.dashboard && window.dashboard.updateBalances) {
                window.dashboard.updateBalances();
            }
        } else {
            console.error('[Dashboard] Execution failed:', data.error);
            if (window.dashboard && window.dashboard.showNotification) {
                window.dashboard.showNotification('İşlem gerçekleştirilemedi: ' + data.error, 'error');
            }
        }
    })
    .catch(error => {
        console.error('[Dashboard] Execution error:', error);
        if (window.dashboard && window.dashboard.showNotification) {
            window.dashboard.showNotification('İşlem hatası: ' + error.message, 'error');
        }
    });
};

