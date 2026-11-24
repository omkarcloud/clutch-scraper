"""HTML / JSON -> clean dicts for every /clutch/* endpoint.

Everything on clutch.co is server-rendered: a directory page carries its
50 company rows, the Leaders Matrix and (in window.filterGetQuery) the
filters it applied; a profile page carries the whole company record; the
calls the page scripts make answer HTML fragments, or JSON that wraps one.
There is no JSON data API to ask for fields by name, so every value here is
read from the markup a signed-out visitor is shown. The "connections"
(people's names behind the profile's sign-in overlay) are not read.

Value conventions (shared with the other scraper packages):
  * money     numbers in USD (the site prints nothing else): "$1,000+" ->
              1000, "$100 - $149 / hr" -> min 100 / max 149, "< $25 / hr"
              -> max 25, "$300+ / hr" -> min 300; "Undisclosed" -> null
  * sizes     "250 - 999" -> min 250 / max 999, "Freelancer" -> 1 / 1,
              "10,000+" -> min 10000
  * dates     ISO: "Feb 9, 2023" -> "2023-02-09"; a project's length
              "Aug. 2022 - Ongoing" -> start "2022-08", end null, ongoing
  * shares    "30% Search Engine Optimization" -> name + percent 30
  * keys      snake_case; `link` not `url`; booleans as questions
  * text      plain text, no tags or entities; a missing value is null

Fixtures captured 2026-11-21 (clutch/fixtures/, the big ones gzipped):
directory pages (first page with sponsors and the Leaders Matrix, a city
page with a nearby sponsor, the last page with sparse rows, a filtered
page, a filter mix with no company, an unknown location, ignored filter
values, a page past the end, an unknown path), four profiles (a sponsor
with packages, a company with one package (captured 2026-11-23), a verified
company with a team, an unclaimed one without reviews) and the 404 page,
review answers (first page with the featured
review, page 2, a filtered one, a company without reviews, past the end,
an unknown company), the portfolio block / list / project, search rows of
both kinds with their end markers, locations, filter values, the
directories page and the XML sitemaps.
"""
import math
import re
from urllib.parse import parse_qs, urlparse

import fastjson
from bs4 import BeautifulSoup

from clutch import refs
from clutch.refs import absolute
from scraper_utils.dates import iso_date
from scraper_utils.pages import assigned_json
from scraper_utils.text import html_to_text

CURRENCY = "USD"
_UNDISCLOSED = {"", "undisclosed", "not provided", "n/a", "na", "-"}

_MONTHS = {"jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6, "jul": 7, "aug": 8, "sep": 9, "oct": 10,
           "nov": 11, "dec": 12}

_LISTING_TYPES = {"Sponsor": "sponsored", "Nearby Sponsor": "nearby_sponsored", "Directory": "organic"}


# ---- small helpers -------------------------------------------------------------------

def _soup(html):
    return BeautifulSoup(html or "", "lxml")


def _text(node, sep=" "):
    """A node's text with whitespace collapsed; None when it is empty."""
    if node is None:
        return None
    value = " ".join(node.get_text(sep, strip=True).split())
    return value or None


def _own_text(node):
    """The text a node holds itself, without its child elements' text."""
    if node is None:
        return None
    value = " ".join(" ".join(str(s) for s in node.find_all(string=True, recursive=False)).split())
    return value or None


def _clean(value):
    if value is None:
        return None
    value = " ".join(str(value).split())
    return value or None


def _plain(value):
    """Text that may carry tags (a tooltip) -> plain text."""
    if not value:
        return None
    return _clean(BeautifulSoup(str(value), "lxml").get_text(" ", strip=True))


def _joined(value):
    """A name the site highlights part of ("<b>New Yo</b>rk", a node or its
    HTML) -> the name, its letters kept together."""
    if value is None or value == "":
        return None
    node = value if hasattr(value, "get_text") else BeautifulSoup(str(value), "lxml")
    return _clean(node.get_text(""))


def _multiline(node):
    """A block of rich text -> readable plain text with its line breaks (a
    list item whose text sits in its own paragraph stays on the dash's line)."""
    if node is None:
        return None
    html = node.decode_contents() if hasattr(node, "decode_contents") else str(node)
    html = re.sub(r"(?s)<button\b.*?</button>", "", html)          # "Read more"
    text = html_to_text(html) or ""
    text = re.sub(r"(?m)^-[ \t]*\n+[ \t]*(?=\S)", "- ", text)
    return re.sub(r"\n{3,}", "\n\n", text).strip() or None


def _int(value):
    """The first whole number in a text ("175 reviews", "(371)", "1,234") -> int."""
    if value is None:
        return None
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return int(value)
    match = re.search(r"\d[\d,]*", str(value))
    return int(match.group(0).replace(",", "")) if match else None


def _float(value):
    if value is None:
        return None
    match = re.search(r"\d+(?:\.\d+)?", str(value))
    return float(match.group(0)) if match else None


def _percent(value):
    number = _float(value)
    if number is None:
        return None
    return int(number) if float(number).is_integer() else number


def _money(value):
    """"$1,250" / "$2,600.50" -> a number; text without a number -> None."""
    match = re.search(r"\d[\d,]*(?:\.\d+)?", str(value or ""))
    if not match:
        return None
    number = float(match.group(0).replace(",", ""))
    return int(number) if number.is_integer() else number


def _amounts(value):
    return [int(a.replace(",", "")) for a in re.findall(r"\d[\d,]*", str(value or ""))]


def min_project_size(value):
    """"$1,000+" -> 1000; "Undisclosed" -> None."""
    text = (_clean(value) or "").lower()
    if text in _UNDISCLOSED:
        return None
    amounts = _amounts(text)
    return amounts[0] if amounts else None


def money_range(value):
    """A printed range -> (min, max): "$100 - $149 / hr" -> (100, 149),
    "< $25 / hr" / "Less than $10,000" -> (None, 25 / 10000), "$300+ / hr" /
    "> $200,000" / "$10,000,000 +" -> (300 / ..., None), "$10,000 to
    $49,999" -> (10000, 49999). "Undisclosed" / "Confidential" -> (None, None)."""
    text = (_clean(value) or "").lower()
    amounts = _amounts(text)
    if text in _UNDISCLOSED or not amounts:
        return None, None
    if len(amounts) >= 2:
        return amounts[0], amounts[1]
    if "<" in text or "less" in text or "under" in text:
        return None, amounts[0]
    return amounts[0], None


def employees_range(value):
    """"250 - 999" -> (250, 999); "Freelancer" -> (1, 1); "10,000+" ->
    (10000, None); a single number -> (n, n); nothing -> (None, None)."""
    text = (_clean(value) or "").lower()
    if not text or text in _UNDISCLOSED:
        return None, None
    if text.startswith("freelance"):
        return 1, 1
    amounts = _amounts(text)
    if not amounts:
        return None, None
    if len(amounts) >= 2:
        return amounts[0], amounts[1]
    return (amounts[0], None) if "+" in text else (amounts[0], amounts[0])


def _pricing(min_size_text, hourly_text):
    low, high = money_range(hourly_text)
    return {"currency": CURRENCY, "min_project_size": min_project_size(min_size_text),
            "hourly_rate_min": low, "hourly_rate_max": high}


