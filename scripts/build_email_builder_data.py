"""Refresh the Email Builder's parts data from the WPS API.

Runs on GitHub's servers (see .github/workflows/refresh-email-builder.yml).
Needs the WPS API token in the WPS_API_TOKEN environment variable.
Writes email-builder/data/{meta.json, vehicles.json, m/<make>.json} and the part-number
lookup index email-builder/data/sku/<first 3 characters>.json (every WPS part, any brand).
Run with --index-only to rebuild just the lookup index from the data already saved (no token needed).
The brand list is taken from the current meta.json, so it stays as set up.
"""
import json, os, re, sys, time, urllib.parse, urllib.request
from datetime import datetime, timezone, timedelta
from pathlib import Path

API = os.environ.get("WPS_API_BASE", "https://api.wps-inc.com").rstrip("/")
TOKEN = os.environ.get("WPS_API_TOKEN", "").strip()
DATA = Path(__file__).resolve().parent.parent / "email-builder" / "data"
PAGE = 500


def get(path, params=None, tries=5):
    url = API + path + ("?" + urllib.parse.urlencode(params, safe="[],") if params else "")
    for n in range(tries):
        try:
            req = urllib.request.Request(url, headers={"Authorization": "Bearer " + TOKEN, "Accept": "application/json"})
            with urllib.request.urlopen(req, timeout=120) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            if e.code in (401, 403):
                sys.exit(f"WPS API refused the token ({e.code}). Check the WPS_API_TOKEN secret.")
            if n == tries - 1 or e.code < 429 and e.code != 408:
                raise
        except Exception:
            if n == tries - 1:
                raise
        time.sleep(5 * (n + 1))


def get_all(path, params=None):
    params = dict(params or {}, **{"page[size]": PAGE})
    out = []
    while True:
        j = get(path, params)
        out += j.get("data", [])
        nxt = ((j.get("meta") or {}).get("cursor") or {}).get("next")
        if not nxt:
            return out
        params["page[cursor]"] = nxt


def rel(obj, name):
    d = (obj.get(name) or {}).get("data")
    return d


# Sorts a vehicle model into Dirt (D), Street (S), UTV (U), ATV (A), Snowmobile (W) or Scooter (C)
# from the WPS category names on the model. Blank when WPS has no category.
TYPE_WORDS = [("W", ("snow",)), ("C", ("scooter", "moped")), ("U", ("utv", "side x side", "side-by-side", "side by side", "sxs", "sxs")),
              ("A", ("atv",)), ("D", ("offroad", "off-road", "off road", "dirt", "motocross", "mx", "enduro")),
              ("S", ("street", "v-twin", "vtwin", "cruiser", "touring", "sport bike", "sportbike", "metric"))]


def vehicle_type(names):
    low = [n.lower() for n in names]
    # A model can be in more than one (a dual sport is Dirt and Street), so keep every match.
    return "".join(code for code, words in TYPE_WORDS if any(w in n for n in low for w in words))


def img_url(im):
    if not im:
        return ""
    url = "/".join(str(im.get(k) or "").strip("/") for k in ("domain", "path", "filename"))
    url = re.sub(r"/+", "/", url)
    return url if url.startswith("http") else "https://" + url


def slug(s):
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")


def item_row(it, b):
    inv = rel(it, "inventory") or {}
    imgs = rel(it, "images") or []
    prod = rel(it, "product") or {}
    return {
        "b": b, "s": it.get("sku", ""), "n": (it.get("name") or "").strip(),
        "p": (prod.get("name") or "").strip(), "st": it.get("status") or "",
        "lp": str(it.get("list_price") or ""),
        "q": int(inv.get("total") or 0), "qi": int(inv.get("in_warehouse") or 0),
        "img": img_url(imgs[0] if imgs else None),
        "m": (it.get("supplier_product_id") or "").strip(),  # manufacturer's part # (dealer-side search only)
        "t": (it.get("product_type") or "").strip(),          # WPS category, e.g. Exhaust, Windshield (Shop by category)
    }


