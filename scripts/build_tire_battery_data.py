"""Builds the Pitboard's tire and battery data from files already in the repo.

Inputs
  email-builder/data/stock-tire-sizes.json   stock front/rear sizes per bike (from Michelin fitment)
  email-builder/data/dunlop-fitment.json     stock sizes + Dunlop's recommended/original tires, 2017+ bikes (Dunlop tire finder)
  email-builder/data/vehicles.json + sku/    WPS bikes and the whole WPS catalog (nightly refresh)
  scripts/battery-finder-source.json         Yuasa 2026 application guide fitment (from the Battery Finder)
Outputs
  email-builder/data/tires.json      tire rules per bike + every WPS street tire in those sizes, tagged by type
  email-builder/data/batteries.json  WPS bike id -> Yuasa battery codes, and code -> WPS battery SKUs
  scripts/tire-type-review.txt       tire models we could not tag (for Cory to review)
No dealer costs are written anywhere: this repo is public.
"""
import json, glob, re
from pathlib import Path
from collections import defaultdict

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "email-builder" / "data"

# ---------- tire types ----------
# First match wins. Order matters (track before hyper, etc.).
TIRE_TYPES = [
    ("track",     r"SLICK|POWER CUP|PERFORMANCE SLICK|\b008 RACE|RAIN\b|HOOK-UP|DRAG|DIRT TRACK|SUPERMOTO|SUPER MOTO"),
    ("hyper",     r"Q5S|Q5A|SPORTMAX Q5|POWER GP2|POWER 2CT|PILOT POWER 2CT|HYPERSPORT|RACING STREET|\bRS1[0-2]\b|\b003 STEALTH|\b010 APEX|\b006 PODIUM"),
    ("sporttour", r"ROAD ?5|ROAD ?6|PILOT ROAD|ROAD W|ROADSMART|SPORT TOURING|\bT3[1-3]\b|\b009 RAVEN|SE890|JOURNEY"),
    ("sport",     r"POWER ?[56]\b|POWER 6|GPR-?300|ROADSPORT|PILOT STREET|SCORCHER SPORT|\b005 ADVANCE|\b011 VERGE|\b016 VERGE|\b017 PEAK|BT46|D207|D250|K591|SR880"),
    ("dualsport", r"D60[56]|EN92|K270|\b244\b|TRAIL WING|GP-?1\b|\bT63\b|K60|DUAL ?SPORT|TRAILMAX(?! MISSION| RAID| META)"),
    ("offroad",   r"GEOMAX|MX3[34]|MX53|MX14|MX12|AT8[12]|EN91|D95[23]|D739|D803|STARCROSS|\bTRACKER\b|MOTOCROSS|\b216MX\b|\b52[05]\b|\b54[06]\b|M5B|M7RR|M12\b|DESERT|\bVE-?3[37]|\bS12\b|OFF-?ROAD|\bMX\b"),
    ("scooter",   r"SCOOT|K330|D306|SR ?56[0-9]|CITY ?GRIP|CITY ?PRO|\bS83\b"),
    ("adventure", r"MUTANT|TRAILMAX|ANAKEE|ADVENTURE|\bA41\b|AX41|AT41|E80[45]|\b705\b|TRAIL WING|GS-23|WF-920"),
    ("cruiser",   r"COMMANDER|AMERICAN ELITE|ELITE 4|\bD40[1-8]\b|D423|SCORCHER (11|21|31)|BATTLECRUISE|EXEDRA|BATTLEWING|SR ?777|SR ?999|LONG HAUL|\b230 TOUR|SMOKE BOMB|STEALTH-D|SR73[3-5]|SR74[01]|712|ROAD CLASSIC|AE2|RX-01|RS-310"),
]
TYPE_RX = [(k, re.compile(p)) for k, p in TIRE_TYPES]
TYPE_LABEL = {"offroad": "Off-road", "dualsport": "Dual sport", "scooter": "Scooter", "hyper": "Hypersport", "sport": "Sport", "sporttour": "Sport touring", "track": "Track only",
              "cruiser": "Cruiser / touring", "adventure": "Adventure"}
