"""Lecture minimale d'une clé publique OpenPGP (RFC 4880 / RFC 9580), sans dépendance.

On ne vérifie AUCUNE signature : on lit seulement ce qui sert à l'enquête, pour chaque clé primaire
- les User ID (« Nom (commentaire) <email> ») ;
- la date de création et l'algorithme ;
- l'empreinte (v4 : SHA-1 ; v5 / v6 : SHA-256) ;
- une éventuelle signature de révocation de la clé (type 0x20) placée juste après elle.
Sur keys.openpgp.org, seules les adresses vérifiées par email sont publiées : le lien adresse-clé est
donc prouvé par le serveur. Le NOM de l'UID, lui, reste déclaratif.
"""
from __future__ import annotations

import base64
import binascii
import hashlib
import re
import struct
from dataclasses import dataclass, field
from datetime import datetime, timezone

TAG_SIGNATURE, TAG_PUBLIC_KEY, TAG_USER_ID, TAG_PUBLIC_SUBKEY = 2, 6, 13, 14
SIG_KEY_REVOCATION = 0x20
ALGORITHMS = {1: "RSA", 2: "RSA", 3: "RSA", 16: "ElGamal", 17: "DSA", 18: "ECDH", 19: "ECDSA",
              22: "EdDSA", 25: "X25519", 26: "X448", 27: "Ed25519", 28: "Ed448"}
UID_RE = re.compile(r"^\s*(?P<name>[^<(]*?)\s*(?:\((?P<comment>[^)]*)\)\s*)?(?:<(?P<email>[^<>\s]+@[^<>\s]+)>)?\s*$")
BARE_EMAIL_RE = re.compile(r"^[^\s@<>]+@[^\s@<>]+\.[^\s@<>]+$")


class PgpError(ValueError):
    pass


@dataclass
class PgpKey:
    version: int
    created: datetime
    algorithm: str
    fingerprint: str  # majuscules, sans espace
    user_ids: list[str] = field(default_factory=list)
    subkeys: int = 0
    revoked: bool = False

    @property
    def emails(self) -> list[str]:
        out: list[str] = []
        for uid in self.user_ids:
            e = parse_uid(uid)["email"]
            if e and e not in out:
                out.append(e)
        return out

    @property
    def names(self) -> list[str]:
        out: list[str] = []
        for uid in self.user_ids:
            n = parse_uid(uid)["name"]
            if n and n not in out:
                out.append(n)
        return out


def parse_uid(uid: str) -> dict:
    """« Jean Dupont (travail) <jean@ex.org> » -> {name, comment, email} ; email en minuscules."""
    uid = uid.strip()
    if BARE_EMAIL_RE.match(uid):
        return {"name": None, "comment": None, "email": uid.lower()}
    m = UID_RE.match(uid)
    if not m:
        return {"name": uid or None, "comment": None, "email": None}
    email = m.group("email")
    return {"name": m.group("name") or None, "comment": m.group("comment") or None,
            "email": email.lower() if email else None}


def dearmor(text: str) -> bytes:
    """Bloc « -----BEGIN PGP PUBLIC KEY BLOCK----- » -> octets ; plusieurs blocs sont concaténés."""
    out = b""
    blocks = re.findall(r"-----BEGIN PGP [A-Z ]+-----(.*?)-----END PGP [A-Z ]+-----", text, re.S)
    if not blocks:
        raise PgpError("aucun bloc armuré PGP")
    for block in blocks:
        lines = block.strip().splitlines()
        # en-têtes (« Comment: … ») jusqu'à la première ligne vide, s'il y en a
        if any(":" in ln for ln in lines[:1]):
            try:
                lines = lines[lines.index(next(ln for ln in lines if not ln.strip())) + 1:]
            except StopIteration:
                raise PgpError("en-têtes d'armure sans ligne vide") from None
        body = "".join(ln.strip() for ln in lines if ln.strip() and not ln.startswith("="))  # « =XXXX » = CRC
        try:
            out += base64.b64decode(body, validate=True)
        except (binascii.Error, ValueError) as e:
            raise PgpError(f"base64 invalide : {e}") from None
    return out


