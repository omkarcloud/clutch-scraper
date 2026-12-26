# 🚀 Clutch Scraper

Clutch Scraper is a **free and open-source** scraper that gets you **unlimited** detailed Clutch data for free.

## ✨ What Can I Get?

- 🏢 **Full profiles of 350K+ companies** — website, phone, every office, headcount, hourly rate, services, clients, verification & credit risk
- ⭐ **All client reviews, 454 on WebFX alone** — ratings, project cost & dates, the reviewer's role and the full interview
- 🗂️ **2,000+ service categories in 157 countries** — any directory, filtered by place, budget, hourly rate, team size, industry and more
- 🏆 **65K+ ranked directory pages** — Clutch Rank, review and rating sorts, plus each category's top 30 with ability-to-deliver scores

## 🏢 Example: A Full Clutch Company

```json
{
  "id": 33049,
  "name": "WebFX",
  "link": "https://clutch.co/profile/webfx",
  "tagline": "Digital Marketing That Drives Revenue® 🤝",
  "founded_year": 1996,
  "rating": 4.9,
  "review_count": 454,
  "ratings": { "quality": 4.9, "schedule": 4.9, "cost": 4.6, "willing_to_refer": 4.9 },
  "verification": { "status": "Premier Verified", "verified_review_count": 433, "credit_report": { "risk": "Low Risk", "source": "Creditsafe" } },
  "pricing": { "currency": "USD", "min_project_size": 1000, "cost_rating": 4.6 },
  "employees": { "min": 250, "max": 999 },
  "services": [
    { "name": "Search Engine Optimization", "percent": 60, "is_clutch_certified": true },
    { "name": "AI Consulting", "percent": 10, "is_clutch_certified": false }
  ],
  "clients": [{ "name": "Enterprise (>$1B)", "percent": 25 }],
  "headquarters": { "street_address": "1705 N Front St", "city": "Harrisburg", "region": "PA", "postal_code": "17102" },
  "website": "https://www.webfx.com",
  "phone": "888-601-5359",
  "social": { "linkedin": "https://www.linkedin.com/company/webfxinc/", "twitter": "https://twitter.com/webfx" },
  "reviews": [
    { "title": "SEO, PPC, Advertising & Web Support for Assistive Tech Co", "rating": 5.0, "quote": "They made it a priority to understand our unique business." }
  ]
}
```

*Trimmed for readability.*

## 🚀 Unlimited Free Clutch Data — Get It in 60 Seconds

1️⃣ Clone and install:
```bash
git clone https://github.com/omkarcloud/clutch-scraper
cd clutch-scraper
python -m pip install -r requirements.txt
```

2️⃣ Start the API:
```bash
python run.py
```

Clutch sits behind Cloudflare, but these requests get through over plain HTTP — no browser, no cookies. No proxy needed: your own connection works. Set `CLUTCH_PROXY=http://user:pass@host:port` only if your connection gets blocked.

3️⃣ Get your first data:
```bash
curl "http://localhost:8000/companies/details?company=webfx"
```

```json
{
  "id": 33049,
  "name": "WebFX",
  "slug": "webfx",
  "link": "https://clutch.co/profile/webfx",
  "tagline": "Digital Marketing That Drives Revenue® 🤝",
  "is_claimed": true,
  "founded_year": 1996,
  "rating": 4.9,
  "review_count": 454,
  "ratings": { "quality": 4.9, "schedule": 4.9, "cost": 4.6, "willing_to_refer": 4.9 },
  "verification": { "status": "Premier Verified", "verified_review_count": 433 },
  "pricing": { "currency": "USD", "min_project_size": 1000, "cost_rating": 4.6 },
  "employees": { "min": 250, "max": 999 },
  "languages": ["English"],
  "services": [
    { "name": "Search Engine Optimization", "percent": 60, "is_clutch_certified": true }
  ],
  "headquarters": { "street_address": "1705 N Front St", "city": "Harrisburg", "region": "PA", "country": "United States" },
  "website": "https://www.webfx.com",
  "phone": "888-601-5359"
}
```

All 12 endpoints are now live at `http://localhost:8000`.

## 📚 Endpoints

12 endpoints cover everything you need.

