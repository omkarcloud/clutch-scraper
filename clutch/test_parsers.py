"""Offline tests for the Clutch parsers, reference resolvers and value helpers.

    python -m pytest clutch/test_parsers.py -q

Fixtures are real clutch.co answers captured 2026-11-21 (clutch/fixtures/,
the large pages gzipped): directory pages (first page, a city page, the last
page, filtered, no company, unknown location, ignored values, past the end,
unknown path), four profiles and the 404 page, review answers, the
portfolio block / list / project, search rows, locations, filter values,
the directories page and the XML sitemaps. No network.
"""
import gzip
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from clutch import parsers as P, refs  # noqa: E402

FX = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures")


def fixture(name):
    path = os.path.join(FX, name)
    opener = gzip.open if name.endswith(".gz") else open
    with opener(path, "rt", encoding="utf-8") as f:
        text = f.read()
    return json.loads(text) if name.replace(".gz", "").endswith(".json") else text


@pytest.fixture(scope="module")
def directory():
    return P.parse_directory(fixture("directory_digital_marketing.html.gz"), "agencies/digital-marketing", 1)


@pytest.fixture(scope="module")
def smartsites():
    return P.parse_profile(fixture("profile_smartsites.html.gz"), "smartsites")


@pytest.fixture(scope="module")
def uamaster():
    return P.parse_profile(fixture("profile_uamaster.html.gz"), "uamaster")


@pytest.fixture(scope="module")
def unclaimed():
    return P.parse_profile(fixture("profile_unclaimed.html"), "lear-marketing")


@pytest.fixture(scope="module")
def reviews_first():
    return P.parse_reviews(fixture("reviews_smartsites_page_1.json.gz"), "smartsites")


# ---- refs -------------------------------------------------------------------------------

@pytest.mark.parametrize("value,expected", [
    ("smartsites", "smartsites"),
    ("SmartSites", "smartsites"),
    ("https://clutch.co/profile/smartsites", "smartsites"),
    ("https://clutch.co/profile/smartsites?page=2#reviews", "smartsites"),
    ("clutch.co/profile/intero-digital-0", "intero-digital-0"),
    ("/profile/uamaster", "uamaster"),
])
def test_resolve_company(value, expected):
    assert refs.resolve_company(value) == expected


@pytest.mark.parametrize("value", ["", "two words", "https://example.com/profile/x", "https://clutch.co/agencies/seo"])
def test_resolve_company_rejects(value):
    with pytest.raises(ValueError):
        refs.resolve_company(value)


@pytest.mark.parametrize("value,expected", [
    ("agencies/digital-marketing", "agencies/digital-marketing"),
    ("/Agencies/Digital-Marketing/", "agencies/digital-marketing"),
    ("https://clutch.co/us/web-developers/new-york?page=3&sort_by=ReviewRating", "us/web-developers/new-york"),
    ("https://www.clutch.co/developers/shopify#leaders-matrix", "developers/shopify"),
    ("seo-firms", "seo-firms"),
    ("directory/mobile-application-developers", "directory/mobile-application-developers"),   # on the site's own list
    ("https://clutch.co/br/hr/s%C3%A3o-paulo", "br/hr/são-paulo"),                              # a city with an accent
    ("co/hr/bogotá", "co/hr/bogotá"),
])
def test_resolve_category(value, expected):
    assert refs.resolve_category(value) == expected


@pytest.mark.parametrize("value", ["", "profile/smartsites", "https://clutch.co/profile/smartsites", "https://clutch.co/search?q=a",
                                   "https://example.com/agencies", "a b", "us/profile/x", "a/b/c/d/e/f/g",
                                   "directory", "directory/facets/data", "https://clutch.co/directory/locations?q=a", "a_b"])
def test_resolve_category_rejects(value):
    with pytest.raises(ValueError):
        refs.resolve_category(value)


def test_resolve_category_takes_every_directory_the_site_lists():
    """What /clutch/categories/list and /clutch/sitemap/links answer goes back in as `category`."""
    for row in P.parse_categories(fixture("categories_page.html")):
        assert refs.resolve_category(row["path"]) == row["path"]
    for row in P.parse_sitemap(fixture("sitemap_directory_1.xml.gz")):
        assert refs.category_link(refs.resolve_category(row["link"])) == row["link"]
    assert refs.encoded_path("br/hr/são-paulo") == "br/hr/s%C3%A3o-paulo"


def test_location_ref():
    assert refs.resolve_location("  New   York ") == "New York"
    assert refs.is_location_id("26002") and not refs.is_location_id("New York")
    with pytest.raises(ValueError):
        refs.resolve_location("")


@pytest.mark.parametrize("href,expected", [
    ("https://r.clutch.co/redirect?pid=25800&u=https%3A%2F%2Fignitevisibility.com%2F%3Futm_source%3Dclutch.co", "https://ignitevisibility.com/"),
    ("https://r.clutch.co/redirect?u=https%3A%2F%2Fa.com%2Fx%3Fa%3D1%26utm_medium%3Dy", "https://a.com/x?a=1"),
    ("https://r.clutch.co/redirect?pid=1&provider_website=learmarketing.com", "https://learmarketing.com"),
    ("https://www.smartsites.com", "https://www.smartsites.com"),
    ("https://r.clutch.co/redirect?pid=1", None),
    ("", None),
])
def test_website_of(href, expected):
    assert refs.website_of(href) == expected


