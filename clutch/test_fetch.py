"""Offline tests for the Clutch transport: what each upstream status and
body becomes. The session is replaced; no network.

    python -m pytest clutch/test_fetch.py -q
"""
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from clutch import fetch as F  # noqa: E402

FX = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures")


def fixture(name):
    with open(os.path.join(FX, name), encoding="utf-8") as f:
        return f.read()


class Response:
    def __init__(self, status=200, text="", headers=None):
        self.status_code, self.text, self.headers = status, text, headers or {}


class Session:
    """Answers the queued responses in order and records the requests."""

    def __init__(self, *responses):
        self.responses, self.requests = list(responses), []

    def get(self, url, params=None, headers=None, timeout=None):
        self.requests.append({"url": url, "params": params, "headers": headers})
        answer = self.responses.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer

    def close(self):
        pass


@pytest.fixture
def site(monkeypatch):
    def install(*responses):
        session = Session(*responses)
        monkeypatch.setattr(F, "_session", lambda: session)
        return session
    monkeypatch.setattr(F, "_drop_session", lambda: None)
    monkeypatch.setattr(F.config, "MAX_RETRIES", 2)
    monkeypatch.setattr(F.config, "RETRY_BACKOFF", 0)
    return install


def test_page_and_script_headers_leave_the_session_its_own():
    for headers in (F.PAGE_HEADERS, F.SCRIPT_HEADERS):
        assert not {"user-agent", "accept-language", "accept-encoding", "cookie"} & {k.lower() for k in headers}
        assert not any(k.lower().startswith("sec-ch-ua") for k in headers)
    assert F.PAGE_HEADERS["sec-fetch-mode"] == "navigate" and F.SCRIPT_HEADERS["sec-fetch-site"] == "same-origin"
    assert F.IMPERSONATE == "safari17_0"


def test_directory_sends_page_from_two_up(site):
    session = site(Response(200, "<html>one</html>"), Response(200, "<html>two</html>"))
    assert F.fetch_directory("agencies/digital-marketing", [("reviews", "5")]) == "<html>one</html>"
    assert session.requests[0]["url"] == "https://clutch.co/agencies/digital-marketing"
    assert session.requests[0]["params"] == [("reviews", "5")]
    F.fetch_directory("agencies/digital-marketing", [], 3)
    assert session.requests[1]["params"] == [("page", 3)]
    assert session.requests[1]["headers"] == F.PAGE_HEADERS


def test_unknown_directory_and_company_are_not_found(site):
    site(Response(404, fixture("directory_not_found.html")))
    with pytest.raises(F.ClutchNotFound):
        F.fetch_directory("nonsense-xyz")
    site(Response(404, fixture("profile_not_found.html")))
    with pytest.raises(F.ClutchNotFound):
        F.fetch_profile("nope")


def test_challenge_page_is_blocked_and_retried(site):
    challenge = Response(403, fixture("blocked.html"), {"cf-mitigated": "challenge"})
    session = site(challenge, Response(200, "<html>ok</html>"))
    assert F.fetch_profile("smartsites") == "<html>ok</html>" and len(session.requests) == 2
    session = site(challenge, challenge)
    with pytest.raises(F.ClutchBlocked):
        F.fetch_profile("smartsites")
    assert len(session.requests) == 2
    site(Response(200, fixture("blocked.html"), {"cf-mitigated": "challenge"}), Response(429, ""))
    with pytest.raises(F.ClutchBlocked):
        F.fetch_profile("smartsites")


def test_transport_failure_and_5xx_are_upstream_errors(site):
    site(ConnectionError("reset"), Response(502, "bad gateway"))
    with pytest.raises(F.ClutchUpstreamError) as caught:
        F.fetch_profile("smartsites")
    assert not isinstance(caught.value, F.ClutchBlocked)


def test_reviews_of_an_unknown_company(site):
    """The site says it with HTTP 503 and an rpc NotFound text: a 404 here, not retried."""
    session = site(Response(503, fixture("reviews_not_found.txt")))
    with pytest.raises(F.ClutchNotFound):
        F.fetch_reviews("zzq-no-such-company")
    assert len(session.requests) == 1
    site(Response(503, "upstream connect error"), Response(503, "upstream connect error"))
    with pytest.raises(F.ClutchUpstreamError):
        F.fetch_reviews("smartsites")


