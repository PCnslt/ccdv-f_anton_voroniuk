import os
from typing import Optional, Dict, Any
import requests
from dotenv import load_dotenv

load_dotenv()


class CustomSearchClient:
    """Wrapper for Google Custom Search JSON API (v1)."""

    BASE_URL = "https://customsearch.googleapis.com/customsearch/v1"
    SITERESTRICT_URL = "https://googleapis.com"

    def __init__(self, api_key: Optional[str] = None, cx: Optional[str] = None):
        self.api_key = api_key or os.getenv("GOOGLE_API_KEY")
        self.cx = cx or os.getenv("GOOGLE_CSE_CX")
        if not self.api_key or not self.cx:
            raise ValueError("Missing GOOGLE_API_KEY or GOOGLE_CSE_CX in environment.")

    def list(
        self,
        query: str,
        use_siterestrict: bool = False,
        search_type: Optional[str] = None,
        date_restrict: Optional[str] = None,
        site_search: Optional[str] = None,
        site_search_filter: Optional[str] = None,
        start: int = 1,
        num: int = 10,
        img_size: Optional[str] = None,
        img_type: Optional[str] = None,
        safe: str = "off",
        **extra_params: Any,
    ) -> Dict[str, Any]:
        """
        Core 'cse.list' / 'cse.siterestrict.list' method.
        Supports all OpenSearch / Custom Search parameters.
        """
        url = self.SITERESTRICT_URL if use_siterestrict else self.BASE_URL
        params: Dict[str, Any] = {
            "key": self.api_key,
            "cx": self.cx,
            "q": query,
            "start": start,
            "num": num,
            "safe": safe,
            **extra_params,
        }

        if search_type:
            params["searchType"] = search_type
        if date_restrict:
            params["dateRestrict"] = date_restrict
        if site_search:
            params["siteSearch"] = site_search
        if site_search_filter:
            params["siteSearchFilter"] = site_search_filter
        if img_size:
            params["imgSize"] = img_size
        if img_type:
            params["imgType"] = img_type

        response = requests.get(url, params=params, timeout=15)
        response.raise_for_status()
        return response.json()

    def search_web(self, query: str, start: int = 1, num: int = 10) -> Dict[str, Any]:
        """Standard web search with pagination."""
        return self.list(query=query, start=start, num=num)

    def search_images(
        self,
        query: str,
        img_size: Optional[str] = None,
        img_type: Optional[str] = None,
        start: int = 1,
    ) -> Dict[str, Any]:
        """Image search (e.g., img_size='large', img_type='photo')."""
        return self.list(
            query=query,
            search_type="image",
            img_size=img_size,
            img_type=img_type,
            start=start,
        )

    def search_recent(self, query: str, date_restrict: str = "d7") -> Dict[str, Any]:
        """Filter by recency (e.g., 'd7' for 7 days, 'w2' for 2 weeks, 'm1' for 1 month)."""
        return self.list(query=query, date_restrict=date_restrict)

    def search_site(
        self, query: str, site: str, include: bool = True
    ) -> Dict[str, Any]:
        """Include ('i') or exclude ('e') a specific domain."""
        return self.list(
            query=query,
            site_search=site,
            site_search_filter="i" if include else "e",
        )


if __name__ == "__main__":
    client = CustomSearchClient()
    results = client.search_web("Washington DC", num=3)
    for item in results.get("items", []):
        print(item["title"], "->", item["link"])