def test_links_and_sitemap_types():
    assert refs.absolute("/profile/x") == "https://clutch.co/profile/x"
    assert refs.absolute("seo-firms/shopify") == "https://clutch.co/seo-firms/shopify"
    assert refs.slug_of("/profile/ignite-visibility#reviews") == "ignite-visibility"
    assert refs.category_of("https://clutch.co/us/agencies?x=1") == "us/agencies"
    assert refs.sitemap_type("https://clutch.co/sitemap-profile-12.xml") == "companies"
    assert refs.sitemap_type("https://clutch.co/sitemap-service-guides.xml") == "service_guides"
    assert refs.sitemap_type("https://clutch.co/sitemap-unknown.xml") is None
    assert refs.public_value("agency_size", "2 - 9") == "2-9"
    assert refs.public_value("industries", "field_pp_if_legal") == "field_pp_if_legal"


# ---- value helpers ----------------------------------------------------------------------

@pytest.mark.parametrize("value,expected", [("$1,000+", 1000), ("$250,000+", 250000), ("Undisclosed", None), ("", None), (None, None)])
def test_min_project_size(value, expected):
    assert P.min_project_size(value) == expected


@pytest.mark.parametrize("value,expected", [
    ("$100 - $149 / hr", (100, 149)), ("< $25 / hr", (None, 25)), ("$300+ / hr", (300, None)),
    ("$10,000 to $49,999", (10000, 49999)), ("Less than $10,000", (None, 10000)), ("$10,000,000 +", (10000000, None)),
    ("> $200,000", (200000, None)), ("Undisclosed", (None, None)), ("Confidential", (None, None)), (None, (None, None)),
])
def test_money_range(value, expected):
    assert P.money_range(value) == expected


@pytest.mark.parametrize("value,expected", [
    ("250 - 999", (250, 999)), ("Freelancer", (1, 1)), ("10,000+", (10000, None)), ("1,000 - 9,999", (1000, 9999)),
    ("1", (1, 1)), ("", (None, None)), (None, (None, None)),
])
def test_employees_range(value, expected):
    assert P.employees_range(value) == expected


@pytest.mark.parametrize("value,expected", [
    ("Aug. 2022 - Ongoing", ("2022-08", None, True)),
    ("Jan. - Dec. 2025", ("2025-01", "2025-12", False)),
    ("Dec. 2023 - Jan. 2026", ("2023-12", "2026-01", False)),
    ("July 2025", ("2025-07", "2025-07", False)),
    ("May - July 2025", ("2025-05", "2025-07", False)),
    ("Sep. 2025 - Ongoing", ("2025-09", None, True)),
    ("soon", (None, None, None)), (None, (None, None, None)),
])
def test_project_period(value, expected):
    assert P.project_period(value) == expected


def test_share_and_award_name():
    assert P.share("30% Search Engine Optimization") == {"name": "Search Engine Optimization", "percent": 30}
    assert P.share("Other") == {"name": "Other", "percent": None}
    assert P.share("") is None
    assert P.award_name("https://x/badges/top_clutch.co_ppc_company_united_states_2026.svg") == "Top PPC Company United States 2026"
    assert P.award_name(None) is None


# ---- directory pages --------------------------------------------------------------------

def test_directory_page(directory):
    assert directory["is_past_end"] is False
    assert directory["total_count"] == 138476
    assert directory["category"] == {"path": "agencies/digital-marketing", "name": "Digital Marketing",
                                     "title": "Top Digital Marketing Agencies",
                                     "link": "https://clutch.co/agencies/digital-marketing"}
    assert directory["location"] is None and directory["sort_by"] == "sponsored" and directory["filters"] == []
    assert directory["page_id"] == "1052000000000" and directory["parent_page_id"] == "1052000000000"
    rows = directory["companies"]
    assert len(rows) == 50 and [r["position"] for r in rows] == list(range(1, 51))
    assert len({r["id"] for r in rows}) == 50                  # the Leaders Matrix rows are not among them
    assert {r["listing_type"] for r in rows} == {"sponsored", "organic"}
    assert sum(r["is_sponsored"] for r in rows) == 26


def test_directory_row(directory):
    row = directory["companies"][0]
    assert row["id"] == 25800 and row["name"] == "Ignite Visibility" and row["slug"] == "ignite-visibility"
    assert row["link"] == "https://clutch.co/profile/ignite-visibility"
    assert row["logo"].startswith("https://img.shgstatic.com/")
    assert row["rating"] == 4.8 and row["review_count"] == 175
    assert row["verification"] == "Premier Verified" and row["is_verified"] is True
    assert row["pricing"] == {"currency": "USD", "min_project_size": 1000, "hourly_rate_min": 100, "hourly_rate_max": 149}
    assert row["employees"] == {"min": 250, "max": 999}
    assert row["services"][0] == {"name": "Search Engine Optimization", "percent": 30, "is_clutch_certified": True}
    assert {"name": "Advertising", "percent": 10, "is_clutch_certified": False} in row["services"]
    assert len(row["services"]) == 8 and sum(s["percent"] for s in row["services"]) == 100
    assert row["location"] == {"name": "San Diego, CA", "city": "San Diego", "region": "CA", "country_code": "US",
                               "street_address": "4370 La Jolla Village Drive", "postal_code": "92122",
                               "is_service_area": False}
    assert row["phone"] == "(619) 752-1955"
    assert row["website"] == "https://ignitevisibility.com/"
    assert row["description"].startswith("Ignite Visibility is a digital marketing agency")
    assert "Show More" not in row["description"]
    types = [i["type"] for i in row["insights"]]
    assert "recent_reviews" in types and "cost_rating" in types and "locations" in types
    cost = next(i for i in row["insights"] if i["type"] == "cost_rating")
    assert "$50,000 to $199,999 (58)" in cost["highlights"]
    assert all("<" not in (i["summary"] or "") for i in row["insights"])


