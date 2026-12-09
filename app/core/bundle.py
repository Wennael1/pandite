"""Paquet de remise (ZIP) vérifiable hors ligne : rapport, captures, journal d'audit, dossier, manifeste.

Arborescence :
    rapport.pdf (ou rapport.html si Chromium manque), rapport.md
    captures/capture-<n>.png | .html | .json   (pièces choisies par l'analyste, empreinte d'acquisition)
    journal/recherche-<n>.json                 (journal d'audit complet de chaque recherche citée)
    dossier.json                               (fiche de cadrage, notes, relectures)
    manifest.json                              (chaque pièce : chemin, taille, SHA-256, nature)
    SHA256SUMS                                 (format sha256sum -c)
    LISEZMOI.txt, verifier.py                  (comment vérifier, sans PANDITE)

Le SHA-256 vérifie l'intégrité ; le journal documente la provenance. L'empreinte du paquet (SHA-256 de
SHA256SUMS) est à transmettre par un autre canal que le paquet lui-même.
"""
from __future__ import annotations

import io
import json
import zipfile
from datetime import datetime, timezone
from pathlib import Path

from app.core.bundle_verify import MANIFEST, SUMS, sha256

MAX_BYTES = 200_000_000
VERIFIER = Path(__file__).with_name("bundle_verify.py")

README = """PAQUET DE REMISE PANDITE
========================

Généré le {generated_at} (UTC). {redacted}

Contenu
- {report} : le rapport ; rapport.md : le même en Markdown.
- captures/ : copies d'écran (PNG) et HTML des pages, faites à la demande de l'analyste ; le .json de
  chaque capture donne l'URL demandée et finale, le statut HTTP, l'heure UTC et la méthode.
- journal/ : journal d'audit de chaque recherche (module, version, heure UTC, URL exacte et finale, statut,
  durée) : il documente la provenance de chaque résultat.
- dossier.json : fiche de cadrage (objectif, base légale, consentement, destinataire, date de fin), notes
  et relecture de l'analyste (validé / faux positif, motif).
- manifest.json : liste des pièces avec leur taille et leur empreinte SHA-256.

Vérifier le paquet (hors ligne)
1. Avec Python 3 :          python verifier.py <ce paquet>.zip
2. Sans Python (décompressé) : sha256sum -c SHA256SUMS
   Windows PowerShell :      Get-FileHash -Algorithm SHA256 <fichier>  (à comparer à SHA256SUMS)
3. Comparez l'empreinte du paquet, SHA-256 de SHA256SUMS, à celle transmise séparément :
   {fingerprint_hint}

Une seule empreinte différente signifie que la pièce a été modifiée après la remise.
"""


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def _json(value) -> bytes:
    return json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True, default=str).encode("utf-8")


class Bundle:
    """Pièces ajoutées une à une ; `build()` ajoute manifeste, SHA256SUMS, notice et vérificateur."""

    def __init__(self):
        self.files: dict[str, tuple[bytes, str]] = {}  # chemin -> (contenu, nature)
        self.captures: list[dict] = []
        self.size = 0

    def add(self, path: str, data: bytes, kind: str) -> None:
        if path in self.files or path in (MANIFEST, SUMS):
            raise ValueError(f"pièce en double : {path}")
        self.size += len(data)
        if self.size > MAX_BYTES:
            raise ValueError("paquet trop lourd : retirez des captures")
        self.files[path] = (data, kind)

    def add_capture(self, meta: dict, png: bytes, html: bytes) -> None:
        n = len(self.captures) + 1
        base = f"captures/capture-{n:02d}"
        self.add(f"{base}.png", png, "capture PNG")
        self.add(f"{base}.html", html, "capture HTML")
        info = {k: meta.get(k) for k in ("url", "final_url", "status", "title", "captured_at", "method", "browser",
                                          "truncated", "blocked_hosts", "result_key", "png_sha256", "html_sha256")}
        self.add(f"{base}.json", _json(info), "métadonnées de capture")
        self.captures.append({**info, "png": f"{base}.png", "html": f"{base}.html"})

    def build(self, *, generated_at: str, redacted: bool, tool_version: str) -> tuple[bytes, str]:
        """(ZIP, empreinte du paquet = SHA-256 de SHA256SUMS)."""
        report = "rapport.pdf" if "rapport.pdf" in self.files else "rapport.html"
        readme = README.format(
            generated_at=generated_at, report=report,
            redacted="Version EXPURGÉE pour le partage : captures non jointes, identifiants masqués." if redacted else "",
            fingerprint_hint="elle est affichée par PANDITE au téléchargement et par verifier.py.")
        self.add("LISEZMOI.txt", readme.encode("utf-8"), "notice")
        self.add("verifier.py", VERIFIER.read_bytes(), "vérificateur hors ligne")
        manifest = {
            "tool": "PANDITE", "tool_version": tool_version, "generated_at": generated_at, "redacted": redacted,
            "hash": "SHA-256",
            "files": [{"path": p, "size": len(d), "sha256": sha256(d), "kind": k} for p, (d, k) in sorted(self.files.items())],
            "captures": self.captures,
        }
        manifest_raw = _json(manifest)
        entries = {**{p: d for p, (d, _) in self.files.items()}, MANIFEST: manifest_raw}
        sums = "".join(f"{sha256(d)}  {p}\n" for p, d in sorted(entries.items())).encode("utf-8")
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            for path, data in sorted(entries.items()):
                z.writestr(path, data)
            z.writestr(SUMS, sums)
        return buf.getvalue(), sha256(sums)


def tool_version() -> str:
    """Empreinte du code de PANDITE qui a produit le paquet (fichiers Python de app/, triés)."""
    root = Path(__file__).resolve().parents[1]
    digest = io.BytesIO()
    for path in sorted(root.rglob("*.py")):
        digest.write(path.relative_to(root).as_posix().encode() + b"\0" + path.read_bytes() + b"\0")
    return "pandite:" + sha256(digest.getvalue())[:12]
