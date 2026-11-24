"""The /clutch/* endpoint functions (route_glue's route_table calls them
with the schema's loaded kwargs).

Every upstream answer is cached once, parsed, and sliced per endpoint
(cache.cached_call, keyed on what was asked of the site):

  clutch.directory   one directory page (path + the site's filter pairs +
                     page): companies/list reads its rows, companies/leaders
                     its Leaders Matrix, locations/autocomplete its page ids
  clutch.filters     a directory's filter values: companies/filters answers
                     them, companies/list checks industries / services /
                     focus areas against them before it asks for the page
  clutch.reviews     one page of a company's reviews; the unfiltered first
                     page also names the values a review filter may take
  clutch.sitemap     one parsed sitemap file, one page of either sitemap
                     endpoint

A filter value the site would ignore never becomes an unfiltered answer: a
value that is not in the directory's (or the company's) own list is a 400
naming the param, and so is one the page reports it dropped.
"""
from functools import partial

import config
from cache import cached_call
from clutch import cache_config as ttl
from clutch import fetch as F
from clutch import parsers, refs
from clutch.fetch import ClutchBadRequest, ClutchNotFound, ClutchUpstreamError

SEARCH_CHUNKS = refs.SEARCH_PAGE_SIZE // refs.SEARCH_UPSTREAM_SIZE
PORTFOLIO_LIST_SIZE = 50     # the most /portfolio/list answered in one call (2026-11-21)


def _has_next_block(page, per_page, has_next):
    """The pagination block of a list the site publishes no total for."""
    return {"page": page, "items_per_page": per_page, "has_next": has_next, "total_pages": None, "total_count": None}


# ---- the shared directory page -------------------------------------------------------

def _directory_page(path, params, page):
    html = F.fetch_directory(path, [tuple(p) for p in params], page)
    return parsers.parse_directory(html, path, page)


def _directory(path, params=(), page=1):
    data = {"path": path, "params": [list(p) for p in params], "page": page}
    return cached_call("clutch.directory", data, _directory_page, ttl.DIRECTORY_CACHE)


def _filters(category):
    return parsers.parse_filters(F.fetch_filters(category))


def _directory_filters(category):
    return cached_call("clutch.filters", {"category": category}, _filters, ttl.FILTERS_CACHE)


def _locations(query, category):
    page_id = parent_id = None
    if category:
        page = _directory(category)
        page_id, parent_id = page["page_id"], page["parent_page_id"]
    rows = F.fetch_locations(query, page_id, parent_id, "/" + category if category else "/")
    return parsers.parse_locations(rows)


def _location_rows(query, category=None):
    return cached_call("clutch.locations", {"query": query.lower(), "category": category}, _locations,
                       ttl.LOCATIONS_CACHE)


def _location_id(location):
    """A location id as it is; a place name -> the id of the site's first
    match that has companies (its first match otherwise)."""
    if refs.is_location_id(location):
        return str(location)
    rows = _location_rows(location)
    match = next((r for r in rows if r["has_companies"]), rows[0] if rows else None)
    if match is None:
        raise ClutchNotFound(f"location {location!r} not found")
    return str(match["id"])


def _listed_key(text):
    """A value or a label as it is compared: any case, any spacing at its commas."""
    return ", ".join(part.strip() for part in str(text).lower().split(","))


def _tokens(param, values, choices, where):
    """The site tokens of the values a caller typed for `param`: each one a
    listed value or its label (any case). An unlisted one is a ValueError
    (a 400 naming the param).

    A label with a comma of its own ("Arts, entertainment & music") arrives
    from a comma list cut at that comma: the longest run of values that
    spells a listed label is read as that label."""
    known = {}
    for choice in choices:
        known.setdefault(_listed_key(choice["value"]), choice)
        if choice.get("label"):
            known.setdefault(_listed_key(choice["label"]), choice)
    out, values, index = [], list(values), 0
    while index < len(values):
        for end in range(len(values), index, -1):
            choice = known.get(_listed_key(", ".join(str(v) for v in values[index:end])))
            if choice is not None:
                break
        else:
            raise ValueError(f"{param}: {values[index]!r} is not one of the values {where} lists for it.")
        if choice["value"] not in out:
            out.append(choice["value"])
        index = end
    return out


def _choices(filters, name):
    return next((f["values"] for f in filters if f["name"] == name), [])


# ---- companies/list ------------------------------------------------------------------

_DIRECTORY_VALUE_PARAMS = ("industries", "services", "focus_areas")
_FIXED_LIST_PARAMS = ("hourly_rate", "company_size", "client_type", "diversity", "specializations")


