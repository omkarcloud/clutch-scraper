"""Clutch transport: plain curl_cffi with Safari TLS on clutch.co's own
server-rendered pages and the calls its page scripts make. No browser, no
login, no cookie and no token (the page's nonce is not checked). One session
per request thread on the exit config.CLUTCH_EXIT names (the server's own
IP in production); a retryable failure drops the session, so the retry rides
a fresh connection / exit.

The site sits behind Cloudflare's bot management. It answers Safari's TLS
handshake from every address tried, and answers Chrome's with a managed
challenge on a share of datacenter addresses (pod probe 2026-11-21:
safari17_0 6 of 6 sessions clean on the pod's own IP, chrome refused the
first request of 3 sessions in 7), so the sessions impersonate safari17_0.

Every answer is HTML, or JSON that wraps HTML (all seen 2026-11-21; the
site's edge caches each for an hour, the filter values for three):

  /<directory path>?<filters>&page=N       a directory page: 50 companies,
        the count of companies, the filters the page applied
        (window.filterGetQuery) and the Leaders Matrix. `page` is sent from 2
        up: page=1 answers page 2 (the site's own links carry no page=1).
        An unknown path answers 404; a page past the last answers HTTP 200
        with the site's 404 body.
  /directory/facets/data?path=/<path>      JSON: every filter of a directory
        with its values and counts. An unknown path answers HTTP 500 with an
        empty body.
  /directory/locations?q=<text>[&pageId&parentPageId]
        JSON: places matching a text, with the count of companies (of that
        directory when its page ids are sent). No match answers `null`.
  /profile/<slug>                          a company profile. Unknown: 404.
  /profile/<slug>/review/facets?page=N&sort_by&verified&project_cost&industry&location&service_provided
        JSON {Providers: the reviews as HTML, FacetsContainer: the review
        filters with counts, Filters: what was applied}. 10 a page; a page
        past the last has no reviews. An unknown company answers HTTP 503
        with "rpc error: code = NotFound".
  /profile/<slug>/portfolio                the portfolio block: key clients,
        awards and the first projects. Unknown company: 404.
  /profile/<slug>/portfolio/list?offset&size   more projects as HTML; an
        offset past the last answers an empty body.
  /profile/<slug>/portfolio/<id>/item      one project in full. Unknown: 404.
  /search/results?v=profiles|companies&limit&offset&q
        HTML rows of the site search: company profiles (4 a call at most) or
        directory pages (200 a call tested). The answer ends with an offset
        marker, 0 when there is nothing after it.
  /sitemap                                 the page listing every directory.
  /sitemap.xml, /sitemap-<type>[-<n>].xml  the XML sitemaps.

Failure taxonomy (scraper_errors, mapped to HTTP by route_glue):
  ClutchUpstreamError  transport failure / 5xx / unexpected body   retryable
  ClutchBlocked        403 / 429 / a Cloudflare challenge          retryable
  ClutchBadRequest     the site ignored a value we sent            never retried
  ClutchNotFound       unknown company / directory / project       never retried
"""
import threading
from concurrent.futures import ThreadPoolExecutor

import config
import egress
import fastjson
from clutch.refs import SITE, encoded_path
from scraper_errors import BadRequest, Blocked, NotFound, UpstreamError
from scraper_utils import fanout, retry, sessions
from scraper_utils.pages import is_challenged

IMPERSONATE = "safari17_0"     # the profile the pod probe chose (module docstring)
PAGE_TIMEOUT = 40              # a directory page is ~3 MB of HTML
CALL_TIMEOUT = 25
FANOUT_WORKERS = 8             # parallel upstream calls of one request (search chunks, portfolio projects)

# A page, as the browser asks for it (samples/pages/*.request.json of the
# research, 2026-11-21). The session sets user-agent, the client hints,
# accept-language, accept-encoding and the cookies by itself.
PAGE_HEADERS = {
    "accept": ("text/html,application/xhtml+xml,application/xml;q=0.9,image/jxl,image/avif,image/webp,image/apng,"
               "*/*;q=0.8,application/signed-exchange;v=b3;q=0.7"),
    "priority": "u=0, i",
    "sec-fetch-dest": "document",
    "sec-fetch-mode": "navigate",
    "sec-fetch-site": "none",
    "sec-fetch-user": "?1",
    "upgrade-insecure-requests": "1",
}

# A call the page's own scripts make with fetch() (facets2.js, reviews.js,
# portfolio.js, search.js): same-origin, with the page it is made from as
# the referer.
SCRIPT_HEADERS = {
    "accept": "*/*",
    "content-type": "application/json",
    "sec-fetch-dest": "empty",
    "sec-fetch-mode": "cors",
    "sec-fetch-site": "same-origin",
}


class ClutchUpstreamError(UpstreamError):
    """Transport failure, 5xx or an unexpected body — retryable."""


