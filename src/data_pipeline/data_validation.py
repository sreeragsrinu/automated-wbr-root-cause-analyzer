import pandas as pd
import os

DATA_PATH = "data/raw"

print("=" * 65)
print("CART - DATA VALIDATION")
print("=" * 65)

# Load datasets
calendar = pd.read_csv(f"{DATA_PATH}/calendar.csv")

sales = pd.read_csv(
    f"{DATA_PATH}/sales_train_validation.csv"
)

prices = pd.read_csv(
    f"{DATA_PATH}/sell_prices.csv"
)

# 1. Calendar validation
print("\n1. CALENDAR VALIDATION")

print("Unique day identifiers:", calendar["d"].nunique())
print("Total calendar records:", len(calendar))
print("Duplicate day identifiers:", calendar["d"].duplicated().sum())

# 2. Sales validation
print("\n2. SALES VALIDATION")

print("Unique product-store records:", sales["id"].nunique())
print("Total sales records:", len(sales))

print(
    "Duplicate product-store combinations:",
    sales.duplicated(
        subset=["item_id", "store_id"]
    ).sum()
)

# 3. Daily sales columns
print("\n3. DAILY SALES VALIDATION")

daily_columns = [
    col for col in sales.columns
    if col.startswith("d_")
]

print("Number of daily sales columns:", len(daily_columns))

print("First day:", daily_columns[0])
print("Last day:", daily_columns[-1])

print(
    "Sales days missing from calendar:",
    len(set(daily_columns) - set(calendar["d"]))
)

# 4. Price validation
print("\n4. PRICE VALIDATION")

print("Total price records:", len(prices))

print(
    "Duplicate store-item-week combinations:",
    prices.duplicated(
        subset=["store_id", "item_id", "wm_yr_wk"]
    ).sum()
)

print("Zero or negative prices:", (prices["sell_price"] <= 0).sum())

print("Missing prices:", prices["sell_price"].isnull().sum())

# 5. Final result
print("\n" + "=" * 65)
print("DATA VALIDATION COMPLETED")
print("=" * 65)