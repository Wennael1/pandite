"""LastPass : le formulaire d'inscription indique si l'email est déjà pris."""
from __future__ import annotations

import httpx

from app.core.http import get_with_retry
from app.core.models import InputType, Query, Result
from app.core.registry import module


@module(name="lastpass", inputs={InputType.EMAIL}, timeout=20, description="Compte LastPass (vérification de disponibilité)")
async def run(query: Query, client: httpx.AsyncClient) -> list[Result]:
    base = dict(module="lastpass", platform="LastPass", domain="lastpass.com")
    r = await get_with_retry(
        client, "https://lastpass.com/create_account.php",
        params={"check": "avail", "skip_login": 1, "username": query.value},
        headers={"User-Agent": "Mozilla/5.0"},
    )
    base["evidence_url"] = str(r.request.url)
    answer = r.text.strip().lower()
    if r.status_code == 200 and answer == "no":  # adresse non disponible = compte existant
        return [Result(**base, exists=True, availability="taken", url="https://lastpass.com")]
    if r.status_code == 200 and answer == "ok":
        return [Result(**base, exists=False, availability="available")]
    return [Result(**base, exists=None, availability="unknown", error=f"réponse inattendue : HTTP {r.status_code} {answer[:40]!r}")]
