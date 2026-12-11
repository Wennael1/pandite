"""Vérification hors ligne d'un paquet de remise PANDITE (ZIP). Python 3 seul, aucune dépendance.

Ce fichier est aussi copié dans chaque paquet sous le nom « verifier.py » :

    python verifier.py paquet.zip            # ou, sans Python : sha256sum -c SHA256SUMS (paquet décompressé)

Contrôles :
1. chaque pièce listée dans SHA256SUMS existe et a la bonne empreinte SHA-256, et aucune pièce n'est en trop ;
2. le manifeste (manifest.json) liste les mêmes pièces avec les mêmes empreintes ;
3. chaque capture a encore l'empreinte notée au moment de la capture (intégrité depuis l'acquisition) ;
4. l'empreinte du paquet (SHA-256 de SHA256SUMS) est affichée : comparez-la à celle transmise à part.
"""
from __future__ import annotations

import hashlib
import io
import json
import sys
import zipfile

SUMS = "SHA256SUMS"
MANIFEST = "manifest.json"


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def parse_sums(text: str) -> dict[str, str]:
    """Lignes « <empreinte>  <chemin> » (format de sha256sum) -> {chemin: empreinte}."""
    out = {}
    for line in text.splitlines():
        if not line.strip():
            continue
        digest, _, path = line.partition("  ")
        out[path.lstrip("*")] = digest.strip().lower()
    return out


def verify_zip(source) -> tuple[list[str], str | None]:
    """(problèmes, empreinte du paquet). Aucun problème = paquet intact. `source` : chemin ou octets."""
    problems: list[str] = []
    raw = source if isinstance(source, (bytes, bytearray)) else open(source, "rb").read()
    try:
        z = zipfile.ZipFile(io.BytesIO(raw))
    except zipfile.BadZipFile:
        return ["ce fichier n'est pas un ZIP lisible"], None
    with z:
        names = [n for n in z.namelist() if not n.endswith("/")]
        if SUMS not in names:
            return [f"{SUMS} absent : paquet incomplet"], None
        sums_raw = z.read(SUMS)
        files = {n: z.read(n) for n in names if n != SUMS}
    if len(names) != len(set(names)):
        return ["pièces en double dans le paquet"], None
    return verify_files(files, sums_raw)


def verify_files(files: dict[str, bytes], sums_raw: bytes) -> tuple[list[str], str]:
    """Contrôles communs au vérificateur hors ligne et à l’import serveur."""
    problems: list[str] = []
    listed = parse_sums(sums_raw.decode("utf-8"))
    lines = [line for line in sums_raw.splitlines() if line.strip()]
    if len(lines) != len(listed) or MANIFEST not in listed:
        problems.append(f"{SUMS} invalide : manifeste absent ou pièces en double")
    for path, digest in listed.items():
        if path not in files:
            problems.append(f"pièce manquante : {path}")
        elif sha256(files[path]) != digest:
            problems.append(f"pièce modifiée (SHA-256 différent) : {path}")
    for path in files:
        if path not in listed:
            problems.append(f"pièce non listée dans {SUMS} : {path}")
    try:
        manifest = json.loads(files[MANIFEST])
    except (KeyError, ValueError):
        problems.append(f"{MANIFEST} absent ou illisible")
        return problems, sha256(sums_raw)
    if not isinstance(manifest, dict) or manifest.get("tool") != "PANDITE" or manifest.get("hash") != "SHA-256":
        return [*problems, "manifeste PANDITE invalide"], sha256(sums_raw)
    items, captures = manifest.get("files"), manifest.get("captures")
    if not isinstance(items, list) or not isinstance(captures, list):
        return [*problems, "liste des pièces ou des captures invalide"], sha256(sums_raw)
    paths = set()
    for item in items:
        path = item.get("path") if isinstance(item, dict) else None
        if not isinstance(path, str) or path in paths or path not in files:
            problems.append(f"pièce du manifeste absente, invalide ou en double : {path}")
            continue
        paths.add(path)
        # Une empreinte déjà signalée suffit pour identifier la pièce modifiée.
        if (item.get("sha256") != listed.get(path) or type(item.get("size")) is not int
                or (item["size"] != len(files[path]) and sha256(files[path]) == listed.get(path))):
            problems.append(f"le manifeste ne concorde pas avec {SUMS} : {path}")
    if listed.keys() - {MANIFEST} - paths:
        problems.append("le manifeste ne couvre pas toutes les pièces")
    for cap in captures:
        if not isinstance(cap, dict):
            problems.append("métadonnées de capture invalides")
            continue
        for kind in ("png", "html"):
            path, digest = cap.get(kind), cap.get(f"{kind}_sha256")
            if not isinstance(path, str) or path not in files or sha256(files[path]) != digest:
                problems.append(f"capture altérée depuis son acquisition : {path}")
    return problems, sha256(sums_raw)


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print("usage : python verifier.py paquet.zip")
        return 2
    problems, fingerprint = verify_zip(argv[1])
    if fingerprint:
        print(f"Empreinte du paquet (SHA-256 de {SUMS}) : {fingerprint}")
    for p in problems:
        print("ÉCHEC :", p)
    print("Paquet intact." if not problems else f"{len(problems)} problème(s) : ne pas se fier à ce paquet.")
    return 0 if not problems else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
