/**
 * Advanced Charts System
 * ======================
 * 
 * Comprehensive arbitrage analytics için gelişmiş grafik sistemi
 * Chart.js tabanlı, responsive ve interaktif grafikler
 */

class AdvancedCharts {
    constructor() {
        this.charts = {};
        this.chartColors = {
            primary: '#667eea',
            success: '#28a745',
            danger: '#dc3545',
            warning: '#ffc107',
            info: '#17a2b8',
            secondary: '#6c757d',
            light: '#f8f9fa',
            dark: '#343a40'
        };
        
        this.networkColors = {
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
        
        this.init();
    }

    init() {
        // Chart.js konfigürasyonu
        Chart.defaults.font.family = "'Inter', sans-serif";
        Chart.defaults.font.size = 12;
        Chart.defaults.color = '#6c757d';
        Chart.defaults.plugins.legend.display = true;
        Chart.defaults.plugins.legend.position = 'top';
        Chart.defaults.responsive = true;
        Chart.defaults.maintainAspectRatio = false;
    }

    /**
     * Network Performance Comparison Chart
     */
    createNetworkPerformanceChart(data, containerId) {
        const ctx = document.getElementById(containerId);
        if (!ctx) return;

        const networks = Object.keys(data);
        const avgProfits = networks.map(network => data[network].avg_profit);
        const avgTimes = networks.map(network => data[network].avg_time);
        const successRates = networks.map(network => data[network].success_rate);

        const chart = new Chart(ctx, {
            type: 'bar',
            data: {
                labels: networks,
                datasets: [
                    {
                        label: 'Ortalama Kar (USDT)',
                        data: avgProfits,
                        backgroundColor: networks.map(network => this.networkColors[network] || this.chartColors.primary),
                        borderColor: networks.map(network => this.networkColors[network] || this.chartColors.primary),
                        borderWidth: 1,
                        yAxisID: 'y'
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
                            text: 'Ortalama Kar (USDT)'
                        }
                    }
                },
                plugins: {
                    title: {
                        display: true,
                        text: 'Network Performans Karşılaştırması',
                        font: {
                            size: 16,
                            weight: 'bold'
                        }
                    },
                    tooltip: {
                        callbacks: {
                            afterLabel: function(context) {
                                const network = context.label;
                                const networkData = data[network];
                                return [
                                    `Ortalama Süre: ${networkData.avg_time.toFixed(1)} sn`,
                                    `Başarı Oranı: ${networkData.success_rate.toFixed(1)}%`,
                                    `İşlem Sayısı: ${networkData.count}`
                                ];
                            }
                        }
                    }
                }
            }
        });

        this.charts[containerId] = chart;
        return chart;
    }

    /**
     * Transfer Time Distribution Chart
     */
    createTransferTimeChart(data, containerId) {
        const ctx = document.getElementById(containerId);
        if (!ctx) return;

        const networks = Object.keys(data);
        const avgTimes = networks.map(network => data[network].avg_time);
        const colors = networks.map(network => this.networkColors[network] || this.chartColors.primary);

        const chart = new Chart(ctx, {
            type: 'doughnut',
            data: {
                labels: networks,
                datasets: [{
                    data: avgTimes,
                    backgroundColor: colors,
                    borderColor: colors.map(color => color + '80'),
                    borderWidth: 2
                }]
            },
            options: {
                responsive: true,
                plugins: {
                    title: {
                        display: true,
                        text: 'Transfer Süre Dağılımı',
                        font: {
                            size: 16,
                            weight: 'bold'
                        }
                    },
                    legend: {
                        position: 'bottom'
                    },
                    tooltip: {
                        callbacks: {
                            label: function(context) {
                                return `${context.label}: ${context.parsed.toFixed(1)} sn`;
                            }
                        }
                    }
                }
            }
        });

        this.charts[containerId] = chart;
        return chart;
    }