# Which tire types suit each kind of bike, best first. Track tires show only for hypersport bikes, labeled.
CLASS_TYPES = {"hyper": ["hyper", "sport", "track"], "sport": ["sport", "hyper", "sporttour"],
               "sporttour": ["sporttour", "sport"], "cruiser": ["cruiser"], "bagger": ["cruiser"],
               "adventure": ["adventure", "sporttour", "dualsport"], "dualsport": ["dualsport", "adventure", "offroad"],
               "offroad": ["offroad"], "scooter": ["scooter"]}

SIZE_RX = re.compile(r"(\d{2,3})/(\d{2,3})\s*-?\s*(ZR|R|B|-)?\s*-?\s*(\d{2})\b")
ALPHA_RX = re.compile(r"\b(M[A-Z])\s?(\d{2})\s?[A-Z]?-?(\d{2})\b")   # Harley-style alpha sizes, e.g. MT90B16, MU85B16
def size_key(s):
    m = SIZE_RX.search(s.upper())
    if m: return f"{m.group(1)}/{m.group(2)}-{m.group(4)}"
    a = ALPHA_RX.search(s.upper())
    return f"{a.group(1)}{a.group(2)}-{a.group(3)}" if a else None

# ---------- which WPS bikes each stock-size entry covers ----------
# make, model regex (on WPS model name), first year, last year, bike class -- one per stock-tire-sizes.json entry, same order
BIKE_RULES = {
    ("Yamaha", "YZF-R6", "2017-2020"):        (r"^YZF-R6\b", "hyper"),
    ("Yamaha", "YZF-R6", "2003-2004"):        (r"^YZF-R6\b", "hyper"),
    ("Yamaha", "YZF-R1", "2015-2026"):        (r"^YZF-R1(S)?$", "hyper"),
    ("Yamaha", "YZF-R1M", "2015-2026"):       (r"^YZF-R1M$", "hyper"),
    ("Yamaha", "MT-09", "2021-2026"):         (r"^MT-09", "sport"),
    ("Yamaha", "MT-07", "2014-2026"):         (r"^MT-07", "sport"),
    ("Yamaha", "XSR700", "2018-2026"):        (r"^XSR700", "sport"),
    ("Yamaha", "Tracer 7 GT", "2021-2026"):   (r"TRACER ?7", "sporttour"),
    ("Honda", "CB1000R", "2018-2026"):        (r"^CB1000R", "sport"),
    ("Honda", "Rebel 500", "2017-2026"):      (r"REBEL 500", "cruiser"),
    ("Honda", "Rebel 1100", "2021-2026"):     (r"REBEL 1100", "cruiser"),
    ("Kawasaki", "Ninja 650", "2012-2026"):   (r"NINJA 650", "sport"),
    ("Kawasaki", "Ninja ZX-4R / ZX-4RR", "2023-2026"): (r"ZX-?4R", "sport"),
    ("Kawasaki", "Ninja 500 / Z500", "2024-2026"):     (r"NINJA 500|^Z500", "sport"),
    ("Kawasaki", "Z900", "2018-2026"):        (r"^Z900( ABS| SE ABS)?$", "sport"),
    ("Kawasaki", "Z900RS", "2018-2026"):      (r"^Z900 ?RS", "sport"),
    ("Kawasaki", "Ninja 1000SX", "2020-2026"):(r"NINJA 1000 ?SX", "sporttour"),
    ("Kawasaki", "Ninja H2", "2015-2026"):    (r"^NINJA H2( CARBON)?$", "hyper"),
    ("Kawasaki", "Ninja ZX-10R", "2004-2005"):(r"ZX-?10R", "hyper"),
    ("Suzuki", "GSX-R600", "2001-2025"):      (r"^GSX-R600", "hyper"),
    ("Suzuki", "GSX-R1000", "2017-2026"):     (r"^GSX-R1000", "hyper"),
    ("Suzuki", "GSX-R1000", "2012"):          (r"^GSX-R1000", "hyper"),
    ("Suzuki", "Hayabusa", "1999-2007"):      (r"HAYABUSA", "hyper"),
    ("Suzuki", "SV650", "2017-2026"):         (r"^SV650", "sport"),
    ("Suzuki", "V-Strom 650", "2020"):        (r"V-STROM", "adventure"),
    ("Harley-Davidson", "Street Glide (FLHX)", "2021"): (r"^FLHX ", "bagger"),
    ("Harley-Davidson", "Street Glide / Road Glide (2024+)", "2024-2026"): (r"STREET GLIDE|ROAD GLIDE", "bagger"),
    ("Harley-Davidson", "Road Glide Custom (FLTRX)", "2011-2023"): (r"^FLTRX ", "bagger"),
    ("Harley-Davidson", "Road Glide Limited / Glide Limited", "2020-2026"): (r"^FLTRK|ROAD GLIDE LIMITED", "bagger"),
    ("BMW", "G 310 R", "2017-2026"):          (r"^G ?310 ?R$", "sport"),
}
WPS_MAKE = {"Harley-Davidson": "Harley Davidson"}

