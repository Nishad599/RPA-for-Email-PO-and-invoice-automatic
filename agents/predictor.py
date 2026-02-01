"""
Stock Predictor Agent
Uses linear regression to predict when items will run out of stock
"""

import os
from datetime import datetime, timedelta
from typing import Dict, Any, List, Optional
from dataclasses import dataclass
import numpy as np
from sklearn.linear_model import LinearRegression
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from dotenv import load_dotenv

import sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from db_setup import Inventory, StockHistory, Base

load_dotenv()


@dataclass
class StockPrediction:
    """Prediction result for a single item"""
    item_id: int
    item_name: str
    sku: str
    current_stock: int
    reorder_level: int
    daily_burn_rate: float  # Average units consumed per day
    days_to_zero: float     # Predicted days until stock depletes
    predicted_stockout_date: Optional[str]
    needs_restock: bool     # True if will run out within threshold days
    data_points: int        # Number of history points used


class StockPredictor:
    """
    Predicts stock depletion using linear regression
    
    Model: stock = m * days + b
    Where m is the burn rate (negative means depleting)
    days_to_zero = -b / m when m < 0
    """
    
    def __init__(self, db_path: str = None, restock_threshold_days: int = 7):
        # Default to inventory.db in project root
        if db_path:
            self.db_path = db_path
        else:
            project_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
            self.db_path = f"sqlite:///{os.path.join(project_root, 'inventory.db')}"
        
        self.engine = create_engine(self.db_path)
        Base.metadata.bind = self.engine
        self.Session = sessionmaker(bind=self.engine)
        self.restock_threshold_days = restock_threshold_days
    
    def _get_session(self):
        return self.Session()
    
    def predict_days_to_zero(self, item_id: int) -> Optional[StockPrediction]:
        """
        Predict when an item will run out of stock
        
        Args:
            item_id: Inventory item ID
            
        Returns:
            StockPrediction or None if no data
        """
        session = self._get_session()
        
        try:
            # Get item details
            item = session.query(Inventory).get(item_id)
            if not item:
                return None
            
            # Get stock history
            history = session.query(StockHistory).filter(
                StockHistory.item_id == item_id
            ).order_by(StockHistory.timestamp).all()
            
            # Need at least 2 data points for regression
            if len(history) < 2:
                # No history - can't predict, use reorder level as indicator
                return StockPrediction(
                    item_id=item_id,
                    item_name=item.item_name,
                    sku=item.sku or "",
                    current_stock=item.current_stock,
                    reorder_level=item.reorder_level,
                    daily_burn_rate=0.0,
                    days_to_zero=float('inf'),
                    predicted_stockout_date=None,
                    needs_restock=item.current_stock <= item.reorder_level,
                    data_points=len(history)
                )
            
            # Prepare data for regression
            base_time = history[0].timestamp
            X = np.array([
                (h.timestamp - base_time).total_seconds() / 86400  # Days
                for h in history
            ]).reshape(-1, 1)
            y = np.array([h.stock_count for h in history])
            
            # Fit linear regression
            model = LinearRegression()
            model.fit(X, y)
            
            # m = slope (burn rate), b = intercept
            burn_rate = -model.coef_[0]  # Negative slope = positive burn
            intercept = model.intercept_
            
            # Calculate days to zero
            if burn_rate > 0:
                # Stock is depleting
                current_day = (datetime.utcnow() - base_time).total_seconds() / 86400
                predicted_stock = model.predict([[current_day]])[0]
                days_to_zero = max(0, predicted_stock / burn_rate)
                stockout_date = (datetime.now() + timedelta(days=days_to_zero)).strftime("%Y-%m-%d")
            else:
                # Stock is stable or increasing
                days_to_zero = float('inf')
                stockout_date = None
            
            return StockPrediction(
                item_id=item_id,
                item_name=item.item_name,
                sku=item.sku or "",
                current_stock=item.current_stock,
                reorder_level=item.reorder_level,
                daily_burn_rate=burn_rate,
                days_to_zero=days_to_zero,
                predicted_stockout_date=stockout_date,
                needs_restock=days_to_zero < self.restock_threshold_days or item.current_stock <= item.reorder_level,
                data_points=len(history)
            )
            
        finally:
            session.close()
    
    def get_restock_alerts(self, limit: int = 20) -> List[StockPrediction]:
        """
        Get items that need restocking soon
        
        Returns:
            List of StockPrediction for items needing restock
        """
        session = self._get_session()
        alerts = []
        
        try:
            # Get items at or below reorder level
            low_stock_items = session.query(Inventory).filter(
                Inventory.current_stock <= Inventory.reorder_level
            ).limit(limit).all()
            
            for item in low_stock_items:
                prediction = self.predict_days_to_zero(item.id)
                if prediction:
                    alerts.append(prediction)
            
            # Sort by urgency (days to zero)
            alerts.sort(key=lambda x: x.days_to_zero)
            
            return alerts
            
        finally:
            session.close()
    
    def get_all_predictions(self, limit: int = 100) -> List[StockPrediction]:
        """Get predictions for all items with history"""
        session = self._get_session()
        predictions = []
        
        try:
            items = session.query(Inventory).limit(limit).all()
            
            for item in items:
                prediction = self.predict_days_to_zero(item.id)
                if prediction:
                    predictions.append(prediction)
            
            return predictions
            
        finally:
            session.close()


def get_stock_predictor() -> StockPredictor:
    """Factory function"""
    return StockPredictor()


# ============================================================
# TESTING
# ============================================================

if __name__ == "__main__":
    print("=" * 60)
    print("Stock Predictor Test")
    print("=" * 60)
    
    predictor = StockPredictor()
    
    # Get restock alerts
    print("\n[Restock Alerts - Items at/below reorder level]")
    alerts = predictor.get_restock_alerts(limit=10)
    
    if alerts:
        for p in alerts:
            print(f"\n   {p.item_name} (SKU: {p.sku})")
            print(f"   Current: {p.current_stock}, Reorder Level: {p.reorder_level}")
            print(f"   Burn Rate: {p.daily_burn_rate:.1f}/day")
            if p.days_to_zero < float('inf'):
                print(f"   Days to Zero: {p.days_to_zero:.0f}")
                print(f"   Stockout Date: {p.predicted_stockout_date}")
            print(f"   NEEDS RESTOCK: {p.needs_restock}")
    else:
        print("   No restock alerts (no items below reorder level)")
    
    print("\n" + "=" * 60)
    print("Test complete!")
    print("=" * 60)