def test_directory_row_without_an_address_keeps_its_printed_rating(directory):
    """Promodo's row has no address, so no schema.org block: it still prints 4.8 and 54 reviews."""
    row = next(r for r in directory["companies"] if r["slug"] == "promodo")
    assert row["location"] is None and row["phone"] is None
    assert row["rating"] == 4.8 and row["review_count"] == 54
    assert all(r["rating"] and r["review_count"] for r in directory["companies"])     # no row of this page lost them


def test_directory_row_rating_falls_back_to_the_data_block():
    from bs4 import BeautifulSoup
    item = BeautifulSoup('<li><span itemprop="aggregateRating"><meta itemprop="reviewCount" content="12">'
                         '<meta itemprop="ratingValue" content="4.5"></span></li>', "lxml").li
    assert P._row_rating(item) == (4.5, 12)
    assert P._row_rating(BeautifulSoup("<li>Not yet reviewed</li>", "lxml").li) == (None, 0)


def test_directory_guarantee_and_every_row_has_the_keys(directory):
    keys = set(directory["companies"][0])
    assert all(set(r) == keys for r in directory["companies"])
    assert any(r["has_clutch_guarantee"] for r in directory["companies"])
    assert all(r["website"] is None or r["website"].startswith("http") for r in directory["companies"])
    assert all("clutch.co" not in (r["website"] or "") for r in directory["companies"])


def test_directory_leaders(directory):
    leaders, contenders = directory["leaders"], directory["contenders"]
    assert len(leaders) == 15 and len(contenders) == 15
    first = leaders[0]
    assert first["id"] == 25800 and first["group"] == "leader" and first["rank"] == 1
    assert first["ability_to_deliver"]["score"] == 38.4 and first["ability_to_deliver"]["max_score"] == 40.0
    assert first["ability_to_deliver"]["parts"][0] == {"name": "Reviews", "score": 20, "max_score": 20}
    assert first["ability_to_deliver"]["parts"][-1] == {"name": "Other", "score": 1.6, "max_score": None}
    assert first["service_focus"] == [{"name": "Digital Marketing", "percent": 60}, {"name": "Other", "percent": 40}]
    assert first["matrix_position"] == {"focus_percent": 10, "ability_to_deliver_percent": 84.286}
    assert first["website"] == "https://ignitevisibility.com/" and first["location"] == {"name": "San Diego, CA"}
    assert contenders[0]["group"] == "contender" and contenders[0]["rank"] == 1 and contenders[0]["matrix_position"] is None
    assert all(c["matrix_position"] for c in leaders)


def test_directory_city_page_has_a_nearby_sponsor():
    page = P.parse_directory(fixture("directory_new_york.html.gz"), "web-developers/new-york", 1)
    assert page["location"] == {"id": 26002, "name": "New York City, New York"}
    assert page["total_count"] == 1687
    assert page["page_id"] == "1006000200000" and page["parent_page_id"] == "1006000000000"
    nearby = [r for r in page["companies"] if r["listing_type"] == "nearby_sponsored"]
    assert nearby and all(r["is_sponsored"] and r["location"]["is_service_area"] for r in nearby)
    assert not nearby[0]["location"]["name"].startswith("Serves")


def test_directory_last_page_sparse_rows():
    page = P.parse_directory(fixture("directory_last_page.html.gz"), "agencies/digital-marketing", 2770)
    rows = page["companies"]
    assert len(rows) == 32 and rows[0]["position"] == 138451
    assert page["category"]["link"] == "https://clutch.co/agencies/digital-marketing"
    sparse = rows[0]
    assert sparse["rating"] is None and sparse["review_count"] == 0 and sparse["is_verified"] is False
    assert sparse["pricing"] == {"currency": "USD", "min_project_size": None, "hourly_rate_min": None, "hourly_rate_max": None}
    assert sparse["employees"] == {"min": 1, "max": 1}
    assert sparse["location"] is None and sparse["phone"] is None and sparse["insights"] == []
    assert len(page["leaders"]) == 15                       # the matrix rides on every page


def test_directory_filtered_page_names_what_it_applied():
    page = P.parse_directory(fixture("directory_filtered.html.gz"), "agencies/digital-marketing", 1)
    assert page["total_count"] == 129 and page["sort_by"] == "reviews"
    assert page["location"] == {"id": 840, "name": "United States"}
    assert page["category"]["link"] == "https://clutch.co/us/agencies/digital-marketing/healthcare-industry"
    by_name = {f["name"]: f["values"] for f in page["filters"]}
    assert by_name["hourly_rate"] == [{"value": "25-49", "label": "$25 - $49"}, {"value": "50-99", "label": "$50 - $99"}]
    assert by_name["industries"] == [{"value": "field_pp_if_healthcare", "label": "Medical"}]
    assert by_name["min_reviews"] == [{"value": "5", "label": "5+"}]
    assert {v["value"] for v in page["applied"]["hourly_rate"]} == {"25-49", "50-99"}
    assert page["ignored"] == []
    counts = [r["review_count"] for r in page["companies"]]
    assert counts == sorted(counts, reverse=True)