def _employees(value):
    low, high = employees_range(value)
    return {"min": low, "max": high}


def share(value):
    """"30% Search Engine Optimization" -> {name, percent}."""
    text = _clean(value)
    if not text:
        return None
    match = re.match(r"^(\d+(?:\.\d+)?)\s*%\s*(.+)$", text)
    if not match:
        return {"name": text, "percent": None}
    return {"name": match.group(2).strip(), "percent": _percent(match.group(1))}


def _month(word):
    return _MONTHS.get(re.sub(r"[^a-z]", "", (word or "").lower())[:3])


def project_period(value):
    """A review's project length -> (start, end, is_ongoing), months as
    "YYYY-MM": "Aug. 2022 - Ongoing" -> ("2022-08", None, True), "Jan. - Dec.
    2025" -> ("2025-01", "2025-12", False), "July 2025" -> the same month
    twice. Text that is not a period -> (None, None, None)."""
    text = _clean(value)
    if not text:
        return None, None, None
    parts = [p.strip() for p in re.split(r"\s+[-–]\s+", text)]

    def read(part):
        match = re.match(r"^([A-Za-z]+)\.?(?:\s+(\d{4}))?$", part)
        if not match or not _month(match.group(1)):
            return None, None
        return _month(match.group(1)), int(match.group(2)) if match.group(2) else None

    start_month, start_year = read(parts[0])
    if start_month is None:
        return None, None, None
    if len(parts) == 1:
        if start_year is None:
            return None, None, None
        month = f"{start_year}-{start_month:02d}"
        return month, month, False
    ongoing = parts[1].lower().startswith("ongoing")
    end_month, end_year = (None, None) if ongoing else read(parts[1])
    if start_year is None:
        start_year = end_year
    start = f"{start_year}-{start_month:02d}" if start_year else None
    end = f"{end_year}-{end_month:02d}" if end_month and end_year else None
    return start, end, ongoing


def _stars(node):
    """A rating printed as a star bar (--sgStarsRating: 98%) -> 4.9."""
    match = re.search(r"sgStarsRating:\s*([\d.]+)%", (node.get("style") or "") if node is not None else "")
    return round(float(match.group(1)) / 20, 1) if match else None


def _tooltip(node):
    return _plain(node.get("data-tooltip-content")) if node is not None else None


def _logo(node):
    img = node.select_one("img") if node is not None and node.name != "img" else node
    return absolute(img.get("src").strip()) if img is not None and img.get("src") else None


def title_of(html):
    """Every <title> of a page, in order (the site's 404 body adds its own
    second one to a page that answers HTTP 200)."""
    return [" ".join(t.split()) for t in re.findall(r"<title[^>]*>(.*?)</title>", html or "", re.S | re.I)]


_NOT_FOUND_TITLE = re.compile(r"404\W+not found", re.I)


def is_not_found_page(html):
    """True for the site's "404 - Not Found" body, whatever status carried it.
    The whole title is matched: a profile's title starts with the company's
    name, and a company may be named "4040 Agency"."""
    return any(_NOT_FOUND_TITLE.fullmatch(t) for t in title_of(html))


# ---- directory pages -----------------------------------------------------------------

def _location_of_row(node):
    """A row's location cell -> {name, city, region, country_code,
    street_address, postal_code, is_service_area}."""
    if node is None:
        return None
    name = _own_text(node)
    meta = {m.get("itemprop"): _clean(m.get("content")) for m in node.select("meta[itemprop]")}
    serves = bool(name and name.lower().startswith("serves "))
    return {
        "name": name[len("Serves "):] if serves else name,
        "city": meta.get("addressLocality"),
        "region": meta.get("addressRegion"),
        "country_code": meta.get("addressCountry"),
        "street_address": meta.get("streetAddress"),
        "postal_code": meta.get("postalCode"),
        "is_service_area": serves,
    }


def _services_of_row(node):
    """A row's "Services provided" list -> [{name, percent, is_clutch_certified}]."""
    out, seen = [], set()
    for item in node.select(".provider__services-list-item") if node is not None else []:
        label = item.select_one(".provider__services-list-item-text") or item
        entry = share(_own_text(label))
        if not entry or entry["name"] in seen:
            continue
        seen.add(entry["name"])
        certified = any("more" not in " ".join(mark.parent.get("class") or [])
                        for mark in label.select(".provider__services-list-item-certified")
                        if mark.parent is label)
        out.append({**entry, "is_clutch_certified": certified})
    return out


def _insights_of_row(node):
    """The "More Info" tabs of a row -> [{type, title, summary, highlights}]:
    what the site tells about recent reviews, industries, cost, countries,
    languages and so on, each tab with its sentences and its listed values."""
    out = []
    for tab in node.select("button.sg-tabs-expanded__tab[data-insight]") if node is not None else []:
        section = tab.find_next_sibling("section")
        summary = highlights = None
        if section is not None:
            block = section.select_one(".provider-insight__summary")
            if block is not None:
                paragraph = block.select_one(".provider-insight__text")
                summary = _text(paragraph) if paragraph is not None else _own_text(block)
            values = []
            for item in section.select(".features__item, .statistic__item, .provider-insight__industry-token, "
                                       ".insight-countries__country, .insight-countries__item, "
                                       ".insight-review__text, .sg-token-v2, .provider-insight__list-item"):
                value = _text(item)
                if value and value not in values:
                    values.append(value)
            highlights = values
        out.append({"type": (tab.get("data-insight") or "").replace("-", "_"), "title": _text(tab),
                    "summary": summary, "highlights": highlights or []})
    return out


def _row_rating(item):
    """A directory row's (rating, review count), as the row prints them. A
    company without an address has no schema.org block on its row (Promodo:
    the row prints 4.8 and 54 reviews, 2026-11-23), so that block is only the
    fallback. A row the site marks "Not yet reviewed" -> (None, 0)."""
    printed = item.select_one(".provider__rating")
    rating = _float(_text(printed.select_one(".sg-rating__number"))) if printed is not None else None
    count = _int(_text(printed.select_one(".sg-rating__reviews"))) if printed is not None else None
    if rating is None:
        block = item.select_one('meta[itemprop="ratingValue"]')
        rating = _float(block.get("content")) if block is not None else None
    if count is None:
        block = item.select_one('meta[itemprop="reviewCount"]')
        count = _int(block.get("content")) if block is not None else None
    return rating or None, count or 0