def years(s):
    a, _, b = s.partition("-"); return int(a), int(b or a)

# MAP (minimum advertised) prices from the Dunlop, Michelin and Bridgestone MAP files, by WPS part #
_mf = ROOT / "scripts" / "tire-map-prices.json"
TIRE_MAP = json.loads(_mf.read_text())["map"] if _mf.exists() else {}
extra_mp = {}

def build_tires(rows, vehicles):
    stock = json.loads((DATA / "stock-tire-sizes.json").read_text())["bikes"]
    rules, by_vid = [], {}
    for e in stock:
        rx, cls = BIKE_RULES[(e["make"], e["model"], e["years"])]
        y0, y1 = years(e["years"])
        mk = WPS_MAKE.get(e["make"], e["make"])
        rule = {"f": size_key(e["front"]), "r": size_key(e["rear"]), "fl": e["front"], "rl": e["rear"],
                "cls": cls, "name": f'{e["make"]} {e["model"]}', "note": e.get("note", ""), "src": e["source"]}
        idx = len(rules); rules.append(rule)
        crx = re.compile(rx, re.I)
        for vid, y, vmk, model, *_ in vehicles:
            if vmk == mk and y0 <= y <= y1 and crx.search(model):
                # a narrower year range wins over a wider one (e.g. 2021 FLHX over 2011-2023)
                old = by_vid.get(vid)
                if old is None or (y1 - y0) < rules[old]["span"]:
                    by_vid[vid] = idx
        rule["span"] = y1 - y0
    for r in rules: r.pop("span", None)
    n_mich = len(by_vid)
    add_dunlop(rules, by_vid, vehicles)
    sizes = {r["f"] for r in rules} | {r["r"] for r in rules}
    tires, review = [], defaultdict(int)
    for r in rows:
        n = r["n"].upper()
        if not n.startswith("TIRE") or r.get("st") in ("NLA", "DSC"): continue
        k = size_key(n)
        if k not in sizes: continue
        hay = (r.get("p") or "") .upper() + " " + n
        t = next((k2 for k2, rx in TYPE_RX if rx.search(hay)), None)
        if not t:
            review[f'{r["b"]} | {r.get("p") or n}'] += 1; continue
        pos = "F" if " FRONT" in n or re.search(r"\bF\b", n) else "R" if " REAR" in n or re.search(r"\bR\b", n) else "FR"
        mp = TIRE_MAP.get(r["s"])
        if mp: extra_mp[r["s"]] = mp
        tires.append({"s": r["s"], "b": r["b"], "n": r["n"], "p": r.get("p", ""), "lp": r.get("lp"), "q": r.get("q", 0),
                      "st": r.get("st", ""), "img": r.get("img", ""), "z": k, "pos": pos, "t": t, **({"mp": mp} if mp else {})})
    out = {"about": "Stock tire sizes from Michelin fitment and the Dunlop tire finder; WPS tires matched by size and tire type.",
           "types": TYPE_LABEL, "classTypes": CLASS_TYPES, "rules": rules,
           "bikes": {str(v): i for v, i in by_vid.items()}, "tires": tires}
    (DATA / "tires.json").write_text(json.dumps(out, separators=(",", ":")))
    (ROOT / "scripts" / "tire-type-review.txt").write_text(
        "Tire models in the stock sizes that are not tagged with a type (they are left out of the Pitboard):\n" +
        "\n".join(f"{k}  ({n})" for k, n in sorted(review.items())) + "\n")
    return len(by_vid), len(tires), len(review)

# ---------- Dunlop fitment (fills every 2017+ bike that Michelin's list doesn't cover) ----------
def _n(s): return re.sub(r"[^A-Z0-9]", "", s.upper())
def _strip(s): return re.sub(r"(ABS|NONABS|SE|SPECIALEDITION)$", "", s)