def test_directory_without_companies_and_unknown_location():
    empty = P.parse_directory(fixture("directory_no_companies.html.gz"), "agencies/digital-marketing", 1)
    assert empty["companies"] == [] and empty["total_count"] == 0 and empty["is_past_end"] is False
    by_name = {f["name"]: f["values"] for f in empty["filters"]}
    assert by_name["company_size"] == [{"value": "freelancer", "label": "Freelance"}]
    assert by_name["client_type"] == [{"value": "enterprise", "label": "Enterprise (>$1B)"}]
    assert by_name["verified"] == [{"value": "true", "label": "Verified"}]
    assert by_name["clutch_guarantee"] == [{"value": "true", "label": "Clutch Guarantee"}]
    unknown = P.parse_directory(fixture("directory_unknown_location.html.gz"), "agencies/digital-marketing", 1)
    assert unknown["companies"] == [] and unknown["total_count"] == 0
    assert "geona_id" not in unknown["applied"] and unknown["location"] is None


def test_directory_reports_values_the_site_ignored():
    page = P.parse_directory(fixture("directory_ignored_values.html.gz"), "agencies/digital-marketing", 1)
    assert sorted(page["ignored"]) == ["hourly_rate", "industries"]
    assert page["applied"] == {} and page["filters"] == []
    assert len(page["companies"]) == 50                      # the unfiltered list: the caller must refuse it


@pytest.mark.parametrize("name", ["directory_past_end.html", "directory_not_found.html"])
def test_directory_404_body(name):
    html = fixture(name)
    assert P.is_not_found_page(html)
    page = P.parse_directory(html, "agencies/digital-marketing", 5000)
    assert page["is_past_end"] is True and page["companies"] == [] and page["total_count"] is None
    assert page["leaders"] == [] and page["contenders"] == []


def test_a_company_named_404_something_is_not_a_404_page():
    """A profile's title starts with the company's name (clutch.co/profile/4040-agency is in the sitemap)."""
    html = fixture("profile_smartsites.html.gz").replace("<title>SmartSites Reviews", "<title>4040 Agency Reviews")
    assert P.title_of(html)[0].startswith("4040 Agency Reviews") and not P.is_not_found_page(html)
    assert P.is_not_found_page("<title>404 - Not Found</title>")


def test_blocked_page_is_not_a_404_page():
    assert not P.is_not_found_page(fixture("blocked.html"))
    assert P.title_of(fixture("blocked.html")) == ["Just a moment..."]
    assert P.total_pages(138476, 50) == 2770 and P.total_pages(0, 50) == 0 and P.total_pages(None, 50) == 0


# ---- filter values, locations, directories ------------------------------------------------

def test_filters():
    filters = P.parse_filters(fixture("filters_digital_marketing.json"))
    by_name = {f["name"]: f for f in filters}
    assert list(by_name) == ["sort_by", "min_reviews", "budget", "hourly_rate", "company_size", "industries", "services",
                             "client_type", "focus_areas", "diversity", "specializations", "verified", "clutch_guarantee"]
    assert [v["value"] for v in by_name["sort_by"]["values"]] == ["sponsored", "verified", "clutch_rank", "reviews", "rating", "name"]
    assert [v["value"] for v in by_name["min_reviews"]["values"]] == ["1", "3", "5", "10", "15", "20"]
    assert {v["value"] for v in by_name["hourly_rate"]["values"]} == {"0-25", "25-49", "50-99", "100-149", "150-199", "200-300", "300+"}
    assert {v["value"] for v in by_name["company_size"]["values"]} == {"freelancer", "2-9", "10-49", "50-249", "250-999", "1000-9999", "10000+"}
    assert {v["value"] for v in by_name["client_type"]["values"]} == {"small_business", "midmarket", "enterprise"}
    assert {"value": "women_owned", "label": "Women Owned", "count": 618} in by_name["diversity"]["values"]
    assert all(v["value"] in refs.DIVERSITY for v in by_name["diversity"]["values"])       # the site's internal tags are out
    assert len(by_name["industries"]["values"]) == 42 and len(by_name["services"]["values"]) == 157
    focus = by_name["focus_areas"]["values"][0]
    assert focus["value"] == "field_pp_seo_content_synd" and focus["group"] == "SEO Focus" and focus["count"] > 0
    assert by_name["verified"]["values"] == [{"value": "true", "label": "Verified", "count": 1573}]
    assert by_name["industries"]["is_multiple"] is True and by_name["budget"]["is_multiple"] is False
    # every value a schema accepts maps back to a token the site knows
    assert {refs.HOURLY_RATES[v["value"]] for v in by_name["hourly_rate"]["values"]} <= set(refs.HOURLY_RATES.values())


def test_locations():
    rows = P.parse_locations(fixture("locations_new_yo.json"))
    assert rows[0] == {"id": 25864, "name": "New York, United States", "type": "region",
                       "company_count": 2854, "population": 19867248, "has_companies": True}
    assert all("country_code" not in row for row in rows)        # the site sends it empty on every row
    assert rows[1]["id"] == 26002 and rows[1]["name"] == "New York City, New York" and rows[1]["type"] == "city"
    assert rows[2]["has_companies"] is False and rows[2]["company_count"] == 0
    assert P.parse_locations(json.loads(fixture("locations_none.txt"))) == []