def _row(item, position):
    """One directory row -> a company dict."""
    box = item.select_one(".provider")
    if box is None:
        return None
    slug = refs.slug_of((item.select_one("a.provider__title-link") or {}).get("href")
                        or (item.select_one("a.provider__logotype") or {}).get("href"))
    rating, review_count = _row_rating(item)
    mark = item.select_one(".provider__verified-mark")
    highlight = lambda name: _own_text(item.select_one(f".provider__highlights-item.{name}"))  # noqa: E731
    phone = item.select_one('meta[itemprop="telephone"]')
    description = item.select_one(".provider__description-text-more")
    website = item.select_one("a.website-link__item")
    kind = box.get("data-type")
    return {
        "id": _int(box.get("data-clutch-pid")),
        "name": _clean(box.get("data-title")) or _text(item.select_one(".provider__title")),
        "slug": slug,
        "link": refs.profile_link(slug) if slug else None,
        "logo": _logo(item.select_one(".provider__logotype")),
        "position": position,
        "listing_type": _LISTING_TYPES.get(kind, "organic"),
        "is_sponsored": kind in ("Sponsor", "Nearby Sponsor"),
        "rating": rating,
        "review_count": review_count,
        "verification": _text(mark),
        "is_verified": mark is not None,
        "has_clutch_guarantee": item.select_one(".provider__guarantee-mark") is not None,
        "description": _own_text(description),
        "pricing": _pricing(highlight("min-project-size"), highlight("hourly-rate")),
        "employees": _employees(highlight("employees-count")),
        "services": _services_of_row(item.select_one(".provider__services--provided")),
        "location": _location_of_row(item.select_one(".provider__highlights-item.location")),
        "phone": _clean(phone.get("content")) if phone is not None else None,
        "website": refs.website_of(website.get("href") or website.get("data-link")) if website is not None else None,
        "insights": _insights_of_row(item.select_one(".provider__insights")),
    }


def _score(value):
    """"20/20 Reviews" -> {name, score, max_score}; "1.6 Other" -> max null."""
    text = _clean(value)
    match = re.match(r"^([\d.]+)(?:\s*/\s*([\d.]+))?\s+(.+)$", text or "")
    if not match:
        return None
    return {"name": match.group(3), "score": _percent(match.group(1)),
            "max_score": _percent(match.group(2)) if match.group(2) else None}


def _leader(item, rank, group, points):
    """One Leaders Matrix row -> a company dict with its scores."""
    box = item.select_one(".provider")
    if box is None:
        return None
    slug = refs.slug_of((item.select_one("a.provider__title-link") or {}).get("href"))
    highlight = lambda name: _own_text(item.select_one(f".provider__highlights-item.{name}"))  # noqa: E731
    ability = item.select_one(".provider__services--ability-to-deliver")
    focus = item.select_one(".provider__services--service-focus")
    total = ability.select_one(".provider__services-score") if ability is not None else None
    parts = [_score(_tooltip(span)) for span in ability.select(".provider__services-chart-item")] if ability is not None else []
    website = item.select_one("a.website-link__item")
    company_id = _int(box.get("data-clutch-pid"))
    return {
        "id": company_id,
        "name": _clean(box.get("data-title")),
        "slug": slug,
        "link": refs.profile_link(slug) if slug else None,
        "logo": _logo(item.select_one(".provider__logotype")),
        "group": group,
        "rank": rank,
        "is_sponsored": "sponsor" in (box.get("class") or []),
        "ability_to_deliver": {
            "score": _float(_text(total.select_one("strong"))) if total is not None else None,
            "max_score": _float((_own_text(total) or "").lstrip("/ ")) if total is not None else None,
            "parts": [p for p in parts if p],
        },
        "service_focus": [s for s in (share(_text(i)) for i in focus.select(".provider__services-list-item"))
                          if s] if focus is not None else [],
        "matrix_position": points.get(str(company_id)),
        "pricing": _pricing(highlight("min-project-size"), highlight("hourly-rate")),
        "employees": _employees(highlight("employees-count")),
        "location": {"name": highlight("location")},
        "website": refs.website_of(website.get("href") or website.get("data-link")) if website is not None else None,
    }


def _leaders(soup):
    """The Leaders Matrix of a directory page -> {leaders, contenders}. The
    list holds the leaders first (each has a point on the chart), then the
    contenders; both are numbered from 1 by the site."""
    section = soup.select_one("#lm-providers__section")
    if section is None:
        return {"leaders": [], "contenders": []}
    points = {}
    for point in soup.select("#chart-points .point"):
        style = point.get("style") or ""
        left = re.search(r"--bubble-left:\s*([\d.]+)%", style)
        bottom = re.search(r"--bubble-bottom:\s*([\d.]+)%", style)
        points[str(point.get("data-id"))] = {
            "focus_percent": _percent(left.group(1)) if left else None,
            "ability_to_deliver_percent": _percent(bottom.group(1)) if bottom else None,
        }
    leaders_count = _int(_text(soup.select_one("#lm-leaders-amount")))
    leaders, contenders = [], []
    for index, item in enumerate(section.select("li.provider-list-item")):
        box = item.select_one(".provider")
        rank = _int(box.get("data-position")) if box is not None else None
        is_leader = index < leaders_count if leaders_count is not None else str(_int((box or {}).get("data-clutch-pid"))) in points
        row = _leader(item, rank, "leader" if is_leader else "contender", points)
        if row:
            (leaders if is_leader else contenders).append(row)
    return {"leaders": leaders, "contenders": contenders}


def _selected(state):
    """window.filterGetQuery's Selected -> ({site key: [{value, name}]},
    {site key: the keys whose value the site ignored})."""
    applied, ignored = {}, []
    for key, entry in ((state or {}).get("Selected") or {}).items():
        values = [v for v in (entry or {}).get("values") or [] if isinstance(v, dict)]
        good = [{"value": str(v.get("value")), "name": _clean(v.get("name"))} for v in values if v.get("value") not in (None, "")]
        if len(good) < len(values):
            ignored.append(key)
        if good:
            applied[key] = good
    return applied, ignored


def parse_directory(html, path, page=1):
    """A directory page -> {category, location, sort_by, filters,
    total_count, companies, leaders, contenders, page_id, parent_page_id,
    applied, ignored, is_past_end}. `applied` / `ignored` are keyed by the
    site's own filter keys, for the caller to check against what it sent.

    A page past the last one is the site's 404 body under HTTP 200: it comes
    back as is_past_end with no rows and no totals."""
    if is_not_found_page(html):
        return {"is_past_end": True, "companies": [], "leaders": [], "contenders": [], "total_count": None,
                "applied": {}, "ignored": [], "category": None, "location": None, "sort_by": None, "filters": [],
                "page_id": None, "parent_page_id": None}
    soup = _soup(html)
    state = assigned_json(html, "window.filterGetQuery") or {}
    applied, ignored = _selected(state)
    companies = []
    for index, item in enumerate(soup.select("#providers__list li.provider-list-item")):
        row = _row(item, (page - 1) * refs.LIST_PAGE_SIZE + index + 1)
        if row:
            companies.append(row)
    amount = soup.select_one("#directory-navbar-companies-amount")
    canonical = soup.select_one('link[rel="canonical"]')
    name = re.search(r'"category":"((?:[^"\\]|\\.)*)"', html)
    query = parse_qs(urlparse(str(state.get("URL") or "")).query)
    sort_token = (query.get("sort_by") or [None])[0]
    place = (applied.get("geona_id") or [None])[0]
    switches = {"verification": "Verified", "clutch_guarantee": "Clutch Guarantee"}
    filters = [{"name": refs.LIST_PARAM_OF_KEY.get(key, key),
                "values": [{"value": refs.public_value(key, v["value"]), "label": switches.get(key, v["name"])} for v in values]}
               for key, values in applied.items() if key != "geona_id"]
    return {
        "category": {
            "path": path,
            "name": _clean(fastjson.loads(f'"{name.group(1)}"')) if name else None,
            "title": _text(soup.select_one("h1")),
            "link": canonical.get("href").split("?")[0] if canonical is not None else refs.category_link(path),
        },
        "location": {"id": _int(place["value"]), "name": place["name"]} if place else None,
        "sort_by": refs.LIST_SORT_OF_TOKEN.get(sort_token, "sponsored"),
        "filters": filters,
        "total_count": _int(_text(amount)) if amount is not None else None,
        "companies": companies,
        **_leaders(soup),
        "page_id": _clean(state.get("PageId")),
        "parent_page_id": _clean(state.get("ParentPageId")),
        "applied": applied,
        "ignored": ignored,
        "is_past_end": False,
    }


