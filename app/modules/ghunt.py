"""Google (GHunt) : compte Google lié à un email, avec la session Google du visiteur.

Sans session : pour une adresse Gmail, une ligne « connexion Google requise » renvoie vers « Mes comptes » ;
pour les autres adresses, rien (pas de bruit). Avec session : toute adresse (un compte Google peut
utiliser un email non Gmail).
"""
from __future__ import annotations

import httpx

from app.core import ghunt, maps
from app.core.profile_text import extract_aka, extract_emails
from app.core.models import InputType, Pivot, Query, Result
from app.core.registry import module
from app.core.sessions import current_session

GMAIL_DOMAINS = {"gmail.com", "googlemail.com"}
LOGIN_URL = "/comptes#google"


# libellés lisibles pour les parties de GHunt en échec
PART_LABELS = {"maps": "Google Maps", "play_games": "Play Games", "calendar": "Agenda"}


def clean(data: dict) -> dict:
    """Retire les champs vides (GHunt renvoie "" pour un nom absent, par exemple)."""
    return {k: v for k, v in data.items() if v not in (None, "", [], {})}


@module(name="ghunt", inputs={InputType.EMAIL}, timeout=120, account="google",
        description="Compte Google (GHunt) : Gaia ID, photo, avis Maps, agenda public — nécessite votre connexion Google")
async def run(query: Query, client: httpx.AsyncClient) -> list[Result]:
    base = dict(module="ghunt", platform="Google (GHunt)", domain="google.com")
    session = current_session()
    connected = session is not None and session.google() is not None

    if not connected:
        if query.email_domain in GMAIL_DOMAINS:
            return [Result(**base, exists=None, url=LOGIN_URL, data={"action": "login_required"},
                           error="connexion Google requise : connectez votre compte dans « Mes comptes »")]
        return []
    if not ghunt.available():
        return [Result(**base, exists=None, error="GHunt n'est pas installé sur le serveur")]

    hunt = await ghunt.email(session, query.value)
    if hunt.status == "found":
        data = clean(hunt.data or {})
        errors = dict(hunt.errors or {})
        pivots: list[Pivot] = []
        if data.get("gaia_id"):
            # la partie Maps de GHunt est cassée : on lit la page publique des avis dans un navigateur
            mr = await maps.read_reviews(data["gaia_id"])
            if mr is not None:
                errors.pop("maps", None)
                if mr["display_name"]:
                    data["name"] = data.get("name") or mr["display_name"]
                if mr["local_guide"]:
                    data["maps_local_guide"] = mr["local_guide"]
                data["maps_reviews_list"] = [
                    " · ".join(x for x in (f"{rv['stars']}★" if rv["stars"] else None, rv["place"], rv["address"],
                                           rv["when"], rv["text"]) if x)
                    for rv in mr["reviews"]]
                text = " ".join(rv["text"] or "" for rv in mr["reviews"])
                pivots += [Pivot(type=InputType.EMAIL, value=e, source="avis Google Maps") for e in extract_emails(text)]
                pivots += [Pivot(type=InputType.USERNAME, value=u, source="avis Google Maps") for u in extract_aka(text)]
        error = None
        if errors:  # le compte est trouvé ; on signale seulement les parties indisponibles
            error = "indisponible côté Google : " + ", ".join(PART_LABELS.get(k, k) for k in errors)
        return [Result(**base, exists=True, url=data.get("maps_reviews"), data=data, error=error, pivots=pivots)]
    if hunt.status == "not_found":
        return [Result(**base, exists=False)]
    if hunt.status == "not_public":
        # connu de Google (ex. dans vos contacts) mais sans compte Google public
        return [Result(**base, exists=False, data={"note": "pas de compte Google public pour cette adresse"})]
    if hunt.status == "session_invalid":
        return [Result(**base, exists=None, url=LOGIN_URL, data={"action": "login_required"},
                       error="session Google expirée : reconnectez-vous dans « Mes comptes »")]
    return [Result(**base, exists=None, error=f"erreur GHunt : {hunt.output.strip()[-200:] or hunt.status}")]
