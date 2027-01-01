"""Refresh the NoBroker homes in data.json from its public search pages.

Keeps active 2/3BHK apartments and 2BHK or larger independent houses at
45 lakh to 1.5 crore that NoBroker records as A-Khata. Houses near Jayanagar and
JP Nagar can cost more; see limits.py.
Copies listing facts only: never owner names, numbers, flat numbers or notes.
Stops at once if the site refuses or rate-limits a request.

  python nobroker.py            run now
  python nobroker.py --if-due   run only if not yet tried today (India time)
"""
import http.client
import json
import re
import sys
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path

import limits

DATA = Path(__file__).with_name("data.json")
BASE = "https://www.nobroker.in"
# [kind, area] pairs for smaller neighbourhoods where a wide search found homes the AREAS pages do not list.
NEIGHBOURHOODS = Path(__file__).with_name("neighbourhoods.json")
AREAS = """arekere banashankari banaswadi bannerghatta_road basavanagudi begur bellandur bommanahalli
brookefield btm_layout carmelaram cv_raman_nagar electronic_city electronic_city_phase_1 gottigere gunjur
harlur hebbal hennur hongasandra hoodi horamavu hosa_road hsr_layout hulimavu jakkur jayanagar j_p_nagar
kadubeesanahalli kadugodi kaggadasapura kaikondrahalli kalyan_nagar kanakapura_road kasavanahalli kengeri koramangala kr_puram kudlu
kudlu_gate mahadevapura malleshwaram marathahalli munnekollal nagarbhavi panathur parappana_agrahara
rajajinagar rajarajeshwari_nagar ramamurthy_nagar sarjapur sarjapur_road singasandra thanisandra
uttarahalli varthur vidyaranyapura vijayanagar whitefield yelahanka
rt_nagar sanjay_nagar sahakara_nagar kothanur nagavara hbr_layout hrbr_layout kammanahalli indiranagar domlur ulsoor frazer_town
cooke_town murugeshpalya old_airport_road new_thippasandra doddanekundi itpl hope_farm_junction budigere_cross old_madras_road
hoskote chandapura attibele bommasandra jigani anekal hosur_road begur_road haralur_road akshayanagar kothnur_dinne
jp_nagar_7th_phase jp_nagar_8th_phase kumaraswamy_layout padmanabhanagar girinagar chikkalasandra subramanyapura talaghattapura
mysore_road magadi_road basaveshwara_nagar nagarbhavi_2nd_stage yeshwanthpur mathikere jalahalli peenya dasarahalli
bagalur devanahalli kogilu hegde_nagar kalkere tc_palya battarahalli medahalli seegehalli kumbalgodu
wilson_garden shanti_nagar richmond_town ejipura tavarekere madiwala bilekahalli jp_nagar_1st_phase""".split()
PAGES, DEEP_PAGES, NEAR_PAGES = 8, 12, 12  # result pages read per search
DEEP = {"jayanagar", "j_p_nagar", "banashankari", "btm_layout", "bannerghatta_road", "basavanagudi", "kasavanahalli",
        "kaikondrahalli", "bellandur", "kadubeesanahalli", "harlur", "hsr_layout", "koramangala"}
HOUSE_PAGES = {"rajarajeshwari_nagar": "rr_nagar", "uttarahalli": "uttarahalli_hobli", "cv_raman_nagar": "c_v_raman_nagar", "malleshwaram": "malleswaram"}
# Listings whose society field looks like a person's name.
NO_SOCIETY = {"8a9fcf8284c759750184c7687bd40843", "8aa9b04ba240003e01a2408bfd153117", "8a9ff58285d7a5930185d7ef45c82ff9"}
MAX_PHOTOS = 10
KINDS = ("2bhk-flats", "3bhk-flats", "independent-house")
SIZES = {"BHK2": 2, "BHK3": 3, "BHK4": 4, "BHK4PLUS": "4+"}
AGE = {-1: "Under construction", 0: "Under 1 year", 1: "1-3 years", 3: "3-5 years", 5: "5-10 years", 10: "Over 10 years"}
WATER = {"CORP_BORE": "Corporation and borewell", "CORPORATION": "Corporation", "BOREWELL": "Borewell only"}
IST = timezone(timedelta(hours=5, minutes=30))
blocked = False
seen = set()  # listing ids met so far, so neighbourhood searches stop once they only repeat them


def fetch(path):
    global blocked
    if blocked:
        return None
    request = urllib.request.Request(BASE + path, headers={"User-Agent": "Mozilla/5.0 (compatible; listing-preview/1.0)"})
    for wait in (5, 0):  # one more try after a dropped connection
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                page = response.read().decode("utf-8", "replace")
            break
        except urllib.error.HTTPError as error:
            if error.code in (401, 403, 429):
                blocked = True
            return None
        except (OSError, http.client.HTTPException):
            if not wait:
                return None
            time.sleep(wait)
    time.sleep(0.4)
    match = re.search(r"nb\.appState\s*=\s*", page)
    if not match:
        return None
    state = json.JSONDecoder().raw_decode(page, match.end())[0]
    return (state.get("listPage") or {}).get("listPageProperties") or []