# KFI plow section: mounts/push tubes show only on machines they fit; these show on every machine.
PLOW_FIT = {"Front Mount Plows", "ATV Mid Plow Mount Kit", "UTV Plow Mount Kit", "Universal ATV Plow Mount",
            "Plow Push Tube", "Plow Push Tube UTV Pro 2.0", "UTV Pro 2.0 Plow Push Tube Kit", "UTV Plow Actuator Bracket Kit",
            "Plow Manual Lift Kit", "UTV Plow Lift Kit", "UTV Plow Lever Lift Kit"}
PLOW_ANY = {"Straight Blade", "UTV Pro Poly Snow Blade", "Lightweight Flex Blade", "Hybrid Plow System",
            "HIGH VIS PRO-POLY PLOW", "Plow Wear Bar", "Plow Markers", "Plow End Markers", "Plow Rubber Flap Kit",
            "72\" Plow Flap Kit", "Plow Skid Kit", "Plow Blade Skid", "Plow Curb Guards"}


def kfi_plow_items(key, kfi_rows, vehicles):
    chart_path = DATA / "plow-chart-fit.json"
    chart = json.loads(chart_path.read_text()) if chart_path.exists() else {}
    out = []
    for it in kfi_rows:
        if (it.get("status") or "").upper() == "NLA":
            continue
        prod = ((rel(it, "product") or {}).get("name") or "").strip()
        if prod in PLOW_ANY:
            out.append(item_row(it, key))
        elif prod in PLOW_FIT:
            vids = {v["id"] for v in (rel(it, "vehicles") or [])} | set(chart.get(it.get("sku"), []))
            vids = sorted(v for v in vids if v in vehicles)
            if vids:
                out.append(dict(item_row(it, key), v=vids))
    return out


def refresh_universal(kfi_rows=None, vehicles=None):
    """Universal products (Cardo by part number, KFI plow parts) from universal-config.json."""
    cfg_path, out_path = DATA / "universal-config.json", DATA / "universal.json"
    if not cfg_path.exists():
        return
    cfg = json.loads(cfg_path.read_text())
    old = {it["b"] + "|" + it["s"]: it for it in json.loads(out_path.read_text())["items"]} if out_path.exists() else {}
    items = []
    for g in cfg["groups"]:
        if g.get("source") == "kfi_plow":
            if kfi_rows is None:
                items += [it for it in old.values() if it.get("b") == g["key"]]
            else:
                items += kfi_plow_items(g["key"], kfi_rows, vehicles)
            continue
        for sku in g.get("skus", []):
            try:
                rows = get("/items", {"filter[sku]": sku, "include": "inventory,images,product"}).get("data", [])
            except Exception as e:
                rows = []
                print(f"  ! {sku}: {e}", flush=True)
            if rows and (rows[0].get("status") or "").upper() != "NLA":
                items.append(item_row(rows[0], g["key"]))
            elif g["key"] + "|" + sku in old and not rows:
                items.append(old[g["key"] + "|" + sku])  # keep last known if WPS didn't answer
            else:
                print(f"  ! {sku} not found or no longer available", flush=True)
    out_path.write_text(json.dumps({"items": items}, separators=(",", ":")))
    print(f"Universal products: {len(items)}", flush=True)


def sku_key(s):
    return re.sub(r"[^A-Z0-9]", "", str(s).upper())


def write_sku_index(rows):
    rows = list(rows)
    """Split parts into small files by the first 3 characters of the part # so a lookup loads ~one tiny file."""
    chunks = {}
    for r in rows:
        k = sku_key(r.get("s"))
        if len(k) < 3:
            continue
        row = {x: r[x] for x in ("b", "s", "n", "p", "st", "lp", "q", "qi", "img", "m") if x in r and r[x] != ""}
        chunks.setdefault(k[:3], {})[k] = row
    out = DATA / "sku"
    out.mkdir(exist_ok=True)
    for p in out.glob("*.json"):
        p.unlink()
    for f, m in chunks.items():
        (out / (f + ".json")).write_text(json.dumps(m, separators=(",", ":")))
    print(f"Part-number index: {sum(len(m) for m in chunks.values())} parts in {len(chunks)} files", flush=True)
    write_search_index(rows)


