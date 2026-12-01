"""Refresh the Email Builder's parts data from the WPS API.

Runs on GitHub's servers (see .github/workflows/refresh-email-builder.yml).
Needs the WPS API token in the WPS_API_TOKEN environment variable.
Writes email-builder/data/{meta.json, vehicles.json, m/<make>.json}.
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


def img_url(im):
    if not im:
        return ""
    url = "/".join(str(im.get(k) or "").strip("/") for k in ("domain", "path", "filename"))
    url = re.sub(r"/+", "/", url)
    return url if url.startswith("http") else "https://" + url


def slug(s):
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")


def main():
    if not TOKEN:
        sys.exit("WPS_API_TOKEN is not set.")
    old_meta = json.loads((DATA / "meta.json").read_text())
    wanted = old_meta["brands"]

    print("Loading makes, models, years and vehicles…", flush=True)
    makes = {m["id"]: m["name"] for m in get_all("/vehiclemakes")}
    models = {m["id"]: m for m in get_all("/vehiclemodels")}
    years = {y["id"]: y["name"] for y in get_all("/vehicleyears")}
    vehicles = {}
    for v in get_all("/vehicles"):
        mo = models.get(v.get("vehiclemodel_id"))
        yr = years.get(v.get("vehicleyear_id"))
        mk = makes.get(mo.get("vehiclemake_id")) if mo else None
        if mo and yr and mk:
            vehicles[v["id"]] = (int(yr), mk.strip(), mo["name"].strip())
    print(f"  {len(vehicles)} vehicles", flush=True)

    brand_ids = {b["name"].strip().upper(): b["id"] for b in get_all("/brands")}
    items = []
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
        n = 0
        for it in rows:
            if (it.get("status") or "").upper() == "NLA":
                continue
            vids = [v["id"] for v in (rel(it, "vehicles") or []) if v["id"] in vehicles]
            if not vids:
                continue
            inv = rel(it, "inventory") or {}
            imgs = rel(it, "images") or []
            prod = rel(it, "product") or {}
            items.append({
                "b": name, "s": it.get("sku", ""), "n": (it.get("name") or "").strip(),
                "p": (prod.get("name") or "").strip(), "st": it.get("status") or "",
                "lp": str(it.get("list_price") or ""),
                "q": int(inv.get("total") or 0), "qi": int(inv.get("in_warehouse") or 0),
                "img": img_url(imgs[0] if imgs else None), "v": vids,
            })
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


if __name__ == "__main__":
    main()
