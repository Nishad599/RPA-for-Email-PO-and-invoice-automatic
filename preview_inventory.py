from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from db_setup import Inventory, Base

DB_PATH = 'sqlite:///inventory.db'

engine = create_engine(DB_PATH)
Base.metadata.bind = engine
DBSession = sessionmaker(bind=engine)
session = DBSession()

print("First 10 rows from Inventory:")
for item in session.query(Inventory).limit(10):
    print(f"ID: {item.id}, Name: {item.item_name}, SKU: {item.sku}, Stock: {item.current_stock}, Reorder Level: {item.reorder_level}")