def total_pages(total_count, page_size):
    return math.ceil(total_count / page_size) if total_count else 0


# ---- the directory's filter values ------------------------------------------------------

def parse_filters(payload):
    """The site's filter data of a directory -> [{name, label, type, values:
    [{value, label, count}]}], named by our own params, with the value a
    caller passes back. Focus areas carry their group; the site's internal
    tags among the diversity flags are left out."""
    groups = {}
    for key, entry in payload.items():
        if key.startswith("group_") and isinstance(entry, dict):
            for choice in entry.get("choices") or []:
                groups[choice.get("slug")] = _clean(entry.get("filterName"))
    labels = {"sort_by": "Sort by", "reviews": "Reviews", "client_budget": "Client budget", "hourly_rate": "Hourly rate",
              "agency_size": "Company size", "industries": "Industry", "related_services": "Services",
              "client_type": "Client type", "focus_areas": "Focus areas", "flags": "Diversity",
              "specializations": "Special criteria", "verification": "Verified", "clutch_guarantee": "Clutch Guarantee"}
    order = ["sort_by", "reviews", "client_budget", "hourly_rate", "agency_size", "industries", "related_services",
             "client_type", "focus_areas", "flags", "specializations", "verification", "clutch_guarantee"]
    out = []
    for key in order:
        entry = payload.get(key)
        if not isinstance(entry, dict):
            continue
        values = []
        for choice in entry.get("choices") or []:
            token, label, count = str(choice.get("value") or ""), _clean(choice.get("label")), choice.get("count")
            if key == "sort_by":
                value = refs.LIST_SORT_OF_TOKEN.get(token, "sponsored")
                values.append({"value": value, "label": label, "count": None})
                continue
            if key in ("verification", "clutch_guarantee"):
                if token != "true":
                    continue
                values.append({"value": "true", "label": labels[key], "count": count})
                continue
            if key in ("reviews", "client_budget") and token == "0":
                continue                                   # "All companies" / "Any price": the unfiltered list
            if token in ("", "-1"):
                continue
            if key in ("flags", "specializations") and token not in refs.PUBLIC_VALUES[key]:
                continue
            value = {"value": refs.public_value(key, token), "label": label, "count": count}
            if key == "focus_areas":
                value["group"] = groups.get(choice.get("slug") or token)
            values.append(value)
        out.append({"name": "sort_by" if key == "sort_by" else refs.LIST_PARAM_OF_KEY[key], "label": labels[key],
                    "is_multiple": entry.get("type") in ("multi", "custom"), "values": values})
    return out


# ---- locations -------------------------------------------------------------------------

_LOCATION_TYPES = {"CITY": "city", "PROVINCE": "region", "COUNTRY": "country"}


def parse_locations(rows):
    """The site's place rows -> [{id, name, type, company_count, population,
    has_companies}]. The rows' CountryCode is left out: the site sends it
    empty on every row, countries included (2026-11-23)."""
    out = []
    for row in rows or []:
        if not isinstance(row, dict) or row.get("GeonaID") in (None, ""):
            continue
        kind = str(row.get("Type") or "")
        out.append({
            "id": row.get("GeonaID"),
            "name": _joined(row.get("Name")),
            "type": _LOCATION_TYPES.get(kind.upper(), kind.lower() or None),
            "company_count": row.get("Count"),
            "population": row.get("Population") or None,
            "has_companies": bool(row.get("HasProviders")),
        })
    return out


# ---- the directories page --------------------------------------------------------------

def parse_categories(html):
    """The site's "All Directories & Reviews" page -> [{group, name, path,
    link, id}], in the page's order."""
    out, seen = [], set()
    for group in _soup(html).select("#sitemap .sitemap-wrap"):
        group_name = _text(group.select_one("button.sitemap-button"))
        for entry in group.select(".sitemap-data"):
            link = entry.select_one("a.sitemap-data__wrap-link")
            path = refs.category_of(link.get("href")) if link is not None else None
            if not path or path in seen:
                continue
            seen.add(path)
            menu = entry.select_one(".sitemap-data__menu-show")
            out.append({
                "id": _int(menu.get("data-id")) if menu is not None else None,
                "name": _text(entry.select_one("button.sitemap-data__wrap-button")),
                "group": group_name,
                "path": path,
                "link": refs.category_link(path),
            })
    return out


# ---- search ----------------------------------------------------------------------------

def _next_offset(html, kind):
    """The offset marker a search answer ends with: the next offset, or 0
    when nothing follows. None when the answer has no marker."""
    match = re.search(r'class="%s-offset"[^>]*data-offset="(\d+)"' % kind, html or "")
    return int(match.group(1)) if match else None


def parse_search_companies(html):
    """Profile rows of the site search -> ([company], has_more)."""
    out = []
    for item in _soup(html).select(".profile__wrap"):
        slug = refs.slug_of((item.select_one("a.profile__view-link") or {}).get("href")
                            or (item.select_one("a.company_info__totals") or {}).get("href"))
        cells = {}
        for cell in item.select(".module-list .list-item"):
            cells[(_tooltip(cell) or "").lower()] = _text(cell)
        services = [_text(chip) for chip in item.select(".profile__chip")]
        more = item.select_one(".profile__link")
        if more is not None:
            services += [s.strip() for s in (_tooltip(more) or "").split(",")]
        rating = _float(_text(item.select_one(".rating")))
        out.append({
            "id": _int(item.get("id")),
            "name": _joined(item.select_one(".company_title")),
            "slug": slug,
            "link": refs.profile_link(slug) if slug else None,
            "logo": _logo(item.select_one(".company_logotype")),
            "rating": rating or None,
            "review_count": _int(_text(item.select_one(".company_info__totals"))) or 0,
            "services": [s for s in services if s],
            "pricing": _pricing(cells.get("min. project size"), cells.get("avg. hourly rate")),
            "employees": _employees(cells.get("employees")),
            "location": {"name": cells.get("location")},
        })
    return out, bool(_next_offset(html, "profiles"))


def parse_search_categories(html):
    """Directory rows of the site search -> ([{name, path, link,
    company_count}], has_more)."""
    out = []
    for item in _soup(html).select("a.companies_item"):
        path = refs.category_of(item.get("href"))
        if not path:
            continue
        count = item.select_one(".companies_count")
        name = item.find("span")
        out.append({"name": _joined(name), "path": path, "link": refs.category_link(path),
                    "company_count": _int(_text(count))})
    return out, bool(_next_offset(html, "companies"))


