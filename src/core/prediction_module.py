"""
Prediction Module - AI-based price direction and arbitrage opportunity prediction
Uses technical indicators and ML models to predict if an arbitrage opportunity will be profitable
"""

import numpy as np
import pandas as pd
import logging
from typing import Dict, Any, Optional, List
from datetime import datetime, timedelta
import pickle
import os

logger = logging.getLogger(__name__)

class TechnicalIndicators:
    """Calculate technical indicators for prediction"""
    
    @staticmethod
    def calculate_rsi(prices: List[float], period: int = 14) -> float:
        """Calculate Relative Strength Index"""
        if len(prices) < period + 1:
            return 50.0  # Neutral
        
        prices = np.array(prices)
        deltas = np.diff(prices)
        seed = deltas[:period+1]
        up = seed[seed >= 0].sum() / period
        down = -seed[seed < 0].sum() / period
        
        if down == 0:
            return 100.0
        
        rs = up / down
        rsi = 100.0 - (100.0 / (1.0 + rs))
        return rsi
    
    @staticmethod
    def calculate_ema(prices: List[float], period: int = 12) -> float:
        """Calculate Exponential Moving Average"""
        if len(prices) < period:
            return np.mean(prices)
        
        prices = np.array(prices)
        ema = prices[0]
        multiplier = 2.0 / (period + 1.0)
        
        for price in prices[1:]:
            ema = (price - ema) * multiplier + ema
        
        return ema
    
    @staticmethod
    def calculate_bollinger_bands(prices: List[float], period: int = 20, std_dev: float = 2.0) -> Dict[str, float]:
        """Calculate Bollinger Bands"""
        if len(prices) < period:
            mean = np.mean(prices)
            return {'upper': mean, 'middle': mean, 'lower': mean, 'bandwidth': 0}
        
        prices = np.array(prices[-period:])
        middle = np.mean(prices)
        std = np.std(prices)
        
        upper = middle + (std_dev * std)
        lower = middle - (std_dev * std)
        bandwidth = (upper - lower) / middle if middle > 0 else 0
        
        return {
            'upper': upper,
            'middle': middle,
            'lower': lower,
            'bandwidth': bandwidth
        }
    
    @staticmethod
    def calculate_momentum(prices: List[float], period: int = 10) -> float:
        """Calculate price momentum"""
        if len(prices) < period + 1:
            return 0.0
        
        current = prices[-1]
        past = prices[-period-1]
        
        if past == 0:
            return 0.0
        
        momentum = ((current - past) / past) * 100
        return momentum


