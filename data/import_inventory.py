
import csv
import sys
import os
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))
from db_setup import Inventory, Base

import os
DB_PATH = f"sqlite:///{os.path.abspath(os.path.join(os.path.dirname(__file__), '..', 'inventory.db'))}"
CSV_PATH = 'data/inventory_synthetic.csv'

def import_inventory():
    engine = create_engine(DB_PATH)
    Base.metadata.bind = engine
    DBSession = sessionmaker(bind=engine)
    session = DBSession()
    with open(CSV_PATH, newline='', encoding='utf-8') as csvfile:
        reader = csv.DictReader(csvfile)
        for row in reader:
            item = Inventory(
                id=int(row['product_id']),
                item_name=row['product_name'],
                sku=row['sku'],
                current_stock=int(row['quantity']),
                reorder_level=int(row['reorder_level'])
            )
            session.merge(item)  # merge to avoid duplicate PK errors
        session.commit()
    print('Inventory data imported.')

if __name__ == '__main__':
    import_inventory()
