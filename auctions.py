"""List upcoming bank auctions of Bangalore flats and houses in auctions.json.

Source: ForeclosureIndia's public pages. Only facts about the property are kept.
Sale notices also name the borrower and bank officers; those are never copied.

  python auctions.py            search now
  python auctions.py --if-due   search only if not yet tried today (India time)
"""
import json
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path

import sites

OUT = Path(__file__).with_name("auctions.json")
BASE = "https://foreclosureindia.com"
LOW, HIGH = 15, 95  # reserve price in lakh
KINDS = {"flat": "Apartment", "apartment": "Apartment", "house": "Individual house", "residential house": "Individual house", "villa": "Individual house",
         "individual house": "Individual house", "residential flat": "Apartment"}
# Bangalore names used by more than one locality, so no map point or distance is given.
UNSURE = re.compile(r"medihalli|thindlu|mylasandra|kenchenahalli|channasandra|seegehalli", re.I)
ROW = re.compile(r"([A-Z][A-Za-z ]{2,30}?) in ([^₹]{2,60}?) listing (\d{6,8}) (.{3,90}?) Auction (?:on )?(\d{1,2} \w{3} \d{4}), ?([\d:]+ [ap]m)"
                 r"(?: \| Apply by (\d{1,2} \w{3} \d{4}))?.{0,60}?ID \3 ₹ ([\d,]+) Reserve price(?: ₹ ([\d,]+) EMD)?")


def day(text):
    return datetime.strptime(text, "%d %b %Y").date().isoformat() if text else None


def rows(page):
    for kind, area, number, bank, date, at, apply_by, price, deposit in ROW.findall(re.split(r"\(20\d\d-\d\d\)", sites.text_of(page))[-1]):
        yield {"id": number, "kind": kind.strip(), "area": area.strip(), "bank": bank.strip(), "date": day(date), "time": at,
               "apply_by": day(apply_by), "reserve_lakh": round(sites.number(price) / 1e5, 2), "deposit_lakh": round(sites.number(deposit) / 1e5, 2) or None}


def details(home):
    """Size, BHK and khata when the notice is free to read."""
    text = sites.text_of(sites.get(home["url"]))
    text = re.split(r"Similar auctions", text)[0]
    notice = text[text.find("Asset Details"):] if "Asset Details" in text else ""
    size = sites.number(sites.find(r"(?:built[ -]?up|carpet)[^.;]{0,60}?([\d,]{3,6})(?:\.\d+)? ?sq\.? ?f", notice))
    home["sqft"] = int(size) if 450 <= size <= 6000 else None
    home["bhk"] = int(sites.number(sites.find(r"\b([1-5]) ?BHK", notice))) or None
    home["khata"] = ("B-khata in the notice" if re.search(r"\bB[ -]?Khath?a", notice, re.I)
                     else "A-khata in the notice" if re.search(r"\bA[ -]?Khath?a", notice, re.I) else "Not stated")
    home["possession"] = sites.find(r"\b(symbolic|physical) possession", notice).lower() or None
    time.sleep(0.5)
    return home


def main():
    old = json.loads(OUT.read_text(encoding="utf-8")) if OUT.exists() else {"homes": []}
    now = datetime.now(timezone.utc)
    today = now.astimezone(sites.IST).date()
    if "--if-due" in sys.argv and old.get("attempt") and datetime.fromisoformat(old["attempt"]).astimezone(sites.IST).date() == today:
        print("Auction search not due yet; skipping.")
        return
    old["attempt"] = now.isoformat()
    sites.save(old, OUT)
    data = json.loads(sites.DATA.read_text(encoding="utf-8"))
    areas = sites.known_areas(data)
    stop = []

    def listing(number):
        if stop:
            return []
        try:
            page = sites.get(f"{BASE}/residential-property-auctions/bengaluru" + (f"/{number}" if number > 1 else ""))
        except sites.Refused as error:
            stop.append(str(error))
            return []
        time.sleep(0.5)
        return list(rows(page))

    first = listing(1)
    total = int(sites.number(sites.find(r"<title>([\d,]+) ", sites.get(f"{BASE}/residential-property-auctions/bengaluru")))) if first else 0
    found = {r["id"]: r for r in first}
    with ThreadPoolExecutor(3) as pool:
        for batch in pool.map(listing, range(2, min(total // 10 + 2, 130))):
            found.update((r["id"], r) for r in batch)
    if stop or not found or len(found) < total / 2:
        print(f"::warning::Incomplete auction search ({len(found)} of {total}, {stop}); kept the existing list.")
        return
    soonest = (today + timedelta(days=2)).isoformat()
    homes = []
    for r in found.values():
        kind, geo = KINDS.get(r["kind"].lower()), None if UNSURE.search(r["area"]) else sites.locate(r["area"], areas)
        if kind and (geo or UNSURE.search(r["area"])) and LOW <= r["reserve_lakh"] <= HIGH and (r["apply_by"] or r["date"]) >= soonest:
            homes.append({**r, "kind": kind, "geo": geo, "url": f"{BASE}/auction/bengaluru/{r['id']}"})
    with ThreadPoolExecutor(3) as pool:
        homes = sorted(pool.map(details, homes), key=lambda h: (h["date"], h["id"]))
    # Banks often list the same or near-identical units several times; keep one with a count.
    groups = {}
    for h in homes:
        key = (re.sub(r" (?:village|hobli|hobil|taluk)$", "", h["area"].lower()), h["bank"], h["date"], h["reserve_lakh"])
        groups.setdefault(key, h)["notices"] = groups.get(key, h).get("notices", 0) + 1
    homes = list(groups.values())
    for h in homes:
        h["area"] = h["area"][:1].upper() + h["area"][1:]
    if not homes and old["homes"]:
        print(f"::warning::None of {len(found)} auctions matched; kept the existing list.")
        return
    print(f"Auctions: {len(found)} of {total} read, {len(homes)} Bangalore flats and houses in budget")
    sites.save({"attempt": old["attempt"], "last": today.isoformat(), "homes": homes}, OUT)


if __name__ == "__main__":
    main()
