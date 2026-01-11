/**
 * Performance Dashboard JavaScript
 * ===============================
 * 
 * Performance monitoring dashboard için JavaScript fonksiyonları
 */

class PerformanceDashboard {
    constructor() {
        this.charts = {};
        this.refreshInterval = null;
        this.currentTimeRange = 24; // hours
        this.isLoading = false;
        
        this.init();
    }

    init() {
        this.bindEvents();
        this.loadInitialData();
        this.startAutoRefresh();
        
        console.log('📊 Performance Dashboard initialized');
    }

    bindEvents() {
        // Time range selector
        document.getElementById('timeRange')?.addEventListener('change', (e) => {
            this.currentTimeRange = parseInt(e.target.value);
            this.loadInitialData();
        });

        // Refresh button
        document.getElementById('refreshBtn')?.addEventListener('click', () => {
            this.refreshData();
        });

        // Back button
        document.getElementById('backBtn')?.addEventListener('click', () => {
            window.location.href = '/dashboard';
        });

        // Manual test button
        document.getElementById('runManualTest')?.addEventListener('click', () => {
            this.runManualTest();
        });

        // Chart control buttons
        document.querySelectorAll('.chart-btn').forEach(btn => {
            btn.addEventListener('click', (e) => {
                const chartContainer = e.target.closest('.chart-container');
                const chartType = e.target.dataset.chart;
                this.switchChartView(chartContainer, chartType);
            });
        });

        // Schedule toggles
        ['hourly', 'daily', 'weekly'].forEach(type => {
            const checkbox = document.getElementById(`${type}Enabled`);
            const samplesInput = document.getElementById(`${type}Samples`);
            
            checkbox?.addEventListener('change', () => {
                this.updateSchedule(type);
            });
            
            samplesInput?.addEventListener('change', () => {
                this.updateSchedule(type);
            });
        });

        // Result filter
        document.getElementById('resultFilter')?.addEventListener('change', (e) => {
            this.filterResults(e.target.value);
        });
    }

    async loadInitialData() {
        if (this.isLoading) return;
        
        this.isLoading = true;
        this.showLoadingState();

        try {
            // Parallel data loading
            const [performanceData, automationStatus, commissionAnalysis] = await Promise.all([
                this.fetchPerformanceData(),
                this.fetchAutomationStatus(),
                this.fetchCommissionAnalysis()
            ]);

            this.updateMetrics(performanceData);
            this.createCharts(performanceData);
            this.updateScheduleStatus(automationStatus);
            this.updateCommissionInfo(commissionAnalysis);
            this.loadRecentResults();

        } catch (error) {
            console.error('Data loading error:', error);
            this.showError('Veri yükleme hatası: ' + error.message);
        } finally {
            this.hideLoadingState();
            this.isLoading = false;
        }
    }

    async fetchPerformanceData() {
        try {
            const response = await fetch(`/api/performance/insights?days=${this.currentTimeRange / 24}`);
            const data = await response.json();
            
            if (data.success) {
                return data.insights;
            } else {
                throw new Error(data.error || 'Performance data fetch failed');
            }
        } catch (error) {
            console.error('Performance data fetch error:', error);
            return this.getMockPerformanceData();
        }
    }

    async fetchAutomationStatus() {
        try {
            const response = await fetch('/api/automation/status');
            const data = await response.json();
            
            if (data.success) {
                return data.status;
            } else {
                throw new Error(data.error || 'Automation status fetch failed');
            }
        } catch (error) {
            console.error('Automation status fetch error:', error);
            return this.getMockAutomationStatus();
        }
    }

    async fetchCommissionAnalysis() {
        try {
            const response = await fetch('/api/commission/analysis');
            const data = await response.json();
            
            if (data.success) {
                return data.analysis;
            } else {
                throw new Error(data.error || 'Commission analysis fetch failed');
            }
        } catch (error) {
            console.error('Commission analysis fetch error:', error);
            return this.getMockCommissionAnalysis();
        }
    }