# ---- reviews ---------------------------------------------------------------------------

_RATING_KEYS = {"quality": "quality", "schedule": "schedule", "cost": "cost", "willing to refer": "willing_to_refer"}
_INTERVIEW_KEYS = ("background", "challenge", "solution", "results")
_NO_ANSWER = {"", "n/a", "na", "n.a.", "-"}        # what a reviewer types to skip a question


def _labelled(article, selector):
    """The cells of a review that say what they are in a tooltip -> {label: node}."""
    return {(_tooltip(cell) or "").lower(): cell for cell in article.select(selector)}


def _interview(block):
    """One section of the interview -> [{question, answer}]: the site prints
    each question in bold, then its answer."""
    out, question, answer = [], None, []

    def flush():
        if question or answer:
            text = "\n".join(answer)
            out.append({"question": question, "answer": None if text.strip().lower() in _NO_ANSWER else text})

    for child in block.find_all(["p", "ul", "ol"], recursive=False):
        strong = child.find("strong")
        text = _text(child)
        if child.name == "p" and strong is not None and _text(strong) == text:
            flush()
            question, answer = text, []
        elif text:
            answer.append(html_to_text(str(child)) if child.name != "p" else text)
    flush()
    return out


def _review(article, slug=None):
    review_id = _int(article.get("data-review-id") or (article.get("id") or "").replace("review-", ""))
    share_button = article.select_one(".profile-review__share-button")
    data = _labelled(article, ".profile-review__data li.data--item")
    who = _labelled(article, ".profile-review__reviewer li.reviewer_list--item")
    size = _text(data.get("project size"))
    size_min, size_max = money_range(size)
    start, end, ongoing = project_period(_text(data.get("project length")))
    ratings = {}
    for box in article.select(".profile-review__rating-metrics dl"):
        key = _RATING_KEYS.get((_text(box.select_one("dt")) or "").lower())
        if key:
            ratings[key] = _float(_text(box.select_one("dd")))
    name = _text(article.select_one(".reviewer_card--name"))
    anonymous = not name or name.lower() == "anonymous"
    interview = {}
    for key in _INTERVIEW_KEYS:
        block = article.select_one(f'[id^="{key}-"]')
        interview[key] = _interview(block) if block is not None else []
    quote = _text(article.select_one(".profile-review__quote"))
    return {
        "id": review_id,
        "title": _text(article.select_one(".profile-review__header h3")),
        "link": refs.review_link(slug, review_id) if slug and review_id else None,
        "share_link": share_button.get("data-url") if share_button is not None else None,
        "is_featured": "profile-review__featured" in (article.get("class") or []),
        "date": iso_date(_text(article.select_one(".profile-review__date"))),
        "rating": _float(_text(article.select_one(".profile-review__rating .sg-rating__number"))),
        "ratings": {key: ratings.get(key) for key in _RATING_KEYS.values()},
        "quote": quote.strip('"“” ') if quote else None,
        "summary": _text(article.select_one(".profile-review__summary")),
        "feedback": _text(article.select_one(".profile-review__feedback")),
        "project": {
            "services": [_text(s) for s in (data.get("services").select(".profile-review__data-item") if data.get("services") is not None else [])],
            "focus_areas": [_text(s) for s in (data.get("focus areas").select(".profile-review__data-item") if data.get("focus areas") is not None else [])],
            "size": None if (size or "").lower() == "confidential" else size,
            "size_min": size_min,
            "size_max": size_max,
            "is_size_confidential": (size or "").lower() == "confidential",
            "currency": CURRENCY,
            "start": start,
            "end": end,
            "is_ongoing": ongoing,
        },
        "reviewer": {
            "name": None if anonymous else name,
            "is_anonymous": anonymous,
            "position": _text(article.select_one(".reviewer_position")),
            "industry": _text(who.get("industry")),
            "location": _text(who.get("location")),
            "company_size": _text(who.get("client size")),
            "is_verified": article.select_one(".profile-review__reviewer-verification-badge") is not None,
        },
        "review_type": _text(who.get("review type")),
        "interview": interview,
    }


def parse_review_cards(html, slug=None):
    """Every review card of a block of HTML -> [review]."""
    return [_review(article, slug) for article in _soup(html).select("article.profile-review")]


def _review_filters(container):
    """The reviews' own filters -> [{name, label, values: [{value, label, count}]}]."""
    spec = (("services", "service_provided", "Services", None), ("project_size", "project_cost", "Project size", refs.PROJECT_SIZE_OF_TOKEN),
            ("industry", "industry", "Industry", None), ("location", "location", "Location", None))
    out = []
    for name, key, label, rename in spec:
        entry = (container or {}).get(key) or {}
        choices = entry.get("choices") or []
        if isinstance(choices, dict):
            choices = list(choices.values())
        values = []
        for choice in choices:
            token = str(choice.get("value") or "")
            if not token:
                continue
            values.append({"value": (rename or {}).get(token, token), "label": _clean(choice.get("label")),
                           "count": choice.get("count")})
        out.append({"name": name, "label": label, "is_multiple": entry.get("type") == "multi", "values": values})
    return out


def parse_reviews(payload, slug=None):
    """The reviews call's JSON -> {total_count, reviews, filters, applied}.
    `applied` is what the site says it filtered by, keyed by its own keys;
    the total is the count the page prints ("Showing 11-20 of 371 Reviews"),
    0 for a company without reviews, None past the last page."""
    html = payload.get("Providers") or ""
    reviews = parse_review_cards(html, slug)
    shown = re.search(r"Showing\s+[\d,]+\s*-\s*[\d,]+\s+of\s+([\d,]+)\s+Review", html)
    container = payload.get("FacetsContainer") or {}
    applied = {key: [str(v) for v in (entry.get("values") or []) if v not in (None, "")]
               for key, entry in container.items() if isinstance(entry, dict)}
    return {
        "total_count": _int(shown.group(1)) if shown else (0 if not reviews and "page=" not in str(payload.get("URL")) else None),
        "reviews": reviews,
        "filters": _review_filters(container),
        "applied": applied,
    }


# ---- profile pages ---------------------------------------------------------------------

def _ld_business(soup):
    """The page's schema.org LocalBusiness block, or {}."""
    for script in soup.select('script[type="application/ld+json"]'):
        try:
            data = fastjson.loads(script.string or "")
        except Exception:
            continue
        if isinstance(data, dict) and data.get("@type") == "LocalBusiness":
            return data
    return {}


def _summary_details(soup):
    """The profile's summary cells -> {label: text} ("min project size": "$1,000+")."""
    out = {}
    for cell in soup.select("#summary_section .profile-summary__detail"):
        label = (_text(cell.select_one(".profile-summary__detail-label")) or "").lower()
        title = cell.select_one(".profile-summary__detail-title")
        if label:
            out[label] = _text(title)
    return out