def write_search_index(rows):
    """One small text file for searching by description: brands on line 1, then sku<TAB>brand#<TAB>name<TAB>product<TAB>stock<TAB>manufacturer part #."""
    brands, lines, seen = [], [], set()
    bidx = {}
    clean = lambda t: re.sub(r"[\t\r\n]+", " ", str(t or "")).strip()
    for r in rows:
        sku = clean(r.get("s"))
        if not sku or sku in seen:
            continue
        seen.add(sku)
        b = clean(r.get("b"))
        if b not in bidx:
            bidx[b] = len(brands)
            brands.append(b)
        n, pr = clean(r.get("n")), clean(r.get("p"))
        if pr and pr.lower() in n.lower():
            pr = ""
        lines.append(f"{sku}\t{bidx[b]}\t{n}\t{pr}\t{int(r.get('q') or 0)}\t{clean(r.get('m'))}")
    (DATA / "search.txt").write_text("\t".join(brands) + "\n" + "\n".join(lines))
    print(f"Search index: {len(lines)} parts", flush=True)


def index_from_saved():
    rows = {}
    if "--from-sku" in sys.argv and (DATA / "sku").exists():
        for p in (DATA / "sku").glob("*.json"):
            rows.update({r["s"]: r for r in json.loads(p.read_text()).values()})
        return write_sku_index(rows.values())
    for p in (DATA / "m").glob("*.json"):
        for it in json.loads(p.read_text()):
            rows[it["s"]] = it
    uni = DATA / "universal.json"
    if uni.exists():
        for it in json.loads(uni.read_text())["items"]:
            rows.setdefault(it["s"], it)
    write_sku_index(rows.values())


def full_catalog(brand_names):
    """Every WPS item (all brands), for the "Add any part by WPS part #" box."""
    rows = []
    for it in get_all("/items", {"include": "inventory,images,product", "fields[inventory]": "total,in_warehouse"}):
        if (it.get("status") or "").upper() == "NLA":
            continue
        rows.append(item_row(it, brand_names.get(it.get("brand_id"), "")))
    return rows