    updateMetrics(performanceData) {
        const overview = performanceData.overview || {};
        
        // Total tests
        const totalTestsEl = document.getElementById('totalTests');
        if (totalTestsEl) {
            totalTestsEl.textContent = this.currentTimeRange * 10 || '0';
        }

        // Average success rate
        const avgSuccessRateEl = document.getElementById('avgSuccessRate');
        if (avgSuccessRateEl) {
            avgSuccessRateEl.textContent = `${(overview.avg_success_rate || 0).toFixed(1)}%`;
        }

        // Total profit
        const totalProfitEl = document.getElementById('totalProfit');
        if (totalProfitEl) {
            totalProfitEl.textContent = `${(overview.total_profit || 0).toFixed(1)} USDT`;
        }

        // Average execution time
        const avgExecutionTimeEl = document.getElementById('avgExecutionTime');
        if (avgExecutionTimeEl) {
            avgExecutionTimeEl.textContent = `${(overview.avg_execution_time || 0).toFixed(1)}s`;
        }

        // Update change indicators (mock data)
        this.updateChangeIndicators();
    }

    updateChangeIndicators() {
        const changes = [
            { id: 'testChange', value: '+5.2%' },
            { id: 'successChange', value: '+2.1%' },
            { id: 'profitChange', value: '+12.3%' },
            { id: 'timeChange', value: '-8.7%' }
        ];

        changes.forEach(change => {
            const el = document.getElementById(change.id);
            if (el) {
                el.textContent = change.value;
                el.className = 'metric-change ' + (change.value.startsWith('+') ? 'positive' : 'negative');
            }
        });
    }

    createCharts(performanceData) {
        // Performance trend chart
        this.createPerformanceTrendChart(performanceData);
        
        // Network performance chart
        this.createNetworkPerformanceChart(performanceData);
        
        // Success distribution chart
        this.createSuccessDistributionChart(performanceData);
        
        // Commission analysis chart
        this.createCommissionAnalysisChart(performanceData);
    }

    createPerformanceTrendChart(data) {
        const ctx = document.getElementById('performanceTrendChart');
        if (!ctx) return;

        // Destroy existing chart
        if (this.charts.performanceTrend) {
            this.charts.performanceTrend.destroy();
        }

        // Mock trend data
        const labels = this.generateTimeLabels(24);
        const successRates = labels.map(() => 70 + Math.random() * 20);
        const profits = labels.map(() => 0.5 + Math.random() * 1.5);

        this.charts.performanceTrend = new Chart(ctx, {
            type: 'line',
            data: {
                labels: labels,
                datasets: [
                    {
                        label: 'Başarı Oranı (%)',
                        data: successRates,
                        borderColor: '#667eea',
                        backgroundColor: '#667eea20',
                        borderWidth: 2,
                        fill: true,
                        tension: 0.4,
                        yAxisID: 'y'
                    },
                    {
                        label: 'Ortalama Kar (USDT)',
                        data: profits,
                        borderColor: '#28a745',
                        backgroundColor: '#28a74520',
                        borderWidth: 2,
                        fill: false,
                        tension: 0.4,
                        yAxisID: 'y1'
                    }
                ]
            },
            options: {
                responsive: true,
                interaction: {
                    mode: 'index',
                    intersect: false,
                },
                scales: {
                    y: {
                        type: 'linear',
                        display: true,
                        position: 'left',
                        title: {
                            display: true,
                            text: 'Başarı Oranı (%)'
                        }
                    },
                    y1: {
                        type: 'linear',
                        display: true,
                        position: 'right',
                        title: {
                            display: true,
                            text: 'Kar (USDT)'
                        },
                        grid: {
                            drawOnChartArea: false,
                        },
                    }
                },
                plugins: {
                    title: {
                        display: true,
                        text: 'Performance Trend (Son 24 Saat)',
                        font: {
                            size: 14,
                            weight: 'bold'
                        }
                    }
                }
            }
        });
    }

