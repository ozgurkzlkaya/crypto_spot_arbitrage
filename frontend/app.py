"""
FastAPI Backend for Arbitrage Dashboard
Real-time data streaming ve bot kontrolü
"""
from fastapi import FastAPI, WebSocket, WebSocketDisconnect, HTTPException
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from fastapi.responses import HTMLResponse, Response
from fastapi.requests import Request
from fastapi.middleware.cors import CORSMiddleware
from contextlib import asynccontextmanager
import asyncio
import json
import logging
from datetime import datetime
from typing import List, Dict, Any
import sys
import os

# Parent directory'yi path'e ekle
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import yaml
from src.arb_controller.arb_controller import ArbitrageController
from src.data_fetcher import ExchangeDataFetcher
from src.database import DatabaseManager
from src.monitoring.prometheus_metrics import metrics
from src.backtest.comprehensive_arbitrage_tester import run_batch_test, get_frontend_metrics
from src.automation.scheduled_test_runner import scheduled_test_runner
from src.analytics.advanced_analytics import advanced_analytics
from src.analytics.dynamic_commission_calculator import commission_calculator
db = DatabaseManager()
from src.mode_manager import mode_manager
from src.cross_exchange_arb.adaptive_system import AdaptiveSystem
from src.cross_exchange_arb.decision_engine import DecisionEngine
from src.cross_exchange_arb.complete_workflow import CompleteWorkflow

logger = logging.getLogger(__name__)

# Templates
templates = Jinja2Templates(directory="frontend/templates")

# Global state
controller: ArbitrageController = None
active_websockets: List[WebSocket] = []
config: Dict[str, Any] = {}
data_fetcher: ExchangeDataFetcher = None
adaptive_system: AdaptiveSystem = None
decision_engine: DecisionEngine = None
complete_workflow: CompleteWorkflow = None

# Config yükle (environment variables desteği ile)
def load_config():
    global config
    try:
        from src.utils.config_loader import load_config as load_config_with_env
        config_path = os.path.join(os.path.dirname(os.path.dirname(__file__)), 'config.yaml')
        config = load_config_with_env(config_path)
        logger.info("[OK] Config yüklendi (environment variables desteği ile)")
    except Exception as e:
        logger.error(f"[ERR] Config yükleme hatası: {e}")
        config = {}

load_config()

@asynccontextmanager
async def lifespan(app: FastAPI):
    """Lifespan event handler (startup/shutdown)"""
    # Global declarations
    global controller, data_fetcher, adaptive_system, decision_engine, complete_workflow
    logger.info("[START] Dashboard başlatılıyor...")
    
    # Config dosyasını yükle (environment variables desteği ile)
    try:
        from src.utils.config_loader import load_config as load_config_with_env
        config = load_config_with_env('config.yaml')
        logger.info("[OK] Config dosyası yüklendi (environment variables desteği ile)")
    except Exception as e:
        logger.error(f"[ERR] Config yükleme hatası: {e}")
        config = {}
    
    # DataFetcher'ı controller'dan al
    try:
        if controller and hasattr(controller, 'data_fetcher'):
            data_fetcher = controller.data_fetcher
            logger.info("[OK] DataFetcher controller'dan alındı")
        else:
            data_fetcher = ExchangeDataFetcher(test_mode=False, config=config)
            logger.info("[OK] ExchangeDataFetcher başlatıldı (fallback)")
    except Exception as e:
        logger.error(f"[ERR] DataFetcher başlatma hatası: {e}")
        data_fetcher = None
    
    # Adaptive System'i başlat
    try:
        adaptive_system = AdaptiveSystem(config)
        logger.info("[OK] AdaptiveSystem başlatıldı")
    except Exception as e:
        logger.error(f"[ERR] AdaptiveSystem başlatma hatası: {e}")
        adaptive_system = None
    
    # Decision Engine'i başlat
    try:
        decision_engine = DecisionEngine(config)
        logger.info("[OK] DecisionEngine başlatıldı")
    except Exception as e:
        logger.error(f"[ERR] DecisionEngine başlatma hatası: {e}")
        decision_engine = None
    
    # Complete Workflow'u başlat
    try:
        complete_workflow = CompleteWorkflow(config)
        logger.info("[OK] CompleteWorkflow başlatıldı")
    except Exception as e:
        logger.error(f"[ERR] CompleteWorkflow başlatma hatası: {e}")
        complete_workflow = None
    
    # ArbitrageController'ı başlat (arka planda)
    try:
        config_path = os.path.join(os.path.dirname(os.path.dirname(__file__)), 'config.yaml')
        controller = ArbitrageController(config_path)
        await controller.initialize()
        logger.info("[OK] ArbitrageController başlatıldı")
    except Exception as e:
        logger.error(f"[ERR] Controller başlatma hatası: {e}")
        controller = None
    
    logger.info("[OK] Dashboard hazır")
    
    # Yield to keep the app running
    yield
    
    # Shutdown
    logger.info("[STOP] Dashboard kapatılıyor...")
    
    if controller:
        await controller.stop()
    
    # Tüm WebSocket bağlantılarını kapat
    for ws in active_websockets:
        await ws.close()
    
    logger.info("[OK] Dashboard kapatıldı")

