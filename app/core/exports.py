"""Exports d'une recherche : CSV (tableur) et coffre Obsidian (une note par compte + un index).

Le contenu vient de l'interface (résultats affichés, déjà expurgés si l'export expurgé est coché) avec
les relectures de l'analyste (validé / faux positif, motif, note). Rien n'est collecté ici.
"""
from __future__ import annotations

import csv
import io
import json
import re
import zipfile
from datetime import datetime, timezone

from app.core.models import Query, Result

CSV_COLUMNS = (
    ("cible", lambda q, r, rv: q.value if q else ""),
    ("type_cible", lambda q, r, rv: q.type.value if q else ""),
    ("module", lambda q, r, rv: r.module),
    ("plateforme", lambda q, r, rv: r.platform),
    ("categorie", lambda q, r, rv: r.category or ""),
    ("existe", lambda q, r, rv: exists_label(r)),
    ("niveau", lambda q, r, rv: r.confirmation or ""),
    ("raison_du_niveau", lambda q, r, rv: r.confirmation_reason or ""),
    ("decision_analyste", lambda q, r, rv: VERDICT_LABEL.get((rv or {}).get("verdict"), "")),
    ("motif", lambda q, r, rv: (rv or {}).get("reason", "")),
    ("note", lambda q, r, rv: (rv or {}).get("note", "")),
    ("url", lambda q, r, rv: r.url or ""),
    ("url_preuve", lambda q, r, rv: r.evidence_url or ""),
    ("collecte_utc", lambda q, r, rv: iso(r.collected_at)),
    ("cree_vers", lambda q, r, rv: r.created_at or ""),
    ("via", lambda q, r, rv: r.via or ""),
    ("cause", lambda q, r, rv: r.status_detail or ""),
    ("erreur", lambda q, r, rv: r.error or ""),
    ("donnees", lambda q, r, rv: json.dumps(public_data(r), ensure_ascii=False, sort_keys=True, default=str)
     if public_data(r) else ""),
    ("cle", lambda q, r, rv: r.data.get("_key", "")),
)
VERDICT_LABEL = {"validated": "validé", "false_positive": "faux positif"}
_FORMULA = ("=", "+", "-", "@", "\t", "\r")


def exists_label(r: Result) -> str:
    return "oui" if r.exists else "non" if r.exists is False else "inconnu"


def iso(value: datetime | None) -> str:
    if value is None:
        return ""
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def public_data(r: Result) -> dict:
    return {k: v for k, v in r.data.items() if not k.startswith("_")}


def safe_cell(value) -> str:
    """Neutralise les formules (=, +, -, @…) qu'un tableur exécuterait à l'ouverture."""
    text = "" if value is None else str(value)
    return "'" + text if text.startswith(_FORMULA) else text


def to_csv(query: Query | None, results: list[Result], reviews: dict[str, dict]) -> bytes:
    """CSV UTF-8 avec BOM, séparateur « ; » (ouverture directe dans un tableur français)."""
    out = io.StringIO()
    writer = csv.writer(out, delimiter=";", lineterminator="\r\n")
    writer.writerow([name for name, _ in CSV_COLUMNS])
    for r in results:
        rv = reviews.get(r.data.get("_key", "")) if r.data.get("_key") else None
        writer.writerow([safe_cell(get(query, r, rv)) for _, get in CSV_COLUMNS])
    return ("﻿" + out.getvalue()).encode("utf-8")


# ---------- Obsidian ----------
_UNSAFE = re.compile(r'[\\/:*?"<>|#^\[\]\x00-\x1f]+')


def note_name(text: str) -> str:
    """Nom de note sûr pour Obsidian et les systèmes de fichiers (sans / : # [ ] …)."""
    name = _UNSAFE.sub(" ", text).strip(" .")
    return re.sub(r"\s+", " ", name)[:100] or "Sans titre"


def yaml_value(value) -> str:
    if value is None or value == "":
        return '""'
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return str(value)
    return json.dumps(str(value), ensure_ascii=False)  # chaîne JSON = chaîne YAML valide


def md_text(value) -> str:
    """Texte inerte dans une note : pas de lien wiki, d'intégration ni de balise HTML involontaires."""
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, default=str)
    return re.sub(r"([\\`*_\[\]<>|#!])", r"\\\1", text.replace("\r", " ").replace("\n", " "))