    createNetworkPerformanceChart(data) {
        const ctx = document.getElementById('networkPerformanceChart');
        if (!ctx) return;

        if (this.charts.networkPerformance) {
            this.charts.networkPerformance.destroy();
        }

        const networkData = data.network_analysis?.networks || {
            'SOL': { avg_profit: 1.2, avg_time: 25, success_rate: 85 },
            'TRC20': { avg_profit: 0.8, avg_time: 65, success_rate: 60 },
            'BEP20': { avg_profit: 1.0, avg_time: 45, success_rate: 75 },
            'ERC20': { avg_profit: 0.6, avg_time: 180, success_rate: 45 },
            'MATIC': { avg_profit: 0.9, avg_time: 35, success_rate: 70 }
        };

        const networks = Object.keys(networkData);
        const profits = networks.map(network => networkData[network].avg_profit);
        const colors = networks.map(network => this.getNetworkColor(network));

        this.charts.networkPerformance = new Chart(ctx, {
            type: 'bar',
            data: {
                labels: networks,
                datasets: [{
                    label: 'Ortalama Kar (USDT)',
                    data: profits,
                    backgroundColor: colors,
                    borderColor: colors,
                    borderWidth: 1
                }]
            },
            options: {
                responsive: true,
                plugins: {
                    title: {
                        display: true,
                        text: 'Network Performance Comparison',
                        font: {
                            size: 14,
                            weight: 'bold'
                        }
                    },
                    tooltip: {
                        callbacks: {
                            afterLabel: function(context) {
                                const network = context.label;
                                const data = networkData[network];
                                return [
                                    `Ortalama Süre: ${data.avg_time}s`,
                                    `Başarı Oranı: ${data.success_rate}%`
                                ];
                            }
                        }
                    }
                },
                scales: {
                    y: {
                        beginAtZero: true,
                        title: {
                            display: true,
                            text: 'Ortalama Kar (USDT)'
                        }
                    }
                }
            }
        });
    }

    createSuccessDistributionChart(data) {
        const ctx = document.getElementById('successDistributionChart');
        if (!ctx) return;

        if (this.charts.successDistribution) {
            this.charts.successDistribution.destroy();
        }

        // Mock distribution data
        const ranges = ['0-20%', '20-40%', '40-60%', '60-80%', '80-100%'];
        const counts = [2, 5, 8, 15, 10];

        this.charts.successDistribution = new Chart(ctx, {
            type: 'doughnut',
            data: {
                labels: ranges,
                datasets: [{
                    data: counts,
                    backgroundColor: [
                        '#dc3545',
                        '#fd7e14',
                        '#ffc107',
                        '#28a745',
                        '#20c997'
                    ],
                    borderWidth: 2
                }]
            },
            options: {
                responsive: true,
                plugins: {
                    title: {
                        display: true,
                        text: 'Başarı Oranı Dağılımı',
                        font: {
                            size: 14,
                            weight: 'bold'
                        }
                    },
                    legend: {
                        position: 'bottom'
                    }
                }
            }
        });
    }

    createCommissionAnalysisChart(data) {
        const ctx = document.getElementById('commissionAnalysisChart');
        if (!ctx) return;

        if (this.charts.commissionAnalysis) {
            this.charts.commissionAnalysis.destroy();
        }

        // Mock commission data
        const exchanges = ['Binance', 'KuCoin', 'OKX'];
        const makerRates = [0.001, 0.001, 0.0008];
        const takerRates = [0.001, 0.001, 0.001];

        this.charts.commissionAnalysis = new Chart(ctx, {
            type: 'bar',
            data: {
                labels: exchanges,
                datasets: [
                    {
                        label: 'Maker Komisyon (%)',
                        data: makerRates.map(r => r * 100),
                        backgroundColor: '#28a74580',
                        borderColor: '#28a745',
                        borderWidth: 1
                    },
                    {
                        label: 'Taker Komisyon (%)',
                        data: takerRates.map(r => r * 100),
                        backgroundColor: '#dc354580',
                        borderColor: '#dc3545',
                        borderWidth: 1
                    }
                ]
            },
            options: {
                responsive: true,
                plugins: {
                    title: {
                        display: true,
                        text: 'Exchange Commission Comparison',
                        font: {
                            size: 14,
                            weight: 'bold'
                        }
                    }
                },
                scales: {
                    y: {
                        beginAtZero: true,
                        title: {
                            display: true,
                            text: 'Komisyon Oranı (%)'
                        }
                    }
                }
            }
        });
    }

    switchChartView(container, chartType) {
        // Update button states
        container.querySelectorAll('.chart-btn').forEach(btn => {
            btn.classList.remove('active');
        });
        
        const activeBtn = container.querySelector(`[data-chart="${chartType}"]`);
        if (activeBtn) {
            activeBtn.classList.add('active');
        }

        // Switch chart data (mock implementation)
        console.log(`Switching to ${chartType} view`);
        // In a real implementation, you would update the chart data here
    }