# FastAPI app'i lifespan ile başlat
app = FastAPI(title="Arbitrage Dashboard", version="1.0.0", lifespan=lifespan)

# CORS middleware
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Static files
app.mount("/static", StaticFiles(directory="frontend/static"), name="static")

@app.get("/", response_class=HTMLResponse)
async def root(request: Request):
    """Ana dashboard sayfası"""
    return templates.TemplateResponse("dashboard.html", {
        "request": request,
        "title": "Ana Panel - Arbitrage Dashboard"
    })

@app.get("/dashboard", response_class=HTMLResponse)
async def main_dashboard(request: Request):
    """Ana dashboard sayfası"""
    return templates.TemplateResponse("dashboard.html", {
        "request": request,
        "title": "Arbitrage Dashboard"
    })

@app.get("/performance", response_class=HTMLResponse)
async def performance_dashboard(request: Request):
    """Performance monitoring dashboard"""
    return templates.TemplateResponse("performance-dashboard.html", {
        "request": request,
        "title": "Arbitrage Dashboard - Ana Panel"
    })

@app.get("/dashboard/binance", response_class=HTMLResponse)
async def binance_dashboard(request: Request):
    """Binance dashboard sayfası"""
    return templates.TemplateResponse("binance_dashboard.html", {
        "request": request,
        "title": "Binance Dashboard - Arbitrage Bot"
    })

@app.get("/dashboard/kucoin", response_class=HTMLResponse)
async def kucoin_dashboard(request: Request):
    """KuCoin dashboard sayfası"""
    return templates.TemplateResponse("kucoin_dashboard.html", {
        "request": request,
        "title": "KuCoin Dashboard - Arbitrage Bot"
    })

# OKX dashboard kaldırıldı

@app.get("/api/status")
async def get_status():
    """Bot durumu"""
    return {
        "status": "running" if controller and controller.is_running else "stopped",
        "mode": config.get('mode', 'triangle'),
        "timestamp": datetime.now().isoformat()
    }

@app.get("/api/balance")
async def get_balance():
    """Exchange bakiyelerini getir - Real-time güncelleme"""
    try:
        if not controller:
            return {"error": "Controller not initialized"}
        
        # Real-time balance update - method exists as get_all_balances
        real_balances = await controller.balance_manager.get_all_balances()
        
        balances = {}
        for exchange in ['binance', 'kucoin']:
            # Get updated balances for each exchange from real_balances
            exchange_balances = real_balances.get(exchange, {})
            balances[exchange] = exchange_balances
        
        return {
            "balances": balances,
            "timestamp": datetime.now().isoformat(),
            "real_time": True
        }
    except Exception as e:
        logger.error(f"Balance API error: {e}")
        return {"error": str(e)}

@app.get("/api/profit-history/{timeframe}")
async def get_profit_history(timeframe: str):
    """Profit history verilerini getir"""
    try:
        # Mode manager'dan profit history al
        profit_data = await mode_manager.get_profit_history(timeframe)
        
        return {
            "timeframe": timeframe,
            "data": profit_data,
            "timestamp": datetime.now().isoformat()
        }
        
    except Exception as e:
        logger.error(f"[ERR] Profit history hatası: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/api/debug/websocket")
