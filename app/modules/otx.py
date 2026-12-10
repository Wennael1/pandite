"""Pulses liés à un domaine ou à une adresse IPv4 (OTX DirectConnect v1)."""
from __future__ import annotations

from urllib.parse import quote

import httpx

from app.core.audit import clean_url
from app.core.keyed_report import fetch_report
from app.core.models import InputType, Query, Result
from app.core.registry import module

# vérifié sur la documentation du 2026-12-10, pas sur une vraie clé
# https://otx.alienvault.com/api et https://github.com/AlienVault-OTX/OTX-Python-SDK
MODULE = "otx"
WEB = "https://otx.alienvault.com"


def _report(payload: dict) -> dict:
    info = payload["pulse_info"]
    pulses = info["pulses"]
    tags = sorted({tag for pulse in pulses for tag in pulse.get("tags", []) if isinstance(tag, str) and tag})
    references = dict.fromkeys(
        url for pulse in pulses for ref in pulse.get("references", []) if (url := clean_url(ref))
    )
    return {"pulses": info["count"], "tags": tags, "references": list(references)}


@module(name=MODULE, inputs={InputType.DOMAIN, InputType.IP}, timeout=15, account=MODULE,
        description="AlienVault OTX : pulses, tags et références pour un domaine ou une IPv4")
async def run(query: Query, client: httpx.AsyncClient) -> list[Result]:
    is_ip = query.type is InputType.IP
    if is_ip and ":" in query.value:
        return []  # Ce module interroge uniquement les routes domain et IPv4.
    kind, web_kind = ("IPv4", "ip") if is_ip else ("domain", "domain")
    target = quote(query.value, safe="")
    result = Result(module=MODULE, platform="AlienVault OTX", domain="otx.alienvault.com", category="info", exists=None,
                    url=f"{WEB}/indicator/{web_kind}/{target}",
                    evidence_url=f"{WEB}/api/v1/indicators/{kind}/{target}/general")
    return await fetch_report(client, result, "X-OTX-API-KEY", _report)
