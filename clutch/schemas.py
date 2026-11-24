"""Marshmallow request schemas for every /clutch/* route.

ONE param per input, never a sibling `url` / `id` pair:

    company    a profile slug ("smartsites") OR a clutch.co profile link
    category   a directory path ("agencies/digital-marketing",
               "us/web-developers/new-york") OR a clutch.co directory link
    location   a place name ("New York") OR a location id from
               /clutch/locations/autocomplete

Filters with a fixed set of values are checked here. The filters whose
values differ per directory or per company (industries, services, focus
areas; a review's industry, location and services) take the value or the
label that /clutch/companies/filters or the reviews answer lists, and are
checked against that list when the request runs: a value the site would
ignore is a 400 naming the param, not an unfiltered answer.
"""
from marshmallow import pre_load, validate

from clutch import refs
from schema_fields import BaseSchema as _SharedBaseSchema
from schema_fields import ChoiceField, CommaListField, PageField, QueryField, RefField, StrippedString, TrueOnlyFlag
from scraper_utils.schema import max_length

# The deepest pages seen to answer on 2026-11-21: page 2,770 of the largest
# directory (138,478 companies), review page 38 of 38, search offset 1,000.
MAX_LIST_PAGE = 5000
MAX_REVIEWS_PAGE = 500
MAX_SEARCH_PAGE = 50
MAX_CATEGORY_SEARCH_PAGE = 100
MAX_SITEMAP_PAGE = 200


class BaseSchema(_SharedBaseSchema):
    """The base of every /clutch/* schema."""

    @pre_load
    def empty_is_absent(self, data, **kwargs):
        """An optional param sent empty (`page=`, `verified=`, `sort_by=`: a
        form or an automation that sends every field) is the absent param,
        so it takes its default. A required param sent empty is still refused."""
        required = {field.data_key or name for name, field in self.fields.items() if field.required}
        return {key: value for key, value in data.items()
                if key in required or not (isinstance(value, str) and not value.strip())}


class CompanyRefField(RefField):
    resolver = staticmethod(refs.resolve_company)


class CategoryRefField(RefField):
    resolver = staticmethod(refs.resolve_category)


class LocationRefField(RefField):
    resolver = staticmethod(refs.resolve_location)


def _values(description, **kwargs):
    return CommaListField(upper=False, metadata={"description": description}, **kwargs)


_CATEGORY = "directory path (agencies/digital-marketing, us/web-developers/new-york) or a clutch.co directory link; /clutch/categories/list has them all"
_COMPANY = "the company's profile slug (smartsites) or its clutch.co profile link"


class CompaniesSearchSchema(BaseSchema):
    query = QueryField(metadata={"description": "company name or keyword to search for"})
    page = PageField(max_page=MAX_SEARCH_PAGE, metadata={"description": "page of 20 companies"})