def test_reviews_request_and_payload(site):
    session = site(Response(200, fixture("reviews_none.json")), Response(200, "<html>not json</html>"), Response(200, "[]"))
    payload = F.fetch_reviews("lear-marketing", [("sort_by", "date_desc")], 2)
    assert "Providers" in payload
    request = session.requests[0]
    assert request["url"] == "https://clutch.co/profile/lear-marketing/review/facets"
    assert request["params"] == [("sort_by", "date_desc"), ("page", 2)]
    assert request["headers"]["referer"] == "https://clutch.co/profile/lear-marketing"
    with pytest.raises(F.ClutchUpstreamError):
        F.fetch_reviews("lear-marketing")


def test_filters_of_an_unknown_directory(site):
    """HTTP 500 with an empty body: the directory's own page says whether the path exists."""
    site(Response(500, ""), Response(404, fixture("directory_not_found.html")))
    with pytest.raises(F.ClutchNotFound):
        F.fetch_filters("nonsense-xyz")
    site(Response(500, ""), Response(200, "<html>a directory</html>"))
    with pytest.raises(F.ClutchUpstreamError):
        F.fetch_filters("agencies/digital-marketing")
    session = site(Response(200, fixture("filters_digital_marketing.json")))
    assert "industries" in F.fetch_filters("agencies/digital-marketing")
    assert session.requests[0]["params"] == {"path": "/agencies/digital-marketing"}


def test_referer_of_a_directory_with_an_accent_is_percent_encoded(site):
    """curl refuses a header with a raw "ã": the referer goes out as a browser writes it."""
    session = site(Response(200, fixture("filters_digital_marketing.json")), Response(200, fixture("locations_none.txt")))
    F.fetch_filters("br/hr/são-paulo")
    assert session.requests[0]["headers"]["referer"] == "https://clutch.co/br/hr/s%C3%A3o-paulo"
    assert session.requests[0]["params"] == {"path": "/br/hr/são-paulo"}
    F.fetch_locations("sao", referer_path="/br/hr/são-paulo")
    assert session.requests[1]["headers"]["referer"] == "https://clutch.co/br/hr/s%C3%A3o-paulo"


def test_locations_null_is_no_match(site):
    session = site(Response(200, fixture("locations_none.txt")), Response(200, fixture("locations_new_yo.json")))
    assert F.fetch_locations("zzqxjwv") == []
    rows = F.fetch_locations("new yo", "1052000000000", "1052000000000", "/agencies/digital-marketing")
    assert len(rows) == 4
    assert session.requests[1]["params"] == {"q": "new yo", "pageId": "1052000000000", "parentPageId": "1052000000000"}


def test_search_and_portfolio_requests(site):
    session = site(Response(200, fixture("search_companies_end.html")), Response(200, ""), Response(404, "x"))
    F.fetch_search("profiles", "shopify", 4, 8)
    assert session.requests[0]["params"] == {"v": "profiles", "limit": 4, "offset": 8, "q": "shopify"}
    assert session.requests[0]["headers"]["content-type"] == "text/html"
    assert F.fetch_portfolio_list("lear-marketing", 0, 50) == ""
    with pytest.raises(F.ClutchNotFound):
        F.fetch_portfolio_item("smartsites", 999999999)


def test_sitemap_must_hold_links(site):
    site(Response(200, fixture("sitemap_index.xml")), Response(404, ""), Response(200, "<html></html>"), Response(200, "<html></html>"))
    assert "<loc>" in F.fetch_sitemap("https://clutch.co/sitemap.xml")
    with pytest.raises(F.ClutchNotFound):
        F.fetch_sitemap("https://clutch.co/sitemap-profile-48.xml")
    with pytest.raises(F.ClutchUpstreamError):
        F.fetch_sitemap("https://clutch.co/sitemap.xml")
