# network_optimizer.py
"""
Network Optimizer with ML Predictor
Analyzes and selects the best network (TRC20, ERC20, BSC, etc.) for transfers
based on fee, speed, and success rate predictions.
"""

import time
import os
import pickle
import numpy as np
import pandas as pd
from sklearn.ensemble import RandomForestRegressor, RandomForestClassifier
from sklearn.preprocessing import OneHotEncoder, StandardScaler
from sklearn.model_selection import train_test_split
from sklearn.compose import ColumnTransformer
import logging

logger = logging.getLogger(__name__)

# ---------- helper: persist model paths ----------
MODEL_DIR = "models"
os.makedirs(MODEL_DIR, exist_ok=True)
TIME_MODEL_PATH = os.path.join(MODEL_DIR, "time_model.pkl")
SUCCESS_MODEL_PATH = os.path.join(MODEL_DIR, "success_model.pkl")
PREPROCESSOR_PATH = os.path.join(MODEL_DIR, "preprocessor.pkl")

# ---------- utility functions ----------
def safe_log(x):
    try:
        return float(np.log(x + 1e-9))
    except:
        return 0.0

# ---------- predictor class ----------
class NetworkPredictor:
    def __init__(self):
        self.time_model = None
        self.success_model = None
        self.preprocessor = None
        self.min_samples_for_training = 50

    def features_from_df(self, df):
        """Extract features from transfer dataframe"""
        df2 = df.copy()
        df2["amount_log"] = df2["amount"].apply(safe_log)
        df2["hour_of_day"] = pd.to_datetime(df2["start_ts"], unit="ms").dt.hour
        df2["day_of_week"] = pd.to_datetime(df2["start_ts"], unit="ms").dt.dayofweek
        df2["duration_sec"] = (df2["end_ts"] - df2["start_ts"]) / 1000.0
        return df2

    def prepare_training(self, df):
        """Train models from historical transfer data"""
        df2 = self.features_from_df(df)
        
        # Features and targets
        X = df2[["coin","network","amount_log","fee_usdt","hour_of_day","day_of_week","from_exchange","to_exchange","confirmations_required"]]
        y_time = df2["duration_sec"].values
        y_success = df2["success"].astype(int).values

        # Preprocessor: OneHot for categorical, StandardScaler for numerical
        cat_features = ["coin","network","from_exchange","to_exchange"]
        num_features = ["amount_log","fee_usdt","hour_of_day","day_of_week","confirmations_required"]

        preprocessor = ColumnTransformer(
            transformers=[
                ("cat", OneHotEncoder(handle_unknown="ignore", sparse_output=False), cat_features),
                ("num", StandardScaler(), num_features)
            ],
            remainder="drop"
        )

        # Fit preprocessor and transform X
        X_trans = preprocessor.fit_transform(X)
        
        # Models
        time_model = RandomForestRegressor(n_estimators=100, max_depth=12, random_state=42, n_jobs=-1)
        success_model = RandomForestClassifier(n_estimators=100, max_depth=12, random_state=42, n_jobs=-1)

        # Train-test split
        X_train, X_test, y_time_train, y_time_test = train_test_split(X_trans, y_time, test_size=0.2, random_state=42)
        _, _, y_s_train, y_s_test = train_test_split(X_trans, y_success, test_size=0.2, random_state=42)

        time_model.fit(X_train, y_time_train)
        success_model.fit(X_train, y_s_train)

        # Persist models
        with open(TIME_MODEL_PATH, "wb") as f:
            pickle.dump(time_model, f)
        with open(SUCCESS_MODEL_PATH, "wb") as f:
            pickle.dump(success_model, f)
        with open(PREPROCESSOR_PATH, "wb") as f:
            pickle.dump(preprocessor, f)

        # Attach to self
        self.time_model = time_model
        self.success_model = success_model
        self.preprocessor = preprocessor

        # Calculate metrics
        time_rmse = float(np.sqrt(np.mean((time_model.predict(X_test)-y_time_test)**2)))
        success_acc = float(success_model.score(X_test, y_s_test))
        
        logger.info(f"[NetworkPredictor] Models trained - Time RMSE: {time_rmse:.2f}s, Success Accuracy: {success_acc:.2%}")

        return {
            "time_test_rmse": time_rmse,
            "success_test_acc": success_acc
        }

    def load(self):
        """Load pre-trained models"""
        try:
            if os.path.exists(TIME_MODEL_PATH) and os.path.exists(SUCCESS_MODEL_PATH) and os.path.exists(PREPROCESSOR_PATH):
                with open(TIME_MODEL_PATH,"rb") as f:
                    self.time_model = pickle.load(f)
                with open(SUCCESS_MODEL_PATH,"rb") as f:
                    self.success_model = pickle.load(f)
                with open(PREPROCESSOR_PATH,"rb") as f:
                    self.preprocessor = pickle.load(f)
                logger.info("[NetworkPredictor] Models loaded successfully")
                return True
        except Exception as e:
            logger.error(f"[NetworkPredictor] Model load error: {e}")
        return False

    def predict(self, single_feature_dict):
        """
        Predict transfer time and success probability
        
        single_feature_dict must contain:
        - coin, network, amount, fee_usdt, start_ts(ms)
        - from_exchange, to_exchange, confirmations_required
        
        Returns: (predicted_time_sec, success_prob)
        """
        if not self.time_model or not self.success_model or not self.preprocessor:
            raise RuntimeError("Models not loaded")
            
        df = pd.DataFrame([{
            "coin": single_feature_dict["coin"],
            "network": single_feature_dict["network"],
            "amount_log": safe_log(single_feature_dict.get("amount",0.0)),
            "fee_usdt": float(single_feature_dict.get("fee_usdt",0.0)),
            "hour_of_day": pd.to_datetime(single_feature_dict["start_ts"], unit="ms").hour,
            "day_of_week": pd.to_datetime(single_feature_dict["start_ts"], unit="ms").dayofweek,
            "from_exchange": single_feature_dict["from_exchange"],
            "to_exchange": single_feature_dict["to_exchange"],
            "confirmations_required": int(single_feature_dict.get("confirmations_required",1))
        }])
        
        X = df[["coin","network","amount_log","fee_usdt","hour_of_day","day_of_week","from_exchange","to_exchange","confirmations_required"]]
        X_trans = self.preprocessor.transform(X)
        
        tpred = float(self.time_model.predict(X_trans)[0])
        spre = float(self.success_model.predict_proba(X_trans)[0][1])  # prob of success=1
        
        return max(0.1, tpred), min(1.0, max(0.0, spre))

