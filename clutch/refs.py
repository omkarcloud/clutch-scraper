"""Reference resolvers and the filter value tables for /clutch/*.

ONE param per input: `company` accepts a profile slug ("smartsites") OR a
clutch.co profile link; `category` accepts a directory path
("agencies/digital-marketing", "us/web-developers/new-york") OR a clutch.co
directory link. Resolvers raise ValueError with a user-facing message
(RefField turns it into a 400).

What identifies a record on clutch.co (seen 2026-11-21):
  * a company   its profile slug, /profile/<slug>. Its numeric id is on every
                row and page, but no page opens by it (/profile/188351 is a 404).
  * a directory its path. A country prefix (/us/...), a city (/new-york), a
                focus (/developers/shopify) and an industry
                (/healthcare-industry) are path segments the site itself
                links to, so a pasted link keeps them.
  * a location  the site's numeric location id (countries use the ISO 3166
                numeric code: 840 = United States), from
                /clutch/locations/autocomplete.
  * a review    a numeric id; a portfolio item a numeric id.

The filter tables hold the token the site's own filter controls send for
every value a caller may type (read from the directory's filter data on
2026-11-21). Industries, services and focus areas differ per directory:
/clutch/companies/filters lists them, and a value the directory does not
know is refused when the page reports it ignored.
"""
import re
from urllib.parse import parse_qs, quote, unquote, urlparse

SITE = "https://clutch.co"
HOSTS = ("clutch.co", "www.clutch.co")

_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{0,150}$")
# Letters of any alphabet: the site's own city segments carry accents
# (/br/hr/são-paulo, /co/hr/bogotá in its directory sitemap, 2026-11-21).
_SEGMENT_RE = re.compile(r"^[^\W_](?:[^\W_]|-){0,80}$")
MAX_SEGMENTS = 6

# First path segments that are not directories (a pasted link to one of
# them is refused before any request).
_NOT_DIRECTORIES = {
    "profile", "search", "resources", "review", "go-to-review", "author", "static", "sitemap", "about-us",
    "methodology", "privacy", "terms", "press-releases", "get-listed", "claim-profile", "connections", "api",
    "lp", "tools", "careers", "advertise", "clutch-verified", "clutch-guarantee",
}
# /directory/<name> is a directory (directory/mobile-application-developers is
# on the site's own list of directories); /directory alone and the calls the
# page scripts make under it are not.
_DIRECTORY_CALLS = {"facets", "locations"}


def _as_link(value):
    """The value as a parsed clutch.co link, or None when it is not a link.
    Raises ValueError for a link to another site."""
    if not re.match(r"^(https?:)?//", value, re.I) and not re.match(r"^(www\.)?clutch\.co/", value, re.I):
        return None
    url = value if "//" in value[:8] else "https://" + value
    if url.startswith("//"):
        url = "https:" + url
    parsed = urlparse(url)
    if (parsed.hostname or "").lower() not in HOSTS:
        raise ValueError("Must be a clutch.co link.")
    return parsed


def resolve_company(value):
    """A profile slug or a clutch.co profile link -> the slug."""
    value = (value or "").strip()
    link = _as_link(value)
    if link is not None:
        match = re.match(r"^/profile/([^/?#]+)", link.path)
        if not match:
            raise ValueError("Must be a clutch.co profile link (https://clutch.co/profile/<company>).")
        value = unquote(match.group(1))
    slug = value.strip("/").lower()
    if slug.startswith("profile/"):
        slug = slug[len("profile/"):]
    if not _SLUG_RE.match(slug):
        raise ValueError("Must be a company's profile slug (smartsites) or its clutch.co profile link.")
    return slug


def resolve_category(value):
    """A directory path or a clutch.co directory link -> the path, without
    slashes at its ends ("agencies/digital-marketing"). The query of a pasted
    link is dropped: filters, sort and page are their own params."""
    value = (value or "").strip()
    link = _as_link(value)
    path = link.path if link is not None else value.split("?")[0].split("#")[0]
    segments = [s for s in unquote(path).lower().split("/") if s]
    if not segments:
        raise ValueError("Must be a directory path (agencies/digital-marketing) or a clutch.co directory link.")
    if segments[0] in _NOT_DIRECTORIES or (len(segments[0]) == 2 and len(segments) > 1 and segments[1] in _NOT_DIRECTORIES):
        raise ValueError("Must be a directory of companies (agencies/digital-marketing), not another clutch.co page.")
    if segments[0] == "directory" and (len(segments) == 1 or segments[1] in _DIRECTORY_CALLS):
        raise ValueError("Must be a directory of companies (agencies/digital-marketing), not another clutch.co page.")
    if len(segments) > MAX_SEGMENTS or not all(_SEGMENT_RE.match(s) for s in segments):
        raise ValueError("Must be a directory path (agencies/digital-marketing) or a clutch.co directory link.")
    return "/".join(segments)