def crawl(job):
    """First result page and the ones after it, until they repeat or run out."""
    kind, area, near = job
    if kind == "independent-house" and not near:
        area = HOUSE_PAGES.get(area, area)
    path = f"/{kind}-for-sale-in-{area}_bangalore" if near else f"/{kind}-for-sale-in-{area.replace('_', '-')}-bangalore"
    found, pages = {}, 0
    for page in range(1, (NEAR_PAGES if near else DEEP_PAGES if area in DEEP else PAGES) + 1):
        listings = fetch(path + (f"-page-{page}" if page > 1 else ""))
        if listings is None:
            break
        pages += 1
        new = {e["id"]: e for e in listings if e["id"] not in found}
        found.update(new)
        fresh = new.keys() - seen if near else new
        seen.update(new)
        if len(fresh) < 5:
            break
    return path, pages, found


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
    house = e.get("propType") == "IH"
    bhk = SIZES.get(e.get("type"))
    if not e.get("active") or not bhk or not e.get("latitude"):
        return None
    geo = [round(float(e["latitude"]), 3), round(float(e["longitude"]), 3)]
    area = next((a for a in (e.get("nbLocality"), e.get("locality")) if a and a != "NOT_FOUND"), "Area not named")
    if limits.outside(geo, area):
        return None
    if not limits.LOW <= price <= limits.highest(house, geo, area):
        return None
    if not house and (e.get("propType") != "AP" or bhk not in (2, 3)):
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
    plot = int(e.get("plotArea") or 0) if house else 0
    if house and plot and plot < 600:
        warnings.append("Small plot, under 600 sq ft: ask for the approved building plan.")
    if house and re.search(r"revenue (?:site|land|property)|panchayat|gramatana|\bGPA\b", notes, re.I):
        warnings.append("Listing mentions revenue or panchayat land or a power of attorney; have a lawyer check the title.")
    image = e.get("thumbnailImage") or ""
    image = image if image.startswith("https://assets.nobroker.in/") and "/static/" not in image and e.get("photoAvailable") else None
    files = [(p.get("imagesMap") or {}).get("medium") or "" for p in e.get("photos") or [] if p.get("state") == "APPROVED" and not p.get("duplicate")]
    images = [f"https://assets.nobroker.in/images/{e['id']}/{f}" for f in files if re.fullmatch(r"[\w-]+\.(?:jpe?g|png|webp)", f)]
    images = list(dict.fromkeys(([image] if image else []) + images))[:MAX_PHOTOS] if image else []
    society = re.sub(r"\s+", " ", str(e.get("society") or "")).strip()
    # Owners type this field themselves and sometimes put their own name in it.
    owner = set(re.findall(r"[a-z]{4,}", str(e.get("ownerName") or "").lower()))
    if (e["id"] in NO_SOCIETY or re.search(r"\d{7,}|^(?:independent|individual|own|private)?\s*(?:house|villa|building|home)$|confidential|stand ?alone|^n/?a$|^.{1,2}$|^(?:app?art?a?ments?|aparatment|apatment|flat|ap|\d ?bhk|\W*)$", society, re.I)
            or owner & set(re.findall(r"[a-z]{4,}", society.lower()))):
        society = ""
    return {
        "id": "nb-" + e["id"],
        "area": area,
        "society": society[:60],
        "type": "Independent house" if house else "Apartment",
        "bhk": bhk,
        "price_lakh": round(price, 2) if price % 1 else int(price),
        "sqft": size,
        **({"plot": plot} if plot else {}),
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
        "geo": geo,
        "image": image,
        **({"images": images} if len(images) > 1 else {}),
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
    jobs = [(kind, area, False) for area in AREAS for kind in KINDS]
    main_jobs = len(jobs)
    jobs += [(kind, area, True) for kind, area in json.loads(NEIGHBOURHOODS.read_text(encoding="utf-8"))]
    homes, pages, missing = {}, 0, []
    with ThreadPoolExecutor(3) as pool:
        for path, count, found in pool.map(crawl, jobs):
            pages += count
            if not count and path.endswith("-bangalore"):
                missing.append(path)
            homes.update((h["id"], h) for h in map(convert, found.values()) if h)
    # The same house is sometimes posted more than once; keep the newest post.
    newest = {}
    for home in sorted(homes.values(), key=lambda h: h["updated"]):
        same = home["type"] == "Independent house" and home["sqft"] > 0 and (home["sqft"], home.get("plot"), *home["geo"])
        newest[same or home["id"]] = home
    homes = {h["id"]: h for h in newest.values()}
    print(f"{pages} pages for {len(jobs)} searches, {len(seen)} listings, {len(homes)} A-khata matches, blocked: {blocked}")
    print("No results page:", ", ".join(missing) or "none")
    if blocked or len(missing) > main_jobs / 2:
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