    /**
     * Profit Distribution Histogram
     */
    createProfitHistogram(data, containerId) {
        const ctx = document.getElementById(containerId);
        if (!ctx) return;

        // Profit değerlerini grupla
        const bins = this.createProfitBins(data);
        const binLabels = bins.map(bin => `${bin.min.toFixed(2)} - ${bin.max.toFixed(2)}`);
        const binCounts = bins.map(bin => bin.count);

        const chart = new Chart(ctx, {
            type: 'bar',
            data: {
                labels: binLabels,
                datasets: [{
                    label: 'İşlem Sayısı',
                    data: binCounts,
                    backgroundColor: binCounts.map(count => {
                        if (count === 0) return this.chartColors.light;
                        if (count < 3) return this.chartColors.warning + '80';
                        if (count < 5) return this.chartColors.info + '80';
                        return this.chartColors.success + '80';
                    }),
                    borderColor: binCounts.map(count => {
                        if (count === 0) return this.chartColors.secondary;
                        if (count < 3) return this.chartColors.warning;
                        if (count < 5) return this.chartColors.info;
                        return this.chartColors.success;
                    }),
                    borderWidth: 1
                }]
            },
            options: {
                responsive: true,
                plugins: {
                    title: {
                        display: true,
                        text: 'Kar Dağılımı (USDT)',
                        font: {
                            size: 16,
                            weight: 'bold'
                        }
                    },
                    legend: {
                        display: false
                    }
                },
                scales: {
                    y: {
                        beginAtZero: true,
                        title: {
                            display: true,
                            text: 'İşlem Sayısı'
                        }
                    },
                    x: {
                        title: {
                            display: true,
                            text: 'Kar Aralığı (USDT)'
                        }
                    }
                }
            }
        });

        this.charts[containerId] = chart;
        return chart;
    }