class CompaniesListSchema(BaseSchema):
    category = CategoryRefField(metadata={"description": _CATEGORY})
    location = LocationRefField(required=False, load_default=None, metadata={
        "description": "place name (New York) or a location id from /clutch/locations/autocomplete"})
    sort_by = ChoiceField(refs.LIST_SORTS, metadata={
        "description": "sponsored (the site's default), verified, clutch_rank, reviews, rating or name"})
    min_reviews = ChoiceField(list(refs.MIN_REVIEWS), metadata={
        "description": "only companies with at least this many reviews: 1, 3, 5, 10, 15 or 20"})
    budget = ChoiceField(list(refs.BUDGETS), metadata={
        "description": "only companies that take projects under this budget in USD: 5000, 10000, 25000, 50000, 75000, 100000 or 250000"})
    hourly_rate = _values("hourly rate bands in USD, comma-separated: 0-25, 25-49, 50-99, 100-149, 150-199, 200-300, 300+",
                          value_map=refs.HOURLY_RATES)
    company_size = _values("employee bands, comma-separated: freelancer, 2-9, 10-49, 50-249, 250-999, 1000-9999, 10000+",
                           value_map=refs.COMPANY_SIZES)
    industries = _values("industries the company works for, comma-separated: a value or label from /clutch/companies/filters")
    services = _values("other services the company offers, comma-separated: a value or label from /clutch/companies/filters")
    focus_areas = _values("focus areas, comma-separated: a value or label from /clutch/companies/filters")
    client_type = _values("client sizes, comma-separated: small_business, midmarket, enterprise", value_map=refs.CLIENT_TYPES)
    diversity = _values("ownership, comma-separated: " + ", ".join(refs.DIVERSITY), value_map=refs.DIVERSITY)
    specializations = _values("special criteria, comma-separated: " + ", ".join(refs.SPECIALIZATIONS),
                              value_map=refs.SPECIALIZATIONS)
    verified = TrueOnlyFlag(metadata={"description": "true = only companies Clutch has verified"})
    clutch_guarantee = TrueOnlyFlag(metadata={"description": "true = only companies covered by the Clutch Guarantee"})
    page = PageField(max_page=MAX_LIST_PAGE, metadata={"description": "page of 50 companies"})


class CompaniesLeadersSchema(BaseSchema):
    category = CategoryRefField(metadata={"description": _CATEGORY})
    location = LocationRefField(required=False, load_default=None, metadata={
        "description": "place name (New York) or a location id from /clutch/locations/autocomplete"})


class CompaniesFiltersSchema(BaseSchema):
    category = CategoryRefField(metadata={"description": _CATEGORY})


class CompanySchema(BaseSchema):
    company = CompanyRefField(metadata={"description": _COMPANY})


class CompanyReviewsSchema(BaseSchema):
    company = CompanyRefField(metadata={"description": _COMPANY})
    sort_by = ChoiceField(refs.REVIEW_SORTS, metadata={
        "description": "relevance (the site's default), newest, highest_rated or lowest_rated"})
    verified = TrueOnlyFlag(metadata={"description": "true = only reviews Clutch has verified"})
    project_size = ChoiceField(refs.PROJECT_SIZES, metadata={
        "description": "project cost band in USD: " + ", ".join(refs.PROJECT_SIZES)})
    industry = StrippedString(load_default=None, validate=max_length(100), metadata={
        "description": "the reviewer's industry: a value or label from this endpoint's filters"})
    location = StrippedString(load_default=None, validate=max_length(100), metadata={
        "description": "the reviewer's location: a value or label from this endpoint's filters"})
    services = _values("services the project covered, comma-separated: a value or label from this endpoint's filters")
    page = PageField(max_page=MAX_REVIEWS_PAGE, metadata={"description": "page of 10 reviews"})


class CategoriesListSchema(BaseSchema):
    pass


class CategoriesSearchSchema(BaseSchema):
    query = QueryField(metadata={"description": "service, technology, industry or place to find directories for"})
    page = PageField(max_page=MAX_CATEGORY_SEARCH_PAGE, metadata={"description": "page of 50 directories"})


class LocationsAutocompleteSchema(BaseSchema):
    query = QueryField(validate=validate.Length(min=2, max=100), metadata={
        "description": "the start of a city, region or country name (2 letters or more)"})
    category = CategoryRefField(required=False, load_default=None, metadata={
        "description": "optional directory: the company counts are then that directory's. " + _CATEGORY})


class SitemapCompaniesSchema(BaseSchema):
    page = PageField(max_page=MAX_SITEMAP_PAGE, metadata={
        "description": "one of the site's company sitemap files a page (about 8,000 profile links each)"})


class SitemapLinksSchema(BaseSchema):
    type = ChoiceField(list(refs.SITEMAP_TYPES), metadata={
        "description": "only this kind of link: " + ", ".join(refs.SITEMAP_TYPES)})
    page = PageField(max_page=MAX_SITEMAP_PAGE, metadata={
        "description": "one of the site's sitemap files a page (up to 10,000 links each)"})