class ClutchBlocked(ClutchUpstreamError, Blocked):
    """403 / 429 or a Cloudflare challenge page — retryable."""


class ClutchBadRequest(BadRequest):
    """The site ignored a value we sent — never retried."""


class ClutchNotFound(NotFound):
    """No such company, directory or project — never retried."""


# ---- sessions ------------------------------------------------------------------------

# One curl session per request thread (a curl handle must not be shared
# across threads). The calls are stateless: no cookie or token is carried.
_local = threading.local()

_pool_lock = threading.Lock()
_fanout_pool = None


def _session():
    return sessions.thread_session(
        _local, lambda: egress.exit_session(config.CLUTCH_EXIT, impersonate=IMPERSONATE))


def _drop_session():
    """Close the thread's session so the retry rides a fresh connection / exit."""
    sessions.drop(_local)


def _retrying(fn):
    """fn() under the shared retry policy: only ClutchUpstreamError (Blocked
    included) is retried; NotFound and BadRequest surface at once."""
    return retry.run(fn, config, ClutchUpstreamError, lambda e: _drop_session())


def _pool():
    """The long-lived pool that runs the parallel calls of one request; its
    threads keep their own sessions."""
    global _fanout_pool
    with _pool_lock:
        if _fanout_pool is None:
            _fanout_pool = ThreadPoolExecutor(max_workers=FANOUT_WORKERS, thread_name_prefix="clutch")
        return _fanout_pool


def run_parallel(fns):
    """Zero-argument callables side by side; results align with `fns`."""
    return fanout.on_pool(_pool(), fns)


# ---- one request ---------------------------------------------------------------------

def _script_headers(referer_path):
    # percent-encoded, as a browser sends it: a header with a raw "ã" (/br/hr/são-paulo) fails inside curl
    return {**SCRIPT_HEADERS, "referer": SITE + encoded_path(referer_path)}


def _get(url, label, headers, params=None, timeout=CALL_TIMEOUT):
    """One GET -> the response. A challenge page and 403 / 429 raise
    ClutchBlocked; a transport failure raises ClutchUpstreamError. Every
    other status goes back to the caller, which knows what it means there."""
    try:
        resp = _session().get(url, params=params, headers=headers, timeout=timeout)
    except Exception as e:
        raise ClutchUpstreamError(f"request failed for {label}: {type(e).__name__}: {e}")
    if is_challenged(resp.status_code, resp.headers, resp.text[:4000]):
        raise ClutchBlocked(f"challenge page for {label}")
    if resp.status_code in (401, 403, 429):
        raise ClutchBlocked(f"HTTP {resp.status_code} for {label}")
    return resp


def _body(resp, label, what):
    """The text of a 200; 404 -> ClutchNotFound; anything else -> upstream."""
    if resp.status_code == 404:
        raise ClutchNotFound(f"{what} not found")
    if resp.status_code != 200:
        raise ClutchUpstreamError(f"HTTP {resp.status_code} for {label}")
    return resp.text


def _json(text, label):
    try:
        return fastjson.loads(text)
    except Exception:
        raise ClutchUpstreamError(f"non-JSON answer for {label}: {text[:120]!r}")


# ---- directories ---------------------------------------------------------------------

def fetch_directory(path, params=(), page=1):
    """A directory page's HTML. `params` are the site's own filter keys as
    (key, value) pairs; `page` is 1-based (sent from 2 up). An unknown path
    raises ClutchNotFound."""
    query = list(params)
    if page > 1:
        query.append(("page", page))
    label = f"directory {path} page {page}"

    def once():
        resp = _get(f"{SITE}/{encoded_path(path)}", label, PAGE_HEADERS, params=query or None, timeout=PAGE_TIMEOUT)
        return _body(resp, label, f"directory {path!r}")
    return _retrying(once)


def directory_exists(path):
    """True when the directory's own page answers, False when it is a 404."""
    try:
        fetch_directory(path)
    except ClutchNotFound:
        return False
    return True


def fetch_filters(path):
    """Every filter of a directory with its values and counts -> the site's
    JSON object. The call answers HTTP 500 with an empty body for a path it
    does not know: the directory's own page then says whether the path
    exists (ClutchNotFound) or the call failed (ClutchUpstreamError)."""
    label = f"filters of {path}"

    def once():
        resp = _get(f"{SITE}/directory/facets/data", label, _script_headers("/" + path),
                    params={"path": "/" + path})
        if resp.status_code == 500 and not resp.text.strip():
            return None
        payload = _json(_body(resp, label, f"directory {path!r}"), label)
        if not isinstance(payload, dict):
            raise ClutchUpstreamError(f"unexpected payload for {label}: {resp.text[:120]!r}")
        return payload
    payload = _retrying(once)
    if payload is None:
        if directory_exists(path):
            raise ClutchUpstreamError(f"HTTP 500 for {label}")
        raise ClutchNotFound(f"directory {path!r} not found")
    return payload