def test_categories():
    rows = P.parse_categories(fixture("categories_page.html"))
    assert len(rows) == 89 and len({r["path"] for r in rows}) == 89
    assert rows[0] == {"id": 54, "name": "Advertising", "group": "Advertising & Marketing", "path": "agencies",
                       "link": "https://clutch.co/agencies"}
    assert {r["group"] for r in rows} == {"Advertising & Marketing", "Development", "Design & Production", "IT Services",
                                          "Business Services"}
    assert any(r["path"] == "agencies/digital-marketing" and r["name"] == "Digital Marketing" for r in rows)


# ---- search -----------------------------------------------------------------------------

def test_search_companies():
    rows, has_more = P.parse_search_companies(fixture("search_companies_shopify.html"))
    assert has_more is True and len(rows) == 4
    row = rows[0]
    assert row["id"] == 2427871 and row["name"] == "UNTWIST - Shopify Agency" and row["slug"] == "untwist-shopify-agency"
    assert row["link"] == "https://clutch.co/profile/untwist-shopify-agency"
    assert row["rating"] == 5.0 and row["review_count"] == 1
    assert row["services"] == ["E-Commerce Development", "Conversion Optimization", "Email Marketing", "UX/UI Design"]
    assert row["pricing"] == {"currency": "USD", "min_project_size": 1000, "hourly_rate_min": 100, "hourly_rate_max": 149}
    assert row["employees"] == {"min": 2, "max": 9} and row["location"] == {"name": "Barcelona, Spain"}


def test_search_companies_last_rows_and_end():
    rows, has_more = P.parse_search_companies(fixture("search_companies_last.html"))
    assert len(rows) == 4 and has_more is False
    assert rows[0]["rating"] is None and rows[0]["review_count"] == 0       # a company without reviews
    assert P.parse_search_companies(fixture("search_companies_end.html")) == ([], False)


def test_search_categories():
    rows, has_more = P.parse_search_categories(fixture("search_categories_shopify.html"))
    assert has_more is True and len(rows) == 50
    assert rows[0] == {"name": "Top Shopify SEO Agencies", "path": "seo-firms/shopify",
                       "link": "https://clutch.co/seo-firms/shopify", "company_count": 4539}


# ---- reviews ----------------------------------------------------------------------------

def test_reviews_first_page(reviews_first):
    assert reviews_first["total_count"] == 371
    reviews = reviews_first["reviews"]
    assert len(reviews) == 11 and [r["is_featured"] for r in reviews] == [True] + [False] * 10
    assert len({r["id"] for r in reviews}) == 11
    assert reviews_first["applied"]["sort_by"] == ["relevance_desc"] and reviews_first["applied"]["verified"] == ["false"]


def test_featured_review(reviews_first):
    review = reviews_first["reviews"][0]
    assert review["id"] == 320820                                # from data-review-id: its element id is "review-featured"
    assert review["title"] == "SEO & Web Dev for Hospitality & Architectural Design Firm"
    assert review["link"] == "https://clutch.co/profile/smartsites#review-320820"
    assert review["share_link"].endswith("/320820")
    assert review["date"] == "2024-10-08" and review["rating"] == 5.0
    assert review["ratings"] == {"quality": 5.0, "schedule": 5.0, "cost": 5.0, "willing_to_refer": 5.0}
    assert review["quote"] == "They're extremely knowledgeable in what they do."
    assert review["summary"].startswith("SmartSites provides SEO and web development services")
    assert review["feedback"].startswith("SmartSites swiftly delivers monthly reports")
    assert review["project"] == {"services": ["Advertising", "Content Marketing", "Search Engine Optimization"],
                                 "focus_areas": [], "size": "$10,000 to $49,999", "size_min": 10000, "size_max": 49999,
                                 "is_size_confidential": False, "currency": "USD", "start": "2024-06", "end": None,
                                 "is_ongoing": True}
    assert review["reviewer"] == {"name": None, "is_anonymous": True, "position": "Manager, Nunzio Marc DeSantis Architects",
                                  "industry": "Other industries", "location": "Dallas, Texas",
                                  "company_size": "11-50 Employees", "is_verified": True}
    assert review["review_type"] == "Online Review"
    assert set(review["interview"]) == {"background", "challenge", "solution", "results"}
    assert review["interview"]["background"][0] == {"question": "Please describe your company and position.",
                                                    "answer": "I am the Manager of Nunzio Marc DeSantis Architects"}
    assert all("<" not in (qa["answer"] or "") for part in review["interview"].values() for qa in part)


def test_review_variants(reviews_first):
    second = reviews_first["reviews"][1]
    assert second["id"] == 180295 and second["reviewer"]["is_verified"] is False
    assert second["project"]["size_min"] is None and second["project"]["size_max"] == 10000
    page_two = P.parse_reviews(fixture("reviews_smartsites_page_2.json.gz"), "smartsites")
    assert page_two["total_count"] == 371 and len(page_two["reviews"]) == 10
    assert not {r["id"] for r in page_two["reviews"]} & {r["id"] for r in reviews_first["reviews"]}
    named = [r for r in page_two["reviews"] if not r["reviewer"]["is_anonymous"]]
    assert named and all(r["reviewer"]["name"] for r in named)
    confidential = [r for r in page_two["reviews"] if r["project"]["is_size_confidential"]]
    assert confidential and all(r["project"]["size"] is None and r["project"]["size_min"] is None for r in confidential)
    keys = set(second)
    assert all(set(r) == keys for r in page_two["reviews"])
    assert all(r["date"] and len(r["date"]) == 10 for r in page_two["reviews"])