def _list_params(category, data):
    """The site's own filter pairs for a companies/list request, in a fixed
    order, and what was sent per site key (to check against the page)."""
    sent = {}
    if data.get("location"):
        sent["geona_id"] = [_location_id(data["location"])]
    for param in ("min_reviews", "budget"):
        if data.get(param):
            sent[refs.LIST_FILTER_KEYS[param]] = [data[param]]
    for param in _FIXED_LIST_PARAMS:
        if data.get(param):
            sent[refs.LIST_FILTER_KEYS[param]] = list(data[param])
    if any(data.get(param) for param in _DIRECTORY_VALUE_PARAMS):
        filters = _directory_filters(category)
        for param in _DIRECTORY_VALUE_PARAMS:
            if data.get(param):
                public = _tokens(param, data[param], _choices(filters, param), "/companies/filters")
                sent[refs.LIST_FILTER_KEYS[param]] = public
    for param in ("verified", "clutch_guarantee"):
        if data.get(param):
            sent[refs.LIST_FILTER_KEYS[param]] = ["true"]
    pairs = [(key, value) for key in sorted(sent) for value in sent[key]]
    if data.get("sort_by"):
        pairs.append(("sort_by", data["sort_by"]))
    return pairs, sent


def _check_applied(page, sent):
    """Raise for a value we sent that the page did not apply. A category
    whose path names a place keeps that place whatever `location` says (the
    site ignores it, 2026-11-23): a 400. An unknown location is a 404, any
    other dropped value a 400 naming its param."""
    if page["is_past_end"]:
        return
    for key, tokens in sent.items():
        applied = {v["value"] for v in page["applied"].get(key, [])}
        missing = [t for t in tokens if t not in applied]
        if not missing and key not in page["ignored"]:
            continue
        if key == "geona_id":
            own_place = page["applied"].get(key)
            if own_place:
                raise ValueError(f"location: the category already names a place "
                                 f"({own_place[0]['name'] or own_place[0]['value']}). "
                                 "Leave location out, or use the category without its place.")
            raise ClutchNotFound(f"location {tokens[0]} not found")
        param = refs.LIST_PARAM_OF_KEY.get(key, key)
        dropped = ", ".join(refs.public_value(key, t) for t in (missing or tokens))
        raise ClutchBadRequest(f"{param}: the site does not apply {dropped} in this directory")


def _list_view(page, number):
    total = page["total_count"]
    if page["is_past_end"] or total is None:
        pagination = _has_next_block(number, refs.LIST_PAGE_SIZE, False)
    else:
        pagination = {"page": number, "items_per_page": refs.LIST_PAGE_SIZE,
                      "total_pages": parsers.total_pages(total, refs.LIST_PAGE_SIZE), "total_count": total}
    return {
        "category": page["category"],
        "location": page["location"],
        "sort_by": page["sort_by"],
        "applied_filters": page["filters"],
        "companies": page["companies"],
        "pagination": pagination,
    }


def companies_list(category, page=1, **data):
    """One page of a directory: 50 companies in the site's order (sponsored
    listings first unless another sort is asked), with the filters the page
    applied. A page past the last one is an empty page."""
    pairs, sent = _list_params(category, data)
    parsed = _directory(category, pairs, page)
    _check_applied(parsed, sent)
    if parsed["is_past_end"]:
        first = _directory(category, pairs, 1)       # the site's 404 body carries nothing: page 1 names the directory
        _check_applied(first, sent)
        return {**_list_view(first, page), "companies": [],
                "pagination": {"page": page, "items_per_page": refs.LIST_PAGE_SIZE,
                               "total_pages": parsers.total_pages(first["total_count"], refs.LIST_PAGE_SIZE),
                               "total_count": first["total_count"]}}
    return _list_view(parsed, page)


# ---- companies/leaders ---------------------------------------------------------------

def companies_leaders(category, location=None):
    """The directory's Leaders Matrix: its leaders and contenders with the
    scores the site ranks them by."""
    sent = {"geona_id": [_location_id(location)]} if location else {}
    pairs = [("geona_id", sent["geona_id"][0])] if sent else []
    page = _directory(category, pairs, 1)
    _check_applied(page, sent)
    return {
        "category": page["category"],
        "location": page["location"],
        "leader_count": len(page["leaders"]),
        "contender_count": len(page["contenders"]),
        "companies": page["leaders"] + page["contenders"],
    }


# ---- companies/filters ---------------------------------------------------------------

def companies_filters(category):
    """Every filter companies/list takes for this directory, each value
    with the number of companies it selects."""
    return {"category": {"path": category, "link": refs.category_link(category)},
            "filters": _directory_filters(category)}


