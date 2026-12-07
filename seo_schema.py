"""Public JSON-LD for pages search engines and answer engines can read."""
from __future__ import annotations

import json

SITE = "https://predictionlab.io"


def script(data: dict) -> str:
    payload = json.dumps(data, ensure_ascii=False).replace("<", "\\u003c")
    return f'<script type="application/ld+json">{payload}</script>'


def software_application() -> str:
    return script({
        "@context": "https://schema.org",
        "@type": "SoftwareApplication",
        "name": "PredictionLab",
        "applicationCategory": "SportsApplication",
        "operatingSystem": "Web",
        "url": SITE + "/",
        "description": (
            "Quantitative machine-learning sports forecasting and data research. "
            "Transparent historical ROI, public model results, and statistical calculators "
            "for implied probability, expected value, market hold, no-vig fair value, "
            "closing line value, and the Kelly criterion."
        ),
        "offers": {"@type": "Offer", "price": "0", "priceCurrency": "USD"},
    })


def dataset(name: str, description: str, url: str) -> str:
    return script({
        "@context": "https://schema.org",
        "@type": "Dataset",
        "name": name,
        "description": description,
        "url": url,
        "creator": {"@type": "Organization", "name": "PredictionLab", "url": SITE + "/"},
        "license": SITE + "/terms",
    })