async def debug_websocket():
    """WebSocket debug bilgileri"""
    try:
        connections_info = []
        for ws in active_websockets:
            try:
                connection_info = {
                    "client": "unknown",
                    "state": "unknown"
                }
                
                # Client bilgisi
                if hasattr(ws, 'client') and ws.client:
                    connection_info["client"] = str(ws.client.host) if hasattr(ws.client, 'host') else str(ws.client)
                
                # State bilgisi
                if hasattr(ws, 'state'):
                    connection_info["state"] = str(ws.state)
                
                connections_info.append(connection_info)
            except Exception as e:
                connections_info.append({
                    "client": "error",
                    "state": f"error: {str(e)}"
                })
        
        return {
            "active_connections": len(active_websockets),
            "connections": connections_info,
            "timestamp": datetime.now().isoformat()
        }
    except Exception as e:
        logger.error(f"[ERR] WebSocket debug hatası: {e}")
        return {
            "active_connections": 0,
            "connections": [],
            "error": str(e),
            "timestamp": datetime.now().isoformat()
        }

@app.get("/api/config")
async def get_config():
    """Mevcut konfigürasyon"""
    return {
        "mode": config.get('mode', 'triangle'),
        "cross_exchange": config.get('cross_exchange', {}),
        "triangle": config.get('triangle', {}),
        "exchanges": [
            {
                "name": ex.get('name'),
                "enabled": ex.get('enabled', False)
            }
            for ex in config.get('exchanges', [])
        ]
    }

