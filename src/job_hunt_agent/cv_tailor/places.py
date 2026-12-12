"""
places.py
---------
Whether a job's location is somewhere the user can work, when the two are
written differently: "BKK" is Bangkok, Bangkok is in Thailand, and "SG" is
Singapore. All code, no LLM.

Each location is read into places: a city (from the table below, with its
country) and/or a country (any name or code pycountry knows, plus a few
common short names). Then they're compared at the right level:

    job        you          match?
    BKK        Bangkok      yes: same city
    Thailand   Bangkok      yes: the job is somewhere in Thailand, which includes Bangkok
    Bangkok    Thailand     yes: you can work anywhere in Thailand
    Singapore  Bangkok      no

A place in neither table falls back to comparing the words themselves.
"""

import re
from dataclasses import dataclass

import pycountry

# Cities internships are often in: name -> country (ISO code). Other names and
# abbreviations for them are in CITY_ALIASES.
CITIES = {
    "bangkok": "TH", "chiang mai": "TH", "phuket": "TH", "pattaya": "TH", "chonburi": "TH", "rayong": "TH",
    "nonthaburi": "TH", "samut prakan": "TH",
    "singapore": "SG", "kuala lumpur": "MY", "penang": "MY", "johor bahru": "MY", "jakarta": "ID",
    "ho chi minh city": "VN", "hanoi": "VN", "da nang": "VN", "manila": "PH", "makati": "PH", "cebu": "PH",
    "hong kong": "HK", "shenzhen": "CN", "shanghai": "CN", "beijing": "CN", "guangzhou": "CN", "taipei": "TW",
    "tokyo": "JP", "osaka": "JP", "seoul": "KR", "bangalore": "IN", "mumbai": "IN", "hyderabad": "IN",
    "dubai": "AE", "sydney": "AU", "melbourne": "AU", "london": "GB", "cambridge": "GB", "dublin": "IE",
    "amsterdam": "NL", "berlin": "DE", "munich": "DE", "paris": "FR", "zurich": "CH",
    "new york": "US", "san francisco": "US", "seattle": "US", "toronto": "CA",
}
CITY_ALIASES = {
    "bkk": "bangkok", "krung thep": "bangkok", "กรุงเทพ": "bangkok", "กรุงเทพฯ": "bangkok", "กรุงเทพมหานคร": "bangkok",
    "sg": "singapore", "sgp": "singapore", "kl": "kuala lumpur", "kul": "kuala lumpur",
    "hcmc": "ho chi minh city", "hcm": "ho chi minh city", "saigon": "ho chi minh city", "ho chi minh": "ho chi minh city",
    "hk": "hong kong", "bengaluru": "bangalore", "blr": "bangalore", "nyc": "new york", "new york city": "new york",
    "sf": "san francisco", "bay area": "san francisco",
}
# Country names pycountry doesn't find, and short names to show instead of official ones
COUNTRY_ALIASES = {"uk": "GB", "united kingdom": "GB", "england": "GB", "korea": "KR", "south korea": "KR",
                   "uae": "AE", "usa": "US", "united states": "US", "vietnam": "VN", "taiwan": "TW",
                   "ประเทศไทย": "TH", "ไทย": "TH"}
SHORT_NAMES = {"GB": "UK", "US": "US", "KR": "South Korea", "VN": "Vietnam", "TW": "Taiwan", "AE": "UAE",
               "RU": "Russia", "IR": "Iran", "LA": "Laos"}
# Words around a place that aren't part of it ("Bangkok office", "based in Singapore")
FILLER = re.compile(r"\b(?:office|offices|based|in|at|hq|headquarters|area|metro|province|city of)\b", re.I)


@dataclass(frozen=True)
class Place:
    city: str | None      # key in CITIES, e.g. "bangkok"
    country: str | None   # ISO code, e.g. "TH"
    text: str             # as written, for the fallback and for messages

    def name(self) -> str:
        if self.city:
            # A city-state is just its name: "Singapore", not "Singapore, Singapore"
            city = self.city.title()
            return city if city == country_name(self.country) else f"{city}, {country_name(self.country)}"
        return country_name(self.country) if self.country else self.text


def country_name(code: str | None) -> str:
    if not code:
        return ""
    return SHORT_NAMES.get(code) or pycountry.countries.get(alpha_2=code).name


def country_of(token: str) -> str | None:
    """The ISO code a word names, if it's a country. Codes ("TH", "THA") only
    count in capitals, so the word "in" isn't India."""
    key = token.strip().lower()
    if key in COUNTRY_ALIASES:
        return COUNTRY_ALIASES[key]
    if len(token) <= 3 and not token.isupper():
        return None
    try:
        return pycountry.countries.lookup(token.strip()).alpha_2
    except LookupError:
        return None


def city_of(token: str) -> str | None:
    key = re.sub(r"\s+", " ", token.strip().lower())
    key = CITY_ALIASES.get(key, key)
    return key if key in CITIES else None


def places(text: str) -> list[Place]:
    """The places in one location string. "Bangkok, Thailand" is one place
    (the country just says where Bangkok is); "Bangkok / Singapore" is two."""
    found: list[Place] = []
    for token in re.split(r"[,/|;()]|\s+-\s+|\s+or\s+|\s+and\s+|&", text):
        token = FILLER.sub(" ", token).strip(" .")
        if not token:
            continue
        if city := city_of(token):
            found.append(Place(city, CITIES[city], token))
        elif country := country_of(token):
            # "Thailand" after "Bangkok" only says where Bangkok is
            if not any(p.country == country for p in found):
                found.append(Place(None, country, token))
        else:
            found.append(Place(None, None, token))
    return found


def words_match(a: str, b: str) -> bool:
    a, b = a.strip().lower(), b.strip().lower()
    return bool(a and b) and (a in b or b in a)


def covers(job: Place, mine: Place) -> bool:
    """Whether a job in `job` is somewhere `mine` says the user can work."""
    if job.city and mine.city:
        return job.city == mine.city
    if job.country and mine.country and (not job.city or not mine.city):
        # A whole country on either side: the same country is enough
        return job.country == mine.country
    return words_match(job.text, mine.text)


def location_ok(job_locations: list[str], my_locations: list[str]) -> bool:
    """Any of the job's places is one the user listed (or inside one)."""
    jobs = [p for loc in job_locations for p in places(loc)]
    mine = [p for loc in my_locations for p in places(loc)]
    return any(covers(j, m) for j in jobs for m in mine)


def show(locations: list[str]) -> str:
    """The job's locations as readable names: "Bangkok, Thailand (BKK)"."""
    shown = []
    for loc in locations:
        for p in places(loc):
            name = p.name()
            if p.text.strip().lower() not in name.lower():
                name += f" ({p.text.strip()})"
            if name not in shown:
                shown.append(name)
    return ", ".join(shown)


def mentions_country(text: str, my_locations: list[str]) -> bool:
    """Whether free text (a work-authorisation line) names a country the user
    listed, by name or code ("eligible to work in TH")."""
    for code in {p.country for loc in my_locations for p in places(loc) if p.country}:
        country = pycountry.countries.get(alpha_2=code)
        names = {country.name, getattr(country, "common_name", country.name), country_name(code)}
        names |= {alias for alias, c in COUNTRY_ALIASES.items() if c == code and len(alias) > 3}
        if any(re.search(rf"(?<!\w){re.escape(n)}(?!\w)", text, re.I) for n in names):
            return True
        # Codes count only in capitals, as with locations
        if re.search(rf"\b(?:{code}|{country.alpha_3})\b", text):
            return True
    return False
