"""Spare part search on Indian seller sites through the Tavily web search API. No invented prices:
if search is not configured or fails, the case says so and shows only the part name."""
import re
import time

import httpx

from .config import settings

SHOPS = ["indiamart.com", "moglix.com", "industrybuying.com", "amazon.in", "flipkart.com", "tradeindia.com"]
_cache = {}
PRICE = re.compile(r"(?:₹|Rs\.?|INR)\s?([0-9][0-9,]{2,8})(?:\.\d+)?", re.I)


def _price(text):
    vals = [int(m.replace(",", "")) for m in PRICE.findall(text or "")]
    vals = [v for v in vals if 100 <= v <= 500000]
    return min(vals) if vals else None


def search(part):
    if not part:
        return {"source": "none", "quotes": [], "note": "No spare part is needed for this repair."}
    if not settings.tavily_api_key:
        return {"source": "not searched", "quotes": [],
                "note": "Online part search is not set up. Add TAVILY_API_KEY to the backend environment to compare sellers."}
    key = part["query"]
    if key in _cache and time.time() - _cache[key][0] < 3600:
        return _cache[key][1]
    try:
        resp = httpx.post("https://api.tavily.com/search", timeout=20, json={
            "api_key": settings.tavily_api_key, "query": f"{key} price India", "max_results": 8,
            "include_domains": SHOPS, "search_depth": "basic"})
        resp.raise_for_status()
    except Exception as e:  # noqa: BLE001
        return {"source": "search failed", "quotes": [],
                "note": f"Online part search failed ({str(e)[:120]}). It runs again on the next case."}
    quotes = []
    for item in resp.json().get("results", []):
        url = item.get("url", "")
        seller = next((s for s in SHOPS if s in url), url.split("/")[2] if "//" in url else "web")
        quotes.append({"seller": seller, "title": (item.get("title") or "")[:110], "url": url,
                       "price_inr": _price((item.get("title") or "") + " " + (item.get("content") or ""))})
    quotes.sort(key=lambda q: (q["price_inr"] is None, q["price_inr"] or 0))
    result = {"source": "internet search", "quotes": quotes[:5],
              "note": "Prices are as listed by the sellers. Confirm stock and delivery before buying."
              if quotes else "No seller listing was found for this part."}
    _cache[key] = (time.time(), result)
    return result
