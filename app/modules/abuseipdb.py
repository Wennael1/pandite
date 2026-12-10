"""Historique des signalements d'une adresse IP (AbuseIPDB API v2)."""
from __future__ import annotations

import httpx

from app.core.keyed_report import fetch_report
from app.core.models import InputType, Query, Result
from app.core.registry import module

# vérifié sur la documentation du 2026-12-10, pas sur une vraie clé
# https://docs.abuseipdb.com/#check-endpoint
MODULE = "abuseipdb"
API = "https://api.abuseipdb.com/api/v2/check"


def _report(payload: dict) -> dict:
    data = payload["data"]
    return {
        "score_abus": data["abuseConfidenceScore"],
        "signalements": data["totalReports"],
        "fai": data.get("isp"),
        "type_usage": data.get("usageType"),
        "tor": data.get("isTor"),
    }


@module(name=MODULE, inputs={InputType.IP}, timeout=15, account=MODULE,
        description="AbuseIPDB : score d’abus et signalements connus sur 90 jours")
async def run(query: Query, client: httpx.AsyncClient) -> list[Result]:
    params = {"ipAddress": query.value, "maxAgeInDays": 90}
    result = Result(module=MODULE, platform="AbuseIPDB", domain="abuseipdb.com", category="info", exists=None,
                    url=f"https://www.abuseipdb.com/check/{query.value}", evidence_url=str(httpx.URL(API, params=params)))
    return await fetch_report(client, result, "Key", _report, daily_limit=1000)