def test_review_filters(reviews_first):
    by_name = {f["name"]: f for f in reviews_first["filters"]}
    assert list(by_name) == ["services", "project_size", "industry", "location"]
    assert by_name["services"]["values"][0] == {"value": "field_pp_sl_sem", "label": "Pay Per Click", "count": 217}
    assert [v["value"] for v in by_name["project_size"]["values"]] == list(refs.PROJECT_SIZES)
    assert by_name["location"]["values"][0] == {"value": "32695", "label": "85004 Phoenix, AZ", "count": 1}
    assert by_name["services"]["is_multiple"] is True and by_name["industry"]["is_multiple"] is False
    filtered = P.parse_reviews(fixture("reviews_smartsites_project_size.json.gz"), "smartsites")
    assert filtered["total_count"] == 110 and filtered["applied"]["project_cost"] == ["less_10000"]
    assert all(r["project"]["size_max"] == 10000 for r in filtered["reviews"])


def test_reviews_none_and_past_end():
    none = P.parse_reviews(fixture("reviews_none.json"), "lear-marketing")
    assert none["reviews"] == [] and none["total_count"] == 0
    past = P.parse_reviews(fixture("reviews_past_end.json"), "smartsites")
    assert past["reviews"] == [] and past["total_count"] == 371


# ---- profiles ---------------------------------------------------------------------------

def test_profile_identity(smartsites):
    assert smartsites["id"] == 188351 and smartsites["name"] == "SmartSites" and smartsites["slug"] == "smartsites"
    assert smartsites["link"] == "https://clutch.co/profile/smartsites"
    assert smartsites["tagline"].startswith("Think Web. Think Smart.")
    assert smartsites["description"].startswith("SmartSites is a full-service digital marketing agency")
    assert "<" not in smartsites["description"] and "Read more" not in smartsites["description"]
    assert smartsites["is_claimed"] is True and smartsites["founded_year"] == 2011
    assert smartsites["rating"] == 4.9 and smartsites["review_count"] == 371
    assert smartsites["ratings"] == {"quality": 4.9, "schedule": 4.9, "cost": 4.9, "willing_to_refer": 4.9}
    assert smartsites["connection_count"] == 87
    assert smartsites["employees"] == {"min": 250, "max": 999}
    assert smartsites["languages"] == ["English", "Spanish"]
    assert smartsites["time_zones"] == [{"code": "EST", "name": "Eastern Standard Time (EST)"}]
    assert smartsites["has_portfolio"] is True


def test_profile_contacts(smartsites):
    assert smartsites["website"] == "https://www.smartsites.com"       # not the sponsor's landing page behind "Visit Website"
    assert smartsites["phone"] == "2018706000"
    assert smartsites["social"] == {"linkedin": "https://www.linkedin.com/company/smartsites/",
                                    "facebook": "https://www.facebook.com/SmartSites/",
                                    "twitter": "http://twitter.com/smartsitesnj",
                                    "instagram": "https://www.instagram.com/smartsitesnj/", "youtube": None}
    assert len(smartsites["locations"]) == 15
    assert smartsites["headquarters"] == {"is_headquarters": True, "is_verified": True, "street_address": "45 Eisenhower Drive",
                                          "city": "Paramus", "region": "NJ", "country": "United States",
                                          "postal_code": "07652", "employees": {"min": 50, "max": 75}, "phone": "2018706000"}
    branch = smartsites["locations"][1]
    assert branch["city"] == "Chamblee" and branch["region"] == "GA" and branch["country"] == "United States"
    assert branch["street_address"] is None and branch["phone"] is None and branch["is_headquarters"] is False
    last = smartsites["locations"][-1]
    assert last["city"] == "San Antonio" and last["street_address"] == "2186 Jackson Keller Road" and last["postal_code"] == "78213"


def test_profile_services_and_focus(smartsites):
    assert smartsites["services"][0] == {"name": "Search Engine Optimization", "percent": 50, "is_clutch_certified": True,
                                         "link": "https://clutch.co/seo-firms"}
    assert sum(s["percent"] for s in smartsites["services"]) == 100
    groups = {g["group"]: g["items"] for g in smartsites["focus_areas"]}
    assert groups["PPC Focus"][0] == {"name": "Google Adwords", "percent": 70}
    assert len(groups) == 7
    assert smartsites["industries"][0] == {"name": "Automotive", "percent": 15}
    assert smartsites["clients"] == [{"name": "Small Business (<$10M)", "percent": 90}, {"name": "Midmarket ($10M - $1B)", "percent": 10}]
    assert smartsites["certifications"][0] == {"name": "Search Engine Optimization", "certified_on": "2024-08-20", "expires_on": "2028-07-23"}
    assert len(smartsites["certifications"]) == 14           # the tags the page prints after "Certified in:"