def _chart(soup, name):
    """One tab of the "Service Lines & Focus" chart -> [{name, percent,
    is_clutch_certified, link}]."""
    out = []
    for item in soup.select(f'.chart-legend__tab-content[data-chart="{name}"] > dl .chart-legend__item, '
                            f'.chart-legend__tab-content[data-chart="{name}"] > .chart-legend__list .chart-legend__item'):
        label = item.select_one(".chart-legend__item-name")
        link = label.select_one("a") if label is not None else None
        if _text(label) is None:
            continue
        out.append({"name": _text(label), "percent": _percent(_text(item.select_one(".chart-legend__item-percent"))),
                    "is_clutch_certified": "chart-legend__item--is-certified" in (item.get("class") or []),
                    "link": absolute(link.get("href")) if link is not None else None})
    return out


def _focus(soup):
    """The chart's Focus tab -> [{group, items: [{name, percent}]}]."""
    out = []
    for group in soup.select('.chart-legend__tab-content[data-chart="focus"] .chart-legend__group'):
        items = [{"name": _text(i.select_one(".chart-legend__item-name")),
                  "percent": _percent(_text(i.select_one(".chart-legend__item-percent")))}
                 for i in group.select(".chart-legend__item")]
        out.append({"group": _text(group.select_one(".chart-legend__group-title")),
                    "items": [i for i in items if i["name"]]})
    return out


# The label the page's own script prints for a service's most common project
# size (its data-most-common-projectcost index; _pricingSnapshot.js, 2026-11-21).
_PROJECT_SIZE_LABELS = (None, "< $10,000", "$10,000 - $49,999", "$50,000 - $199,999", "$200,000 - $999,999",
                        "$1,000,000 - $9,999,999", "$10,000,000+", None)


def _pricing_snapshot(soup, details):
    box = soup.select_one("#pricing-snapshot")
    base = _pricing(details.get("min project size"), details.get("hourly rate"))
    if box is None:
        return {**base, "cost_rating": None, "clients_feedback": None, "most_common_project_size": None,
                "by_service": [], "packages_from": []}
    def bucket(index):
        try:
            return _PROJECT_SIZE_LABELS[int(index)]
        except (TypeError, ValueError, IndexError):
            return None

    common = box.select_one("#common-project-size-value")
    common_label = _text(common.select_one("b")) if common is not None else None
    low, high = money_range(common_label)
    by_service = []
    for button in box.select(".pricing-snapshot__service"):
        if (button.get("data-service-line") or "").lower() == "all":
            continue
        confidential = button.get("data-confidential") == "true"
        label = None if confidential else bucket(button.get("data-most-common-projectcost"))
        s_low, s_high = money_range(label)
        if label and label.endswith("+"):
            s_low, s_high = s_high or s_low, None
        by_service.append({"service": _clean(button.get("data-service-line")),
                           "most_common_project_size": label, "project_size_min": s_low, "project_size_max": s_high,
                           "review_count": _int(button.get("data-reviews-count")),
                           "pricing_guide_link": button.get("data-guidance-link") or None})
    packages = []
    for item in box.select(".pricing-snapshot__package"):
        price = item.select_one(".pricing-snapshot__package-pricing")
        period = re.search(r"/\s*([a-z]+)\s*$", _text(price) or "")
        packages.append({"name": _text(item.select_one(".pricing-snapshot__package-title")),
                         "starting_price": _money(_text(price.select_one("b")) if price is not None else None),
                         "period": period.group(1) if period else None})
    return {
        **base,
        "cost_rating": _float(_own_text(box.select_one(".profile-metrics__value--rating"))),
        "clients_feedback": _text(box.select_one(".pricing-snapshot__clients-feedback-description")),
        "most_common_project_size": {
            "label": common_label, "min": low, "max": high,
            "review_count": _int(_own_text(common)),
        } if common_label else None,
        "by_service": by_service,
        "packages_from": packages,
    }


def _packages(soup, priced=()):
    """The Packages section -> [{name, title, description, tiers: [{name,
    price, period, is_featured, features}], features: [{name, values}]}]:
    the tiers with their key features, and the full comparison table. A
    company with one package has no dropdown to name it: the name then comes
    from `priced`, the pricing snapshot's cards ("SEO Packages" -> "SEO")."""
    names = [_clean(i.get("title")) for i in soup.select("#packages-details-dropdown .sg-dropdown-v2-list-item__input")]
    blocks = soup.select("#packages .package-content")
    if not names and len(priced) == len(blocks):
        names = [re.sub(r"\s+packages?$", "", card.get("name") or "", flags=re.I) or None for card in priced]
    out = []
    for index, block in enumerate(blocks):
        tiers = []
        for tier in block.select(".profile-packages__tiers .profile-packages__tier"):
            unit = (_text(tier.select_one(".profile-packages__tier-unit")) or "").lstrip("/ ") or None
            tiers.append({"name": _text(tier.select_one(".profile-packages__tier-title")),
                          "price": _money(_text(tier.select_one(".profile-packages__tier-amount"))),
                          "currency": CURRENCY,
                          "period": unit,
                          "is_featured": "profile-packages__tier--featured" in (tier.get("class") or []),
                          "key_features": [f for f in (_text(i) for i in tier.select(".profile-packages__tier-feature")) if f]})
        features = []
        table = block.select_one(".packages-details-table__container")
        if table is not None:
            columns = [_text(c) for c in table.select("thead .packages-details-table__price-title")]
            for row in table.select("tbody tr"):
                name = _text(row.select_one("th"))
                if not name:
                    continue
                if row.select_one("td button") is not None:        # the "Request a Quote" row
                    continue
                values = []
                for column, cell in zip(columns, row.select("td")):
                    text = _text(cell)
                    if text in ("–", "-", "—"):                    # the site's "not in this tier"
                        text = None
                    included = cell.select_one('[class*="icon-check"]') is not None
                    values.append({"tier": column, "value": text, "is_included": bool(text) or included})
                features.append({"name": name, "values": values})
        out.append({"name": names[index] if index < len(names) else None,
                    "title": _text(block.select_one(".packages-details__package-info-title")),
                    "description": _text(block.select_one(".packages-details__package-info-description")),
                    "tiers": tiers, "features": features})
    return out


def _team(soup):
    section = soup.select_one("section#about-the-team")
    if section is None:
        return None
    story = None
    content = section.select_one(".profile-company-story__content")
    if content is not None:        # the story's paragraphs follow the title (the site nests a <p> in a <p>)
        story = _multiline("".join(str(c) for c in content.children
                                   if "profile-company-story__title" not in (getattr(c, "get", lambda *_: [])("class") or [])))
    image = section.select_one(".profile-company-story__image")
    members = []
    for card in section.select(".profile-team-member-card"):
        name = card.select_one(".profile-team-member-card__name")
        photo = card.select_one("img")
        members.append({"name": _text(name.select_one("b")) if name is not None else None,
                        "title": _own_text(name),
                        "photo": absolute(photo.get("src")) if photo is not None and photo.get("src") else None})
    facts = []
    for item in section.select(".profile-company-quick-facts__item"):
        details = [_text(li) for li in BeautifulSoup(item.get("data-tooltip-content") or "", "lxml").select("li")]
        facts.append({"name": _text(item), "details": [d for d in details if d]})
    return {
        "story": story,
        "story_image": absolute(image.get("src")) if image is not None and image.get("src") else None,
        "members": [m for m in members if m["name"]],
        "quick_facts": [f for f in facts if f["name"]],
    }