class PredictionModule:
    """AI-based prediction for arbitrage opportunities"""
    
    def __init__(self, config):
        """
        Initialize prediction module
        
        Args:
            config: Configuration dict
        """
        self.config = config
        self.price_history = {}  # {symbol: [prices]}
        self.max_history_size = 100
        self.confidence_threshold = 0.75
        self.model = None
        self.model_path = 'models/arbitrage_predictor.pkl'
        
        # Try to load existing model
        self._load_model()
    
    def _load_model(self):
        """Load pre-trained ML model if exists"""
        try:
            if os.path.exists(self.model_path):
                with open(self.model_path, 'rb') as f:
                    self.model = pickle.load(f)
                logger.info("[Prediction] ML model loaded successfully")
            else:
                logger.info("[Prediction] No pre-trained model found, using rule-based approach")
        except Exception as e:
            logger.error(f"[Prediction] Error loading model: {e}")
            self.model = None
    
    def update_price_history(self, symbol: str, price: float):
        """Update price history for a symbol"""
        if symbol not in self.price_history:
            self.price_history[symbol] = []
        
        self.price_history[symbol].append(price)
        
        # Keep only last N prices
        if len(self.price_history[symbol]) > self.max_history_size:
            self.price_history[symbol] = self.price_history[symbol][-self.max_history_size:]
    
    def predict_opportunity(
        self,
        opportunity: Dict[str, Any],
        price_data: Dict[str, List[float]] = None
    ) -> Dict[str, Any]:
        """
        Predict if an arbitrage opportunity will be profitable
        
        Args:
            opportunity: Opportunity dict with symbol, prices, exchanges
            price_data: Optional dict of {exchange: [price_history]}
            
        Returns:
            {
                'should_execute': bool,
                'confidence': float (0-1),
                'reason': str,
                'indicators': {...}
            }
        """
        symbol = opportunity.get('symbol')
        buy_price = opportunity.get('buy_price', 0)
        sell_price = opportunity.get('sell_price', 0)
        
        # Get price history
        if price_data:
            # Use provided price data
            all_prices = []
            for exchange_prices in price_data.values():
                all_prices.extend(exchange_prices)
        else:
            # Use internal history
            all_prices = self.price_history.get(symbol, [])
        
        # If not enough data, use simple rule-based approach
        if len(all_prices) < 20:
            return self._simple_prediction(opportunity)
        
        # Calculate technical indicators
        indicators = self._calculate_indicators(all_prices, buy_price, sell_price)
        
        # Use ML model if available
        if self.model:
            prediction = self._ml_prediction(opportunity, indicators)
        else:
            prediction = self._rule_based_prediction(opportunity, indicators)
        
        logger.info(f"[Prediction] {symbol}: Execute={prediction['should_execute']}, "
                   f"Confidence={prediction['confidence']:.2%}, Reason={prediction['reason']}")
        
        return prediction
    
    def _calculate_indicators(
        self,
        prices: List[float],
        current_buy: float,
        current_sell: float
    ) -> Dict[str, Any]:
        """Calculate all technical indicators"""
        ti = TechnicalIndicators()
        
        # Current spread
        spread_pct = ((current_sell - current_buy) / current_buy * 100) if current_buy > 0 else 0
        
        indicators = {
            'rsi': ti.calculate_rsi(prices),
            'ema_12': ti.calculate_ema(prices, 12),
            'ema_26': ti.calculate_ema(prices, 26),
            'momentum': ti.calculate_momentum(prices),
            'bollinger': ti.calculate_bollinger_bands(prices),
            'spread_pct': spread_pct,
            'current_price': prices[-1] if prices else 0,
            'price_volatility': np.std(prices[-20:]) if len(prices) >= 20 else 0
        }
        
        # Add derived indicators
        indicators['ema_trend'] = 'bullish' if indicators['ema_12'] > indicators['ema_26'] else 'bearish'
        indicators['rsi_signal'] = 'overbought' if indicators['rsi'] > 70 else ('oversold' if indicators['rsi'] < 30 else 'neutral')
        
        # Check if price is near Bollinger bands
        bb = indicators['bollinger']
        current = indicators['current_price']
        if current > bb['upper']:
            indicators['bb_position'] = 'above_upper'
        elif current < bb['lower']:
            indicators['bb_position'] = 'below_lower'
        else:
            indicators['bb_position'] = 'middle'
        
        return indicators
    
    def _simple_prediction(self, opportunity: Dict[str, Any]) -> Dict[str, Any]:
        """Simple prediction when not enough data"""
        net_profit_pct = opportunity.get('net_profit_pct', 0)
        
        # Simple rule: if profit is > 0.5% and spread > 0.3%, probably good
        should_execute = net_profit_pct > 0.5 and opportunity.get('spread_pct', 0) > 0.3
        confidence = min(0.6, net_profit_pct / 1.0)  # Max 60% confidence
        
        return {
            'should_execute': should_execute,
            'confidence': confidence,
            'reason': 'Insufficient history - using simple rules',
            'indicators': {}
        }
    
    def _rule_based_prediction(
        self,
        opportunity: Dict[str, Any],
        indicators: Dict[str, Any]
    ) -> Dict[str, Any]:
        """Rule-based prediction using technical indicators"""
        score = 0.0
        reasons = []
        
        # Check RSI
        rsi = indicators['rsi']
        if 40 <= rsi <= 60:
            score += 0.2
            reasons.append('RSI neutral (good)')
        elif rsi < 30:
            score += 0.15
            reasons.append('RSI oversold (opportunity)')
        elif rsi > 70:
            score -= 0.1
            reasons.append('RSI overbought (risky)')
        
        # Check trend
        if indicators['ema_trend'] == 'bullish' and opportunity.get('buy_exchange'):
            score += 0.15
            reasons.append('Bullish trend')
        elif indicators['ema_trend'] == 'bearish':
            score += 0.05
            reasons.append('Bearish trend (acceptable)')
        
        # Check momentum
        momentum = indicators['momentum']
        if abs(momentum) < 2.0:  # Low momentum = stable
            score += 0.2
            reasons.append('Low momentum (stable)')
        elif abs(momentum) > 5.0:  # High momentum = risky
            score -= 0.1
            reasons.append('High momentum (volatile)')
        
        # Check Bollinger bands
        if indicators['bb_position'] == 'middle':
            score += 0.15
            reasons.append('Price in BB middle')
        elif indicators['bb_position'] == 'below_lower':
            score += 0.1
            reasons.append('Price below lower BB')
        
        # Check volatility
        volatility = indicators['price_volatility']
        avg_price = indicators['current_price']
        vol_pct = (volatility / avg_price * 100) if avg_price > 0 else 0
        
        if vol_pct < 1.0:  # Low volatility
            score += 0.2
            reasons.append(f'Low volatility ({vol_pct:.2f}%)')
        elif vol_pct > 3.0:  # High volatility
            score -= 0.15
            reasons.append(f'High volatility ({vol_pct:.2f}%)')
        
        # Check spread
        spread = indicators['spread_pct']
        if spread > 0.5:
            score += 0.2
            reasons.append(f'Good spread ({spread:.2f}%)')
        elif spread < 0.2:
            score -= 0.1
            reasons.append(f'Low spread ({spread:.2f}%)')
        
        # Normalize score to 0-1
        confidence = max(0.0, min(1.0, score))
        should_execute = confidence >= self.confidence_threshold
        
        reason = '; '.join(reasons) if reasons else 'No clear signals'
        
        return {
            'should_execute': should_execute,
            'confidence': confidence,
            'reason': reason,
            'indicators': indicators
        }
    
    def _ml_prediction(
        self,
        opportunity: Dict[str, Any],
        indicators: Dict[str, Any]
    ) -> Dict[str, Any]:
        """ML-based prediction using trained model"""
        try:
            # Prepare features for ML model
            features = [
                indicators['rsi'],
                indicators['ema_12'],
                indicators['ema_26'],
                indicators['momentum'],
                indicators['bollinger']['bandwidth'],
                indicators['spread_pct'],
                indicators['price_volatility'],
                opportunity.get('net_profit_pct', 0),
                opportunity.get('liquidity_score', 1.0)
            ]
            
            # Predict
            features_array = np.array(features).reshape(1, -1)
            prediction = self.model.predict_proba(features_array)[0]
            
            confidence = prediction[1]  # Probability of success
            should_execute = confidence >= self.confidence_threshold
            
            return {
                'should_execute': should_execute,
                'confidence': confidence,
                'reason': f'ML model prediction (confidence: {confidence:.2%})',
                'indicators': indicators
            }
            
        except Exception as e:
            logger.error(f"[Prediction] ML prediction error: {e}")
            # Fallback to rule-based
            return self._rule_based_prediction(opportunity, indicators)
    
    def train_model(self, historical_data: pd.DataFrame):
        """
        Train ML model from historical trade data
        
        Args:
            historical_data: DataFrame with columns:
                - rsi, ema_12, ema_26, momentum, bb_bandwidth, spread_pct, volatility
                - net_profit_pct, liquidity_score
                - success (target: 1 if profitable, 0 if not)
        """
        try:
            from sklearn.ensemble import RandomForestClassifier
            from sklearn.model_selection import train_test_split
            
            # Prepare data
            feature_cols = [
                'rsi', 'ema_12', 'ema_26', 'momentum', 'bb_bandwidth',
                'spread_pct', 'volatility', 'net_profit_pct', 'liquidity_score'
            ]
            
            X = historical_data[feature_cols].values
            y = historical_data['success'].values
            
            # Split data
            X_train, X_test, y_train, y_test = train_test_split(
                X, y, test_size=0.2, random_state=42
            )
            
            # Train model
            self.model = RandomForestClassifier(
                n_estimators=100,
                max_depth=10,
                random_state=42,
                n_jobs=-1
            )
            
            self.model.fit(X_train, y_train)
            
            # Evaluate
            train_score = self.model.score(X_train, y_train)
            test_score = self.model.score(X_test, y_test)
            
            logger.info(f"[Prediction] Model trained - Train accuracy: {train_score:.2%}, Test accuracy: {test_score:.2%}")
            
            # Save model
            os.makedirs(os.path.dirname(self.model_path), exist_ok=True)
            with open(self.model_path, 'wb') as f:
                pickle.dump(self.model, f)
            
            logger.info(f"[Prediction] Model saved to {self.model_path}")
            
            return {
                'train_accuracy': train_score,
                'test_accuracy': test_score
            }
            
        except Exception as e:
            logger.error(f"[Prediction] Model training error: {e}")
            return None