def test_profile_pricing(smartsites):
    pricing = smartsites["pricing"]
    assert (pricing["currency"], pricing["min_project_size"], pricing["hourly_rate_min"], pricing["hourly_rate_max"]) == ("USD", 1000, 100, 149)
    assert pricing["cost_rating"] == 4.9
    assert pricing["clients_feedback"].startswith("SmartSites offers competitive pricing")
    assert pricing["most_common_project_size"] == {"label": "$10,000 - $49,999", "min": 10000, "max": 49999, "review_count": 265}
    assert pricing["by_service"][0] == {"service": "Pay Per Click", "most_common_project_size": "< $10,000",
                                        "project_size_min": None, "project_size_max": 10000, "review_count": 153,
                                        "pricing_guide_link": "https://clutch.co/agencies/ppc/pricing"}
    assert all(s["service"] != "All" for s in pricing["by_service"])
    assert pricing["packages_from"] == [{"name": "Social Marketing Packages", "starting_price": 1250, "period": "month"},
                                        {"name": "SEO Packages", "starting_price": 2600, "period": "month"},
                                        {"name": "PPC Packages", "starting_price": 750, "period": "month"}]


def test_profile_packages(smartsites):
    packages = smartsites["packages"]
    assert [p["name"] for p in packages] == ["Social Media Marketing", "Search Engine Optimization", "Pay Per Click"]
    first = packages[0]
    assert first["title"].startswith("Expand brand awareness")
    assert [(t["name"], t["price"], t["period"], t["is_featured"]) for t in first["tiers"]] == [
        ("Small", 1250, "month", False), ("Medium", 2500, "month", True), ("Large", 4000, "month", False)]
    assert len(first["tiers"][0]["key_features"]) == 4
    feature = first["features"][0]
    assert feature["name"].endswith("Number of Social Media Platforms")
    assert feature["values"] == [{"tier": "Small", "value": "4", "is_included": True},
                                 {"tier": "Medium", "value": "4", "is_included": True},
                                 {"tier": "Large", "value": "4", "is_included": True}]
    checks = first["features"][1]["values"]
    assert all(v["value"] is None and v["is_included"] is True for v in checks)
    assert any(v["is_included"] is False for f in first["features"] for v in f["values"])


def test_profile_with_one_package_takes_its_name_from_the_pricing_card():
    """One package: the page has no dropdown to name it, its pricing card does ("SEO Packages")."""
    record = P.parse_profile(fixture("profile_one_package.html.gz"), "seotonic-web-solutions")
    assert [card["name"] for card in record["pricing"]["packages_from"]] == ["SEO Packages"]
    assert [package["name"] for package in record["packages"]] == ["SEO"]
    assert record["packages"][0]["tiers"]


def test_profile_without_packages_stays_empty(unclaimed):
    assert unclaimed["packages"] == [] and unclaimed["pricing"]["packages_from"] == []


def test_profile_verification(smartsites, uamaster):
    v = smartsites["verification"]
    assert v["status"] == "Premier Verified" and v["is_verified"] is True and v["verified_review_count"] == 290
    assert v["last_updated"] == "2026-11-18"
    assert v["business_entity"] == {"name": "Melen, LLC", "id": "0600372607", "status": "Active", "jurisdiction": "New Jersey",
                                    "formation_date": "2011-04-15",
                                    "source": "New Jersey Division of Revenue & Enterprise Services", "last_updated": "2022-04-24"}
    assert v["credit_report"] == {"risk": "Low Risk", "source": "Creditsafe", "last_updated": "2022-04-24"}
    assert uamaster["verification"]["status"] == "Verified" and uamaster["verification"]["verified_review_count"] == 75


def test_profile_review_insights_and_first_reviews(smartsites):
    insights = smartsites["review_insights"]
    assert insights["top_mentions"][0] == {"name": "Timely", "review_count": 87}
    assert insights["highlights"][0]["title"] == "Personalized Customer Service"
    assert len(smartsites["reviews"]) == 11 and smartsites["reviews"][0]["is_featured"] is True
    assert smartsites["reviews"][0]["id"] == 320820


def test_profile_team(smartsites, uamaster):
    assert smartsites["team"]["story"].startswith("SmartSites was founded in 2011 by brothers")
    assert smartsites["team"]["members"] == [] and smartsites["team"]["story_image"].startswith("https://")
    team = uamaster["team"]
    assert team["members"] == [{"name": "Eugen Shevchenko", "title": "CEO", "photo": team["members"][0]["photo"]}]
    assert team["members"][0]["photo"].startswith("https://img.shgstatic.com/")
    assert team["quick_facts"][0] == {"name": "Multilingual Team", "details": ["English", "French", "Ukrainian"]}
    assert {"name": "22 years in business", "details": []} in team["quick_facts"]
    assert "- Digital strategy" in uamaster["description"]
    assert uamaster["headquarters"]["city"] == "Kyiv" and uamaster["headquarters"]["region"] is None
    assert uamaster["headquarters"]["country"] == "Ukraine" and uamaster["headquarters"]["is_verified"] is False