def _table(node):
    """A two-column table -> {label in lower case: value}."""
    out = {}
    cells = [_own_text(td) or _text(td) for td in node.select("td")] if node is not None else []
    for label, value in zip(cells[0::2], cells[1::2]):
        if label:
            out[label.lower()] = value
    return out


def _verification(soup):
    section = soup.select_one("section#verification")
    mark = soup.select_one("#header .profile-summary__verified-mark-heading")
    status = _text(mark)
    if section is None:
        return {"status": status, "is_verified": status is not None, "description": None,
                "verified_review_count": None, "last_updated": None, "business_entity": None, "credit_report": None}
    cards = {(_text(c.select_one("dt")) or "").lower(): c.select_one("dd") for c in section.select(".profile-verification__metrics-card")}
    tables = {(_text(t.select_one(".profile-verification__table-title")) or "").lower(): _table(t.select_one("table"))
              for t in section.select(".profile-verification__table")}
    entity, credit = tables.get("business entity"), tables.get("credit report results")
    return {
        "status": status,
        "is_verified": status is not None,
        "description": _text(section.select_one(".profile-verification__info-text")),
        "verified_review_count": _int(_own_text(cards.get("verified client reviews"))),
        "last_updated": iso_date(_text(cards.get("last updated"))),
        "business_entity": {
            "name": entity.get("business entity name"),
            "id": entity.get("id"),
            "status": entity.get("status"),
            "jurisdiction": entity.get("jurisdiction of formation"),
            "formation_date": iso_date(entity.get("date of formation")),
            "source": entity.get("source"),
            "last_updated": iso_date(entity.get("last updated")),
        } if entity else None,
        "credit_report": {
            "risk": credit.get("international credit risk assessment"),
            "source": credit.get("source"),
            "last_updated": iso_date(credit.get("last updated")),
        } if credit else None,
    }


def _locations(soup):
    """The Location section -> [{is_headquarters, is_verified, street_address,
    city, region, country, postal_code, employees, phone}]."""
    out = []
    for item in soup.select("#locations-list > div.profile-locations--item"):
        address = item.select_one("address")
        lines = address.find_all("span", recursive=False) if address is not None else []
        parts = []
        for line in lines:
            inner = [_text(s) for s in line.find_all("span", recursive=False)]
            parts.append([p for p in inner if p] if inner else _text(line))
        place = next((p for p in parts if isinstance(p, list)), [])
        singles = [p for p in parts if isinstance(p, str)]
        button = item.select_one(".location-button")
        title = [_text(s) for s in button.find_all("span")] if button is not None else []
        city = region = country = None
        if len(place) >= 3:
            city, region, country = place[0], place[1], place[-1]
        elif len(place) == 2:
            city, country = place
        elif len(place) == 1:
            country = place[0]
        if title:                                     # a branch office names its city in the button
            city = title[0] or city
            region = title[1] if len(title) > 1 else region
        postal = next((s for s in singles[1:] if re.search(r"\d", s)), None) if len(singles) > 1 else None
        street = singles[0] if singles and singles[0] != postal else None
        phone = item.select_one("a.tel")
        employees = _text(item.select_one(".employees"))
        low, high = employees_range(employees)
        out.append({
            "is_headquarters": "profile-locations--item--main" in (item.get("class") or []),
            "is_verified": item.select_one(".profile-locations--verified-icon") is not None,
            "street_address": street,
            "city": city,
            "region": region,
            "country": country,
            "postal_code": postal,
            "employees": {"min": low, "max": high},
            "phone": _text(phone),
        })
    return out


def _social(soup):
    out = {"linkedin": None, "facebook": None, "twitter": None, "instagram": None, "youtube": None}
    for link in soup.select(".profile-social-media__link"):
        kind = (link.get("data-type") or "").lower()
        if kind and link.get("href"):
            out[kind] = link.get("href").strip()
    return out


def _certifications(soup, business):
    """The services the page's "Certified in:" tags name -> [{name,
    certified_on, expires_on}]. The dates are not printed: they come from
    the page's own data block (the caller decides whether they are shown)."""
    dates = {}
    for item in business.get("hasCredential") or []:
        name = _clean(item.get("name")) or ""
        dates[name.split("—")[-1].strip().lower()] = (iso_date(item.get("dateCreated")), iso_date(item.get("expires")))
    out = []
    for tag in soup.select("#clutch-certified-tags .clutch-certified__tag"):
        name = _text(tag)
        if name and name not in [c["name"] for c in out]:
            certified_on, expires_on = dates.get(name.lower(), (None, None))
            out.append({"name": name, "certified_on": certified_on, "expires_on": expires_on})
    return out


def parse_profile(html, slug=None):
    """A company profile page -> the full company record."""
    soup = _soup(html)
    root = soup.select_one("#profile2") or {}
    business = _ld_business(soup)
    details = _summary_details(soup)
    slug = _clean(root.get("data-provider-slug")) or slug
    header = soup.select_one("section#header")
    visit = soup.select_one("a.profile-short-actions__website-link, a.website-link__item")
    website = refs.website_of(visit.get("href") or visit.get("data-link")) if visit is not None else None
    reviews_label = _text(header.select_one(".profile-rating")) if header is not None else None
    aggregate = business.get("aggregateRating") or {}
    insights = soup.select_one(".profile-insights")
    ratings = {}
    for item in insights.select(".profile-insights__rating-list-item") if insights is not None else []:
        key = _RATING_KEYS.get((_own_text(item) or "").lower())
        if key:
            ratings[key] = _float(_text(item.select_one(".profile-insights__rating-list-item-value")))
    mentions = []
    for chip in insights.select(".profile-insights__mentions .profile-insights__mentions-list-button") if insights is not None else []:
        match = re.match(r"^(.*?)\s*\((\d+)\)$", _text(chip) or "")
        if match:
            mentions.append({"name": match.group(1), "review_count": int(match.group(2))})
    highlights = [{"title": _text(i.select_one(".profile-insights__highlight-title")),
                   "description": _text(i.select_one(".profile-insights__highlight-description"))}
                  for i in (insights.select(".profile-insights__highlight") if insights is not None else [])]
    founded = _int(details.get("year founded")) or _int(business.get("foundingDate"))
    connections = _int(_text(header.select_one(".connections-count__text"))) if header is not None else None
    locations = _locations(soup)
    headquarters = next((l for l in locations if l["is_headquarters"]), None)
    review_count = _int(reviews_label) if reviews_label and re.search(r"\d", reviews_label) else _int(aggregate.get("reviewCount"))
    time_zones = [{"code": _text(z.select_one("dt")), "name": _text(z.select_one("dd"))}
                  for z in soup.select("#profile-timezones dl")]
    sections = [_text(a) for a in soup.select("#profile_navigation_block a, #profile_navigation_block button")]
    pricing = _pricing_snapshot(soup, details)
    return {
        "id": _int(root.get("data-profile-id")),
        "name": _clean(root.get("data-provider-title")) or _text(soup.select_one("h1.profile-header__title")),
        "slug": slug,
        "link": refs.profile_link(slug) if slug else None,
        "logo": _logo(header.select_one(".profile-header__logotype")) if header is not None else None,
        "tagline": _text(soup.select_one("#summary_section .profile-summary__tagline")),
        "description": _multiline(soup.select_one("#profile-summary-text")),
        "is_claimed": soup.select_one(".profile-header__unclaimed") is None,
        "founded_year": founded,
        "rating": _float(aggregate.get("ratingValue")) or (_stars(header.select_one(".sg-rating__stars")) if header is not None else None),
        "review_count": review_count or 0,
        "ratings": {key: ratings.get(key) for key in _RATING_KEYS.values()},
        "connection_count": connections,
        "verification": _verification(soup),
        "pricing": pricing,
        "employees": _employees(details.get("employees")),
        "languages": [t for t in (_text(li) for li in soup.select("#profile-language li")) if t],
        "time_zones": [z for z in time_zones if z["name"]],
        "services": _chart(soup, "service_provided"),
        "focus_areas": _focus(soup),
        "industries": [{"name": i["name"], "percent": i["percent"]} for i in _chart(soup, "industries")],
        "clients": [{"name": i["name"], "percent": i["percent"]} for i in _chart(soup, "clients")],
        "certifications": _certifications(soup, business),
        "review_insights": {"top_mentions": mentions, "highlights": [h for h in highlights if h["title"]]},
        "packages": _packages(soup, pricing["packages_from"]),
        "team": _team(soup),
        "has_portfolio": any((s or "").lower() == "portfolio" for s in sections),
        "headquarters": headquarters,
        "locations": locations,
        "website": _clean(business.get("sameAs")) or website,     # the company's own site; a sponsor's button leads to a landing page
        "phone": (headquarters or {}).get("phone") or _clean(business.get("telephone")),
        "social": _social(soup),
        "reviews": parse_review_cards(str(soup.select_one("#reviews-list") or ""), slug),
    }