# A WPS model may only add these trim words to a Dunlop model name (same wheels); anything else must match exactly.
TRIM_OK = re.compile(r"^(SP|S|LE|PRO|FACTORY|LIMITED|LIMITEDEDITION|SPECIAL|SPECIALEDITION|TRIPLEBLACK|TROPHY|DLX|DELUXE|MIDNIGHT|CARBON|STEALTH|OPTION719\w*|MONSTERENERGY\w*|WORLDGP\w*|60TH\w*|ANNIVERSARY\w*)?$")

MAKE_NAME = {"bmw": "BMW", "cf-moto": "CFMOTO", "csc": "CSC", "ktm": "KTM", "mv-agusta": "MV Agusta"}

def add_dunlop(rules, by_vid, vehicles):
    f = ROOT / "scripts" / "dunlop-fitment-raw.txt"
    if not f.exists(): return
    by_make = defaultdict(list)
    for line in f.read_text().splitlines():
        if not line.strip() or line.startswith("#"): continue
        mk, mo, yr, front, rear, rec, oem = (line.split("^") + [""] * 7)[:7]
        ys = [int(y) for y in re.findall(r"\d{4}", yr)]; y0, y1 = min(ys), max(ys)
        fk, rk = size_key(front), size_key(rear)
        if not fk or not rk: continue
        cls = next((k for k, rx in TYPE_RX if rx.search(rec.upper())), None)
        if cls == "track": cls = "hyper"
        if cls not in CLASS_TYPES: continue
        code, _, name = mo.partition(" - ")
        by_make[_n(mk)].append({"y0": y0, "y1": y1, "code": _n(code), "name": _strip(_n(name or code)), "full": _strip(_n(code + name)),
            "rule": {"f": fk, "r": rk, "fl": front, "rl": rear, "cls": cls, "name": f"{MAKE_NAME.get(mk, mk.title())} {(name or code).strip()}",
                     "note": "", "src": "Dunlop 2026 fitment guide", "dl": [rec] if rec else []}})
    idx_of = {}
    for vid, y, vmk, model, *_ in vehicles:
        if vid in by_vid: continue
        cands = by_make.get(_n(vmk))
        if not cands: continue
        wm = _n(model); ws = _strip(wm)
        best, score, sizes = None, 0, set()
        for c in cands:
            if not (c["y0"] <= y <= c["y1"]): continue
            pre = ws[:-len(c["name"])] if c["name"] and ws.endswith(c["name"]) else None
            if ws == c["name"] or wm == c["code"] or ws == c["full"]: sc = 100
            elif pre and len(c["name"]) >= 4 and c["code"].startswith(pre): sc = 90   # "EX400 Ninja 400" = EX 400 H + Ninja 400
            elif len(c["name"]) >= 3 and ws.startswith(c["name"]) and TRIM_OK.match(ws[len(c["name"]):]): sc = 50 + len(c["name"])
            else: continue
            if sc > score: best, score, sizes = c, sc, {(c["rule"]["f"], c["rule"]["r"])}
            elif sc == score: sizes.add((c["rule"]["f"], c["rule"]["r"]))
        if not best or len(sizes) > 1: continue   # unsure which one: leave it out rather than guess
        key = id(best)
        if key not in idx_of: idx_of[key] = len(rules); rules.append(best["rule"])
        by_vid[vid] = idx_of[key]

# ---------- batteries ----------
BAT_MAKE = {"Harley-Davidson": "Harley Davidson"}
def tokens(model):
    m = model.upper().replace("\xa0", " ")
    words = re.findall(r"[A-Z0-9]+(?:-[A-Z0-9]+)*", m)
    codes = {w.replace("-", "") for w in words if re.search(r"\d", w) and re.search(r"[A-Z]", w)}
    return re.sub(r"[^A-Z0-9]", "", m), codes, {w.replace("-", "") for w in words}

