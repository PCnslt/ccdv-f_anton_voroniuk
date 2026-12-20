import os
from typing import Optional, List, Dict, Any
import requests
from dotenv import load_dotenv

load_dotenv()


class PageSpeedClient:
    """Wrapper for Google PageSpeed Insights API (v5)."""

    BASE_URL = "https://pagespeedonline.googleapis.com/pagespeedonline/v5/runPagespeed"

    def __init__(self, api_key: Optional[str] = None):
        self.api_key = api_key or os.getenv("GOOGLE_API_KEY")
        if not self.api_key:
            raise ValueError("Missing GOOGLE_API_KEY in environment.")

    def run_pagespeed(
        self,
        url: str,
        strategy: str = "desktop",
        categories: Optional[List[str]] = None,
        locale: Optional[str] = None,
        utm_campaign: Optional[str] = None,
        utm_source: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Core 'pagespeedapi.runpagespeed' method.
        strategy: 'desktop' or 'mobile'
        categories: list of ['performance', 'accessibility', 'best-practices', 'seo', 'pwa']
        """
        params: Dict[str, Any] = {
            "url": url,
            "key": self.api_key,
            "strategy": strategy,
        }
        if categories:
            params["category"] = categories
        if locale:
            params["locale"] = locale
        if utm_campaign:
            params["utm_campaign"] = utm_campaign
        if utm_source:
            params["utm_source"] = utm_source

        response = requests.get(self.BASE_URL, params=params, timeout=60)
        response.raise_for_status()
        return response.json()

    def run_full_audit(self, url: str, strategy: str = "mobile") -> Dict[str, Any]:
        """Runs all major Lighthouse audit categories at once."""
        all_categories = ["performance", "accessibility", "best-practices", "seo"]
        return self.run_pagespeed(url=url, strategy=strategy, categories=all_categories)

    def get_scores_summary(self, url: str, strategy: str = "mobile") -> Dict[str, int]:
        """Returns 0-100 scores for Performance, Accessibility, Best Practices, and SEO."""
        data = self.run_full_audit(url=url, strategy=strategy)
        categories = data.get("lighthouseResult", {}).get("categories", {})
        return {
            key: round(val["score"] * 100)
            for key, val in categories.items()
            if val.get("score") is not None
        }

    def get_crux_metrics(self, url: str, strategy: str = "mobile") -> Dict[str, Any]:
        """Extracts real-user Chrome UX Report (CrUX) Core Web Vitals."""
        data = self.run_pagespeed(url=url, strategy=strategy)
        return data.get("loadingExperience", {}).get("metrics", {})


if __name__ == "__main__":
    psi = PageSpeedClient()
    scores = psi.get_scores_summary("https://example.com", strategy="desktop")
    print("Audit Scores:", scores)