# ---- portfolio -------------------------------------------------------------------------

def parse_portfolio_cards(html):
    """Project cards (the profile's portfolio block or a /portfolio/list
    answer) -> [{id, title, image, services}]; `services` is what the card
    prints, the full list is on the project itself."""
    out = []
    for card in _soup(html).select(".portfolio-item"):
        item_id = _int(card.get("data-gtm_portfolio_id") or card.get("id"))
        image = card.select_one("img")
        out.append({"id": item_id,
                    "title": _text(card.select_one(".portfolio-item__info-title")),
                    "image": absolute((image.get("src") or "").strip()) if image is not None else None,
                    "services": [s for s in (_text(c) for c in card.select(".portfolio-item__info-service-chip")) if s]})
    return [c for c in out if c["id"]]


_UPPER_WORDS = {"ppc", "seo", "sem", "smm", "ai", "it", "bpo", "hr", "pr", "ui", "ux", "crm", "erp", "b2b", "b2c",
                "cms", "usa", "uk", "uae", "iot", "ar", "vr", "erp", "qa", "si"}


def award_name(src):
    """A Clutch award's name from its badge file, the only place the page
    names it: ".../top_clutch.co_ppc_company_united_states_2026.svg" ->
    "Top PPC Company United States 2026". None when there is no file."""
    match = re.search(r"/([^/?#]+?)\.(?:svg|png|jpe?g|webp)(?:[?#]|$)", (src or "").strip(), re.I)
    if not match:
        return None
    words = [w for w in re.split(r"[_\-\s]+", match.group(1).replace("clutch.co", "")) if w]
    return " ".join(w.upper() if w.lower() in _UPPER_WORDS else w.capitalize() for w in words) or None


def parse_portfolio(html):
    """The profile's portfolio block -> {key_clients, awards, recognitions,
    items}: the clients the company names, its Clutch awards, the industry
    recognitions it lists, and its first project cards."""
    soup = _soup(html)
    clients = [t for t in (_text(i) for i in soup.select(".profile-portfolio-section__key-clients-list-item")) if t]
    awards = []
    for item in soup.select(".profile-featured-awards__item"):
        image = item.select_one("img")
        link = item if item.name == "a" else item.select_one("a")
        name = _text(item) or award_name(image.get("src") if image is not None else None)
        awards.append({"name": name,
                       "image": absolute(image.get("src").strip()) if image is not None and image.get("src") else None,
                       "link": absolute(link.get("href")) if link is not None and link.get("href") else None})
    recognitions = []
    for item in soup.select(".profile-portfolio-section__awards-list-item"):
        link = item.select_one("a")
        recognitions.append({"name": _text(item), "link": link.get("href").strip() if link is not None and link.get("href") else None})
    return {"key_clients": clients, "awards": [a for a in awards if a["name"] or a["image"]],
            "recognitions": [r for r in recognitions if r["name"]], "items": parse_portfolio_cards(html)}


def parse_portfolio_item(html, slug=None, item_id=None):
    """One project in full -> {id, title, link, description, services,
    images, videos}."""
    soup = _soup(html)
    article = soup.select_one(".portfolio-modal__article")
    if item_id is None and article is not None:
        item_id = _int(article.get("id"))
    images = [absolute((i.get("src") or i.get("data-src") or "").strip()) for i in soup.select(".portfolio-modal__media img")]
    # Until marketing cookies are accepted, the site's cookie banner keeps a
    # YouTube iframe's address in data-cookieblock-src and gives it no src
    # (2026-11-24, appinventiv project 1904829).
    videos = [absolute((v.get("data-cookieblock-src") or v.get("src") or v.get("data-src") or "").strip())
              for v in soup.select(".portfolio-modal__media iframe, .portfolio-modal__media video, .portfolio-modal__media source")]
    return {
        "id": item_id,
        "title": _text(soup.select_one(".portfolio-modal__title")),
        "link": refs.portfolio_link(slug, item_id) if slug and item_id else None,
        "description": _multiline(soup.select_one(".portfolio-modal__article-text")),
        "services": [s for s in (_text(c) for c in soup.select(".portfolio-modal__service-line-item")) if s],
        "images": [i for i in images if i],
        "videos": [v for v in videos if v],
    }


# ---- sitemaps --------------------------------------------------------------------------

_ENTRY_RE = re.compile(r"<(?:url|sitemap)>\s*<loc>([^<]+)</loc>(?:\s*<lastmod>([^<]*)</lastmod>)?", re.S)


def parse_sitemap(xml):
    """An XML sitemap (or the index) -> [{link, last_modified}]."""
    out = []
    for link, modified in _ENTRY_RE.findall(xml or ""):
        out.append({"link": link.strip().replace("&amp;", "&"), "last_modified": _clean(modified)})
    return out


def parse_sitemap_index(xml):
    """The sitemap index -> [{type, link}], in the site's order; a file of a
    type we do not know keeps the word of its own name."""
    out = []
    for entry in parse_sitemap(xml):
        word = re.search(r"/sitemap-([a-z-]+?)(?:-\d+)?\.xml", entry["link"])
        out.append({"type": refs.sitemap_type(entry["link"]) or (word.group(1).replace("-", "_") if word else None),
                    "link": entry["link"]})
    return out