def level_label(r: Result, rv: dict | None) -> str:
    if (rv or {}).get("verdict") == "false_positive":
        return "faux positif"
    return r.confirmation or ("trouvé" if r.exists else "non trouvé" if r.exists is False else "inconnu")


def account_note(query: Query | None, r: Result, rv: dict | None) -> str:
    username = r.data.get("username")
    front = {
        "plateforme": r.platform, "pseudo": username, "url": r.url, "url_preuve": r.evidence_url,
        "niveau": level_label(r, rv), "decision": VERDICT_LABEL.get((rv or {}).get("verdict"), ""),
        "motif": (rv or {}).get("reason", ""), "modules": r.module, "collecte_utc": iso(r.collected_at),
        "cree_vers": r.created_at, "cible": query.value if query else "", "cle": r.data.get("_key", ""),
    }
    lines = ["---", *(f"{k}: {yaml_value(v)}" for k, v in front.items() if v not in (None, "")),
             "tags: [pandite, compte]", "---", "", f"# {md_text(r.platform)}", ""]
    if r.url:
        lines.append(f"- Profil : <{r.url}>")
    if r.evidence_url and r.evidence_url != r.url:
        lines.append(f"- Preuve : <{r.evidence_url}>")
    lines.append(f"- Niveau : {md_text(level_label(r, rv))}"
                 + (f" ({md_text(r.confirmation_reason)})" if r.confirmation_reason else ""))
    if r.via:
        lines.append(f"- Trouvé via : {md_text(r.via)}")
    lines.append("- Retour à l'[[Index]]")
    data = public_data(r)
    if data:
        lines += ["", "## Données publiques", ""]
        lines += [f"- **{md_text(k)}** : {md_text(v)}" for k, v in data.items() if v not in (None, "", [], {})]
    if rv and (rv.get("verdict") or rv.get("note")):
        lines += ["", "## Relecture de l'analyste", ""]
        if rv.get("verdict"):
            lines.append(f"- Décision : {VERDICT_LABEL[rv['verdict']]} ({md_text(rv.get('reason', ''))})")
        if rv.get("note"):
            lines.append(f"- Note : {md_text(rv['note'])}")
    return "\n".join(lines) + "\n"


def obsidian_vault(query: Query | None, results: list[Result], reviews: dict[str, dict],
                   notes: str = "") -> bytes:
    """ZIP d'un dossier Obsidian : une note par compte trouvé, un index qui les relie, les autres éléments."""
    target = query.value if query else "recherche"
    root = note_name(f"PANDITE {target}")
    accounts = [r for r in results if r.exists and r.category == "account"]
    others = [r for r in results if r.exists and r.category != "account"]
    names: dict[int, str] = {}
    used: set[str] = set()
    for r in accounts:
        base = note_name(f"{r.platform} - {r.data['username']}" if r.data.get("username") else r.platform)
        name, n = base, 2
        while name.lower() in used or name.lower() == "index":
            name, n = f"{base} ({n})", n + 1
        used.add(name.lower())
        names[id(r)] = name
    review = lambda r: reviews.get(r.data.get("_key", "")) if r.data.get("_key") else None  # noqa: E731
    order = {"confirmé": 0, "probable": 1, "possible": 2}
    index = ["---", f"cible: {yaml_value(target)}",
             f"type: {yaml_value(query.type.value if query else '')}",
             f"genere_utc: {yaml_value(iso(datetime.now(timezone.utc)))}", "tags: [pandite, index]", "---", "",
             f"# {md_text(target)}", ""]
    if accounts:
        index += ["## Comptes", ""]
        for r in sorted(accounts, key=lambda r: (level_label(r, review(r)) == "faux positif",
                                                 order.get(r.confirmation or "", 3), r.platform.lower())):
            index.append(f"- [[{names[id(r)]}]] · {md_text(level_label(r, review(r)))}")
    if others:
        index += ["", "## Autres éléments", ""]
        for r in others:
            data = "; ".join(f"{k} : {md_text(v)}" for k, v in list(public_data(r).items())[:6])
            index.append(f"- **{md_text(r.platform)}** ({md_text(r.module)})" + (f" — {data}" if data else ""))
    if notes:
        index += ["", "## Notes du dossier", "", *(md_text(line) for line in notes.splitlines())]
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr(f"{root}/Index.md", "\n".join(index) + "\n")
        for r in accounts:
            z.writestr(f"{root}/{names[id(r)]}.md", account_note(query, r, review(r)))
    return buf.getvalue()