    updateScheduleStatus(status) {
        const schedules = status.schedules || {};
        
        ['hourly', 'daily', 'weekly'].forEach(type => {
            const enabled = schedules[type]?.enabled || false;
            const samples = schedules[type]?.samples || 10;
            const lastResult = status.last_results?.[type];
            
            // Update checkbox
            const checkbox = document.getElementById(`${type}Enabled`);
            if (checkbox) {
                checkbox.checked = enabled;
            }
            
            // Update samples input
            const samplesInput = document.getElementById(`${type}Samples`);
            if (samplesInput) {
                samplesInput.value = samples;
            }
            
            // Update last run
            const lastRunEl = document.getElementById(`${type}LastRun`);
            if (lastRunEl && lastResult?.timestamp) {
                const date = new Date(lastResult.timestamp);
                lastRunEl.textContent = date.toLocaleString();
            }
            
            // Update result
            const resultEl = document.getElementById(`${type}Result`);
            if (resultEl && lastResult?.success_rate !== undefined) {
                resultEl.textContent = `${lastResult.success_rate.toFixed(1)}%`;
                resultEl.className = `result-badge ${lastResult.success_rate > 70 ? 'success' : 'warning'}`;
            }
        });
    }

    updateCommissionInfo(analysis) {
        // Update commission recommendations
        console.log('Commission analysis:', analysis);
    }

    async loadRecentResults() {
        try {
            // Mock recent results data
            const mockResults = this.generateMockRecentResults();
            this.displayRecentResults(mockResults);
        } catch (error) {
            console.error('Recent results loading error:', error);
        }
    }

    generateMockRecentResults() {
        const results = [];
        const now = new Date();
        
        for (let i = 0; i < 20; i++) {
            const timestamp = new Date(now - i * 60 * 60 * 1000); // Every hour
            const types = ['hourly', 'daily', 'weekly', 'manual'];
            const type = types[Math.floor(Math.random() * types.length)];
            
            results.push({
                timestamp: timestamp.toISOString(),
                type: type,
                test_count: Math.floor(Math.random() * 50) + 10,
                success_rate: 60 + Math.random() * 30,
                total_profit: Math.random() * 100,
                duration: Math.random() * 60 + 30,
                status: Math.random() > 0.1 ? 'success' : 'error'
            });
        }
        
        return results;
    }

    displayRecentResults(results) {
        const tbody = document.getElementById('recentResultsBody');
        if (!tbody) return;
        
        tbody.innerHTML = '';
        
        results.forEach(result => {
            const row = document.createElement('tr');
            const date = new Date(result.timestamp);
            
            row.innerHTML = `
                <td>${date.toLocaleString()}</td>
                <td><span class="type-badge ${result.type}">${result.type}</span></td>
                <td>${result.test_count}</td>
                <td>${result.success_rate.toFixed(1)}%</td>
                <td>${result.total_profit.toFixed(2)} USDT</td>
                <td>${result.duration.toFixed(1)}s</td>
                <td><span class="status-badge ${result.status}">${result.status}</span></td>
            `;
            
            tbody.appendChild(row);
        });
    }

    filterResults(filter) {
        const rows = document.querySelectorAll('#recentResultsBody tr');
        
        rows.forEach(row => {
            const typeBadge = row.querySelector('.type-badge');
            if (!typeBadge) return;
            
            const type = typeBadge.textContent;
            const shouldShow = filter === 'all' || filter === type;
            
            row.style.display = shouldShow ? '' : 'none';
        });
    }

    async runManualTest() {
        try {
            const samples = 20; // Default samples
            
            const response = await fetch('/api/automation/manual-test', {
                method: 'POST',
                headers: {
                    'Content-Type': 'application/json'
                },
                body: JSON.stringify({ samples })
            });
            
            const data = await response.json();
            
            if (data.success) {
                this.showNotification(data.message, 'success');
                // Refresh data after a short delay
                setTimeout(() => this.refreshData(), 2000);
            } else {
                this.showNotification(data.error, 'error');
            }
            
        } catch (error) {
            console.error('Manual test error:', error);
            this.showNotification('Manuel test hatası: ' + error.message, 'error');
        }
    }