# ---- companies/details ---------------------------------------------------------------

def _profile(company):
    html = F.fetch_profile(company)
    if parsers.is_not_found_page(html):
        raise ClutchNotFound(f"company {company!r} not found")
    record = parsers.parse_profile(html, company)
    if not record.get("id") and not record.get("name"):
        raise ClutchUpstreamError(f"profile {company} answered a page without a company")
    if not config.CLUTCH_SHOW_CERTIFICATION_DATES:      # in the page's data block only, never printed
        for certification in record["certifications"]:
            certification["certified_on"] = certification["expires_on"] = None
    return record


def company_details(**data):
    """A company's full profile, with the first ten of its reviews."""
    return cached_call("clutch.company", data, _profile, ttl.PROFILE_CACHE)


# ---- companies/reviews ---------------------------------------------------------------

def _reviews_page(company, params, page):
    payload = F.fetch_reviews(company, [tuple(p) for p in params], page)
    return parsers.parse_reviews(payload, company)


def _reviews(company, params=(), page=1):
    data = {"company": company, "params": [list(p) for p in params], "page": page}
    return cached_call("clutch.reviews", data, _reviews_page, ttl.REVIEWS_CACHE)


def company_reviews(company, page=1, sort_by=None, verified=None, project_size=None, industry=None, location=None,
                    services=None):
    """One page of a company's reviews (10 a page, the featured review on
    top of the first), with the values each review filter takes."""
    pairs = []
    if industry or location or services:
        listed = _reviews(company)["filters"]
        where = "this endpoint's available_filters"
        if industry:
            pairs.append(("industry", _tokens("industry", [industry], _choices(listed, "industry"), where)[0]))
        if location:
            pairs.append(("location", _tokens("location", [location], _choices(listed, "location"), where)[0]))
        for token in _tokens("services", services or [], _choices(listed, "services"), where):
            pairs.append(("service_provided", token))
    if project_size:
        pairs.append(("project_cost", project_size))
    if sort_by:
        pairs.append(("sort_by", sort_by))
    if verified:
        pairs.append(("verified", "true"))
    parsed = _reviews(company, pairs, page)
    total = parsed["total_count"]
    if total is None:
        pagination = _has_next_block(page, refs.REVIEWS_PAGE_SIZE, False)
    else:
        pagination = {"page": page, "items_per_page": refs.REVIEWS_PAGE_SIZE,
                      "total_pages": parsers.total_pages(total, refs.REVIEWS_PAGE_SIZE), "total_count": total}
    sort_token = (parsed["applied"].get("sort_by") or [None])[0]
    return {
        "company": {"slug": company, "link": refs.profile_link(company)},
        "sort_by": next((name for name, token in refs.REVIEW_SORTS.items() if token == sort_token), "relevance"),
        "is_verified_only": (parsed["applied"].get("verified") or ["false"])[0] == "true",
        "reviews": parsed["reviews"],
        "available_filters": parsed["filters"],
        "pagination": pagination,
    }


# ---- companies/portfolio -------------------------------------------------------------

def _portfolio_item(company, card):
    """A project in full; the card alone when its own call fails."""
    try:
        item = parsers.parse_portfolio_item(F.fetch_portfolio_item(company, card["id"]), company, card["id"])
    except (ClutchNotFound, ClutchUpstreamError):
        item = {"id": card["id"], "title": card["title"], "link": refs.portfolio_link(company, card["id"]),
                "description": None, "services": card["services"], "images": [], "videos": []}
    if card.get("image") and card["image"] not in item["images"]:
        item["images"] = item["images"] or [card["image"]]
    item["title"] = item["title"] or card["title"]
    return item


def _portfolio(company):
    block = parsers.parse_portfolio(F.fetch_portfolio(company))
    cards, offset = [], 0
    while offset < config.CLUTCH_PORTFOLIO_MAX_ITEMS:
        batch = parsers.parse_portfolio_cards(F.fetch_portfolio_list(company, offset, PORTFOLIO_LIST_SIZE))
        cards.extend(c for c in batch if c["id"] not in {x["id"] for x in cards})
        if len(batch) < PORTFOLIO_LIST_SIZE:
            break
        offset += PORTFOLIO_LIST_SIZE
    cards = (cards or block["items"])[:config.CLUTCH_PORTFOLIO_MAX_ITEMS]
    items = F.run_parallel([partial(_portfolio_item, company, card) for card in cards])
    return {
        "company": {"slug": company, "link": refs.profile_link(company)},
        "key_clients": block["key_clients"],
        "awards": block["awards"],
        "recognitions": block["recognitions"],
        "item_count": len(items),
        "items": items,
    }


