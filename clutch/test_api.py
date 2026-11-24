"""Offline tests for the /clutch/* endpoint functions: the fetch layer and
the cache are replaced, the fixtures answer.

    python -m pytest clutch/test_api.py -q
"""
import gzip
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from clutch import api, refs  # noqa: E402
from clutch.fetch import ClutchBadRequest, ClutchNotFound  # noqa: E402

FX = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures")


def fixture(name):
    opener = gzip.open if name.endswith(".gz") else open
    with opener(os.path.join(FX, name), "rt", encoding="utf-8") as f:
        text = f.read()
    return json.loads(text) if name.replace(".gz", "").endswith(".json") else text


class Site:
    """Stands in for clutch.fetch: answers fixtures and records the calls."""

    def __init__(self):
        self.calls = []
        self.directory = "directory_digital_marketing.html.gz"
        self.reviews = "reviews_smartsites_page_1.json.gz"

    def fetch_directory(self, path, params=(), page=1):
        self.calls.append(("directory", path, list(params), page))
        name = self.directory(path, list(params), page) if callable(self.directory) else self.directory
        return fixture(name)

    def fetch_filters(self, path):
        self.calls.append(("filters", path))
        return fixture("filters_digital_marketing.json")

    def fetch_locations(self, query, page_id=None, parent_page_id=None, referer_path="/"):
        self.calls.append(("locations", query, page_id, parent_page_id))
        return [] if query == "zzq" else fixture("locations_new_yo.json")

    def fetch_reviews(self, slug, params=(), page=1):
        self.calls.append(("reviews", slug, list(params), page))
        name = self.reviews(list(params), page) if callable(self.reviews) else self.reviews
        return fixture(name)

    def fetch_search(self, kind, query, limit, offset):
        self.calls.append(("search", kind, query, limit, offset))
        if kind == "companies":
            return fixture("search_categories_shopify.html")
        return fixture("search_companies_shopify.html" if offset == 0 else
                       "search_companies_last.html" if offset == 4 else "search_companies_end.html")

    def fetch_portfolio(self, slug):
        return fixture("portfolio_smartsites.html")

    def fetch_portfolio_list(self, slug, offset, size):
        self.calls.append(("portfolio_list", offset, size))
        return fixture("portfolio_list_smartsites.html") if offset == 0 else ""

    def fetch_portfolio_item(self, slug, item_id):
        if item_id != 1015976:
            raise ClutchNotFound("gone")
        return fixture("portfolio_item_1015976.html")

    def fetch_profile(self, slug):
        return fixture("profile_not_found.html" if slug == "nope" else "profile_unclaimed.html")

    def fetch_sitemap(self, url):
        self.calls.append(("sitemap", url))
        return fixture("sitemap_index.xml" if url == refs.SITEMAP_INDEX else "sitemap_profile_1.xml.gz")

    @staticmethod
    def run_parallel(fns):
        return [fn() for fn in fns]


@pytest.fixture
def site(monkeypatch):
    fake = Site()
    monkeypatch.setattr(api, "F", fake)
    monkeypatch.setattr(api, "cached_call", lambda namespace, data, fn, ttl, **kw: fn(**data))
    return fake


# ---- companies/list -------------------------------------------------------------------

def test_list_first_page(site):
    out = api.companies_list("agencies/digital-marketing")
    assert site.calls == [("directory", "agencies/digital-marketing", [], 1)]
    assert list(out) == ["category", "location", "sort_by", "applied_filters", "companies", "pagination"]
    assert len(out["companies"]) == 50 and "leaders" not in out
    assert out["pagination"] == {"page": 1, "items_per_page": 50, "total_pages": 2770, "total_count": 138476}