def resolve_location(value):
    """A location id ("26002") or a place name ("New York") -> the value,
    trimmed. A name is looked up when the request runs."""
    value = " ".join((value or "").split())
    if not value or len(value) > 100:
        raise ValueError("Must be a place name (New York) or a location id from /locations/autocomplete.")
    return value


def is_location_id(value):
    return bool(re.match(r"^\d{1,10}$", str(value or "")))


# ---- links ---------------------------------------------------------------------------

def absolute(href):
    """A site href -> an absolute link; None for an empty one."""
    href = (href or "").strip()
    if not href:
        return None
    if href.startswith("//"):
        return "https:" + href
    if href.startswith(("http://", "https://")):
        return href
    return SITE + "/" + href.lstrip("/")


def profile_link(slug):
    return f"{SITE}/profile/{slug}"


def category_link(path):
    return f"{SITE}/{path}"


def review_link(slug, review_id):
    return f"{SITE}/profile/{slug}#review-{review_id}"


def portfolio_link(slug, item_id):
    return f"{SITE}/profile/{slug}#portfolio-and-awards&portfolioId={item_id}"


def slug_of(href):
    """The profile slug inside a profile href; None when it has none."""
    match = re.search(r"/profile/([^/?#\s]+)", href or "")
    return unquote(match.group(1)).lower() if match else None


def category_of(href):
    """The directory path of a directory href ("seo-firms/shopify",
    "https://clutch.co/us/agencies") -> "seo-firms/shopify"; None for an
    empty one."""
    href = (href or "").strip()
    if not href:
        return None
    path = urlparse(href).path if "//" in href else href.split("?")[0]
    return path.strip("/").lower() or None


def website_of(href):
    """The company's own website out of the site's tracked "Visit Website"
    link (r.clutch.co/redirect?...&u=<website>), without the utm_* tags the
    site appends. A plain link passes through; None when there is none."""
    href = (href or "").strip()
    if not href:
        return None
    parsed = urlparse(href)
    if parsed.hostname and parsed.hostname.lower().endswith("clutch.co"):
        target = (parse_qs(parsed.query).get("u") or [None])[0]
        if not target:
            target = (parse_qs(parsed.query).get("provider_website") or [None])[0]
        if not target:
            return None
        href = target if "//" in target else "https://" + target
        parsed = urlparse(href)
    if not parsed.hostname:
        return None
    kept = [part for part in parsed.query.split("&") if part and not part.lower().startswith(("utm_", "ref=clutch"))]
    cleaned = parsed._replace(query="&".join(kept), fragment="").geturl()
    return cleaned.rstrip("?")


# ---- the directory's filters -----------------------------------------------------------

LIST_PAGE_SIZE = 50          # fixed by the site (limit / per_page are ignored, 2026-11-21)
REVIEWS_PAGE_SIZE = 10       # fixed by the site
SEARCH_UPSTREAM_SIZE = 4     # the most the profile search answers in one call
SEARCH_PAGE_SIZE = 20        # five upstream calls
CATEGORY_SEARCH_PAGE_SIZE = 50

# public value -> the token the site's sort control sends (None = the site's default order)
LIST_SORTS = {
    "sponsored": None,
    "verified": "Verification",
    "clutch_rank": "ClutchRank",
    "reviews": "NumberOfReviews",
    "rating": "ReviewRating",
    "name": "CompanyName",
}
LIST_SORT_OF_TOKEN = {token: name for name, token in LIST_SORTS.items() if token}

MIN_REVIEWS = ("1", "3", "5", "10", "15", "20")
BUDGETS = ("5000", "10000", "25000", "50000", "75000", "100000", "250000")