def build_batteries(rows, vehicles):
    src = json.loads((ROOT / "scripts" / "battery-finder-source.json").read_text())
    items = src["items"]
    live = {r["s"]: r for r in rows}
    code_skus = defaultdict(list)
    for it in items:
        r = live.get(it["s"])
        if not r or r.get("st") in ("NLA", "DSC"): continue
        for c in it["codes"]:
            if it["s"] not in code_skus[c]: code_skus[c].append(it["s"])
    sku_codes = defaultdict(set)
    for it in items:
        for c in it["codes"]: sku_codes[it["s"]].add(c)
    # index the Yuasa tree: (wps make, year) -> list of (norm, codes, words, item idx list)
    idx = defaultdict(list)
    for mk, models in src["tree"].items():
        wmk = BAT_MAKE.get(mk, mk)
        for model, ys in models.items():
            nm, cd, wd = tokens(model)
            for y, ids in ys.items():
                idx[(wmk, int(y))].append((nm, cd, wd, model, ids))
    def best(mk, y, model):
        nm, cd, wd = tokens(model)
        top, score = None, 0
        for cand in idx.get((mk, y), []):
            cnm, ccd, cwd, cmodel, ids = cand
            if cnm == nm: s = 100
            elif cd and cd & ccd: s = 70 + 5 * len(wd & cwd)
            else: continue
            if s > score: top, score = cand, s
        return top
    # WPS's own battery fitment (Fire Power etc.) adds codes for bikes the Yuasa names don't line up with
    wps_codes = defaultdict(set)
    meta = json.loads((DATA / "meta.json").read_text())
    for f in set(meta.get("makeFiles", {}).values()):
        try: part_rows = json.loads((DATA / "m" / f).read_text())
        except Exception: continue
        for r in part_rows:
            if r["s"] in sku_codes and r.get("v"):
                for v in r["v"]: wps_codes[v] |= sku_codes[r["s"]]
    fit, guessed, vmake = {}, 0, {}
    for vid, y, mk, model, *_ in vehicles:
        vmake[str(vid)] = mk
        if vid in wps_codes:
            codes = sorted(c for c in wps_codes[vid] if c in code_skus)
            if codes: fit[str(vid)] = {"c": codes}; continue
        hit, base = best(mk, y, model), y
        if not hit:  # new bikes usually keep last year's battery: look back up to 6 years, and flag it
            for back in (1, 2, 3, 4, 5, 6):
                hit = best(mk, y - back, model)
                if hit: base = y - back; break
        if not hit: continue
        codes = sorted({c for i in hit[4] for c in items[i]["codes"] if c in code_skus})
        if not codes: continue
        fit[str(vid)] = {"c": codes, "y": base} if base != y else {"c": codes}
        guessed += base != y
    # one small file per make (loaded when a bike is picked) + one shared file of battery items
    bdir = DATA / "bat"; bdir.mkdir(exist_ok=True)
    for old in bdir.glob("*.json"): old.unlink()
    per = defaultdict(dict)
    for vid, v in fit.items(): per[vmake[vid]][vid] = v
    files = {}
    for mk, d in per.items():
        slug = re.sub(r"[^a-z0-9]+", "-", mk.lower()).strip("-")
        files[mk] = slug + ".json"
        (bdir / files[mk]).write_text(json.dumps(d, separators=(",", ":")))
    kind = {it["s"]: it["k"] for it in items}
    used = {s for ss in code_skus.values() for s in ss}
    rows_out = {s: {"s": s, "b": live[s]["b"], "n": live[s]["n"], "p": live[s].get("p", ""), "lp": live[s].get("lp"),
                    "q": live[s].get("q", 0), "st": live[s].get("st", ""), "img": live[s].get("img", ""),
                    "k": kind.get(s, ""), "c": sorted(sku_codes[s])} for s in used}
    (bdir / "_items.json").unlink(missing_ok=True)  # GitHub Pages hides files whose names start with "_", so the site never served it
    (bdir / "battery-items.json").write_text(json.dumps({"about": "Battery items by Yuasa code. Fitment from the Yuasa 2026 guide plus WPS fitment; 'y' on a bike = taken from that earlier model year, confirm before ordering.",
        "makes": files, "codes": code_skus, "items": rows_out}, separators=(",", ":")))
    old = DATA / "batteries.json"
    if old.exists(): old.unlink()
    return len(fit), guessed

if __name__ == "__main__":
    rows = []
    for f in glob.glob(str(DATA / "sku" / "*.json")): rows += json.loads(Path(f).read_text()).values()
    vehicles = json.loads((DATA / "vehicles.json").read_text())
    print("tires: bikes %d, tires %d, untagged models %d" % build_tires(rows, vehicles))
    print("batteries: bikes %d (from an earlier year %d)" % build_batteries(rows, vehicles))
