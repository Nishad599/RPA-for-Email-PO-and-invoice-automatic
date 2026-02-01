import csv
import random
from faker import Faker

fake = Faker()

PRODUCT_CATEGORIES = [
    "Electronics", "Clothing", "Home & Kitchen", "Books", "Toys", "Sports", "Beauty", "Automotive", "Grocery", "Health"
]

NUM_ROWS = 10000

with open('data/inventory_synthetic.csv', 'w', newline='', encoding='utf-8') as csvfile:
    fieldnames = [
        'product_id', 'sku', 'product_name', 'category', 'unit_price', 'quantity', 'supplier', 'reorder_level', 'description'
    ]
    writer = csv.DictWriter(csvfile, fieldnames=fieldnames)
    writer.writeheader()
    for i in range(1, NUM_ROWS + 1):
        category = random.choice(PRODUCT_CATEGORIES)
        product_name = fake.word().capitalize() + ' ' + category[:-1] + f" {random.randint(1000, 9999)}"
        writer.writerow({
            'product_id': i,
            'sku': f"SKU{i:05d}",
            'product_name': product_name,
            'category': category,
            'unit_price': round(random.uniform(5, 500), 2),
            'quantity': random.randint(0, 1000),
            'supplier': fake.company(),
            'reorder_level': random.randint(10, 100),
            'description': fake.sentence(nb_words=8)
        })
print("Synthetic inventory data generated: data/inventory_synthetic.csv")