def packets(data: bytes) -> list[tuple[int, bytes]]:
    """Découpe en paquets (tag, corps), anciens et nouveaux formats d'en-tête."""
    out: list[tuple[int, bytes]] = []
    i, n = 0, len(data)
    while i < n:
        head = data[i]
        if not head & 0x80:
            raise PgpError(f"octet d'en-tête invalide à la position {i}")
        i += 1
        if head & 0x40:  # nouveau format
            tag, body = head & 0x3F, b""
            while True:
                if i >= n:
                    raise PgpError("paquet tronqué")
                o1 = data[i]
                if o1 < 192:
                    length, i, partial = o1, i + 1, False
                elif o1 < 224:
                    if i + 1 >= n:
                        raise PgpError("paquet tronqué")
                    length, i, partial = ((o1 - 192) << 8) + data[i + 1] + 192, i + 2, False
                elif o1 == 255:
                    if i + 5 > n:
                        raise PgpError("paquet tronqué")
                    length, i, partial = struct.unpack(">I", data[i + 1:i + 5])[0], i + 5, False
                else:  # longueur partielle (paquets de données seulement)
                    length, i, partial = 1 << (o1 & 0x1F), i + 1, True
                if i + length > n:
                    raise PgpError("paquet tronqué")
                body += data[i:i + length]
                i += length
                if not partial:
                    break
        else:  # ancien format
            tag, ltype = (head >> 2) & 0x0F, head & 0x03
            if ltype == 3:
                length = n - i
            else:
                size = (1, 2, 4)[ltype]
                if i + size > n:
                    raise PgpError("paquet tronqué")
                length = int.from_bytes(data[i:i + size], "big")
                i += size
            if i + length > n:
                raise PgpError("paquet tronqué")
            body = data[i:i + length]
            i += length
        out.append((tag, body))
    return out


def fingerprint(body: bytes) -> str:
    """Empreinte d'un paquet de clé publique (corps complet du paquet)."""
    version = body[0]
    if version == 4:
        return hashlib.sha1(b"\x99" + struct.pack(">H", len(body)) + body).hexdigest().upper()
    if version in (5, 6):
        prefix = b"\x9a" if version == 5 else b"\x9b"
        return hashlib.sha256(prefix + struct.pack(">I", len(body)) + body).hexdigest().upper()
    raise PgpError(f"version de clé non gérée : {version}")


def _key_header(body: bytes) -> tuple[int, datetime, str]:
    if len(body) < 6:
        raise PgpError("paquet de clé trop court")
    version = body[0]
    if version not in (4, 5, 6):
        raise PgpError(f"version de clé non gérée : {version}")
    created = datetime.fromtimestamp(struct.unpack(">I", body[1:5])[0], tz=timezone.utc)
    algo = ALGORITHMS.get(body[5], f"algorithme {body[5]}")
    return version, created, algo


def parse_keys(data: bytes) -> list[PgpKey]:
    """Clés primaires d'un flux binaire, avec leurs UID."""
    keys: list[PgpKey] = []
    current: PgpKey | None = None
    after_primary = False  # une révocation de la clé suit directement le paquet de clé primaire
    for tag, body in packets(data):
        if tag == TAG_PUBLIC_KEY:
            version, created, algo = _key_header(body)
            current = PgpKey(version, created, algo, fingerprint(body))
            keys.append(current)
            after_primary = True
            continue
        if current is None:
            continue
        if tag == TAG_SIGNATURE:
            if after_primary and len(body) > 1 and body[0] in (3, 4, 5, 6):
                sig_type = body[2] if body[0] == 3 else body[1]  # v3 : longueur du bloc haché avant le type
                if sig_type == SIG_KEY_REVOCATION:
                    current.revoked = True
            continue
        after_primary = False
        if tag == TAG_USER_ID:
            uid = body.decode("utf-8", errors="replace").strip()
            if uid and uid not in current.user_ids:
                current.user_ids.append(uid)
        elif tag == TAG_PUBLIC_SUBKEY:
            current.subkeys += 1
    if not keys:
        raise PgpError("aucune clé publique dans le bloc")
    return keys


def parse_armored(text: str) -> list[PgpKey]:
    """Clés d'un bloc armuré ; toute donnée mal formée lève PgpError."""
    try:
        return parse_keys(dearmor(text))
    except PgpError:
        raise
    except (IndexError, struct.error, ValueError, OverflowError) as e:
        raise PgpError(f"clé mal formée : {e}") from None


def format_fingerprint(fpr: str) -> str:
    """« F314452F… » -> « F314 452F … » (groupes de 4, comme gpg)."""
    return " ".join(fpr[i:i + 4] for i in range(0, len(fpr), 4))
