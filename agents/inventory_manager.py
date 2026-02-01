"""
Inventory Manager Agent
Handles inventory lookup, stock checking, and fuzzy matching of PO items
"""

import os
from difflib import SequenceMatcher
from typing import List, Dict, Any, Optional, Tuple
from dataclasses import dataclass
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from dotenv import load_dotenv

import sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from db_setup import Inventory, Orders, StockHistory, Base

load_dotenv()


@dataclass
class InventoryResult:
    """Result of inventory lookup for a single item"""
    requested_item: str
    requested_qty: float
    matched_item: Optional[str]
    matched_sku: Optional[str]
    inventory_id: Optional[int]
    available_qty: int
    unit_price: float
    is_available: bool
    match_confidence: float
    status: str  # 'in_stock', 'partial', 'out_of_stock', 'not_found'


class InventoryManager:
    """
    Manages inventory operations:
    - Fuzzy match PO items to inventory
    - Check stock availability
    - Reserve/deduct stock
    """
    
    def __init__(self, db_path: str = None):
        # Default to inventory.db in project root
        if db_path:
            self.db_path = db_path
        else:
            project_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
            self.db_path = f"sqlite:///{os.path.join(project_root, 'inventory.db')}"
        
        self.engine = create_engine(self.db_path)
        Base.metadata.bind = self.engine
        self.Session = sessionmaker(bind=self.engine)
        self.min_match_threshold = 0.5  # Minimum similarity for a match
    
    def _get_session(self):
        return self.Session()
    
    def _fuzzy_match(self, query: str, candidates: List[Tuple[int, str, str]]) -> Tuple[Optional[int], str, str, float]:
        """
        Find best fuzzy match for an item name
        
        Args:
            query: Item name from PO
            candidates: List of (id, name, sku) from inventory
            
        Returns:
            (inventory_id, matched_name, sku, confidence) or (None, "", "", 0.0)
        """
        query_lower = query.lower().strip()
        best_match = (None, "", "", 0.0)
        
        for inv_id, name, sku in candidates:
            # Check name similarity
            name_ratio = SequenceMatcher(None, query_lower, name.lower()).ratio()
            
            # Check SKU match (exact or partial)
            sku_ratio = 0.0
            if sku and query_lower in sku.lower():
                sku_ratio = 0.9
            elif sku:
                sku_ratio = SequenceMatcher(None, query_lower, sku.lower()).ratio()
            
            # Use best of name or SKU match
            confidence = max(name_ratio, sku_ratio)
            
            if confidence > best_match[3]:
                best_match = (inv_id, name, sku, confidence)
        
        return best_match
    
    def check_availability(self, items: List[Dict[str, Any]]) -> List[InventoryResult]:
        """
        Check inventory availability for a list of PO items
        
        Args:
            items: List of items from PO extraction, each with 'name', 'quantity', etc.
            
        Returns:
            List of InventoryResult for each item
        """
        session = self._get_session()
        results = []
        
        try:
            # Get all inventory items for matching
            all_inventory = session.query(Inventory).all()
            candidates = [(inv.id, inv.item_name, inv.sku or "") for inv in all_inventory]
            
            # Create lookup dict for quick access
            inventory_lookup = {inv.id: inv for inv in all_inventory}
            
            for item in items:
                item_name = item.get('name', '')
                requested_qty = float(item.get('quantity', 0))
                
                if not item_name:
                    continue
                
                # Find best match
                inv_id, matched_name, matched_sku, confidence = self._fuzzy_match(item_name, candidates)
                
                if inv_id and confidence >= self.min_match_threshold:
                    inv = inventory_lookup[inv_id]
                    available = inv.current_stock
                    
                    # Determine status
                    if available >= requested_qty:
                        status = 'in_stock'
                        is_available = True
                    elif available > 0:
                        status = 'partial'
                        is_available = True  # Partial available
                    else:
                        status = 'out_of_stock'
                        is_available = False
                    
                    results.append(InventoryResult(
                        requested_item=item_name,
                        requested_qty=requested_qty,
                        matched_item=matched_name,
                        matched_sku=matched_sku,
                        inventory_id=inv_id,
                        available_qty=available,
                        unit_price=getattr(inv, 'unit_price', 0) or item.get('unit_price', 0),
                        is_available=is_available,
                        match_confidence=confidence,
                        status=status
                    ))
                else:
                    # No match found
                    results.append(InventoryResult(
                        requested_item=item_name,
                        requested_qty=requested_qty,
                        matched_item=None,
                        matched_sku=None,
                        inventory_id=None,
                        available_qty=0,
                        unit_price=item.get('unit_price', 0),
                        is_available=False,
                        match_confidence=confidence,
                        status='not_found'
                    ))
            
            return results
            
        finally:
            session.close()
    
    def reserve_stock(self, items: List[InventoryResult]) -> bool:
        """
        Deduct stock for fulfilled items
        
        Args:
            items: List of InventoryResult (only in_stock items will be deducted)
            
        Returns:
            True if successful
        """
        session = self._get_session()
        
        try:
            for item in items:
                if item.is_available and item.inventory_id:
                    inv = session.query(Inventory).get(item.inventory_id)
                    if inv:
                        deduct_qty = min(item.requested_qty, inv.current_stock)
                        inv.current_stock -= int(deduct_qty)
            
            session.commit()
            return True
            
        except Exception as e:
            session.rollback()
            print(f"Error reserving stock: {e}")
            return False
        finally:
            session.close()
    
    def get_inventory_summary(self) -> Dict[str, Any]:
        """Get summary of inventory status"""
        session = self._get_session()
        
        try:
            total_items = session.query(Inventory).count()
            low_stock = session.query(Inventory).filter(
                Inventory.current_stock <= Inventory.reorder_level
            ).count()
            out_of_stock = session.query(Inventory).filter(
                Inventory.current_stock == 0
            ).count()
            
            return {
                'total_items': total_items,
                'low_stock_items': low_stock,
                'out_of_stock_items': out_of_stock
            }
        finally:
            session.close()


def get_inventory_manager() -> InventoryManager:
    """Factory function"""
    return InventoryManager()


# ============================================================
# TESTING
# ============================================================

if __name__ == "__main__":
    print("=" * 60)
    print("Inventory Manager Test")
    print("=" * 60)
    
    manager = InventoryManager()
    
    # Test summary
    print("\n[Inventory Summary]")
    summary = manager.get_inventory_summary()
    print(f"   Total items: {summary['total_items']}")
    print(f"   Low stock: {summary['low_stock_items']}")
    print(f"   Out of stock: {summary['out_of_stock_items']}")
    
    # Test matching with sample PO items
    print("\n[Testing Item Matching]")
    test_items = [
        {"name": "beaut 3601", "quantity": 3},
        {"name": "TLH225 L pot", "quantity": 1},
        {"name": "Filter ser 3", "quantity": 2},
        {"name": "random item xyz", "quantity": 5},
    ]
    
    results = manager.check_availability(test_items)
    
    for r in results:
        print(f"\n   Requested: {r.requested_item} x{r.requested_qty}")
        if r.matched_item:
            print(f"   -> Matched: {r.matched_item} (SKU: {r.matched_sku})")
            print(f"   -> Available: {r.available_qty}, Confidence: {r.match_confidence:.0%}")
            print(f"   -> Status: {r.status}")
        else:
            print(f"   -> No match found (confidence: {r.match_confidence:.0%})")
    
    print("\n" + "=" * 60)
    print("Test complete!")
    print("=" * 60)