    updateSchedule(type) {
        const enabled = document.getElementById(`${type}Enabled`).checked;
        const samples = parseInt(document.getElementById(`${type}Samples`).value);
        
        const scheduleConfig = {
            [type]: {
                enabled: enabled,
                samples: samples
            }
        };
        
        // Update schedule via API
        fetch('/api/automation/update-schedule', {
            method: 'POST',
            headers: {
                'Content-Type': 'application/json'
            },
            body: JSON.stringify({ schedule: scheduleConfig })
        }).then(response => response.json())
        .then(data => {
            if (data.success) {
                this.showNotification('Zamanlama güncellendi', 'success');
            } else {
                this.showNotification(data.error, 'error');
            }
        }).catch(error => {
            console.error('Schedule update error:', error);
            this.showNotification('Zamanlama güncelleme hatası', 'error');
        });
    }

    refreshData() {
        this.loadInitialData();
    }

    startAutoRefresh() {
        // Refresh every 5 minutes
        this.refreshInterval = setInterval(() => {
            this.refreshData();
        }, 5 * 60 * 1000);
    }

    stopAutoRefresh() {
        if (this.refreshInterval) {
            clearInterval(this.refreshInterval);
            this.refreshInterval = null;
        }
    }

    showLoadingState() {
        // Show loading indicators
        document.querySelectorAll('.metric-value').forEach(el => {
            el.style.opacity = '0.5';
        });
    }

    hideLoadingState() {
        // Hide loading indicators
        document.querySelectorAll('.metric-value').forEach(el => {
            el.style.opacity = '1';
        });
    }

    showNotification(message, type = 'info') {
        // Create notification element
        const notification = document.createElement('div');
        notification.className = `notification ${type}`;
        notification.textContent = message;
        
        // Add to container
        let container = document.getElementById('notifications-container');
        if (!container) {
            container = document.createElement('div');
            container.id = 'notifications-container';
            document.body.appendChild(container);
        }
        
        container.appendChild(notification);
        
        // Auto remove after 5 seconds
        setTimeout(() => {
            if (notification.parentNode) {
                notification.parentNode.removeChild(notification);
            }
        }, 5000);
    }

    showError(message) {
        this.showNotification(message, 'error');
    }

    generateTimeLabels(hours) {
        const labels = [];
        const now = new Date();
        
        for (let i = hours - 1; i >= 0; i--) {
            const time = new Date(now - i * 60 * 60 * 1000);
            labels.push(time.toLocaleTimeString('tr-TR', { 
                hour: '2-digit', 
                minute: '2-digit' 
            }));
        }
        
        return labels;
    }

    getNetworkColor(network) {
        const colors = {
            'SOL': '#14f195',
            'TRC20': '#ff060a',
            'BEP20': '#f0b90b',
            'ERC20': '#627eea',
            'MATIC': '#8247e5',
            'AVAX': '#e84142',
            'ARBITRUM': '#28a0f0',
            'OPTIMISM': '#ff0420',
            'BASE': '#0052ff',
            'BTC': '#f7931a'
        };
        
        return colors[network] || '#6c757d';
    }

    getMockPerformanceData() {
        return {
            overview: {
                avg_success_rate: 75.2,
                total_profit: 542.8,
                avg_execution_time: 48.5
            },
            trends: {
                success_trend: 'improving',
                profit_trend: 'improving'
            },
            network_analysis: {
                networks: {
                    'SOL': { avg_profit: 1.2, avg_time: 25, success_rate: 85 },
                    'TRC20': { avg_profit: 0.8, avg_time: 65, success_rate: 60 },
                    'BEP20': { avg_profit: 1.0, avg_time: 45, success_rate: 75 }
                }
            }
        };
    }

    getMockAutomationStatus() {
        return {
            is_running: true,
            schedules: {
                hourly: { enabled: true, samples: 10 },
                daily: { enabled: true, samples: 50 },
                weekly: { enabled: false, samples: 100 }
            },
            last_results: {
                hourly: { timestamp: new Date().toISOString(), success_rate: 78.5 },
                daily: { timestamp: new Date(Date.now() - 86400000).toISOString(), success_rate: 82.1 }
            }
        };
    }

    getMockCommissionAnalysis() {
        return {
            volume: 350,
            optimal_strategy: {
                best_exchange: 'okx',
                best_order_type: 'maker',
                savings_vs_worst: { savings_usdt: 12.5 }
            }
        };
    }
}

// Initialize when DOM is loaded
document.addEventListener('DOMContentLoaded', () => {
    window.performanceDashboard = new PerformanceDashboard();
});

// Cleanup on page unload
window.addEventListener('beforeunload', () => {
    if (window.performanceDashboard) {
        window.performanceDashboard.stopAutoRefresh();
    }
});
