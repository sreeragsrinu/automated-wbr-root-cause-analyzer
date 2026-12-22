import pandas as pd
import os

DATA_PATH = "data/raw"
OUTPUT_PATH = "reports/data_profiling_report.txt"

files = [
    "calendar.csv",
    "sales_train_validation.csv",
    "sales_train_evaluation.csv",
    "sell_prices.csv",
    "sample_submission.csv"
]

os.makedirs("reports", exist_ok=True)

with open(OUTPUT_PATH, "w", encoding="utf-8") as report:

    report.write("CART - DATASET PROFILING REPORT\n")
    report.write("=" * 60 + "\n")

    for file in files:

        file_path = os.path.join(DATA_PATH, file)

        report.write(f"\n\nDATASET: {file}\n")
        report.write("-" * 60 + "\n")

        if not os.path.exists(file_path):
            report.write("ERROR: File not found!\n")
            continue

        df = pd.read_csv(file_path)

        report.write(f"Rows: {df.shape[0]:,}\n")
        report.write(f"Columns: {df.shape[1]:,}\n")
        report.write(f"Duplicate rows: {df.duplicated().sum():,}\n")

        report.write("\nColumn names:\n")
        report.write(str(df.columns[:12].tolist()) + "\n")

        report.write("\nData types:\n")
        report.write(str(df.dtypes.value_counts().to_dict()) + "\n")

        report.write("\nMissing values:\n")
        missing = df.isnull().sum()
        missing = missing[missing > 0]

        if missing.empty:
            report.write("No missing values found.\n")
        else:
            report.write(str(missing.head(15)) + "\n")

        report.write("\nSample records:\n")
        report.write(df.iloc[:3, :10].to_string(index=False) + "\n")

print("Dataset profiling completed.")
print(f"Report saved to: {OUTPUT_PATH}")