HOURLY_RATES = {
    "0-25": "0-25", "25-49": "25-49", "50-99": "50-99", "100-149": "100-149",
    "150-199": "150-199", "200-300": "200-300", "300+": "300", "300": "300",
}
COMPANY_SIZES = {
    "freelancer": "Freelancer", "2-9": "2 - 9", "10-49": "10 - 49", "50-249": "50 - 249",
    "250-999": "250 - 999", "1000-9999": "1,000 - 9,999", "10000+": "10,000+", "10000": "10,000+",
}
CLIENT_TYPES = {
    "small_business": "field_pp_cs_small_biz",
    "midmarket": "field_pp_cs_midmarket",
    "enterprise": "field_pp_cs_enterprise",
}
DIVERSITY = {
    "women_owned": "womenowned", "minority_owned": "minorityowned", "lgbtq_owned": "lgbtqowned",
    "veteran_owned": "veteranowned", "black_owned": "blackowned", "latinx_hispanic_owned": "latinxhispanicowned",
    "asian_owned": "asianowned", "disability_owned": "disabledowned", "indigenous_owned": "indigenousowned",
    "native_american_owned": "nativeamericanowned", "pacific_islander_owned": "pacificislanderowned",
}
SPECIALIZATIONS = {
    "diversity_inclusion": "field_diversity_inclusion",
    "multicultural": "field_multicultural",
    "accessibility": "field_accessibility",
}

# our param -> the query key the site's filter controls send
LIST_FILTER_KEYS = {
    "min_reviews": "reviews",
    "budget": "client_budget",
    "hourly_rate": "hourly_rate",
    "company_size": "agency_size",
    "industries": "industries",
    "services": "related_services",
    "client_type": "client_type",
    "focus_areas": "focus_areas",
    "diversity": "flags",
    "specializations": "specializations",
    "verified": "verification",
    "clutch_guarantee": "clutch_guarantee",
}
LIST_PARAM_OF_KEY = {key: param for param, key in LIST_FILTER_KEYS.items()}
LIST_PARAM_OF_KEY["geona_id"] = "location"

# site token -> the value a caller types, for the filters whose values we rename
PUBLIC_VALUES = {
    "agency_size": {token: name for name, token in COMPANY_SIZES.items() if name != "10000"},
    "hourly_rate": {token: name for name, token in HOURLY_RATES.items() if name != "300"},
    "client_type": {token: name for name, token in CLIENT_TYPES.items()},
    "flags": {token: name for name, token in DIVERSITY.items()},
    "specializations": {token: name for name, token in SPECIALIZATIONS.items()},
}


def public_value(key, token):
    """The value a caller types for a site token of filter `key` (the token
    itself where we do not rename)."""
    return PUBLIC_VALUES.get(key, {}).get(token, token)


# ---- the reviews' filters --------------------------------------------------------------

REVIEW_SORTS = {
    "relevance": None,
    "newest": "date_desc",
    "highest_rated": "rating_desc",
    "lowest_rated": "rating_asc",
}
PROJECT_SIZES = {
    "under_10000": "less_10000",
    "10000_49999": "10000",
    "50000_199999": "50000",
    "200000_999999": "1000000",
    "1000000_9999999": "10000000",
    "10000000_plus": "more_10000000",
    "confidential": "confidential",
}
PROJECT_SIZE_OF_TOKEN = {token: name for name, token in PROJECT_SIZES.items()}


# ---- sitemaps --------------------------------------------------------------------------

SITEMAP_INDEX = SITE + "/sitemap.xml"
# our type -> the word in the site's sitemap file names (sitemap-<word>[-<n>].xml)
SITEMAP_TYPES = {
    "companies": "profile",
    "directories": "directory",
    "articles": "articles",
    "resources": "resources",
    "pricing": "pricing",
    "service_guides": "service-guides",
    "press_releases": "press-releases",
    "pages": "standalone",
    "blocks": "block",
}
SITEMAP_TYPE_OF_WORD = {word: name for name, word in SITEMAP_TYPES.items()}


def sitemap_type(link):
    """The type of a sitemap file link (".../sitemap-profile-3.xml" ->
    "companies"); None for a file name we do not know."""
    match = re.search(r"/sitemap-([a-z-]+?)(?:-\d+)?\.xml", link or "")
    return SITEMAP_TYPE_OF_WORD.get(match.group(1)) if match else None


def encoded_path(path):
    return quote(path, safe="/-_.~")
