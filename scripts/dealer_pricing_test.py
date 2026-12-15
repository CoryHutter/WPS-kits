"""One-time test: what does WPS Dealer Pricing return for this account's token?
Reports only field names and how cost compares to standard pricing (as a %), never actual prices,
because this repo and its logs are public. Writes scripts/dealer-pricing-test-result.json."""
import json, sys, time, urllib.request
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))
from build_email_builder_data import get, API, TOKEN

SKUS = ["87-21001", "87-21003", "87-4364S", "49-2285"]  # Michelin Power 6 F/R, Shinko 505 rear, Fire Power CTZ7S
out = {"items": []}

# CORS check: would a dealer's browser be allowed to call the API directly?
try:
    req = urllib.request.Request(API + "/items?page[size]=1", method="GET",
                                 headers={"Authorization": "Bearer " + TOKEN, "Origin": "https://coryhutter.github.io"})
    with urllib.request.urlopen(req, timeout=60) as r:
        out["cors_allow_origin"] = r.headers.get("Access-Control-Allow-Origin")
except Exception as e:
    out["cors_error"] = str(e)[:200]

def pct(a, b):
    try:
        a, b = float(a), float(b)
        return round((a - b) / b * 100, 1) if b else None
    except Exception:
        return None

for sku in SKUS:
    row = {"sku": sku}
    try:
        it = get(f"/items/crutch/{sku}")["data"]
        row["item_price_fields"] = sorted(k for k in it if "price" in k or "cost" in k)
        std = it.get("standard_dealer_price"); lp = it.get("list_price")
        dp = None
        for _ in range(6):
            req = urllib.request.Request(f"{API}/dealer-pricing/{it['id']}",
                                         headers={"Authorization": "Bearer " + TOKEN, "Accept": "application/json"})
            with urllib.request.urlopen(req, timeout=60) as r:
                code = r.status; body = json.load(r)
            if code == 200:
                dp = body; break
            time.sleep(10)
        if dp is None:
            row["dealer_pricing"] = "no 200 response"
        else:
            d = dp.get("data", dp)
            if isinstance(d, list): d = d[0] if d else {}
            row["dealer_pricing_fields"] = sorted(d.keys()) if isinstance(d, dict) else str(type(d))
            nums = {k: v for k, v in (d.items() if isinstance(d, dict) else []) if "price" in k or "cost" in k}
            row["dealer_price_vs_standard_pct"] = {k: pct(v, std) for k, v in nums.items()}
            row["dealer_price_vs_list_pct"] = {k: pct(v, lp) for k, v in nums.items()}
    except Exception as e:
        row["error"] = str(e)[:200]
    out["items"].append(row)

Path(__file__).with_name("dealer-pricing-test-result.json").write_text(json.dumps(out, indent=1))
print("done")