def test_unclaimed_profile_is_sparse(unclaimed, smartsites):
    assert set(unclaimed) == set(smartsites)                 # the same keys, nulls where the page has nothing
    assert unclaimed["id"] == 1269528 and unclaimed["name"] == "Lear Marketing" and unclaimed["is_claimed"] is False
    assert unclaimed["rating"] is None and unclaimed["review_count"] == 0 and unclaimed["reviews"] == []
    assert unclaimed["connection_count"] is None and unclaimed["team"] is None and unclaimed["packages"] == []
    assert unclaimed["verification"]["is_verified"] is False and unclaimed["verification"]["business_entity"] is None
    assert unclaimed["pricing"]["min_project_size"] is None and unclaimed["pricing"]["by_service"] == []
    assert unclaimed["employees"] == {"min": 1, "max": 1} and unclaimed["founded_year"] == 2017
    assert unclaimed["industries"] == [] and unclaimed["clients"] == [] and unclaimed["has_portfolio"] is False
    assert unclaimed["website"] == "https://learmarketing.com" and unclaimed["phone"] == "+1.617.388.8112"
    assert unclaimed["social"] == {"linkedin": None, "facebook": None, "twitter": None, "instagram": None, "youtube": None}
    assert unclaimed["headquarters"]["city"] == "Ipswich" and unclaimed["headquarters"]["postal_code"] == "01938"


def test_profile_never_reads_the_connections(smartsites):
    """The names behind the profile's sign-in overlay stay out of the record."""
    text = json.dumps(smartsites)
    assert "Asif Khan" in fixture("profile_smartsites.html.gz")
    assert "Asif Khan" not in text and "Animus Webs" not in text


def test_profile_not_found_page():
    html = fixture("profile_not_found.html")
    assert P.is_not_found_page(html)
    record = P.parse_profile(html, "nope")
    assert record["id"] is None and record["name"] is None and record["reviews"] == []


# ---- portfolio --------------------------------------------------------------------------

def test_portfolio_block():
    block = P.parse_portfolio(fixture("portfolio_smartsites.html"))
    assert block["key_clients"] == ["Porsche"]
    assert block["awards"][0] == {"name": "Top PPC Company United States 2026",
                                  "image": "https://shareables-prod-static.clutch.co/badges/top_clutch.co_ppc_company_united_states_2026.svg",
                                  "link": None}
    assert block["recognitions"][0] == {"name": "SEMRush Certified Agency", "link": "https://www.semrush.com/agencies/smartsites/"}
    assert len(block["recognitions"]) == 23 and len(block["items"]) == 6
    assert block["items"][0]["id"] == 1015976 and block["items"][0]["services"] == ["Web Design"]
    assert P.parse_portfolio(fixture("portfolio_none.html")) == {"key_clients": [], "awards": [], "recognitions": [], "items": []}


def test_portfolio_list_and_item():
    cards = P.parse_portfolio_cards(fixture("portfolio_list_smartsites.html"))
    assert len(cards) == 14 and len({c["id"] for c in cards}) == 14
    assert cards[0]["title"] == "Digital Marketing for Data Center Company" and cards[0]["image"].startswith("https://")
    assert P.parse_portfolio_cards("") == []
    item = P.parse_portfolio_item(fixture("portfolio_item_1015976.html"), "smartsites")
    assert item == {"id": 1015976, "title": "Digital Marketing for Data Center Company",
                    "link": "https://clutch.co/profile/smartsites#portfolio-and-awards&portfolioId=1015976",
                    "description": "Web Design, SEO, PPC",
                    "services": ["Web Design", "Search Engine Optimization", "Pay Per Click"],
                    "images": [item["images"][0]], "videos": []}
    assert item["images"][0].startswith("https://img.shgstatic.com/")


def test_portfolio_item_video_behind_the_cookie_banner():
    """The iframe has no src until marketing cookies are accepted: its address is in data-cookieblock-src."""
    item = P.parse_portfolio_item(fixture("portfolio_item_1904829.html"), "appinventiv", 1904829)
    assert item["title"] == "IKEA"
    assert item["link"] == "https://clutch.co/profile/appinventiv#portfolio-and-awards&portfolioId=1904829"
    assert item["videos"] == ["https://www.youtube.com/embed/P4DnyLUVNzM"]


# ---- sitemaps ---------------------------------------------------------------------------

def test_sitemaps():
    index = P.parse_sitemap_index(fixture("sitemap_index.xml"))
    assert len(index) == 61 and index[0] == {"type": "directories", "link": "https://clutch.co/sitemap-directory-1.xml"}
    assert sum(1 for e in index if e["type"] == "companies") == 47
    assert {e["type"] for e in index} == set(refs.SITEMAP_TYPES)
    companies = P.parse_sitemap(fixture("sitemap_profile_1.xml.gz"))
    assert len(companies) == 8506
    assert companies[0] == {"link": "https://clutch.co/profile/techno-brain-bpo-ites-0", "last_modified": "2026-11-14T03:11:19Z"}
    directories = P.parse_sitemap(fixture("sitemap_directory_1.xml.gz"))
    assert len(directories) == 10000 and directories[0]["link"] == "https://clutch.co/se/it-services/msp"
    assert P.parse_sitemap("") == []


def test_interview_answer_a_reviewer_skipped_is_null():
    from bs4 import BeautifulSoup
    block = BeautifulSoup("<div><p><strong>Any areas for improvement?</strong></p><p>N/A</p>"
                          "<p><strong>What impressed you?</strong></p><p>None</p></div>", "lxml").div
    assert P._interview(block) == [{"question": "Any areas for improvement?", "answer": None},
                                   {"question": "What impressed you?", "answer": "None"}]
