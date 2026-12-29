"""Search eBangaloreProperty, PE Realtors, PPC Real Estate, Settlin, Jumbo Homes and OneCityProperty.

Adds new A-khata homes to data.json and does not change existing ones, except that
Jumbo Homes listings the site has taken down are removed. A site that
answers 401, 403 or 429 is left alone until the next day. No owner names,
phone numbers or email addresses are copied.

  python sites.py            search now
  python sites.py --if-due   search only if not yet tried today (India time)
"""
import gzip
import html
import json
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path

import limits

DATA = Path(__file__).with_name("data.json")
OLDEST = "2024-01-01"
MAX_PHOTOS = 10
SETTLIN_PER_DAY = 40
JUMBO_PER_DAY = 150
IST = timezone(timedelta(hours=5, minutes=30))
PHONE = re.compile(r"(?<!\d)(?:\+?91[\s-]?)?[6-9]\d{4}[\s-]?\d{5}(?!\d)")
HOME_SLUG = re.compile(r"(?<!\d)[23](?:-[23])?-?bhk", re.I)
HOUSE = re.compile(r"villa|independent-(?!floor)|house|duplex|triplex", re.I)
NOT_FLAT = re.compile(r"rent|lease|villa|independent|house|plot|building|duplex", re.I)
NOT_HOME = re.compile(r"rent|lease|plot|building", re.I)


LOGO = re.compile(r"logo|cropped|favicon|banner|E-Bangalore-Property\.png", re.I)


class Refused(Exception):
    pass


def get(url):
    request = urllib.request.Request(urllib.parse.quote(url, safe=":/%?=&"), headers={
        "User-Agent": "Mozilla/5.0 (compatible; listing-preview/1.0)", "Accept-Encoding": "gzip"})
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            body = response.read()
            return (gzip.decompress(body) if body[:2] == b"\x1f\x8b" else body).decode("utf-8", "replace")
    except urllib.error.HTTPError as error:
        if error.code in (401, 403, 429):
            raise Refused(f"HTTP {error.code}") from None
        return ""
    except OSError:
        return ""


