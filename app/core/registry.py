"""Registre des modules.

Ajouter un module = ajouter un fichier dans app/modules/ contenant :

    from app.core.models import InputType, Query, Result
    from app.core.registry import module

    @module(name="exemple", inputs={InputType.EMAIL}, timeout=20)
    async def run(query: Query, client: httpx.AsyncClient) -> list[Result]:
        ...
"""
from __future__ import annotations

import importlib
import logging
import pkgutil
from dataclasses import dataclass
from typing import Awaitable, Callable

import httpx

from app.core.models import InputType, Query, Result

log = logging.getLogger(__name__)

ModuleFunc = Callable[[Query, httpx.AsyncClient], Awaitable[list[Result]]]


@dataclass(frozen=True)
class ModuleSpec:
    name: str
    inputs: frozenset[InputType]
    func: ModuleFunc
    timeout: float = 30.0
    enabled: bool = True
    description: str = ""
    # Compte, contact ou clé du visiteur (« google », « wikimedia », ou un nom de sessions.KEYS).
    # account_optional : le module marche sans, en moins bien (quota partagé…)
    account: str = ""
    account_optional: bool = False


_REGISTRY: dict[str, ModuleSpec] = {}


def module(
    name: str,
    inputs: set[InputType],
    timeout: float = 30.0,
    enabled: bool = True,
    description: str = "",
    account: str = "",
    account_optional: bool = False,
) -> Callable[[ModuleFunc], ModuleFunc]:
    def deco(func: ModuleFunc) -> ModuleFunc:
        if name in _REGISTRY:
            raise ValueError(f"module déjà enregistré : {name}")
        _REGISTRY[name] = ModuleSpec(name, frozenset(inputs), func, timeout, enabled, description,
                                     account, account_optional)
        return func

    return deco


def discover(package: str = "app.modules") -> dict[str, ModuleSpec]:
    """Importe tous les fichiers du package ; un module cassé est ignoré, pas fatal."""
    pkg = importlib.import_module(package)
    for info in pkgutil.iter_modules(pkg.__path__, pkg.__name__ + "."):
        try:
            importlib.import_module(info.name)
        except Exception:
            log.exception("module ignoré (erreur à l'import) : %s", info.name)
    return dict(_REGISTRY)


def modules_for(input_type: InputType, only: set[str] | None = None) -> list[ModuleSpec]:
    """Modules acceptant ce type d'entrée (les modules actifs, ou ceux demandés dans `only`)."""
    return [
        m
        for m in _REGISTRY.values()
        if input_type in m.inputs
        and (m.name in only if only is not None else m.enabled)
    ]
