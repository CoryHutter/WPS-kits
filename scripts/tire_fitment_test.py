"""One-time test: does the WPS API know stock tire sizes, and which tires fit a CRF450R?
Writes scripts/tire-test-result.json. Runs on GitHub (see .github/workflows/tire-fitment-test.yml)."""
import json, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))
from build_email_builder_data import get, get_all, rel

OUT = Path(__file__).parent / "tire-test-result.json"
V = json.loads((Path(__file__).parent.parent / "email-builder/data/vehicles.json").read_text())
picks = [v for v in V if v[2] == "Honda" and v[3] == "CRF450R" and v[1] in (2025, 2021, 2017, 2009)]
result = {}
for vid, year, make, model, _ in picks:
    row = {"vehicle_id": vid}
    try:
        av = get(f"/vehicles/{vid}/attributevalues", {"include": "attributekey", "page[size]": 500})
        row["specs"] = [{"key": ((rel(a, "attributekey") or {}).get("name")), "value": a.get("name")} for a in av.get("data", [])]
    except Exception as e:
        row["specs_error"] = str(e)
    try:
        items = get_all(f"/vehicles/{vid}/items", {"include": "brand,product,inventory"})
        row["parts_total"] = len(items)
        tires = []
        for it in items:
            name = (it.get("name") or "")
            prod = ((rel(it, "product") or {}).get("name") or "")
            if "TIRE" in name.upper() or "tire" in prod.lower():
                tires.append({"brand": (rel(it, "brand") or {}).get("name"), "sku": it.get("sku"), "name": name,
                              "stock": int((rel(it, "inventory") or {}).get("total") or 0)})
        row["tires"] = sorted(tires, key=lambda t: (t["brand"] or "", t["name"]))
    except Exception as e:
        row["items_error"] = str(e)
    result[f"{year} {make} {model}"] = row
OUT.write_text(json.dumps(result, indent=1))
print(json.dumps({k: {"specs": len(v.get("specs", [])), "tires": len(v.get("tires", []))} for k, v in result.items()}))