def text_of(page):
    page = re.sub(r"(?is)<(script|style|nav|footer|header|form|select|aside)\b.*?</\1>", " ", page)
    return PHONE.sub("", re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", page)))).strip()


def find(pattern, text, flags=re.I):
    match = re.search(pattern, text, flags)
    return match.group(1).strip() if match else ""


def number(value):
    value = value.replace(",", "")
    return float(value) if re.fullmatch(r"\d+(\.\d+)?", value) else 0


def meta_image(page):
    tag = find(r"(<meta[^>]+og:image[\"'][^>]*>)", page)
    url = html.unescape(find(r"content=[\"']([^\"']+)", tag))
    return url if url.startswith("https://") and not LOGO.search(url) else None


def is_live(url):
    request = urllib.request.Request(urllib.parse.quote(url, safe=":/%"), method="HEAD", headers={"User-Agent": "Mozilla/5.0 (compatible; listing-preview/1.0)"})
    try:
        with urllib.request.urlopen(request, timeout=15) as response:
            return response.status == 200
    except OSError:
        return False


def ppc_photos(page, main):
    """PPC has deleted many files its pages still link to, so keep the first copy of each photo that exists."""
    gallery = re.findall(r'<a href="(https://[^"]+)" data-fancybox="gallery"(.*?)</a>', page, re.S)
    out = []
    for link, inside in gallery[:15]:
        for url in dict.fromkeys(re.findall(r'data-src="(https://[^"]+)"', inside)[:1] + [link]):
            if is_live(html.unescape(url)):
                out.append(html.unescape(url))
                break
        if len(out) == MAX_PHOTOS:
            break
    return out or ([main] if is_live(main) else [])


def photos(page, main=None):
    """Up to MAX_PHOTOS photos of this home only: never logos or related listings."""
    main = main or meta_image(page)
    if not main:
        return []
    found = [html.unescape(u) for u in re.findall(r"https://[^\"' )\\<>,]+?\.(?:jpe?g|png|webp)", page, re.I)]
    if "/jumbo_media/" in main:
        folder = re.search(r"/jumbo_media/(.+)/", main).group(1)
        names = [u.split("/upload/")[1] for u in found if f"/jumbo_media/{folder}/" in u and re.search(r"/upload/v\d+/", u)]
        return ["https://res.cloudinary.com/dewcjgpc7/image/upload/w_768,q_auto,f_auto,c_limit/" + n for n in dict.fromkeys(names)][:MAX_PHOTOS] or [main]
    if "onecityproperty.com" in main:
        return [main]  # its pages mix in photos of other homes
    if "res.cloudinary.com" in main:
        folder = main.rsplit("/", 1)[0].split("/properties/")[-1]
        names = [u.split("/upload/")[-1].split("/", 1)[1] for u in [main] + found if f"/properties/{folder}/" in u]
        names = list({n.rsplit("/", 1)[-1].rsplit(".", 1)[0]: n for n in reversed(names)}.values())[::-1]
        return ["https://res.cloudinary.com/dyfo7vtj0/image/upload/w_768,q_80,f_auto,c_limit/" + n for n in names][:MAX_PHOTOS]
    if "media.settlin.in/units/" in main:
        unit = main.split("/units/")[1].split("/")[0]
        found = [u for u in found if f"media.settlin.in/units/{unit}/" in u]
    elif "ppc-realestate.com" in main:
        return ppc_photos(page, main)
    else:
        # WordPress: full-size uploads from the month of the main photo. Related listings use resized copies.
        folder = main.rsplit("/", 1)[0] + "/"
        found = [u for u in found if u.startswith(folder) and not re.search(r"-\d+x\d+\.\w+$", u) and not LOGO.search(u)]
    return list(dict.fromkeys([main] + found))[:MAX_PHOTOS]


def sitemap(url, since):
    """URLs changed on or after the date `since`."""
    rows = re.findall(r"<url>(.*?)</url>", get(url), re.S)
    out = []
    for row in rows:
        loc = find(r"<loc>\s*(?:<!\[CDATA\[)?(.*?)(?:\]\]>)?\s*</loc>", row, re.S)
        if loc and (find(r"<lastmod>\s*(?:<!\[CDATA\[)?(\d{4}-\d\d-\d\d)", row) or "9") >= since:
            out.append(loc)
    return out


def slug(url):
    return url.rstrip("/").rsplit("/", 1)[-1]


def ebangalore_urls(state, since):
    urls = sitemap("https://ebangaloreproperty.com/property-sitemap.xml", since)
    flats = [u for u in urls if HOME_SLUG.search(slug(u)) and not NOT_FLAT.search(slug(u))]
    # Houses here start at 1.2 crore, so only the areas with the higher limit matter.
    return flats + [u for u in urls if re.match(r"(?:jp-nagar|jayanagar)-.*\dbhk", slug(u)) and HOUSE.search(slug(u)) and not NOT_HOME.search(slug(u))]


def plot_size(text):
    """Site size in sq ft. The dimensions win when the two disagree, as the size field has typing errors."""
    size, sides = number(find(r"Site Size ([\d,]+)", text)), re.search(r"(\d\d) ?[×x] ?(\d\d)\b", text)
    area = int(sides.group(1)) * int(sides.group(2)) if sides else 0
    return area if area and not 0.7 <= size / area <= 1.4 else size


def ebangalore(url, page):
    text = re.split(r"Similar (?:Listings|Propert)|Related Propert", text_of(page))[0]
    house = bool(HOUSE.search(slug(url))) and "penthouse" not in slug(url)
    if not re.search(rf"{'(?:Property|Site|House)' if house else 'Flat'} (?:now |also )*(?:has|have) (?:BBMP |BDA |GBA )?A[ -]?Khata", text, re.I):
        return None
    oc = find(r"OC ?[/&] ?CC ?:? ?(Not Available|Available)", text)
    return {
        "area": find(r"For Sale (?:Apartment|Independent House|Villa) (.{5,60}?)(?: ?[-–] ?\d ?BHK)", text) or find(r"<title>(.{5,60}?)(?:- |–|\|)", page),
        "bhk": number(find(r"(\d)bhk", slug(url)) if house else find(r"Bedrooms (\d)", text)), "price_lakh": number(find(r"₹ ?([\d,]{7,})", text)) / 1e5,
        "sqft": number(find(r"Built-up Area ([\d,]+)", text)), "built": int(number(find(r"Year Built (\d{4})", text))) or None,
        "khata": "A-khata" if house else "Land and flat: A-khata", "plot": plot_size(text) if house else 0,
        "oc": {"available": "Yes", "not available": "No"}.get(oc.lower(), "Not stated"),
        "water": "Cauvery (listing)" if re.search(r"(?:cauvery|kaveri)", text, re.I) else "",
        "type": "Independent house" if house else "Apartment (builder floor)" if re.search(r"builder floor", text, re.I) else "Apartment",
        "listed": find(r'"datePublished":"(\d{4}-\d\d-\d\d)', page), "place": [find(r"₹ ?[\d,]{7,} (.{5,120}?) \d+ Photos", text), slug(url) + " " + text[:400]],
        "image": meta_image(page) or next((u for u in re.findall(
            r"https://ebangaloreproperty\.com/wp-content/uploads/202\d/[^\"' )]+?\.(?:jpg|jpeg|png|webp)", page)
            if not LOGO.search(u) and not re.search(r"-\d+x\d+\.", u)), None),
    }


def pe_urls(state, since):
    page = get("https://www.perealtors.com/properties/flats-for-sale")
    paths = sorted(set(re.findall(r"/properties/[a-z0-9-]+-\d{6}", page)))
    return ["https://www.perealtors.com" + p for p in paths if HOME_SLUG.search(p)]


def pe(url, page):
    text = text_of(page)
    # The Title field is this home's own khata; other mentions can be related listings.
    if not re.search(r"Documentation Title BLR - (?:BBMP|BDA|GBA) A Khath?a", text, re.I):
        return None
    rent = number(find(r"Estimated Monthly Yield ₹ ?([\d,]+)", text))
    return {
        "area": slug(url).split("-sale-in-")[-1].rsplit("-", 1)[0].replace("-", " ").title(),
        "bhk": number(find(r"Configuration (\d) BHK", text)), "price_lakh": number(find(r"Expected Sale Price ₹ ?([\d,]+)", text)) / 1e5,
        "sqft": number(find(r"Super Built-up ([\d,]+)", text)), "age_text": find(r"Property Age ([\d+-]+ years)", text).lower(),
        "khata": "BBMP A-khata", "rent": rent, "rent_basis": "Broker's estimate",
        "place": slug(url) + " " + text[:300], "image": meta_image(page),
    }


def ppc_urls(state, since):
    index = get("https://ppc-realestate.com/sitemap.xml")
    urls = [u for m in re.findall(r"<loc>(\S+?/property-sitemap\d*\.xml)</loc>", index) for u in sitemap(m, max(since, OLDEST))]
    homes = [u for u in urls if HOME_SLUG.search(slug(u)) or HOUSE.search(slug(u)) and re.search(r"\d-?bhk", slug(u))]
    return [u for u in homes if "sale" in slug(u) and not NOT_HOME.search(slug(u))]


PPC_LABELS = (r"PROJECT NAME|LOCATION|SOCIETY|TOTAL|FLOOR S?|FLAT ON FLOOR|BUIL[TD] ?UP AREA|SBA|CARPET AREA|BHK|BATHROOM|FACING|"
              r"PROPERTY AGE|BUILDING AGE|AGE|BALCONIES|PARKING|AMENI?TIES|WATER|KHATH?A|PRICE|NEGOTIABLE|EMPTY|FURNISHED|VISIT|TYPE|FLAT")


def ppc_field(label, text):
    """Value after an upper-case label, up to the next label. Pages use 'WATER - x' or 'WATER x'."""
    return find(rf"\b(?:{label})\b ?[–:-]* ?(.{{0,60}}?) ?[–:-]* ?(?=\b(?:{PPC_LABELS})\b)", text, 0)


def tidy_area(value):
    value = re.sub(r"(?i)^area ?:? |\b(?:bangalore|bengaluru)\b", " ", value)
    value = re.sub(r"\s+", " ", re.sub(r"\s\d$", "", value.strip())).strip(" ,-–")
    return value.title() if value.isupper() or value.islower() else value


def ppc(url, page):
    text = text_of(page)
    # The first price is this home's own; later ones belong to related listings.
    head = re.search(r"^[^₹]*?(.{0,40})₹ ?([\d.,]+) ?(cr|l)", text, re.I)
    if not head or re.search(r"sold|rented|lease", head.group(1), re.I):
        return None
    details = text[head.end():]
    khata = ppc_field("KHATH?A", details)
    if not re.search(r"\bA\b", khata) or re.search(r"\bB\b", khata, re.I):
        return None
    society = re.sub(r"(?i)^NAME\W*|\s+(?:Phase$|NO OF\b.*|Built ?up\b.*)", "", tidy_area(ppc_field("PROJECT NAME|SOCIETY", details)))
    if len(society) < 3 or re.search(r"stand ?alone|^n/?a$|^no\b|^yes$", society, re.I):
        society = ""
    # The name in the link is used when the location label is missing.
    named = tidy_area(re.split(r"-(?:sale|resale)-(?:in-|at-)?", slug(url))[-1].replace("-", " "))
    location = tidy_area(ppc_field("LOCATION", details))
    return {
        "area": location or named, "society": society, "type": "Independent house" if HOUSE.search(slug(url)) else "Apartment",
        "bhk": number(find(r"(?<!\d)(\d)-?bhk", slug(url))),
        "price_lakh": number(head.group(2)) * (100 if head.group(3).lower() == "cr" else 1),
        "sqft": number(find(r"^.{0,200}?Area ([\d,]+) ?s", details)),
        "age_text": find(r"^(\d+ ?y(?:ea)?rs?|New)", ppc_field("PROPERTY AGE|BUILDING AGE|AGE", details)).lower().replace("new", "New when posted"),
        "khata": "A-khata", "oc": "Yes" if re.search(r"\b(?:OC|occupancy certificate) (?:is )?(?:received|available|obtained)", details, re.I) else "",
        "listed": find(r'"datePublished":"(\d{4}-\d\d-\d\d)', page),
        "water": re.sub(r"(?i)\bca[uv]+[eao]r+[iy]\b", "Cauvery", re.sub(r"(?i)\bbor[ew]?[ew]*l+\b", "Borewell", ppc_field("WATER", details)))[:50],
        "place": [location, named, head.string[:300]], "image": meta_image(page),
    }


def settlin_urls(state, since):
    urls = [u for u in sitemap("https://settlin.in/media/sitemaps/units/available/1.xml", "")
            if re.search(r"/units/[23]bhk-apartment-for-sale", u) and not u.endswith("/tour")]
    start = state.get("settlin_next", 0) % max(len(urls), 1)
    return urls[start:start + SETTLIN_PER_DAY]


def settlin(url, page):
    text = text_of(page)
    own = text[text.find(" Overview ₹"):]
    if "Not Available This unit" in text or " Overview ₹" not in text or not re.search(r"Construction A Khatha", own):
        return None
    price = re.search(r"Overview ₹([\d.]+) (Lakh|Crore)", own)
    title = re.search(r"([^/|]{3,60}?) \(([^)]{3,40})\), Bangalore", html.unescape(find(r"<title>(.*?)</title>", page, re.S)))
    rent = re.search(r"Monthly Rental Value ₹([\d.]+) (Thousand|Lakh)", own)
    return {
        "area": title.group(2) if title else slug(url).split("-in-")[-1].rsplit("-", 1)[0].replace("-", " ").title(),
        "society": re.sub(r"^.*nearby ", "", title.group(1)) if title else "",
        "bhk": number(find(r"/units/(\d)bhk", url)), "price_lakh": float(price.group(1)) * (100 if price.group(2) == "Crore" else 1) if price else 0,
        "sqft": number(find(r"Super Built-up Area ([\d,]+) sqft Project", own) or find(r"Parking (?:\d Balcony )?([\d,]+) sqft", own)),
        "age_text": find(r"Property age (\d+ Years?)", own).lower(), "khata": "Land and flat: A-khata",
        "oc": "Yes" if re.search(r"Occupancy Certificate|\bOC\b", find(r"Documents (.*?) Construction A", own)) else "Not stated",
        "water": find(r"Water Source (.{3,60}?) Amenities", own),
        "rent": float(rent.group(1)) * (1000 if rent.group(2) == "Thousand" else 1e5) if rent else 0,
        "rent_basis": "Settlin's figure", "place": slug(url).replace("-", " "), "image": meta_image(page),
    }


def jumbo_urls(state, since):
    urls = [u for u in sitemap("https://jumbohomes.in/sitemap.xml", "") if "/home/" in u]
    # Used to drop homes that were taken down; ignored when the list looks incomplete.
    state["jumbo_live"] = urls if len(urls) > 200 else []
    start = state.get("jumbo_next", 0) % max(len(urls), 1)
    return urls[start:start + JUMBO_PER_DAY]


def jumbo(url, page):
    text = text_of(page)
    head = re.search(r"^(\d(?:\.5)?) BHK (Flat|Apartment|Villa|House)[^|]*? for Sale in (.{3,60}?), ([^,|]{3,40}?) \|", text, re.I)
    price = re.search(r"BHK,? ?₹([\d.]+) ?(Cr|L)", text)
    own = find(r"(Property Overview .{0,900}?)(?: Hospitals | Legal Report|$)", text)
    if not head or not price or not re.search(r"Khata Khata '?A\b", own):
        return None
    issues = find(r"Known Issues (.{3,90}?) (?:Inspection|Locality|Floor Plan|Life Score)", own)
    later = find(r"Possession by (\d\d/\d{4})", text)
    return {
        "area": head.group(4), "society": head.group(3), "bhk": int(float(head.group(1))),
        "price_lakh": round(float(price.group(1)) * (100 if price.group(2) == "Cr" else 1), 2),
        "type": "Independent house" if head.group(2).lower() in ("villa", "house") else "Apartment",
        "sqft": number(find(r"Area ([\d,]+) sqft", own)), "khata": "A-khata (Jumbo Homes)",
        "age_text": f"Ready by {later}" if later else find(r"Age ((?:about |over |almost )?\d+ (?:years?|months?))", own),
        "note": f"Jumbo Homes lists these known issues: {issues}." if issues else "",
        "place": [head.group(4), text[:200]], "image": meta_image(page),
    }


def onecity_urls(state, since):
    index = re.findall(r"<loc>\s*(\S+?)\s*</loc>", get("https://www.onecityproperty.com/sitemap.xml"))
    urls = [u for m in index if m.endswith(".xml") for u in sitemap(m, max(since, OLDEST))]
    return [u for u in dict.fromkeys(urls) if "/properties/" in u and re.search(r"\d-?bhk", slug(u)) and not NOT_HOME.search(slug(u))]


def onecity(url, page):
    text = text_of(page).split("Latest Properties")[0]
    # Many pages explain khata in general; only a statement about this home counts.
    if (not re.search(r"(?:Khata|Legal Status|Documents|Land Type) ?: ?(?:Clear )?(?:BDA |BBMP |GBA )?'?A[ -]?Khata|features A[ -]?Khata|secure BBMP A Khata|with A Khata and", text, re.I)
            or re.search(r"\bB[ -]?Khata (?:property|site|flat)|Khata ?: ?B\b", text, re.I)):
        return None
    house = bool(HOUSE.search(slug(url)))
    date = re.search(r"Views (\d\d)/(\d\d)/(\d{4})", text)
    area = find(r"-in-(.+)$", slug(url)) or find(r"-at-(.+)$", slug(url))
    area = re.split(r"-(?:bengaluru|bangalore|semi|bda|rs\d|premi|\d$)", area)[0].replace("-", " ").title().replace("Jp ", "JP ").replace("Hbr ", "HBR ")
    return {
        "area": area, "bhk": number(find(r"(\d)-?bhk", slug(url))), "price_lakh": number(find(r"₹ ?([\d,]{7,})", text)) / 1e5,
        "sqft": number(find(r"(?:Built-up Area|Area|Square) ?: ?([\d,]{3,6}) ?(?:sq|ft)", text)),
        "plot": number(find(r"\(([\d,]{3,5}) ?Sq", find(r"(Plot Size.{0,60})", text))) if house else 0,
        "type": "Independent house" if house else "Apartment", "khata": "A-khata",
        "oc": "Yes" if re.search(r"(?:OC\)?|OC/CC)[^.]{0,20}: ?Available|available OC", text, re.I) else "",
        "water": "Kaveri water (listing)" if re.search(r"(?:kaveri|cauvery)", text, re.I) else "",
        "age_text": find(r"Age(?: of Property)? ?: ?(\d+\+? years)", text), "listed": f"{date[3]}-{date[2]}-{date[1]}" if date else "",
        "place": [area, slug(url).replace("-", " ")], "image": meta_image(page), "local": True,
    }


SITES = {  # name: (id prefix, URL finder, page reader, requests at once, pause in seconds)
    "eBangaloreProperty": ("eb-", ebangalore_urls, ebangalore, 3, 0.3),
    "PE Realtors": ("pe-", pe_urls, pe, 3, 0.3),
    "PPC Real Estate": ("ppc-", ppc_urls, ppc, 3, 0.3),
    "Settlin": ("st-", settlin_urls, settlin, 1, 3.0),
    "Jumbo Homes": ("jb-", jumbo_urls, jumbo, 3, 0.3),
    "OneCityProperty": ("oc-", onecity_urls, onecity, 3, 0.3),
}


# Localities the NoBroker data does not cover, from OpenStreetMap.
EXTRA_AREAS = {
    "horamavu": [13.0273, 77.6602], "horamavu agara": [13.0378, 77.6504], "hbr layout": [13.032, 77.6281], "hrbr layout": [13.0142, 77.6341],
    "ombr layout": [13.0082, 77.6528], "rt nagar": [13.0227, 77.5957], "r t nagar": [13.0227, 77.5957], "kanaka nagar": [13.0374, 77.6082],
    "kanakanagar": [13.0374, 77.6082], "frazer town": [12.9975, 77.6136], "kogilu": [13.1067, 77.6173], "budigere": [13.1351, 77.7471],
    "kalkere": [13.031, 77.6684], "uttarahalli": [12.9055, 77.5455], "kadugondanahalli": [13.0207, 77.6215], "cox town": [12.9935, 77.6251],
    "kammanahalli": [13.0149, 77.6382], "banaswadi": [13.0142, 77.6519], "kalyan nagar": [13.0221, 77.6403], "thanisandra": [13.0522, 77.6316], "thanissandra": [13.0522, 77.6316],
    "talaghattapura": [12.8698, 77.5357], "sarjapur": [12.8601, 77.7861], "hoskote": [13.073, 77.7921], "devanahalli": [13.2484, 77.7134],
    "anjanapura": [12.8582, 77.5573], "jp nagar": [12.907, 77.585], "halehalli": [12.736, 77.753], "kodathi": [12.8905, 77.7133], "kammasandra": [12.8608, 77.7415],
    "sarjapura": [12.8601, 77.7861], "chandapura": [12.8009, 77.7115],
    "anekal": [12.689, 77.713], "attibele": [12.7751, 77.7709], "chikkalasandra": [12.9122, 77.5476], "hirandahalli": [13.041, 77.7255],
    "hirandahhali": [13.041, 77.7255], "rayasandra": [12.8766, 77.6821], "rayansandra": [12.8766, 77.6821], "yeshwanthpur": [13.0177, 77.5555],
    "yeshwantpur": [13.0177, 77.5555], "bidarahalli": [13.062, 77.7146],
    "electronic city": [12.845, 77.66], "attibelle": [12.7751, 77.7709], "harlur": [12.908, 77.664], "hopefarm": [12.984, 77.752],
    "marathalli": [12.961, 77.703], "hennur": [13.026, 77.651], "hoodi": [12.992, 77.716], "hsr": [12.912, 77.639], "kr puram": [13.008, 77.695],
    "jigani": [12.7808, 77.641], "bommasandra": [12.816, 77.6892], "beguru": [12.8776, 77.6245], "bagaluru": [13.1331, 77.6687],
    "hanumantha nagar": [12.9427, 77.5584], "budigere cross": [13.0465, 77.7505], "vidhyaranyapura": [13.097, 77.546],
    "bagalur": [13.1331, 77.6687], "gummanahalli": [13.1331, 77.6687], "basapura": [12.8686, 77.6441], "subbayanapalya": [13.0065, 77.6396],
}


def locate(place, areas):
    """Coordinates of the longest known locality named in the text."""
    for part in [place] if isinstance(place, str) else place:
        words = " " + re.sub(r"[^a-z0-9]+", " ", part.lower()) + " "
        hits = [a for a in areas if f" {a} " in words]
        if hits:
            return areas[max(hits, key=len)]
    return None


def finish(url, prefix, raw, areas):
    if not raw or not (raw["sqft"] or raw.get("plot")):
        return None
    house, geo = raw.get("type") == "Independent house", locate(raw["place"], areas)
    if raw.get("local") and not geo:  # some sites also list homes far outside the city
        return None
    if not (raw["bhk"] >= 2 if house else raw["bhk"] in (2, 3)):
        return None
    if not limits.LOW <= raw["price_lakh"] <= limits.highest(house, geo, raw["area"]):
        return None
    if raw.get("listed") and raw["listed"] < OLDEST:
        return None
    price, rent, oc = round(raw["price_lakh"], 2), int(raw.get("rent") or 0) or None, raw.get("oc") or "Not stated"
    warnings = []
    if oc != "Yes":
        warnings.append("Listing says there is no occupancy certificate." if oc == "No" else "Listing does not mention an occupancy certificate.")
    if raw["sqft"] and price * 1e5 / raw["sqft"] < 4500:
        warnings.append("Unusually cheap for its size; check why.")
    if raw.get("listed") and raw["listed"] < "2026":
        warnings.append(f"Posted in {raw['listed'][:4]}, so it may be sold.")
    if raw.get("note"):
        warnings.append(raw["note"])
    home = {
        "id": prefix + slug(url)[-70:], "area": re.sub(r"\s+A[ -]?Khata$", "", raw["area"], flags=re.I)[:60], "society": (raw.get("society") or "")[:60], "bhk": int(raw["bhk"]) if raw["bhk"] <= 4 else "4+", "type": raw.get("type", "Apartment"),
        "price_lakh": int(price) if price % 1 == 0 else price, "sqft": int(raw["sqft"]), "built": raw.get("built"),
        "age_text": raw.get("age_text") or "Not stated", "khata": raw["khata"], "oc": oc, "metro": None,
        "water": raw.get("water") or "Not stated", "rent_low": rent, "rent_high": rent, "rent_basis": raw.get("rent_basis", "No estimate"),
        "flood": "Not checked", "warnings": " ".join(warnings), "url": url, "geo": geo, "image": raw.get("image"),
        "added": datetime.now(timezone.utc).date().isoformat(),
    }
    if raw.get("listed"):
        home["listed"] = raw["listed"]
    if raw.get("plot"):
        home["plot"] = int(raw["plot"])
    if len(raw.get("images") or []) > 1:
        home["images"] = raw["images"]
    return home


def search(name, data, state, known, areas):
    prefix, find_urls, read, workers, pause = SITES[name]
    # Two days of overlap in case a site updates its list late.
    since = state.get("done", {}).get(name)
    since = (datetime.fromisoformat(since) - timedelta(days=2)).date().isoformat() if since else ""
    urls, found, opened, matched, refused = [], [], 0, 0, None

    def one(url):
        if refused:
            return None
        page = get(url)
        time.sleep(pause)
        raw = read(url, page) if page else {}
        return {**raw, "images": photos(page, raw["image"])} if raw else raw

    try:
        urls = find_urls(state, since)
        with ThreadPoolExecutor(workers) as pool:
            for url, raw in zip(urls, pool.map(one, urls)):
                opened += 1
                matched += bool(raw)
                home = finish(url, prefix, raw, areas)
                if home and url.rstrip("/") not in known:
                    found.append(home)
    except Refused as error:
        refused = str(error)
    if name in ("Settlin", "Jumbo Homes"):
        key = {"Settlin": "settlin_next", "Jumbo Homes": "jumbo_next"}[name]
        state[key] = state.get(key, 0) + opened
    if not refused and opened:
        state.setdefault("done", {})[name] = datetime.now(timezone.utc).isoformat()
    print(f"{name}: {opened} of {len(urls)} pages, {matched} A-khata, {len(found)} new" + (f", stopped: {refused}" if refused else ""), flush=True)
    return found


def known_areas(data):
    """Coordinates by locality name, from NoBroker homes and EXTRA_AREAS."""
    areas = {re.sub(r"[^a-z0-9]+", " ", h["area"].lower()).strip(): h["geo"] for h in data["homes"] if h["id"].startswith("nb-") and h.get("geo")}
    return {**areas, **EXTRA_AREAS}


def save(data, path=DATA):
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def main():
    data = json.loads(DATA.read_text(encoding="utf-8"))
    state = data.setdefault("sites", {})
    now = datetime.now(timezone.utc)
    if "--if-due" in sys.argv and state.get("attempt") and datetime.fromisoformat(state["attempt"]).astimezone(IST).date() == now.astimezone(IST).date():
        print("Site search not due yet; skipping.")
        return
    state["attempt"] = now.isoformat()
    save(data)
    known = {h["url"].rstrip("/") for h in data["homes"]}
    areas = known_areas(data)
    with ThreadPoolExecutor(len(SITES)) as pool:
        jobs = {n: pool.submit(search, n, data, state, known, areas) for n in SITES}
    for name, job in jobs.items():
        try:
            data["homes"] += job.result()
        except Exception as error:  # one broken site must not stop the others
            print(f"::warning::{name} search failed: {error!r}")
    live = {u.rstrip("/") for u in state.pop("jumbo_live", [])}
    if live:
        kept = [h for h in data["homes"] if not h["id"].startswith("jb-") or h["url"].rstrip("/") in live]
        print(f"Jumbo Homes: {len(data['homes']) - len(kept)} taken down")
        data["homes"] = kept
    state["last"] = now.date().isoformat()
    save(data)


if __name__ == "__main__":
    main()
