"""Print the native AkShare SSE ETF share response for a requested date.

Run from the project root:
    .\\.venv\\Scripts\\python.exe scripts\\tests\\test_akshare_sse_etf_shares.py 20261204
"""

import sys

import akshare as ak


trade_date = sys.argv[1] if len(sys.argv) > 1 else "20261204"
result = ak.fund_etf_scale_sse(date=trade_date)

print(f"AkShare version: {ak.__version__}")
print(f"Requested date: {trade_date}")
print(f"Returned shape: {result.shape}")
print(f"Returned columns: {list(result.columns)}")
print("\nAkShare return value:")
print(result.to_string(index=False))

print("\nRows for fund_code 510300:")
if "基金代码" in result.columns:
    matched = result[result["基金代码"].astype(str).str.contains("510300", regex=False)]
    if matched.empty:
        print("<no matching row>")
    else:
        print(matched.to_string(index=False))
else:
    print("<基金代码 column not present>")