def fetch_locations(query, page_id=None, parent_page_id=None, referer_path="/"):
    """Places matching a text -> the site's list of rows ([] for no match).
    With a directory's page ids the counts are that directory's."""
    params = {"q": query}
    if page_id:
        params.update({"pageId": page_id, "parentPageId": parent_page_id or page_id})
    label = f"locations {query!r}"

    def once():
        resp = _get(f"{SITE}/directory/locations", label, _script_headers(referer_path), params=params)
        payload = _json(_body(resp, label, "locations"), label)
        if payload is None:
            return []
        if not isinstance(payload, list):
            raise ClutchUpstreamError(f"unexpected payload for {label}: {resp.text[:120]!r}")
        return payload
    return _retrying(once)


def fetch_categories_page():
    """The site's page that lists every directory."""
    def once():
        return _body(_get(f"{SITE}/sitemap", "directories page", PAGE_HEADERS), "directories page", "the directories page")
    return _retrying(once)


# ---- companies -----------------------------------------------------------------------

def fetch_profile(slug):
    """A company profile's HTML. Unknown slug -> ClutchNotFound."""
    label = f"profile {slug}"

    def once():
        resp = _get(f"{SITE}/profile/{encoded_path(slug)}", label, PAGE_HEADERS, timeout=PAGE_TIMEOUT)
        return _body(resp, label, f"company {slug!r}")
    return _retrying(once)


def fetch_reviews(slug, params=(), page=1):
    """One page of a company's reviews -> the site's JSON object. `params`
    are the site's own filter keys as (key, value) pairs. Unknown company ->
    ClutchNotFound (the site says it with HTTP 503 and an rpc NotFound text)."""
    query = list(params)
    if page > 1:
        query.append(("page", page))
    label = f"reviews of {slug} page {page}"

    def once():
        resp = _get(f"{SITE}/profile/{encoded_path(slug)}/review/facets", label,
                    _script_headers(f"/profile/{slug}"), params=query or None)
        if resp.status_code in (404, 503) and "notfound" in resp.text[:300].lower().replace(" ", ""):
            raise ClutchNotFound(f"company {slug!r} not found")
        payload = _json(_body(resp, label, f"company {slug!r}"), label)
        if not isinstance(payload, dict) or "Providers" not in payload:
            raise ClutchUpstreamError(f"unexpected payload for {label}: {resp.text[:120]!r}")
        return payload
    return _retrying(once)


def fetch_portfolio(slug):
    """The profile's portfolio block (key clients, awards, the first
    projects) as HTML. Unknown company -> ClutchNotFound."""
    label = f"portfolio of {slug}"

    def once():
        resp = _get(f"{SITE}/profile/{encoded_path(slug)}/portfolio", label, _script_headers(f"/profile/{slug}"))
        return _body(resp, label, f"company {slug!r}")
    return _retrying(once)


def fetch_portfolio_list(slug, offset, size):
    """Projects from `offset` on as HTML ("" past the last one)."""
    label = f"portfolio list of {slug} from {offset}"

    def once():
        resp = _get(f"{SITE}/profile/{encoded_path(slug)}/portfolio/list", label,
                    _script_headers(f"/profile/{slug}"), params={"offset": offset, "size": size})
        return _body(resp, label, f"company {slug!r}")
    return _retrying(once)


def fetch_portfolio_item(slug, item_id):
    """One project in full, as HTML. Unknown project -> ClutchNotFound."""
    label = f"portfolio item {item_id} of {slug}"

    def once():
        resp = _get(f"{SITE}/profile/{encoded_path(slug)}/portfolio/{item_id}/item", label,
                    _script_headers(f"/profile/{slug}"))
        return _body(resp, label, f"portfolio item {item_id}")
    return _retrying(once)


# ---- search --------------------------------------------------------------------------

def fetch_search(kind, query, limit, offset):
    """Rows of the site search as HTML: kind "profiles" (company profiles, 4
    a call at most) or "companies" (directory pages)."""
    label = f"search {kind} {query!r} from {offset}"
    headers = {**_script_headers("/search"), "content-type": "text/html"}

    def once():
        resp = _get(f"{SITE}/search/results", label, headers,
                    params={"v": kind, "limit": limit, "offset": offset, "q": query})
        return _body(resp, label, "search")
    return _retrying(once)


# ---- sitemaps ------------------------------------------------------------------------

def fetch_sitemap(url):
    """An XML sitemap's text. A file the site does not have -> ClutchNotFound."""
    label = f"sitemap {url.rsplit('/', 1)[-1]}"

    def once():
        resp = _get(url, label, PAGE_HEADERS, timeout=PAGE_TIMEOUT)
        text = _body(resp, label, label)
        if "<loc>" not in text:
            raise ClutchUpstreamError(f"unexpected body for {label}: {text[:120]!r}")
        return text
    return _retrying(once)