# ---------- optimizer that wraps predictor ----------
class NetworkOptimizer:
    def __init__(self, predictor: NetworkPredictor, historical_lookup_fn):
        """
        predictor: instance of NetworkPredictor (loaded)
        historical_lookup_fn(symbol, network, from_ex, to_ex) -> dict with keys:
           avg_time_sec, avg_fee_usdt, success_rate, samples
        """
        self.predictor = predictor
        self.historical_lookup = historical_lookup_fn
        self.cache = {}  # simple in-memory cache

    def score_network(self, feat):
        """Calculate score for a network based on predictions"""
        # Try to predict
        try:
            pred_time, pred_succ = self.predictor.predict(feat)
        except Exception as e:
            # Fallback to historical
            stats = self.historical_lookup(feat["coin"], feat["network"], feat["from_exchange"], feat["to_exchange"])
            if not stats or stats.get("samples",0) < 5:
                # Worst-case fallback: use fee only
                pred_time = stats.get("avg_time_sec", 60.0) if stats else 60.0
                pred_succ = stats.get("success_rate", 0.9) if stats else 0.9
            else:
                pred_time = stats["avg_time_sec"]
                pred_succ = stats["success_rate"]
                
        fee = float(feat.get("fee_usdt", 0.0))
        eps = 1e-6
        
        # If success too low, penalize heavily
        penalty = 0.1 if pred_succ < 0.6 else 1.0
        
        score = (pred_succ * penalty) / (pred_time * (fee + eps))
        
        return {
            "pred_time": pred_time,
            "pred_succ": pred_succ,
            "fee": fee,
            "score": score
        }

    def get_best_network(self, coin, networks_info, amount, from_ex, to_ex, use_cache_seconds=300):
        """
        Select best network based on ML predictions and scoring
        
        networks_info: list of dicts with keys: network, fee_usdt, confirmations_required, status
        Returns: best_network_info (dict)
        """
        key = (coin, from_ex, to_ex)
        now = time.time()
        
        # Check cache
        if key in self.cache and now - self.cache[key]["ts"] < use_cache_seconds:
            logger.debug(f"[NetworkOptimizer] Using cached result for {key}")
            return self.cache[key]["best"]

        best = None
        best_meta = None
        
        for n in networks_info:
            if n.get("status","active") != "active":
                continue
                
            feat = {
                "coin": coin,
                "network": n["network"],
                "amount": amount,
                "fee_usdt": n.get("fee_usdt",0.0),
                "start_ts": int(time.time()*1000),
                "from_exchange": from_ex,
                "to_exchange": to_ex,
                "confirmations_required": n.get("confirmations_required",1)
            }
            
            meta = self.score_network(feat)
            meta["network"] = n["network"]
            meta["fee_usdt"] = n.get("fee_usdt",0.0)
            
            if best is None or meta["score"] > best_meta["score"]:
                best = n
                best_meta = meta

        if not best:
            # Fallback: pick lowest fee
            best = sorted(networks_info, key=lambda x: x.get("fee_usdt",999999))[0]
            best_meta = {"score":0.0,"pred_time":None,"pred_succ":None,"fee":best.get("fee_usdt",0.0)}
            
        out = {"network": best["network"], "meta": best_meta}
        self.cache[key] = {"ts": now, "best": out}
        
        logger.info(f"[NetworkOptimizer] Selected {best['network']} for {coin} ({from_ex}->{to_ex}): "
                   f"Fee={best_meta['fee']}USDT, Time={best_meta.get('pred_time','N/A')}s, "
                   f"Success={best_meta.get('pred_succ','N/A'):.1%}, Score={best_meta['score']:.4f}")
        
        return out

# ---------- example historical lookup function ----------
def sample_historical_lookup(coin, network, from_ex, to_ex):
    """
    Stub function - integrator should query DB for last N transfers
    matching these keys and compute averages
    """
    return None

# ---------- usage example ----------
if __name__ == "__main__":
    # Initialize predictor
    pred = NetworkPredictor()
    loaded = pred.load()
    
    if not loaded:
        print("Models not found. Train models by calling predictor.prepare_training(df)")
        
    optimizer = NetworkOptimizer(pred, sample_historical_lookup)

    # Sample networks_info from exchanges
    networks_info = [
        {"network":"TRC20","fee_usdt":0.3,"confirmations_required":1,"status":"active"},
        {"network":"ERC20","fee_usdt":6.5,"confirmations_required":12,"status":"active"},
        {"network":"BEP20","fee_usdt":0.2,"confirmations_required":15,"status":"active"},
    ]
    
    best = optimizer.get_best_network("USDT", networks_info, amount=20.0, from_ex="binance", to_ex="kucoin")
    print("Selected network:", best)

