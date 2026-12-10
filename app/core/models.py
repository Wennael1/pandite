"""Format de données commun à tous les modules."""
from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Any, Literal

from pydantic import BaseModel, Field


class InputType(str, Enum):
    EMAIL = "email"
    USERNAME = "username"
    PHONE = "phone"
    IP = "ip"
    DOMAIN = "domain"
    NAME = "name"  # prénom + nom
    COMPANY = "company"  # entreprise : SIREN (9 chiffres), SIRET (14) ou nom libre si type forcé


class Query(BaseModel):
    """Entrée normalisée transmise aux modules."""

    raw: str
    type: InputType
    value: str  # forme normalisée : email/domaine en minuscules, téléphone en E.164, IP compressée, pseudo/nom tels quels
    phone_country_code: int | None = None  # ex. 33
    phone_national: str | None = None  # ex. "612345678"
    keyword: str | None = None  # nom + prénom : mot-clé optionnel (ville, année, employeur…)
    siren: str | None = None  # entreprise : SIREN (9 chiffres), absent pour un nom libre
    siret: str | None = None  # entreprise : SIRET (14 chiffres) si c'est ce qui a été saisi

    @property
    def email_domain(self) -> str | None:
        if self.type is InputType.EMAIL:
            return self.value.rsplit("@", 1)[1]
        return None

    @property
    def domain(self) -> str | None:
        """Domaine visé : celui de l'email, ou l'entrée elle-même pour le type domaine."""
        if self.type is InputType.DOMAIN:
            return self.value
        return self.email_domain


class Pivot(BaseModel):
    """Identifiant découvert par un module, à relancer ou à proposer (ex. pseudo d'un compte lié)."""

    type: InputType | Literal["id"]  # "id" : identifiant de plateforme, proposition informative
    value: str
    source: str  # d'où il vient, affiché à l'utilisateur (ex. « Gravatar : compte X lié »)
    strong: bool = True  # False = simple supposition (ex. début de l'adresse email)
    domain: str | None = None  # plateforme où cet identifiant est déjà connu (sert de preuve pour confirmer)
    profile_link: bool = False  # lien explicite dont la force dépend de la confirmation du profil source
    ancestor_keys: list[str] = Field(default_factory=list)


class Result(BaseModel):
    """Une ligne de résultat : une plateforme, existe oui / non / inconnu."""

    module: str
    platform: str
    exists: bool | None  # None = inconnu (rate-limit, erreur, timeout)
    url: str | None = None
    evidence_url: str | None = None
    collected_at: datetime | None = None
    created_at: str | None = None
    latency: float | None = Field(default=None, exclude=True)  # durée du site si le module la mesure
    availability: Literal["taken", "available", "unknown"] | None = None
    domain: str | None = None  # domaine de la plateforme, sert au logo (ex. "spotify.com")
    data: dict[str, Any] = Field(default_factory=dict)  # données publiques
    error: str | None = None
    pivots: list[Pivot] = Field(default_factory=list)  # identifiants à relancer
    via: str | None = None  # résultat obtenu par relance : « pseudo beaulebens (Gravatar : compte X lié) »
    ancestor_keys: list[str] = Field(default_factory=list)  # clés des résultats à l'origine de la relance
    confirmation: str | None = None  # niveau : « confirmé » / « probable » / « possible » (voir investigation.py)
    confirmation_reason: str | None = None  # pourquoi ce niveau (affiché à l'utilisateur)
    # cause d'un inconnu : timeout | blocked | network | action_required | quota | error (app/core/status.py)
    status_detail: str | None = None
    category: str | None = None  # account | info | link