def main():
    if "--index-only" in sys.argv:
        return index_from_saved()
    if not TOKEN:
        sys.exit("WPS_API_TOKEN is not set.")
    old_meta = json.loads((DATA / "meta.json").read_text())
    wanted = old_meta["brands"]

    print("Loading makes, models, years and vehicles…", flush=True)
    makes = {m["id"]: m["name"] for m in get_all("/vehiclemakes")}
    try:
        models = {m["id"]: m for m in get_all("/vehiclemodels", {"include": "taxonomyterms"})}
    except Exception as e:
        print(f"  ! could not load model types ({e}); loading models without them", flush=True)
        models = {m["id"]: m for m in get_all("/vehiclemodels")}
    mtype, raw = {}, {}
    for mid, mo in models.items():
        names = sorted({(t.get("name") or "").strip() for t in (rel(mo, "taxonomyterms") or []) if isinstance(t, dict)} - {""})
        raw[" | ".join(names) or "(none)"] = raw.get(" | ".join(names) or "(none)", 0) + 1
        mtype[mid] = vehicle_type(names)
    years = {y["id"]: y["name"] for y in get_all("/vehicleyears")}
    vehicles = {}
    for v in get_all("/vehicles"):
        mo = models.get(v.get("vehiclemodel_id"))
        yr = years.get(v.get("vehicleyear_id"))
        mk = makes.get(mo.get("vehiclemake_id")) if mo else None
        if mo and yr and mk:
            vehicles[v["id"]] = (int(yr), mk.strip(), mo["name"].strip(), mtype.get(mo["id"], ""))
    print(f"  {len(vehicles)} vehicles", flush=True)
    (DATA / "vehicle-types-raw.json").write_text(json.dumps(dict(sorted(raw.items(), key=lambda x: -x[1])), indent=0))
    print("  model types:", dict(sorted(raw.items(), key=lambda x: -x[1])[:25]), flush=True)

    brand_ids = {b["name"].strip().upper(): b["id"] for b in get_all("/brands")}
    items, kfi_rows = [], None
    for name in wanted:
        bid = brand_ids.get(name.upper())
        if not bid:
            print(f"  ! brand not found in WPS: {name}", flush=True)
            continue
        rows = get_all("/items", {
            "filter[brand_id]": bid,
            "include": "vehicles,inventory,images,product",
            "fields[vehicles]": "id",
            "fields[inventory]": "total,in_warehouse",
        })
        if name.upper() == "KFI":
            kfi_rows = rows
        n = 0
        for it in rows:
            if (it.get("status") or "").upper() == "NLA":
                continue
            vids = [v["id"] for v in (rel(it, "vehicles") or []) if v["id"] in vehicles]
            if not vids:
                continue
            items.append(dict(item_row(it, name), v=vids))
            n += 1
        print(f"  {name}: {n} parts", flush=True)

    # Safety check: don't replace good data with a broken pull.
    old_count = sum(len(json.loads(p.read_text())) for p in (DATA / "m").glob("*.json"))
    new_count = sum(len({vehicles[v][1] for v in it["v"]}) for it in items)
    print(f"Part rows: before {old_count}, now {new_count}", flush=True)
    if new_count < old_count * 0.6:
        sys.exit("New pull is much smaller than the last one. Keeping the old data.")

    by_make, used = {}, set()
    for it in items:
        groups = {}
        for v in it["v"]:
            groups.setdefault(vehicles[v][1], []).append(v)
        for mk, vids in groups.items():
            by_make.setdefault(mk, []).append(dict(it, v=sorted(vids)))
            used.update(vids)

    if kfi_rows is None and "KFI" in brand_ids:
        kfi_rows = get_all("/items", {"filter[brand_id]": brand_ids["KFI"], "include": "vehicles,inventory,images,product",
                                      "fields[vehicles]": "id", "fields[inventory]": "total,in_warehouse"})
    refresh_universal(kfi_rows, vehicles)

    out_dir = DATA / "m"
    for p in out_dir.glob("*.json"):
        p.unlink()
    make_files = {}
    for mk in sorted(by_make, key=lambda m: -len(by_make[m])):
        fn = slug(mk) + ".json"
        make_files[mk] = fn
        (out_dir / fn).write_text(json.dumps(by_make[mk], separators=(",", ":")))

    vlist = sorted(([vid, *vehicles[vid]] for vid in used), key=lambda x: (-x[1], x[2], x[3]))
    (DATA / "vehicles.json").write_text(json.dumps(vlist, separators=(",", ":")))
    today = datetime.now(timezone(timedelta(hours=-6)))
    meta = {"updated": today.strftime("%b %-d, %Y"), "brands": wanted, "makeFiles": make_files}
    (DATA / "meta.json").write_text(json.dumps(meta, separators=(",", ":")))
    print(f"Done: {len(vlist)} bikes, {len(make_files)} makes.", flush=True)

    print("Loading the full WPS catalog for part-number lookup…", flush=True)
    try:
        names = {}
        for b in get_all("/brands"):
            names[b["id"]] = b["name"].strip().upper()
        cat = full_catalog(names)
        if len(cat) < 1000:
            raise RuntimeError(f"only {len(cat)} items came back")
        write_sku_index(cat)
    except Exception as e:
        print(f"  ! Full catalog failed ({e}); using the parts already saved instead.", flush=True)
        index_from_saved()


if __name__ == "__main__":
    main()
