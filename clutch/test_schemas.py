"""Offline tests for the /clutch/* request schemas.

    python -m pytest clutch/test_schemas.py -q
"""
import os
import sys

import pytest
from marshmallow import ValidationError

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from clutch import refs, schemas  # noqa: E402

ALL = [getattr(schemas, name) for name in dir(schemas) if name.endswith("Schema") and name != "BaseSchema"]


def errors(schema, params):
    with pytest.raises(ValidationError) as caught:
        schema().load(params)
    return caught.value.messages


def test_every_field_has_a_description():
    for schema in ALL:
        for name, field in schema().fields.items():
            assert field.metadata.get("description"), f"{schema.__name__}.{name}"


def test_unknown_params_are_rejected():
    for schema in ALL:
        assert "nope" in errors(schema, {"nope": "1"})


# ---- company --------------------------------------------------------------------------

def test_company_accepts_slug_and_link():
    assert schemas.CompanySchema().load({"company": "SmartSites"}) == {"company": "smartsites"}
    assert schemas.CompanySchema().load({"company": "https://clutch.co/profile/smartsites?page=2#reviews"}) == {"company": "smartsites"}


@pytest.mark.parametrize("value", ["", "two words", "https://example.com/profile/x", "https://clutch.co/agencies/seo"])
def test_company_rejects(value):
    assert "company" in errors(schemas.CompanySchema, {"company": value})


def test_company_is_required_and_has_no_sibling_param():
    assert errors(schemas.CompanySchema, {}) == {"company": ["Missing data for required field."]}
    assert "url" in errors(schemas.CompanySchema, {"company": "smartsites", "url": "https://clutch.co/profile/smartsites"})


def test_company_error_message_says_what_to_pass():
    message = errors(schemas.CompanySchema, {"company": "https://clutch.co/agencies/seo"})["company"][0]
    assert "profile link" in message


# ---- companies/list -------------------------------------------------------------------

def test_list_defaults():
    loaded = schemas.CompaniesListSchema().load({"category": "agencies/digital-marketing"})
    assert loaded["category"] == "agencies/digital-marketing" and loaded["page"] == 1
    assert all(loaded[key] is None for key in loaded if key not in ("category", "page"))


def test_list_category_accepts_a_link_and_drops_its_query():
    loaded = schemas.CompaniesListSchema().load({"category": "https://clutch.co/us/web-developers/new-york?page=3&sort_by=x"})
    assert loaded["category"] == "us/web-developers/new-york"


def test_list_values_become_the_sites_tokens():
    loaded = schemas.CompaniesListSchema().load({
        "category": "seo-firms", "location": " New   York ", "sort_by": "Rating", "min_reviews": "10", "budget": "25000",
        "hourly_rate": "25-49, 300+", "company_size": "freelancer,10000+,2-9", "client_type": "Enterprise",
        "diversity": "women_owned,black_owned", "specializations": "accessibility", "industries": "Medical, field_pp_if_legal",
        "services": "Branding", "focus_areas": "field_pp_smm_tiktok", "verified": "true", "clutch_guarantee": "1", "page": "3"})
    assert loaded == {
        "category": "seo-firms", "location": "New York", "sort_by": "ReviewRating", "min_reviews": "10", "budget": "25000",
        "hourly_rate": ["25-49", "300"], "company_size": ["Freelancer", "10,000+", "2 - 9"],
        "client_type": ["field_pp_cs_enterprise"], "diversity": ["womenowned", "blackowned"],
        "specializations": ["field_accessibility"], "industries": ["Medical", "field_pp_if_legal"], "services": ["Branding"],
        "focus_areas": ["field_pp_smm_tiktok"], "verified": True, "clutch_guarantee": True, "page": 3}


def test_list_plus_sign_lost_in_a_query_string_still_reads():
    """`+` in a query string arrives as a space: "300+" -> "300 ", "10000+" -> "10000 "."""
    loaded = schemas.CompaniesListSchema().load({"category": "seo-firms", "hourly_rate": "300 ", "company_size": "10000 "})
    assert loaded["hourly_rate"] == ["300"] and loaded["company_size"] == ["10,000+"]


def test_list_default_sort_sends_nothing():
    assert schemas.CompaniesListSchema().load({"category": "seo-firms", "sort_by": "sponsored"})["sort_by"] is None


@pytest.mark.parametrize("param,value,needle", [
    ("sort_by", "price", "sponsored, verified, clutch_rank, reviews, rating, name"),
    ("min_reviews", "2", "1, 3, 5, 10, 15, 20"),
    ("budget", "123", "5000"),
    ("hourly_rate", "7-9", "'7-9' is not one of"),
    ("company_size", "huge", "'huge' is not one of"),
    ("client_type", "startup", "small_business"),
    ("diversity", "x", "women_owned"),
    ("specializations", "x", "accessibility"),
    ("verified", "false", "Must be true"),
    ("clutch_guarantee", "no", "Must be true"),
    ("page", "0", "Must be greater than or equal to 1"),
    ("page", "5001", "5000"),
    ("category", "profile/smartsites", "directory of companies"),
    ("category", "https://example.com/agencies", "clutch.co link"),
])
def test_list_rejects_a_wrong_value_naming_the_param(param, value, needle):
    params = {"category": "seo-firms", param: value}
    messages = errors(schemas.CompaniesListSchema, params)
    assert list(messages) == [param] and needle in messages[param][0]