def test_list_sends_the_sites_own_pairs(site):
    site.directory = "directory_filtered.html.gz"
    out = api.companies_list("agencies/digital-marketing", location="840", sort_by="NumberOfReviews", min_reviews="5",
                             hourly_rate=["25-49", "50-99"], industries=["Medical"])
    assert site.calls[0] == ("filters", "agencies/digital-marketing")          # the label "Medical" is looked up
    assert site.calls[1] == ("directory", "agencies/digital-marketing",
                             [("geona_id", "840"), ("hourly_rate", "25-49"), ("hourly_rate", "50-99"),
                              ("industries", "field_pp_if_healthcare"), ("reviews", "5"), ("sort_by", "NumberOfReviews")], 1)
    assert out["sort_by"] == "reviews" and out["location"] == {"id": 840, "name": "United States"}
    assert out["pagination"]["total_count"] == 129 and out["pagination"]["total_pages"] == 3


def test_list_value_not_in_the_directory_is_a_400_before_any_page(site):
    with pytest.raises(ValueError) as caught:
        api.companies_list("agencies/digital-marketing", industries=["nonsense"])
    assert str(caught.value).startswith("industries: 'nonsense' is not one of")
    assert [c[0] for c in site.calls] == ["filters"]


def test_list_label_with_a_comma_of_its_own_is_one_value(site):
    """The comma list cuts "Arts, entertainment & music" in two: the pieces are read as the label they spell."""
    site.directory = "directory_filtered.html.gz"
    with pytest.raises(ClutchBadRequest):                 # the fixture page applied Medical, not the two asked for
        api.companies_list("agencies/digital-marketing", industries=["Arts", "entertainment & music", "Medical",
                                                                      "GPS", "Navigation & GIS"])
    assert site.calls[1][2] == [("industries", "field_pp_if_arts"), ("industries", "field_pp_if_healthcare"),
                                ("industries", "field_pp_if_gps")]
    with pytest.raises(ValueError) as caught:
        api.companies_list("agencies/digital-marketing", industries=["Arts", "nonsense"])
    assert str(caught.value).startswith("industries: 'Arts' is not one of")


def test_list_value_the_page_dropped_is_a_400(site):
    site.directory = "directory_ignored_values.html.gz"
    with pytest.raises(ClutchBadRequest) as caught:
        api.companies_list("agencies/digital-marketing", hourly_rate=["25-49"])
    assert str(caught.value).startswith("hourly_rate:")


def test_list_unknown_location_is_a_404(site):
    site.directory = "directory_unknown_location.html.gz"
    with pytest.raises(ClutchNotFound) as caught:
        api.companies_list("agencies/digital-marketing", location="999999999")
    assert "999999999" in str(caught.value)
    with pytest.raises(ClutchNotFound):
        api.companies_list("agencies/digital-marketing", location="zzq")


def test_list_location_name_becomes_the_first_place_with_companies(site):
    site.directory = "directory_new_york.html.gz"
    with pytest.raises(ValueError):              # the fixture page keeps 26002, the name resolves to 25864
        api.companies_list("web-developers", location="new yo")
    assert site.calls[0][:2] == ("locations", "new yo")
    assert site.calls[1][2] == [("geona_id", "25864")]


@pytest.mark.parametrize("endpoint", [api.companies_list, api.companies_leaders])
def test_location_on_a_category_that_names_another_place_is_a_400(site, endpoint):
    site.directory = "directory_new_york.html.gz"            # the path's own place: New York City (26002)
    with pytest.raises(ValueError) as caught:
        endpoint("web-developers/new-york", location="25864")
    assert str(caught.value) == ("location: the category already names a place (New York City, New York). "
                                 "Leave location out, or use the category without its place.")
    assert not isinstance(caught.value, ClutchNotFound)


@pytest.mark.parametrize("endpoint", [api.companies_list, api.companies_leaders])
def test_location_equal_to_the_categorys_own_place_is_answered(site, endpoint):
    site.directory = "directory_new_york.html.gz"
    out = endpoint("web-developers/new-york", location="26002")
    assert out["location"] == {"id": 26002, "name": "New York City, New York"} and out["companies"]


def test_location_past_the_last_page_of_a_category_that_names_a_place_is_a_400(site):
    site.directory = lambda path, params, page: "directory_past_end.html" if page > 1 else "directory_new_york.html.gz"
    with pytest.raises(ValueError, match="already names a place"):
        api.companies_list("web-developers/new-york", location="25864", page=5000)


