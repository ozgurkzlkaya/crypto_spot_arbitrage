/**
 * Baloncuk Animasyon Sistemi
 * Arka planda sürekli yükselen baloncuklar
 */

class BubbleSystem {
    constructor(containerId, options = {}) {
        this.container = document.getElementById(containerId);
        if (!this.container) {
            console.error('Bubble container bulunamadı!');
            return;
        }
        
        // Ayarlar
        this.options = {
            maxBubbles: options.maxBubbles || 35, // Daha fazla baloncuk
            spawnInterval: options.spawnInterval || 1000, // Daha hızlı oluşturma
            minSize: options.minSize || 30,
            maxSize: options.maxSize || 100,
            minDuration: options.minDuration || 8, // saniye
            maxDuration: options.maxDuration || 15,
            colors: options.colors || ['color-1', 'color-2', 'color-3', 'color-4', 'color-5']
        };
        
        this.bubbles = [];
        this.isRunning = false;
        this.spawnTimer = null;
    }
    
    /**
     * Sistem başlat
     */
    start() {
        if (this.isRunning) return;
        
        this.isRunning = true;
        console.log('[Bubbles] Sistem başlatıldı');
        
        // İlk baloncukları oluştur
        for (let i = 0; i < this.options.maxBubbles / 2; i++) {
            setTimeout(() => this.createBubble(), i * 500);
        }
        
        // Sürekli yeni baloncuk oluştur
        this.spawnTimer = setInterval(() => {
            if (this.bubbles.length < this.options.maxBubbles) {
                this.createBubble();
            }
        }, this.options.spawnInterval);
    }
    
    /**
     * Sistem durdur
     */
    stop() {
        if (!this.isRunning) return;
        
        this.isRunning = false;
        console.log('[Bubbles] Sistem durduruldu');
        
        if (this.spawnTimer) {
            clearInterval(this.spawnTimer);
            this.spawnTimer = null;
        }
        
        // Tüm baloncukları temizle
        this.bubbles.forEach(bubble => {
            if (bubble.element && bubble.element.parentNode) {
                bubble.element.remove();
            }
        });
        this.bubbles = [];
    }
    
    /**
     * Yeni baloncuk oluştur
     */
    createBubble() {
        const bubble = document.createElement('div');
        bubble.className = 'bubble';
        
        // Rastgele boyut
        const sizeClass = this.getRandomSize();
        bubble.classList.add(sizeClass);
        
        // Rastgele renk
        const colorClass = this.options.colors[Math.floor(Math.random() * this.options.colors.length)];
        bubble.classList.add(colorClass);
        
        // Rastgele pozisyon (yatay)
        const leftPos = Math.random() * 100;
        bubble.style.left = `${leftPos}%`;
        
        // Rastgele animasyon süresi
        const duration = this.options.minDuration + Math.random() * (this.options.maxDuration - this.options.minDuration);
        bubble.style.animationDuration = `${duration}s`;
        
        // Rastgele sapma (drift)
        const drift = (Math.random() - 0.5) * 200; // -100px ile +100px arası
        bubble.style.setProperty('--drift', `${drift}px`);
        
        // Rastgele sallanma
        const swayAmount = (Math.random() - 0.5) * 100;
        bubble.style.setProperty('--sway-amount', `${swayAmount}px`);
        
        // Container'a ekle
        this.container.appendChild(bubble);
        
        // Bubble objesini kaydet
        const bubbleObj = {
            element: bubble,
            createdAt: Date.now(),
            duration: duration * 1000
        };
        this.bubbles.push(bubbleObj);
        
        // Animasyon bittiğinde temizle
        setTimeout(() => {
            this.removeBubble(bubbleObj);
        }, duration * 1000);
        
        // İsteğe bağlı: Tıklanabilir yap
        bubble.addEventListener('click', () => {
            this.popBubble(bubbleObj);
        });
    }
    
    /**
     * Baloncuğu kaldır
     */
    removeBubble(bubbleObj) {
        const index = this.bubbles.indexOf(bubbleObj);
        if (index > -1) {
            this.bubbles.splice(index, 1);
        }
        
        if (bubbleObj.element && bubbleObj.element.parentNode) {
            bubbleObj.element.remove();
        }
    }
    
    /**
     * Baloncuğu patlat
     */
    popBubble(bubbleObj) {
        if (!bubbleObj.element) return;
        
        // Patlama animasyonu ekle
        bubbleObj.element.classList.add('popping');
        
        // Ses efekti (opsiyonel)
        // this.playPopSound();
        
        // Animasyon bitince kaldır
        setTimeout(() => {
            this.removeBubble(bubbleObj);
        }, 300);
    }
    
    /**
     * Rastgele boyut seç
     */
    getRandomSize() {
        const rand = Math.random();
        if (rand < 0.4) return 'small';
        if (rand < 0.7) return 'medium';
        if (rand < 0.9) return 'large';
        return 'xlarge';
    }
    
    /**
     * Patlama sesi çal (opsiyonel)
     */
    playPopSound() {
        // Web Audio API ile ses efekti eklenebilir
        const audioContext = new (window.AudioContext || window.webkitAudioContext)();
        const oscillator = audioContext.createOscillator();
        const gainNode = audioContext.createGain();
        
        oscillator.connect(gainNode);
        gainNode.connect(audioContext.destination);
        
        oscillator.frequency.value = 800;
        oscillator.type = 'sine';
        
        gainNode.gain.setValueAtTime(0.3, audioContext.currentTime);
        gainNode.gain.exponentialRampToValueAtTime(0.01, audioContext.currentTime + 0.1);
        
        oscillator.start(audioContext.currentTime);
        oscillator.stop(audioContext.currentTime + 0.1);
    }
    
    /**
     * Baloncuk sayısını al
     */
    getBubbleCount() {
        return this.bubbles.length;
    }
    
    /**
     * Tüm baloncukları patlat
     */
    popAll() {
        const bubblesToPop = [...this.bubbles];
        bubblesToPop.forEach((bubble, index) => {
            setTimeout(() => {
                this.popBubble(bubble);
            }, index * 50); // Sırayla patlat
        });
    }
}

// Global bubble system instance
let bubbleSystem = null;

// Sayfa yüklendiğinde başlat
document.addEventListener('DOMContentLoaded', () => {
    bubbleSystem = new BubbleSystem('bubblesContainer', {
        maxBubbles: 25,
        spawnInterval: 1500,
        minSize: 40,
        maxSize: 120,
        minDuration: 12,
        maxDuration: 25
    });
    
    bubbleSystem.start();
    
    console.log('[Bubbles] Animasyon sistemi hazır');
});

// Export (module kullanımı için)
if (typeof module !== 'undefined' && module.exports) {
    module.exports = BubbleSystem;
}