def company_portfolio(**data):
    """A company's portfolio: the clients it names, its Clutch awards and
    industry recognitions, and every project in full."""
    return cached_call("clutch.portfolio", data, _portfolio, ttl.PORTFOLIO_CACHE)


# ---- companies/search ----------------------------------------------------------------

def _search_companies(query, page):
    start = (page - 1) * refs.SEARCH_PAGE_SIZE
    chunks = F.run_parallel([partial(F.fetch_search, "profiles", query, refs.SEARCH_UPSTREAM_SIZE,
                                     start + i * refs.SEARCH_UPSTREAM_SIZE) for i in range(SEARCH_CHUNKS)])
    rows, seen, has_next = [], set(), False
    for html in chunks:
        found, has_next = parsers.parse_search_companies(html)
        for row in found:
            if row["id"] not in seen:
                seen.add(row["id"])
                rows.append(row)
        if not has_next:
            break
    return {"query": query, "companies": rows,
            "pagination": _has_next_block(page, refs.SEARCH_PAGE_SIZE, has_next)}


def companies_search(**data):
    """Companies matching a name or keyword, 20 a page, as the site's own
    search ranks them."""
    return cached_call("clutch.search", data, _search_companies, ttl.SEARCH_CACHE)


# ---- categories ----------------------------------------------------------------------

def _categories():
    categories = parsers.parse_categories(F.fetch_categories_page())
    if not categories:
        raise ClutchUpstreamError("the directories page answered no directory")
    return {"category_count": len(categories), "categories": categories}


def categories_list():
    """Every directory of the site, grouped as the site groups them."""
    return cached_call("clutch.categories", {}, _categories, ttl.CATEGORIES_CACHE)


def _search_categories(query, page):
    html = F.fetch_search("companies", query, refs.CATEGORY_SEARCH_PAGE_SIZE,
                          (page - 1) * refs.CATEGORY_SEARCH_PAGE_SIZE)
    rows, has_next = parsers.parse_search_categories(html)
    return {"query": query, "categories": rows,
            "pagination": _has_next_block(page, refs.CATEGORY_SEARCH_PAGE_SIZE, has_next)}


def categories_search(**data):
    """Directory pages matching a keyword (a service, a technology, an
    industry, a place), each with its number of companies."""
    return cached_call("clutch.category_search", data, _search_categories, ttl.SEARCH_CACHE)


# ---- locations -----------------------------------------------------------------------

def locations_autocomplete(query, category=None):
    """Places matching the start of a name, with the id companies/list takes
    as `location` and the number of companies there."""
    return {"query": query, "category": category, "locations": _location_rows(query, category)}


# ---- sitemaps ------------------------------------------------------------------------

def _sitemap_index():
    return parsers.parse_sitemap_index(F.fetch_sitemap(refs.SITEMAP_INDEX))


def _index():
    return cached_call("clutch.sitemap_index", {}, _sitemap_index, ttl.SITEMAP_CACHE)


def _sitemap_file(link):
    return parsers.parse_sitemap(F.fetch_sitemap(link))


def _file(link):
    return cached_call("clutch.sitemap", {"link": link}, _sitemap_file, ttl.SITEMAP_CACHE)


def _sitemap_page(files, page):
    """The links of the page-th sitemap file ([] past the last) and the
    pagination block: one file a page, so the page size is the file's."""
    entry = files[page - 1] if page <= len(files) else None
    rows = _file(entry["link"]) if entry else []
    pagination = {"page": page, "items_per_page": None, "total_pages": len(files), "total_count": None}
    return entry, rows, pagination


def sitemap_companies(page):
    """Every company profile the site lists in its sitemaps: one sitemap
    file a page (about 8,000 profiles), each with its last change."""
    files = [f for f in _index() if f["type"] == "companies"]
    _, rows, pagination = _sitemap_page(files, page)
    companies = [{"slug": refs.slug_of(row["link"]), "link": row["link"], "last_modified": row["last_modified"]}
                 for row in rows]
    return {"sitemap_count": len(files), "companies": companies, "pagination": pagination}


def sitemap_links(page, type=None):
    """Every link the site publishes in its sitemaps, all kinds or one: one
    sitemap file a page (up to 10,000 links)."""
    index = _index()
    files = [f for f in index if not type or f["type"] == type]
    entry, rows, pagination = _sitemap_page(files, page)
    links = [{"type": entry["type"], **row} for row in rows]
    return {"type": type, "sitemaps": index, "links": links, "pagination": pagination}