def test_list_page_past_the_end_is_an_empty_page_with_the_totals(site):
    site.directory = lambda path, params, page: "directory_past_end.html" if page > 1 else "directory_digital_marketing.html.gz"
    out = api.companies_list("agencies/digital-marketing", page=5000)
    assert out["companies"] == [] and out["category"]["name"] == "Digital Marketing"
    assert out["pagination"] == {"page": 5000, "items_per_page": 50, "total_pages": 2770, "total_count": 138476}


def test_list_no_company_is_an_empty_first_page(site):
    site.directory = "directory_no_companies.html.gz"
    out = api.companies_list("agencies/digital-marketing", company_size=["Freelancer"], client_type=["field_pp_cs_enterprise"],
                             verified=True, clutch_guarantee=True, focus_areas=["Tik Tok Advertising"])
    assert out["companies"] == [] and out["pagination"]["total_count"] == 0 and out["pagination"]["total_pages"] == 0
    assert {f["name"] for f in out["applied_filters"]} == {"company_size", "client_type", "verified", "clutch_guarantee", "focus_areas"}


# ---- leaders, filters, locations --------------------------------------------------------

def test_leaders(site):
    out = api.companies_leaders("agencies/digital-marketing")
    assert out["leader_count"] == 15 and out["contender_count"] == 15 and len(out["companies"]) == 30
    assert [c["group"] for c in out["companies"]] == ["leader"] * 15 + ["contender"] * 15
    assert all("website" in c for c in out["companies"])


def test_filters_and_locations(site):
    out = api.companies_filters("agencies/digital-marketing")
    assert out["category"] == {"path": "agencies/digital-marketing", "link": "https://clutch.co/agencies/digital-marketing"}
    assert len(out["filters"]) == 13
    plain = api.locations_autocomplete("new yo")
    assert plain["locations"][1]["id"] == 26002 and site.calls[-1] == ("locations", "new yo", None, None)
    api.locations_autocomplete("new yo", "agencies/digital-marketing")
    assert site.calls[-1] == ("locations", "new yo", "1052000000000", "1052000000000")
    assert api.locations_autocomplete("zzq")["locations"] == []


# ---- reviews ----------------------------------------------------------------------------

def test_reviews_first_page(site):
    out = api.company_reviews("smartsites")
    assert site.calls == [("reviews", "smartsites", [], 1)]
    assert list(out) == ["company", "sort_by", "is_verified_only", "reviews", "available_filters", "pagination"]
    assert out["sort_by"] == "relevance" and out["is_verified_only"] is False and len(out["reviews"]) == 11
    assert out["pagination"] == {"page": 1, "items_per_page": 10, "total_pages": 38, "total_count": 371}


def test_reviews_filters_take_a_label_or_a_value(site):
    api.company_reviews("smartsites", industry="legal", location="3663", services=["Pay Per Click", "field_pp_sl_seo"],
                        project_size="less_10000", sort_by="date_desc", verified=True, page=2)
    assert site.calls[-1] == ("reviews", "smartsites", [
        ("industry", "field_pp_if_legal"), ("location", "3663"), ("service_provided", "field_pp_sl_sem"),
        ("service_provided", "field_pp_sl_seo"), ("project_cost", "less_10000"), ("sort_by", "date_desc"),
        ("verified", "true")], 2)


@pytest.mark.parametrize("param,value", [("industry", "nonsense"), ("location", "999999999"), ("services", ["nonsense"])])
def test_reviews_unknown_filter_value_is_a_400(site, param, value):
    with pytest.raises(ValueError) as caught:
        api.company_reviews("smartsites", **{param: value})
    assert str(caught.value).startswith(param + ":")
    assert len(site.calls) == 1                    # only the unfiltered page that lists the values


def test_list_unknown_filter_value_names_the_public_filters_path(site):
    with pytest.raises(ValueError) as caught:
        api.companies_list("agencies/digital-marketing", industries=["nonsense"])
    message = str(caught.value)
    assert message == "industries: 'nonsense' is not one of the values /companies/filters lists for it."
    assert "/clutch/" not in message


