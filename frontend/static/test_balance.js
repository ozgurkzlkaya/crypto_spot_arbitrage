// Frontend Balance Element Testi
console.log(' Frontend Element Test Başlıyor...');

// API'den balance çek
fetch('/api/balance')
  .then(response => response.json())
  .then(data => {
    console.log(' API Yanıtı:', data);
    
    // Element ID'lerini kontrol et
    const exchanges = ['binance', 'kucoin'];
    exchanges.forEach(exchange => {
      const elementId = exchange + 'USDT';
      const element = document.getElementById(elementId);
      
      if (element) {
        console.log(' Element bulundu: ' + elementId);
        const balance = data.balances[exchange].USDT || 0;
        element.textContent = '$' + balance.toFixed(2);
        console.log(' ' + exchange + ' balance güncellendi: $' + balance.toFixed(2));
      } else {
        console.error(' Element bulunamadı: ' + elementId);
      }
    });
  })
  .catch(error => {
    console.error(' API Hatası:', error);
  });