    /**
     * ROI Trend Line Chart
     */
    createROITrendChart(data, containerId) {
        const ctx = document.getElementById(containerId);
        if (!ctx) return;

        const timestamps = data.map(item => new Date(item.timestamp));
        const roiValues = data.map(item => item.roi_adj_);
        const profitValues = data.map(item => item.adjusted_profit);

        const chart = new Chart(ctx, {
            type: 'line',
            data: {
                labels: timestamps,
                datasets: [
                    {
                        label: 'ROI (%)',
                        data: roiValues,
                        borderColor: this.chartColors.primary,
                        backgroundColor: this.chartColors.primary + '20',
                        borderWidth: 2,
                        fill: true,
                        tension: 0.4,
                        yAxisID: 'y'
                    },
                    {
                        label: 'Kar (USDT)',
                        data: profitValues,
                        borderColor: this.chartColors.success,
                        backgroundColor: this.chartColors.success + '20',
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
                    x: {
                        type: 'time',
                        time: {
                            displayFormats: {
                                minute: 'HH:mm'
                            }
                        },
                        title: {
                            display: true,
                            text: 'Zaman'
                        }
                    },
                    y: {
                        type: 'linear',
                        display: true,
                        position: 'left',
                        title: {
                            display: true,
                            text: 'ROI (%)'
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
                        text: 'ROI Trend Analizi',
                        font: {
                            size: 16,
                            weight: 'bold'
                        }
                    },
                    tooltip: {
                        callbacks: {
                            afterLabel: function(context) {
                                if (context.datasetIndex === 0) {
                                    return `ROI: ${context.parsed.y.toFixed(3)}%`;
                                } else {
                                    return `Kar: ${context.parsed.y.toFixed(3)} USDT`;
                                }
                            }
                        }
                    }
                }
            }
        });

        this.charts[containerId] = chart;
        return chart;
    }

    /**
     * Commission Analysis Chart
     */
    createCommissionChart(commissionData, containerId) {
        const ctx = document.getElementById(containerId);
        if (!ctx) return;

        const exchanges = commissionData.map(item => item.exchange);
        const makerRates = commissionData.map(item => item.maker.final_rate * 100);
        const takerRates = commissionData.map(item => item.taker.final_rate * 100);

        const chart = new Chart(ctx, {
            type: 'bar',
            data: {
                labels: exchanges,
                datasets: [
                    {
                        label: 'Maker Komisyon (%)',
                        data: makerRates,
                        backgroundColor: this.chartColors.success + '80',
                        borderColor: this.chartColors.success,
                        borderWidth: 1
                    },
                    {
                        label: 'Taker Komisyon (%)',
                        data: takerRates,
                        backgroundColor: this.chartColors.danger + '80',
                        borderColor: this.chartColors.danger,
                        borderWidth: 1
                    }
                ]
            },
            options: {
                responsive: true,
                plugins: {
                    title: {
                        display: true,
                        text: 'Exchange Komisyon Karşılaştırması',
                        font: {
                            size: 16,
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

        this.charts[containerId] = chart;
        return chart;
    }

    /**
     * Performance Gauge Chart
     */
    createPerformanceGauge(value, maxValue, containerId, title) {
        const ctx = document.getElementById(containerId);
        if (!ctx) return;

        const percentage = (value / maxValue) * 100;
        let color = this.chartColors.success;
        
        if (percentage < 30) color = this.chartColors.danger;
        else if (percentage < 60) color = this.chartColors.warning;
        else if (percentage < 80) color = this.chartColors.info;

        const chart = new Chart(ctx, {
            type: 'doughnut',
            data: {
                datasets: [{
                    data: [percentage, 100 - percentage],
                    backgroundColor: [color, this.chartColors.light],
                    borderWidth: 0,
                    cutout: '75%'
                }]
            },
            options: {
                responsive: true,
                plugins: {
                    title: {
                        display: true,
                        text: title,
                        font: {
                            size: 16,
                            weight: 'bold'
                        }
                    },
                    legend: {
                        display: false
                    },
                    tooltip: {
                        enabled: false
                    }
                }
            }
        });

        // Center text
        const centerText = document.createElement('div');
        centerText.style.position = 'absolute';
        centerText.style.top = '50%';
        centerText.style.left = '50%';
        centerText.style.transform = 'translate(-50%, -50%)';
        centerText.style.fontSize = '24px';
        centerText.style.fontWeight = 'bold';
        centerText.style.color = color;
        centerText.textContent = value.toFixed(1);
        
        ctx.parentNode.style.position = 'relative';
        ctx.parentNode.appendChild(centerText);

        this.charts[containerId] = chart;
        return chart;
    }

    /**
     * Helper: Create profit bins for histogram
     */
    createProfitBins(data, binCount = 10) {
        const profits = data.map(item => item.adjusted_profit);
        const minProfit = Math.min(...profits);
        const maxProfit = Math.max(...profits);
        const binWidth = (maxProfit - minProfit) / binCount;
        
        const bins = [];
        for (let i = 0; i < binCount; i++) {
            const binMin = minProfit + (i * binWidth);
            const binMax = minProfit + ((i + 1) * binWidth);
            const count = profits.filter(profit => profit >= binMin && profit < binMax).length;
            
            bins.push({
                min: binMin,
                max: binMax,
                count: count
            });
        }
        
        return bins;
    }

    /**
     * Update existing chart
     */
    updateChart(chartId, newData) {
        if (this.charts[chartId]) {
            // Chart güncelleme mantığı buraya gelecek
            this.charts[chartId].update();
        }
    }

    /**
     * Destroy chart
     */
    destroyChart(chartId) {
        if (this.charts[chartId]) {
            this.charts[chartId].destroy();
            delete this.charts[chartId];
        }
    }

    /**
     * Destroy all charts
     */
    destroyAllCharts() {
        Object.keys(this.charts).forEach(chartId => {
            this.destroyChart(chartId);
        });
    }

    /**
     * Export chart as image
     */
    exportChart(chartId, filename = 'chart.png') {
        if (this.charts[chartId]) {
            const url = this.charts[chartId].toBase64Image();
            const link = document.createElement('a');
            link.download = filename;
            link.href = url;
            link.click();
        }
    }
}

// Global instance
window.advancedCharts = new AdvancedCharts();
