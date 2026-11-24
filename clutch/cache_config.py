"""Cache TTL per /clutch/* endpoint (cache.py, keyed on the validated
params). clutch.co's own edge caches every page and call for an hour and the
filter values for three (cache-control seen 2026-11-21), so nothing here is
fresher than that; a profile or a ranking moves when a review is published
or a sponsorship changes, which is days, not minutes.

Several endpoints slice one upstream answer: companies/list and
companies/leaders read one parsed directory page (DIRECTORY_CACHE), and the
sitemap endpoints read one parsed sitemap file per page (SITEMAP_CACHE).
"""
from datetime import timedelta

# One row per directory page (path + filters + page): its 50 companies and its Leaders Matrix.
DIRECTORY_CACHE = timedelta(hours=6)
# A directory's filter values and counts: the site itself keeps them three hours.
FILTERS_CACHE = timedelta(hours=12)
# One row per company profile; a new review or an edit shows within the day.
PROFILE_CACHE = timedelta(hours=12)
# One row per page of a company's reviews; reviews arrive a few a week at most.
REVIEWS_CACHE = timedelta(hours=6)
# A portfolio costs one upstream call per project, and companies edit it rarely.
PORTFOLIO_CACHE = timedelta(hours=24)
# Site search results follow new profiles and renamed companies.
SEARCH_CACHE = timedelta(hours=12)
# The list of directories and the place names change with the site's own releases.
CATEGORIES_CACHE = timedelta(hours=24)
LOCATIONS_CACHE = timedelta(hours=24)
# The site regenerates its sitemaps about daily (lastmod stamps, 2026-11-21).
SITEMAP_CACHE = timedelta(hours=24)