def test_reviews_past_the_end_and_none(site):
    site.reviews = "reviews_past_end.json"
    out = api.company_reviews("smartsites", page=39)
    assert out["reviews"] == [] and out["pagination"]["total_pages"] == 38
    site.reviews = "reviews_none.json"
    out = api.company_reviews("lear-marketing")
    assert out["reviews"] == [] and out["pagination"] == {"page": 1, "items_per_page": 10, "total_pages": 0, "total_count": 0}


# ---- details, portfolio, search, sitemaps ------------------------------------------------

def test_details_certification_dates_follow_the_switch(site, monkeypatch):
    site.fetch_profile = lambda slug: fixture("profile_smartsites.html.gz")
    monkeypatch.setattr(api.config, "CLUTCH_SHOW_CERTIFICATION_DATES", False)
    hidden = api.company_details(company="smartsites")["certifications"]
    assert len(hidden) == 14 and hidden[0] == {"name": "Search Engine Optimization", "certified_on": None, "expires_on": None}
    monkeypatch.setattr(api.config, "CLUTCH_SHOW_CERTIFICATION_DATES", True)
    shown = api.company_details(company="smartsites")["certifications"]
    assert shown[0] == {"name": "Search Engine Optimization", "certified_on": "2024-08-20", "expires_on": "2028-07-23"}


def test_details_and_not_found(site):
    assert api.company_details(company="lear-marketing")["name"] == "Lear Marketing"
    with pytest.raises(ClutchNotFound):
        api.company_details(company="nope")
    # a company whose name starts with 404 is a company, not the site's 404 page
    site.fetch_profile = lambda slug: fixture("profile_unclaimed.html").replace("<title>Lear Marketing", "<title>4040 Agency")
    assert api.company_details(company="4040-agency")["id"] == 1269528


def test_portfolio_reads_every_project_and_keeps_the_card_of_a_failed_one(site):
    out = api.company_portfolio(company="smartsites")
    assert out["item_count"] == 14 and out["key_clients"] == ["Porsche"] and len(out["awards"]) == 5
    assert out["items"][0]["description"] == "Web Design, SEO, PPC" and len(out["items"][0]["services"]) == 3
    kept = out["items"][1]                           # its own call answered 404: the card's data stands
    assert kept["title"] and kept["description"] is None and kept["images"] and kept["link"].endswith(str(kept["id"]))
    assert [c for c in site.calls if c[0] == "portfolio_list"] == [("portfolio_list", 0, 50)]


def test_search_companies_stops_at_the_end_marker(site):
    out = api.companies_search(query="shopify", page=1)
    assert len(out["companies"]) == 8 and out["pagination"]["has_next"] is False
    assert [c[4] for c in site.calls] == [0, 4, 8, 12, 16]
    assert out["pagination"]["items_per_page"] == 20 and out["pagination"]["total_count"] is None


def test_search_categories(site):
    out = api.categories_search(query="shopify", page=2)
    assert site.calls == [("search", "companies", "shopify", 50, 50)]
    assert len(out["categories"]) == 50 and out["pagination"]["has_next"] is True


def test_sitemaps_one_file_a_page(site):
    out = api.sitemap_companies(page=2)
    assert site.calls[-1] == ("sitemap", "https://clutch.co/sitemap-profile-2.xml")
    assert out["sitemap_count"] == 47 and len(out["companies"]) == 8506
    assert out["companies"][0] == {"slug": "techno-brain-bpo-ites-0", "link": "https://clutch.co/profile/techno-brain-bpo-ites-0",
                                   "last_modified": "2026-11-14T03:11:19Z"}
    assert out["pagination"] == {"page": 2, "items_per_page": None, "total_pages": 47, "total_count": None}
    past = api.sitemap_companies(page=48)
    assert past["companies"] == [] and past["pagination"]["total_pages"] == 47
    links = api.sitemap_links(page=1, type="directories")
    assert links["links"][0]["type"] == "directories" and links["pagination"]["total_pages"] == 7
    assert len(links["sitemaps"]) == 61
    assert api.sitemap_links(page=1)["pagination"]["total_pages"] == 61