def test_list_requires_a_category():
    assert errors(schemas.CompaniesListSchema, {"location": "London"}) == {"category": ["Missing data for required field."]}


def test_bad_location_names_the_public_autocomplete_path():
    message = errors(schemas.CompaniesListSchema, {"category": "seo-firms", "location": "x" * 101})["location"][0]
    assert "/locations/autocomplete" in message and "/clutch/" not in message


def test_leaders_and_filters():
    assert schemas.CompaniesLeadersSchema().load({"category": "/web-developers/", "location": "26002"}) == \
        {"category": "web-developers", "location": "26002"}
    assert schemas.CompaniesLeadersSchema().load({"category": "web-developers"})["location"] is None
    assert schemas.CompaniesFiltersSchema().load({"category": "https://clutch.co/seo-firms"}) == {"category": "seo-firms"}
    assert "category" in errors(schemas.CompaniesFiltersSchema, {})


# ---- companies/reviews ----------------------------------------------------------------

def test_reviews_values():
    loaded = schemas.CompanyReviewsSchema().load({
        "company": "smartsites", "sort_by": "newest", "verified": "true", "project_size": "under_10000",
        "industry": "Legal", "location": "3663", "services": "Pay Per Click,field_pp_sl_seo", "page": 2})
    assert loaded == {"company": "smartsites", "sort_by": "date_desc", "verified": True, "project_size": "less_10000",
                      "industry": "Legal", "location": "3663", "services": ["Pay Per Click", "field_pp_sl_seo"], "page": 2}
    assert schemas.CompanyReviewsSchema().load({"company": "smartsites", "sort_by": "relevance"})["sort_by"] is None


@pytest.mark.parametrize("value,token", list(refs.PROJECT_SIZES.items()))
def test_reviews_every_project_size(value, token):
    assert schemas.CompanyReviewsSchema().load({"company": "x", "project_size": value})["project_size"] == token


@pytest.mark.parametrize("value,token", [("relevance", None), ("newest", "date_desc"), ("highest_rated", "rating_desc"),
                                         ("lowest_rated", "rating_asc")])
def test_reviews_every_sort(value, token):
    assert schemas.CompanyReviewsSchema().load({"company": "x", "sort_by": value})["sort_by"] == token


@pytest.mark.parametrize("param,value", [("sort_by", "oldest"), ("project_size", "big"), ("verified", "false"),
                                         ("page", "501"), ("industry", "x" * 101)])
def test_reviews_rejects(param, value):
    assert list(errors(schemas.CompanyReviewsSchema, {"company": "smartsites", param: value})) == [param]


def test_reviews_empty_optional_values_are_absent():
    loaded = schemas.CompanyReviewsSchema().load({"company": "smartsites", "industry": "", "location": " ", "services": ""})
    assert loaded["industry"] is None and loaded["location"] is None and loaded["services"] is None


def test_an_optional_param_sent_empty_is_the_absent_param():
    """A form that sends every field (`page=&verified=&sort_by=`) gets the defaults, not a 400."""
    required = {"category": "seo-firms", "company": "smartsites", "query": "shopify"}
    for schema in ALL:
        fields = schema().fields
        filled = {name: required[name] for name, field in fields.items() if field.required}
        assert schema().load({**{name: "" for name in fields}, **filled}) == schema().load(filled), schema.__name__
    assert schemas.CompaniesListSchema().load({"category": "seo-firms", "page": " ", "verified": ""})["page"] == 1
    assert "category" in errors(schemas.CompaniesListSchema, {"category": "", "page": ""})      # a required one is still refused


# ---- search, categories, locations, sitemaps ------------------------------------------

def test_search_schemas():
    assert schemas.CompaniesSearchSchema().load({"query": "  shopify   plus "}) == {"query": "shopify plus", "page": 1}
    assert "query" in errors(schemas.CompaniesSearchSchema, {})
    assert "query" in errors(schemas.CompaniesSearchSchema, {"query": " "})
    assert "page" in errors(schemas.CompaniesSearchSchema, {"query": "a", "page": 51})
    assert schemas.CategoriesSearchSchema().load({"query": "shopify", "page": "2"}) == {"query": "shopify", "page": 2}
    assert schemas.CategoriesListSchema().load({}) == {}


def test_locations_schema():
    assert schemas.LocationsAutocompleteSchema().load({"query": "lon"}) == {"query": "lon", "category": None}
    loaded = schemas.LocationsAutocompleteSchema().load({"query": "lon", "category": "https://clutch.co/seo-firms"})
    assert loaded["category"] == "seo-firms"
    assert "query" in errors(schemas.LocationsAutocompleteSchema, {"query": "l"})
    assert "category" in errors(schemas.LocationsAutocompleteSchema, {"query": "lon", "category": "profile/x"})


def test_sitemap_schemas():
    assert schemas.SitemapCompaniesSchema().load({}) == {"page": 1}
    assert schemas.SitemapLinksSchema().load({"type": "Companies", "page": 3}) == {"type": "companies", "page": 3}
    assert schemas.SitemapLinksSchema().load({})["type"] is None
    message = errors(schemas.SitemapLinksSchema, {"type": "videos"})["type"][0]
    assert "companies" in message and "directories" in message
    assert "page" in errors(schemas.SitemapCompaniesSchema, {"page": 0})
