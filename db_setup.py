from sqlalchemy import create_engine, Column, Integer, String, Float, DateTime, ForeignKey
from sqlalchemy.ext.declarative import declarative_base
from sqlalchemy.orm import sessionmaker, relationship
from datetime import datetime

Base = declarative_base()

class Inventory(Base):
    __tablename__ = 'inventory'
    id = Column(Integer, primary_key=True)
    item_name = Column(String, nullable=False)
    sku = Column(String, nullable=True)
    current_stock = Column(Integer, nullable=False)
    reorder_level = Column(Integer, nullable=False)

class StockHistory(Base):
    __tablename__ = 'stock_history'
    id = Column(Integer, primary_key=True)
    item_id = Column(Integer, ForeignKey('inventory.id'))
    stock_count = Column(Integer, nullable=False)
    timestamp = Column(DateTime, default=datetime.utcnow)
    item = relationship('Inventory')

class Orders(Base):
    __tablename__ = 'orders'
    id = Column(Integer, primary_key=True)
    customer = Column(String, nullable=False)
    total_val = Column(Float, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)

# DB setup
if __name__ == '__main__':
    engine = create_engine('sqlite:///inventory.db')
    Base.metadata.create_all(engine)
    print('Database and tables created.')