| Endpoint | Path | Returns |
|---|---|---|
| Company Details | `/companies/details` | The whole company profile in a single call (website contacts: hosted API only) |
| Category Companies | `/companies/list` | Any category's companies, 13 filters, 50 per page (website contacts: hosted API only) |
| Search Companies | `/companies/search` | Companies by name or keyword, 20 per page |
| Category Leaders | `/companies/leaders` | A category's top 30 with scores (website contacts: hosted API only) |
| Company Reviews | `/companies/reviews` | Every client review with ratings and the full interview |
| Company Portfolio | `/companies/portfolio` | Key clients, awards, recognitions and every project in full |
| Category Filters | `/companies/filters` | Every filter value of a category with its company count |
| Categories / Search Categories | `/categories/list`, `/categories/search` | Every main category, or directory pages for any keyword |
| Location Suggestions | `/locations/autocomplete` | Place ids with their company counts |
| Sitemap Companies / Links | `/sitemap/companies`, `/sitemap/links` | Every company link and every page link Clutch publishes |

## 🔍 Exploring Parameters

The same API is hosted on Omkar Cloud, and its playground is the easiest place to try parameters and see raw responses. Once a request looks right, run it locally for **unlimited free** data.

1. [Try the endpoints in the playground](https://www.omkar.cloud/tools/clutch-scraper/playground?utm_source=github&utm_medium=readme&utm_campaign=clutch-scraper&utm_content=exploring-parameters). Every parameter is pre-filled, so you see real data in one click. No sign-up needed.
2. [Sign up free](https://www.omkar.cloud/auth/sign-up?redirect=/tools/clutch-scraper/playground&utm_source=github&utm_medium=readme&utm_campaign=clutch-scraper&utm_content=exploring-parameters-sign-up) for 1,000 calls every month, no credit card.
3. Open the **Code** tab, copy the code, replace `https://clutch-scraper.omkar.cloud` with `http://localhost:8000` and drop the `API-Key` header. It now runs against your local API.

```python
import requests

# copied from the playground, host swapped for the local API
response = requests.get(
    "http://localhost:8000/companies/details",
    params={"company": "webfx"},
)
print(response.json())
```

## 💬 Have Questions? We Have Answers.

You're a developer — we know how hard completing a project can be. So we offer full support: just message us and we'll reply ✅ with a solution within 1 working day.

[![Message Us on WhatsApp about Clutch Scraper](https://raw.githubusercontent.com/omkarcloud/assets/master/images/whatsapp-us.png)](https://www.omkar.cloud/l/clutch-scraper-github-whatsapp)

[![Ask Us by Email about Clutch Scraper](https://raw.githubusercontent.com/omkarcloud/assets/master/images/ask-on-email.png)](mailto:happy.to.help@omkar.cloud?subject=Help%20with%20Clutch%20Scraper%20API&body=I%20need%20help%20using%20the%20Clutch%20Scraper%20API.)

## ⚡ Popular Scrapers by Omkar Cloud

- [**Google Maps Scraper (3,100+ GitHub Stars)**](https://github.com/omkarcloud/google-maps-scraper) — type "dentists in New York", get every business as a ready-to-call lead list: phones, emails, websites & reviews. Up to 100K free leads/month.
- [**G2 Scraper**](https://www.omkar.cloud/tools/g2-scraper) — G2 product details, ratings & AI-found contacts
- [**Website Email Contact Scraper**](https://www.omkar.cloud/tools/website-email-contact-scraper) — emails, phones & socials from any website
- [**AliExpress Scraper**](https://www.omkar.cloud/tools/aliexpress-scraper-api) — live product details, SKU variants, stock & shipping
- [**Booking Scraper**](https://www.omkar.cloud/tools/booking-scraper) — Booking.com hotels: prices, ratings, rooms & amenities
- [**Etsy Scraper**](https://www.omkar.cloud/tools/etsy-scraper) — Etsy products: prices, discounts, shops & variations

## ⭐ Love It? [Star It ⭐!](https://github.com/omkarcloud/clutch-scraper)

Star the repo ⭐ and become my star hero!

It's just 1 click, but it means the world to me.

[![Star us on GitHub](https://raw.githubusercontent.com/omkarcloud/google-maps-scraper/master/screenshots/star-us.png)](https://github.com/omkarcloud/clutch-scraper)