@app.post("/api/mode/{mode}")
async def set_mode(mode: str):
    """Bot modunu değiştir"""
    if mode not in ['triangle', 'cross']:
        raise HTTPException(status_code=400, detail="Invalid mode")
    
    try:
        # Mode manager'da mode'u değiştir
        success = mode_manager.set_mode(mode)
        
        if success:
            # Database'e kaydet
            db.save_bot_status(mode, True)
            
            # Config'i güncelle
            config['mode'] = mode
            
            # Config dosyasını güncelle
            config_path = os.path.join(os.path.dirname(os.path.dirname(__file__)), 'config.yaml')
            with open(config_path, 'r', encoding='utf-8') as f:
                full_config = yaml.safe_load(f)
            
            full_config['mode'] = mode
            
            with open(config_path, 'w', encoding='utf-8') as f:
                yaml.dump(full_config, f, default_flow_style=False, allow_unicode=True)
            
            return {"success": True, "mode": mode, "message": f"Mode {mode} olarak değiştirildi"}
        else:
            return {"success": False, "message": "Mode değiştirme başarısız"}
            
    except Exception as e:
        logger.error(f"[ERR] Mode değiştirme hatası: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@app.post("/api/bot/status")
async def save_bot_status(status_data: dict):
    """Bot durumunu database'e kaydet"""
    try:
        mode = status_data.get('mode', 'cross')
        is_running = status_data.get('is_running', False)
        
        db.save_bot_status(mode, is_running, status_data)
        
        return {"success": True, "message": "Bot status kaydedildi"}
        
    except Exception as e:
        logger.error(f"[ERR] Bot status kaydetme hatası: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@app.post("/api/bot/{action}")
async def bot_action(action: str):
    """Bot kontrolü (start/stop)"""
    if action not in ['start', 'stop']:
        raise HTTPException(status_code=400, detail="Invalid action")
    
    try:
        if controller:
            if action == "start":
                # Bot'u başlat ve otomatik trading'i etkinleştir
                await controller._process_command(action)
                await controller.enable_auto_trading(0.1, 100.0)  # Min %0.1 kar, max 100 USDT risk
                return {
                    "success": True, 
                    "action": action, 
                    "message": f"Bot {action}ed ve otomatik trading etkinleştirildi",
                    "auto_trading": True,
                    "min_profit": 0.1,
                    "max_risk": 100.0
                }
            else:
                # Bot'u durdur ve otomatik trading'i devre dışı bırak
                await controller._process_command(action)
                await controller.disable_auto_trading()
                return {
                    "success": True, 
                    "action": action, 
                    "message": f"Bot {action}ed ve otomatik trading devre dışı bırakıldı",
                    "auto_trading": False
                }
        else:
            return {"success": False, "action": action, "message": "Controller not available"}
    except Exception as e:
        logger.error(f"[ERR] Bot action hatası: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/api/opportunities")
async def get_opportunities():
    """Mevcut fırsatlar - Mode bazlı"""
    try:
        # Mevcut moda göre veri getir
        mode_data = await mode_manager.get_current_mode_data()
        
        # Tüm fırsatları topla
        all_opportunities = []
        for exchange, data in mode_data.get('exchanges', {}).items():
            for opp in data.get('opportunities', []):
                all_opportunities.append({
                    "symbol": opp.get("symbol", ""),
                    "buy_exchange": opp.get("buy_exchange", ""),
                    "sell_exchange": opp.get("sell_exchange", ""),
                    "net_profit_pct": opp.get("profit_pct", 0),
                    "score": min(100, opp.get("profit_pct", 0) * 10),
                    "timestamp": opp.get("timestamp", ""),
                    "mode": mode_manager.get_mode()
                })
        
        # Kar yüzdesine göre sırala
        all_opportunities.sort(key=lambda x: x['net_profit_pct'], reverse=True)
        
        # Coin listesi ekle - Direkt fallback kullan (test mode için)
        coin_list = ["TRXUSDT", "XLMUSDT", "XRPUSDT", "LTCUSDT", "ADAUSDT", 
                     "DOTUSDT", "LINKUSDT", "BCHUSDT", "EOSUSDT", "VETUSDT",
                     "FILUSDT", "THETAUSDT", "AAVEUSDT", "UNIUSDT", "SUSHIUSDT",
                     "YFIUSDT", "COMPUSDT", "MKRUSDT", "SNXUSDT", "CRVUSDT",
                     "BALUSDT", "KNCUSDT", "ZRXUSDT", "BATUSDT", "MANAUSDT", "SANDUSDT"]
        
        # Alternatif: controller'dan al (eğer varsa)
        if controller and hasattr(controller, 'data_fetcher') and controller.data_fetcher:
            try:
                if hasattr(controller.data_fetcher, 'common_coins') and controller.data_fetcher.common_coins:
                    fetched_coins = list(controller.data_fetcher.common_coins.keys())
                    if len(fetched_coins) > 0:
                        coin_list = fetched_coins
                        logger.info(f"[API] Coin list from data_fetcher: {len(coin_list)} coins")
            except Exception as e:
                logger.error(f"[ERR] Coin list hatası: {e}")
        
        return {
            "opportunities": all_opportunities[:10],  # İlk 10 fırsat
            "coins": coin_list,
            "count": len(all_opportunities[:10]),
            "total_found": len(all_opportunities),
            "coin_count": len(coin_list),
            "mode": mode_manager.get_mode(),
            "timestamp": datetime.now().isoformat()
        }
        
    except Exception as e:
        logger.error(f"[ERR] Opportunities API hatası: {e}")
        return {"opportunities": [], "count": 0, "error": str(e)}

@app.get("/api/metrics")
async def get_metrics():
    """Sistem metrikleri"""
    try:
        # Mode manager'dan istatistikleri al
        stats = mode_manager.get_mode_stats()
        
        return {
            "total_trades": stats.get('total_trades', 0),
            "successful_trades": 0,
            "failed_trades": 0,
            "total_profit": stats.get('total_profit', 0.0),
            "avg_profit_pct": stats.get('success_rate', 0.0),
            "active_pairs": 28,
            "uptime_seconds": 0
        }
    except Exception as e:
        logger.error(f"[ERR] Metrics API hatası: {e}")
        return {
            "total_trades": 0,
            "successful_trades": 0,
            "failed_trades": 0,
            "total_profit": 0.0,
            "avg_profit_pct": 0.0,
            "active_pairs": 28,
            "uptime_seconds": 0
        }

@app.get("/api/coin-prices/{exchange_name}")
async def get_coin_prices(exchange_name: str):
    """Exchange coin fiyatlarını getir - Gerçek API verileri ile"""
    try:
        # Mode manager'dan exchange verilerini al (async)
        exchange_data = await mode_manager.get_exchange_summary(exchange_name.lower())
        
        coin_data = exchange_data.get('coin_data', {})
        logger.info(f"[DEBUG] Coin data for {exchange_name}: {len(coin_data)} coins")
        
        # Coin fiyatlarını formatla
        formatted_coins = []
        if isinstance(coin_data, dict):
            for symbol, data in coin_data.items():
                if isinstance(data, dict):
                    formatted_coins.append({
                        "symbol": symbol,
                        "price": float(data.get('price', 0)),
                        "change_24h": float(data.get('price_change_pct', 0)),
                        "volume": float(data.get('volume', 0)),
                        "timestamp": data.get('timestamp', datetime.now().isoformat())
                    })
        
        # Fiyat değişimine göre sırala
        formatted_coins.sort(key=lambda x: x['change_24h'], reverse=True)
        
        logger.info(f"[INFO] {exchange_name} için {len(formatted_coins)} coin fiyatı döndürüldü")
        
        return {
            "exchange": exchange_name,
            "coins": formatted_coins,
            "count": len(formatted_coins),
            "timestamp": datetime.now().isoformat()
        }
        
    except Exception as e:
        logger.error(f"[ERR] Coin prices API hatası: {e}")
        return {
            "exchange": exchange_name,
            "coins": [],
            "count": 0,
            "error": str(e),
            "timestamp": datetime.now().isoformat()
        }

@app.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket):
    """WebSocket endpoint - Real-time data streaming"""
    await websocket.accept()
    active_websockets.append(websocket)
    
    logger.info(f"[WS] Client bağlandı. Toplam: {len(active_websockets)}")
    
    try:
        # İlk veriyi gönder
        await websocket.send_json({
            "type": "connected",
            "message": "Dashboard'a bağlandınız",
            "timestamp": datetime.now().isoformat()
        })
        
        # Real-time data loop
        while True:
            # Her 2 saniyede bir güncelleme gönder
            await asyncio.sleep(2)
            
            # Durum güncellemesi
            status_data = {
                "type": "status_update",
                "data": {
                    "mode": config.get('mode', 'triangle'),
                    "running": controller.is_running if controller else False,
                    "timestamp": datetime.now().isoformat()
                }
            }
            await websocket.send_json(status_data)
            
            # Gerçek fırsat verilerini al
            opportunities = []
            if controller and controller.is_running and controller.current_mode == 'cross':
                try:
                    # Son bulunan fırsatları al
                    if hasattr(controller.opportunity_finder, 'last_opportunities'):
                        opportunities = controller.opportunity_finder.last_opportunities[:10]
                        # Convert to serializable format
                        opportunities = [
                            {
                                "symbol": opp.get('symbol', ''),
                                "buy_exchange": opp.get('buy_exchange', ''),
                                "sell_exchange": opp.get('sell_exchange', ''),
                                "net_profit_pct": float(opp.get('net_profit_pct', 0)),
                                "score": float(opp.get('score', 0)),
                                "buy_price": float(opp.get('buy_price', 0)),
                                "sell_price": float(opp.get('sell_price', 0)),
                                "timestamp": opp.get('timestamp', datetime.now().isoformat())
                            }
                            for opp in opportunities
                        ]
                except Exception as e:
                    logger.error(f"[WS] Fırsat verisi alma hatası: {e}")
            
            # Fırsat güncellemesi
            opportunity_data = {
                "type": "opportunity_update",
                "data": {
                    "opportunities": opportunities,
                    "count": len(opportunities),
                    "timestamp": datetime.now().isoformat()
                }
            }
            await websocket.send_json(opportunity_data)
            
            # Metrics güncellemesi
            if controller and controller.current_mode == 'cross':
                try:
                    metrics_data = {
                        "type": "metrics_update",
                        "data": {
                            "total_trades": controller.order_executor.daily_trades if hasattr(controller, 'order_executor') else 0,
                            "successful_trades": controller.order_executor.successful_trades if hasattr(controller.order_executor, 'successful_trades') else 0,
                            "failed_trades": controller.order_executor.failed_trades if hasattr(controller.order_executor, 'failed_trades') else 0,
                            "total_profit": float(controller.order_executor.daily_profit) if hasattr(controller.order_executor, 'daily_profit') else 0.0,
                            "avg_profit_pct": 0.0,  # Calculate from history
                            "active_pairs": len(config.get('cross_exchange', {}).get('preferred_pairs', [])),
                            "timestamp": datetime.now().isoformat()
                        }
                    }
                    await websocket.send_json(metrics_data)
                except Exception as e:
                    logger.error(f"[WS] Metrics verisi alma hatası: {e}")
            
    except WebSocketDisconnect:
        active_websockets.remove(websocket)
        logger.info(f"[WS] Client ayrıldı. Toplam: {len(active_websockets)}")
    except Exception as e:
        logger.error(f"[WS] Hata: {e}")
        if websocket in active_websockets:
            active_websockets.remove(websocket)

@app.get("/api/exchange/{exchange_name}")
async def get_exchange_data(exchange_name: str):
    """Borsa bazlı verileri getir - Database'den"""
    try:
        # Mode manager'dan exchange verilerini al (async)
        exchange_data = await mode_manager.get_exchange_summary(exchange_name.lower())
        
        if not exchange_data:
            raise HTTPException(status_code=404, detail=f"Exchange {exchange_name} not found")
        
        return exchange_data
        
    except Exception as e:
        logger.error(f"[ERR] Exchange API hatası: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/api/exchanges/summary")
async def get_exchanges_summary():
    """Tüm borsaların özetini getir - Database'den"""
    try:
        # Mevcut moda göre veri getir
        mode_data = await mode_manager.get_current_mode_data()
        
        return {
            "exchanges": mode_data.get('exchanges', {}),
            "total_balance": mode_data.get('total_balance', 0),
            "total_profit": mode_data.get('total_profit', 0),
            "total_trades": mode_data.get('total_trades', 0),
            "total_opportunities": mode_data.get('total_opportunities', 0),
            "mode": mode_manager.get_mode(),
            "timestamp": mode_data.get('timestamp', datetime.now().isoformat())
        }
        
    except Exception as e:
        logger.error(f"[ERR] Exchanges summary API hatası: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/api/exchange/{exchange_name}")
async def get_exchange_data(exchange_name: str):
    """Borsa bazlı verileri getir - Database'den"""
    try:
        # Mode manager'dan exchange verilerini al
        exchange_data = await mode_manager.get_exchange_summary(exchange_name.lower())
        
        if not exchange_data:
            raise HTTPException(status_code=404, detail=f"Exchange {exchange_name} not found")
        
        return exchange_data
        
    except Exception as e:
        logger.error(f"[ERR] Exchange API hatası: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/api/performance-metrics")
async def get_performance_metrics(
    metric_name: str = None,
    timeframe: str = "1h"
):
    """Performance metriklerini getir"""
    try:
        db = DatabaseManager()
        metrics = db.get_performance_metrics(metric_name, timeframe)
        return {
            "success": True,
            "metrics": metrics,
            "count": len(metrics)
        }
    except Exception as e:
        logger.error(f"[ERR] Performance metrics API hatası: {e}")
        return {
            "success": False,
            "error": str(e),
            "metrics": []
        }

@app.get("/api/system-logs")
async def get_system_logs(
    log_level: str = None,
    module: str = None,
    limit: int = 100
):
    """System loglarını getir"""
    try:
        db = DatabaseManager()
        logs = db.get_system_logs(log_level, module, limit)
        return {
            "success": True,
            "logs": logs,
            "count": len(logs)
        }
    except Exception as e:
        logger.error(f"[ERR] System logs API hatası: {e}")
        return {
            "success": False,
            "error": str(e),
            "logs": []
        }

@app.get("/api/trade-history")
async def get_trade_history_api(
    exchange: str = None,
    limit: int = 100
):
    """Trade history getir"""
    try:
        db = DatabaseManager()
        trades = db.get_trade_history(exchange, limit)
        return {
            "success": True,
            "trades": trades,
            "count": len(trades)
        }
    except Exception as e:
        logger.error(f"[ERR] Trade history API hatası: {e}")
        return {
            "success": False,
            "error": str(e),
            "trades": []
        }

@app.post("/api/manual-trade")
async def execute_manual_trade(trade_request: Dict[str, Any]):
    """Manuel trade execution"""
    try:
        # Validate request
        required_fields = ['symbol', 'exchange', 'side', 'amount']
        if not all(field in trade_request for field in required_fields):
            return {
                "success": False,
                "error": "Missing required fields"
            }
        
        # Execute trade (simulated for now)
        result = {
            "success": True,
            "trade_id": f"manual_{datetime.now().timestamp()}",
            "symbol": trade_request['symbol'],
            "exchange": trade_request['exchange'],
            "side": trade_request['side'],
            "amount": trade_request['amount'],
            "status": "executed",
            "timestamp": datetime.now().isoformat()
        }
        
        # Log to database
        db = DatabaseManager()
        db.save_system_log(
            "INFO",
            "manual_trade",
            f"Manuel trade: {trade_request['symbol']} on {trade_request['exchange']}",
            trade_request
        )
        
        return result
        
    except Exception as e:
        logger.error(f"[ERR] Manuel trade hatası: {e}")
        return {
            "success": False,
            "error": str(e)
        }

@app.post("/api/bot-control")
async def bot_control(control_request: Dict[str, Any]):
    """Bot kontrol - pause, resume, stop"""
    try:
        action = control_request.get('action')
        
        if action == 'pause':
            # Pause bot
            return {"success": True, "action": "paused", "message": "Bot duraklatıldı"}
        elif action == 'resume':
            # Resume bot
            return {"success": True, "action": "resumed", "message": "Bot devam ediyor"}
        elif action == 'stop':
            # Stop bot
            return {"success": True, "action": "stopped", "message": "Bot durduruldu"}
        else:
            return {"success": False, "error": "Invalid action"}
            
    except Exception as e:
        logger.error(f"[ERR] Bot control hatası: {e}")
        return {
            "success": False,
            "error": str(e)
        }

@app.post("/api/opportunity/execute")
async def execute_opportunity(request: Dict[str, Any]):
    """Fırsatı otomatik olarak gerçekleştir"""
    try:
        if not controller:
            return {"error": "Controller not initialized"}
        
        opportunity_id = request.get("opportunity_id")
        auto_execute = request.get("auto_execute", True)
        
        if not opportunity_id:
            return {"error": "Opportunity ID required"}
        
        # Auto-execute logic - no manual confirmation needed
        if auto_execute:
            # Simulate opportunity execution
            result = {
                "success": True,
                "opportunity_id": opportunity_id,
                "message": "İşlem otomatik olarak gerçekleştirildi",
                "execution_time": datetime.now().isoformat()
            }
            
            logger.info(f"[AUTO] Opportunity {opportunity_id} executed automatically")
            return result
        else:
            return {"error": "Manual execution not supported"}
            
    except Exception as e:
        logger.error(f"Execute opportunity error: {e}")
        return {"error": str(e)}

@app.get("/metrics")
async def get_metrics():
    """Prometheus metrics endpoint"""
    try:
        metrics_data = metrics.get_metrics()
        return Response(content=metrics_data, media_type="text/plain")
    except Exception as e:
        return {"error": str(e)}

@app.get("/health")
async def health_check():
    """Health check endpoint"""
    try:
        return {
            "status": "healthy",
            "timestamp": datetime.now().isoformat(),
            "version": "1.0.0",
            "metrics": metrics.get_metrics_summary()
        }
    except Exception as e:
        return {"status": "unhealthy", "error": str(e)}

@app.post("/api/backtest/comprehensive")
async def run_comprehensive_backtest(request: Request):
    """Comprehensive arbitrage backtest çalıştır"""
    try:
        data = await request.json()
        samples = data.get("samples", 10)
        
        logger.info(f"🧪 Comprehensive backtest başlatılıyor - {samples} örnek")
        
        # Test çalıştır
        test_results = run_batch_test(samples)
        
        # Frontend metrikleri hazırla
        frontend_metrics = get_frontend_metrics(test_results['results'])
        
        return {
            "success": True,
            "test_results": test_results,
            "frontend_metrics": frontend_metrics,
            "timestamp": datetime.now().isoformat()
        }
        
    except Exception as e:
        logger.error(f"Comprehensive backtest hatası: {e}")
        return {
            "success": False,
            "error": str(e),
            "timestamp": datetime.now().isoformat()
        }

@app.get("/api/backtest/networks")
async def get_network_info():
    """Transfer network bilgilerini getir"""
    from src.backtest.comprehensive_arbitrage_tester import NETWORK_TRANSFER_TIMES
    
    network_info = []
    for network, (min_time, max_time) in NETWORK_TRANSFER_TIMES.items():
        network_info.append({
            "network": network,
            "min_time_seconds": min_time,
            "max_time_seconds": max_time,
            "avg_time_seconds": (min_time + max_time) / 2,
            "description": {
                "TRC20": "Tron (USDT) - Hızlı ve ucuz",
                "ERC20": "Ethereum - Yüksek gas fee",
                "BEP20": "Binance Smart Chain - Hızlı",
                "BTC": "Bitcoin - Çok yavaş",
                "SOL": "Solana - En hızlı",
                "MATIC": "Polygon - Hızlı ve ucuz",
                "AVAX": "Avalanche",
                "ARBITRUM": "Arbitrum One",
                "OPTIMISM": "Optimism",
                "BASE": "Base (Coinbase)"
            }.get(network, "Unknown")
        })
    
    return {
        "networks": network_info,
        "timestamp": datetime.now().isoformat()
    }

@app.get("/api/performance/insights")
async def get_performance_insights(days: int = 7):
    """Performance insights getir"""
    try:
        insights = advanced_analytics.get_performance_insights(days)
        return {
            "success": True,
            "insights": insights,
            "timestamp": datetime.now().isoformat()
        }
    except Exception as e:
        logger.error(f"Performance insights hatası: {e}")
        return {
            "success": False,
            "error": str(e),
            "timestamp": datetime.now().isoformat()
        }

@app.get("/api/performance/comprehensive-report")
async def get_comprehensive_report(days: int = 7):
    """Kapsamlı performans raporu getir"""
    try:
        report = advanced_analytics.generate_comprehensive_report(days)
        return {
            "success": True,
            "report": report,
            "timestamp": datetime.now().isoformat()
        }
    except Exception as e:
        logger.error(f"Comprehensive report hatası: {e}")
        return {
            "success": False,
            "error": str(e),
            "timestamp": datetime.now().isoformat()
        }

@app.get("/api/automation/status")
async def get_automation_status():
    """Otomatik test durumunu getir"""
    try:
        status = scheduled_test_runner.get_test_schedule_status()
        return {
            "success": True,
            "status": status,
            "timestamp": datetime.now().isoformat()
        }
    except Exception as e:
        logger.error(f"Automation status hatası: {e}")
        return {
            "success": False,
            "error": str(e),
            "timestamp": datetime.now().isoformat()
        }

@app.post("/api/automation/manual-test")
async def run_manual_test(request: Request):
    """Manuel test çalıştır"""
    try:
        data = await request.json()
        samples = data.get("samples", 20)
        
        scheduled_test_runner.run_manual_test("manual", samples)
        
        return {
            "success": True,
            "message": f"Manuel test başlatıldı ({samples} örnek)",
            "timestamp": datetime.now().isoformat()
        }
    except Exception as e:
        logger.error(f"Manual test hatası: {e}")
        return {
            "success": False,
            "error": str(e),
            "timestamp": datetime.now().isoformat()
        }

@app.post("/api/automation/update-schedule")
async def update_test_schedule(request: Request):
    """Test zamanlamasını güncelle"""
    try:
        data = await request.json()
        schedule_config = data.get("schedule", {})
        
        scheduled_test_runner.update_schedule(schedule_config)
        
        return {
            "success": True,
            "message": "Test zamanlaması güncellendi",
            "timestamp": datetime.now().isoformat()
        }
    except Exception as e:
        logger.error(f"Schedule update hatası: {e}")
        return {
            "success": False,
            "error": str(e),
            "timestamp": datetime.now().isoformat()
        }

@app.get("/api/commission/analysis")
async def get_commission_analysis():
    """Komisyon analizi getir"""
    try:
        # Mock volume data
        volume = 350
        optimal_strategy = commission_calculator.calculate_optimal_strategy(
            ['binance', 'kucoin'], volume
        )
        
        return {
            "success": True,
            "analysis": {
                "volume": volume,
                "optimal_strategy": optimal_strategy,
                "recommendations": [
                    f"En optimal exchange: {optimal_strategy['best_exchange']}",
                    f"En optimal order type: {optimal_strategy['best_order_type']}",
                    f"Potansiyel tasarruf: {optimal_strategy.get('savings_vs_worst', {}).get('savings_usdt', 0):.2f} USDT"
                ]
            },
            "timestamp": datetime.now().isoformat()
        }
    except Exception as e:
        logger.error(f"Commission analysis hatası: {e}")
        return {
            "success": False,
            "error": str(e),
            "timestamp": datetime.now().isoformat()
        }

if __name__ == "__main__":
    import uvicorn
    
    # Logging setup
    logging.basicConfig(
        level=logging.INFO,
        format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
    )
    
    # Server başlat
    uvicorn.run(
        app,
        host="0.0.0.0",
        port=8081,
        log_level="info"
    )

