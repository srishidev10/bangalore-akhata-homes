"""Refresh the NoBroker homes in data.json from its public search pages.

Keeps active 2/3BHK apartments at 45-95 lakh that NoBroker records as A-Khata.
Copies listing facts only: never owner names, numbers, flat numbers or notes.
Stops at once if the site refuses or rate-limits a request.

  python nobroker.py            run now
  python nobroker.py --if-due   run only if not yet tried today (India time)
"""
import json
import re
import sys
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path

DATA = Path(__file__).with_name("data.json")
BASE = "https://www.nobroker.in"
AREAS = """arekere banashankari banaswadi bannerghatta_road basavanagudi begur bellandur bommanahalli
brookefield btm_layout carmelaram cv_raman_nagar electronic_city electronic_city_phase_1 gottigere gunjur
harlur hebbal hennur hongasandra hoodi horamavu hosa_road hsr_layout hulimavu jakkur jayanagar jp_nagar
kadubeesanahalli kadugodi kaggadasapura kalyan_nagar kanakapura_road kasavanahalli kengeri kr_puram kudlu
kudlu_gate mahadevapura malleshwaram marathahalli munnekollal nagarbhavi panathur parappana_agrahara
rajajinagar rajarajeshwari_nagar ramamurthy_nagar sarjapur sarjapur_road singasandra thanisandra
uttarahalli varthur vidyaranyapura vijayanagar whitefield yelahanka""".split()
AGE = {-1: "Under construction", 0: "Under 1 year", 1: "1-3 years", 3: "3-5 years", 5: "5-10 years", 10: "Over 10 years"}
WATER = {"CORP_BORE": "Corporation and borewell", "CORPORATION": "Corporation", "BOREWELL": "Borewell only"}
IST = timezone(timedelta(hours=5, minutes=30))
blocked = False


def fetch(path):
    global blocked
    if blocked:
        return None
    request = urllib.request.Request(BASE + path, headers={"User-Agent": "Mozilla/5.0 (compatible; listing-preview/1.0)"})
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            page = response.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as error:
        if error.code in (401, 403, 429):
            blocked = True
        return None
    time.sleep(0.4)
    match = re.search(r"nb\.appState\s*=\s*", page)
    if not match:
        return None
    state = json.JSONDecoder().raw_decode(page, match.end())[0]
    return (state.get("listPage") or {}).get("listPageProperties") or []


def deep(node, key):
    if isinstance(node, dict):
        if key in node:
            value = node[key]
            value = value.get("value") if isinstance(value, dict) else value
            return None if value in (None, "null", "NULL") else str(value)
        node = list(node.values())
    if isinstance(node, list):
        for child in node:
            found = deep(child, key)
            if found is not None:
                return found
    return None


def convert(e):
    price = (e.get("price") or 0) / 1e5
    if not e.get("active") or e.get("propType") != "AP" or e.get("type") not in ("BHK2", "BHK3") or not 45 <= price <= 95:
        return None
    if deep(e, "KHATA_CERTIFICATE_TYPE") != "A-Khata":
        return None
    notes = " ".join(str(x) for x in (e.get("ownerDescription"), e.get("description"), deep(e, "FRM_NOTES")))
    if re.search(r"\bB[\s-]*kh?at", notes, re.I):
        return None
    size = int(e.get("propertySize") or 0)
    if not size:
        return None
    age = int(e.get("propertyAge", 99))
    oc = {"YES": "Yes", "NO": "No"}.get(deep(e, "OCCUPATION_CERTIFICATE"), "Not stated")
    rent = round(float(e.get("expectedRent") or 0) / 500) * 500 or None
    warnings = []
    if oc == "No":
        warnings.append("No occupancy certificate, according to NoBroker's record.")
    if price * 1e5 / size < 4500:
        warnings.append("Unusually cheap for its size; check why.")
    image = e.get("thumbnailImage") or ""
    society = re.sub(r"\s+", " ", str(e.get("society") or "")).strip()
    if re.search(r"\d{7,}", society):
        society = ""
    return {
        "id": "nb-" + e["id"],
        "area": e.get("nbLocality") or e.get("locality"),
        "society": society[:60],
        "type": "Apartment",
        "bhk": int(e["type"][-1]),
        "price_lakh": round(price, 2) if price % 1 else int(price),
        "sqft": size,
        "built": None,
        "age_text": AGE.get(age, "Not stated"),
        "khata": "A-khata (NoBroker's record)",
        "oc": oc,
        "metro": None,
        "water": WATER.get(e.get("waterSupply"), "Not stated"),
        "rent_low": rent,
        "rent_high": rent,
        "rent_basis": "NoBroker's estimate",
        "flood": "Not checked",
        "warnings": " ".join(warnings),
        "url": BASE + e["detailUrl"],
        "updated": datetime.fromtimestamp(e["lastUpdateDate"] / 1000, timezone.utc).date().isoformat(),
        "geo": [round(float(e["latitude"]), 3), round(float(e["longitude"]), 3)],
        "image": image if image.startswith("https://assets.nobroker.in/") and e.get("photoAvailable") else None,
    }


def save(data):
    DATA.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def main():
    data = json.loads(DATA.read_text(encoding="utf-8"))
    now = datetime.now(timezone.utc)
    last = data.get("nobroker_attempt")
    if "--if-due" in sys.argv and last and datetime.fromisoformat(last).astimezone(IST).date() == now.astimezone(IST).date():
        print("NoBroker search not due yet; skipping.")
        return
    # Saved before searching, so a refusal is not retried until tomorrow.
    data["nobroker_attempt"] = now.isoformat()
    save(data)
    paths = [f"/{bhk}bhk-flats-for-sale-in-{area}_bangalore" for area in AREAS for bhk in (2, 3)]
    homes, seen, pages = {}, set(), 0
    with ThreadPoolExecutor(3) as pool:
        for listings in pool.map(fetch, paths):
            pages += listings is not None
            for e in listings or []:
                seen.add(e["id"])
                home = convert(e)
                if home:
                    homes[home["id"]] = home
    print(f"{pages} of {len(paths)} pages, {len(seen)} listings, {len(homes)} A-khata matches, blocked: {blocked}")
    if blocked or pages < len(paths) / 2:
        print("::warning::Incomplete NoBroker search; kept the existing homes.")
        return
    before = {h["id"]: h for h in data["homes"]}
    for key, home in homes.items():
        if "latest" in before.get(key, {}):
            home["latest"] = before[key]["latest"]
    data["homes"] = [h for h in data["homes"] if not h["id"].startswith("nb-")] + sorted(homes.values(), key=lambda h: h["id"])
    print(f"{len(homes.keys() - before.keys())} new homes added")
    data["compiled"] = data["nobroker_search"] = now.date().isoformat()
    save(data)


if __name__ == "__main__":
    main()
