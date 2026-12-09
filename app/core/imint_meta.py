"""Lecture locale des métadonnées étendues d'une image : XMP, IPTC, manifeste C2PA et marqueurs d'IA générative.

Tout est lu dans les octets reçus, sans requête. Ce sont des INDICES :
- l'absence de manifeste C2PA ou de marqueur IA ne prouve rien (les réseaux sociaux et la plupart des logiciels
  les suppriment) ;
- un manifeste C2PA est seulement LU ici : ni la signature ni les empreintes ne sont vérifiées, l'état reste
  « non vérifié » (vérification complète : contentcredentials.org/verify ou c2patool) ;
- un marqueur IA peut être ajouté ou retiré par n'importe qui.
"""
from __future__ import annotations

import json
import re
import struct
import xml.etree.ElementTree as ET

from PIL import Image, IptcImagePlugin

NOTE = ("Indices seulement : l'absence de C2PA ou de marqueur IA ne prouve rien (les réseaux sociaux les "
        "suppriment), un marqueur peut être ajouté ou retiré par n'importe qui, et le manifeste C2PA est lu sans "
        "vérifier sa signature (vérification : contentcredentials.org/verify).")
MAX_XMP = 2 * 1024 * 1024
MAX_C2PA = 8 * 1024 * 1024

# --------------------------------------------------------------------------- XMP

NS = {
    "http://purl.org/dc/elements/1.1/": "dc",
    "http://ns.adobe.com/xap/1.0/": "xmp",
    "http://ns.adobe.com/photoshop/1.0/": "photoshop",
    "http://iptc.org/std/Iptc4xmpCore/1.0/xmlns/": "Iptc4xmpCore",
    "http://iptc.org/std/Iptc4xmpExt/2008-02-29/": "Iptc4xmpExt",
    "http://ns.adobe.com/exif/1.0/": "exif",
    "http://ns.adobe.com/tiff/1.0/": "tiff",
    "http://ns.adobe.com/xap/1.0/mm/": "xmpMM",
    "http://ns.adobe.com/exif/1.0/aux/": "aux",
    "http://ns.adobe.com/xap/1.0/sType/ResourceEvent#": "stEvt",
    "http://ns.adobe.com/xap/1.0/rights/": "xmpRights",
}
RDF = "http://www.w3.org/1999/02/22-rdf-syntax-ns#"
XMP_KEEP = {
    "dc:creator", "dc:rights", "dc:title", "dc:description", "dc:subject",
    "xmp:CreatorTool", "xmp:CreateDate", "xmp:ModifyDate", "xmp:MetadataDate",
    "photoshop:DateCreated", "photoshop:City", "photoshop:State", "photoshop:Country", "photoshop:Credit",
    "photoshop:Source", "photoshop:Headline", "photoshop:AuthorsPosition",
    "Iptc4xmpCore:Location", "Iptc4xmpCore:CountryCode", "Iptc4xmpCore:CreatorContactInfo",
    "Iptc4xmpExt:DigitalSourceType", "Iptc4xmpExt:PersonInImage", "Iptc4xmpExt:LocationShown",
    "exif:DateTimeOriginal", "exif:GPSLatitude", "exif:GPSLongitude", "tiff:Make", "tiff:Model",
    "aux:SerialNumber", "aux:Lens", "xmpMM:DocumentID", "xmpMM:OriginalDocumentID", "xmpRights:WebStatement",
}


def _qname(tag: str) -> str | None:
    if not tag.startswith("{"):
        return None
    uri, local = tag[1:].split("}", 1)
    prefix = NS.get(uri)
    return f"{prefix}:{local}" if prefix else None


def _value(e: ET.Element):
    items = [li.text.strip() for li in e.iter(f"{{{RDF}}}li") if li.text and li.text.strip()]
    if items:
        return items if len(items) > 1 else items[0]
    if e.text and e.text.strip():
        return e.text.strip()
    attrs = {q: v for k, v in e.attrib.items() if (q := _qname(k))}
    return attrs or None


def _xmp_packet(img: Image.Image) -> str | None:
    raw = img.info.get("xmp") or img.info.get("XML:com.adobe.xmp")
    if raw is None:
        return None
    if isinstance(raw, bytes):
        raw = raw.decode("utf-8", errors="replace")
    return raw[:MAX_XMP]


def read_xmp(img: Image.Image) -> dict:
    """Champs XMP utiles (auteur, logiciel, dates, lieu, source numérique) + historique d'édition (xmpMM:History)."""
    text = _xmp_packet(img)
    if not text:
        return {}
    if "<!DOCTYPE" in text or "<!ENTITY" in text:  # pas d'entités XML (bombe de décompression, XXE)
        return {"_error": "paquet XMP refusé (déclaration DOCTYPE/ENTITY)"}
    start = text.find("<x:xmpmeta")
    if start < 0:
        start = text.find("<rdf:RDF")
    end = max(text.rfind("</x:xmpmeta>") + len("</x:xmpmeta>"), text.rfind("</rdf:RDF>") + len("</rdf:RDF>"))
    try:
        root = ET.fromstring(text[max(start, 0):end] if end > start >= 0 else text)
    except ET.ParseError:
        return {"_error": "paquet XMP illisible"}
    out: dict = {}
    history: list[dict] = []
    for desc in root.iter(f"{{{RDF}}}Description"):
        for k, v in desc.attrib.items():
            q = _qname(k)
            if q in XMP_KEEP and v.strip():
                out.setdefault(q, v.strip())
        for child in desc:
            q = _qname(child.tag)
            if q == "xmpMM:History":
                for li in child.iter(f"{{{RDF}}}li"):
                    ev = {(_qname(k) or "").split(":")[-1]: v for k, v in li.attrib.items() if _qname(k)}
                    for sub in li:
                        if (q2 := _qname(sub.tag)) and sub.text:
                            ev[q2.split(":")[-1]] = sub.text.strip()
                    if ev:
                        history.append({k: ev[k] for k in ("action", "softwareAgent", "when", "changed") if k in ev})
            elif q in XMP_KEEP:
                v = _value(child)
                if v:
                    out.setdefault(q, v)
    if history:
        out["xmpMM:History"] = history[:30]
    return out


# --------------------------------------------------------------------------- IPTC (IIM)

IPTC = {(2, 5): "Titre", (2, 25): "Mots-clés", (2, 55): "Date de création", (2, 60): "Heure de création",
        (2, 65): "Programme", (2, 80): "Auteur", (2, 85): "Fonction de l'auteur", (2, 90): "Ville",
        (2, 92): "Lieu précis", (2, 95): "Région", (2, 100): "Code pays", (2, 101): "Pays", (2, 105): "Titre court",
        (2, 110): "Crédit", (2, 115): "Source", (2, 116): "Copyright", (2, 120): "Légende", (2, 122): "Rédacteur"}


def _dec(b) -> str:
    if isinstance(b, bytes):
        try:
            return b.decode("utf-8").strip()
        except UnicodeDecodeError:
            return b.decode("latin-1").strip()
    return str(b).strip()


def read_iptc(img: Image.Image) -> dict:
    try:
        info = IptcImagePlugin.getiptcinfo(img) or {}
    except Exception:  # segment Photoshop mal formé : on ignore, ce n'est qu'un indice de plus
        return {}
    out = {}
    for key, label in IPTC.items():
        v = info.get(key)
        if v is None:
            continue
        vals = [_dec(x) for x in v] if isinstance(v, list) else [_dec(v)]
        vals = [x for x in vals if x]
        if vals:
            out[label] = vals if len(vals) > 1 else vals[0]
    return out


# --------------------------------------------------------------------------- CBOR (minimal, lecture seule)

class _Cbor:
    """Décodeur CBOR minimal (RFC 8949) pour lire les assertions C2PA : borné en profondeur et en taille."""

    def __init__(self, data: bytes):
        self.d, self.i = data, 0

    def _take(self, n: int) -> bytes:
        if n < 0 or self.i + n > len(self.d):
            raise ValueError("CBOR tronqué")
        b = self.d[self.i:self.i + n]
        self.i += n
        return b

    def _arg(self, info: int) -> int | None:
        if info < 24:
            return info
        if info in (24, 25, 26, 27):
            return int.from_bytes(self._take(1 << (info - 24)), "big")
        if info == 31:
            return None  # longueur indéfinie
        raise ValueError("CBOR invalide")

    def decode(self, depth: int = 0):
        if depth > 40:
            raise ValueError("CBOR trop profond")
        ib = self._take(1)[0]
        major, info = ib >> 5, ib & 31
        if major == 7:
            if info == 20:
                return False
            if info == 21:
                return True
            if info in (22, 23):
                return None
            if info == 25:
                h = int.from_bytes(self._take(2), "big")
                return struct.unpack(">e", h.to_bytes(2, "big"))[0]
            if info == 26:
                return struct.unpack(">f", self._take(4))[0]
            if info == 27:
                return struct.unpack(">d", self._take(8))[0]
            if info == 31:
                raise StopIteration
            return info if info < 24 else self._take(1)[0]
        n = self._arg(info)
        if major == 0:
            return n
        if major == 1:
            return -1 - n
        if major in (2, 3):
            if n is None:
                parts = []
                while self.d[self.i] != 0xFF:
                    parts.append(self.decode(depth + 1))
                self.i += 1
                return (b"" if major == 2 else "").join(parts)
            raw = self._take(n)
            return raw if major == 2 else raw.decode("utf-8", errors="replace")
        if major == 4:
            out = []
            while n is None or len(out) < n:
                if n is None and self.d[self.i] == 0xFF:
                    self.i += 1
                    break
                out.append(self.decode(depth + 1))
            return out
        if major == 5:
            m: dict = {}
            count = 0
            while n is None or count < n:
                if n is None and self.d[self.i] == 0xFF:
                    self.i += 1
                    break
                k = self.decode(depth + 1)
                m[k if isinstance(k, (str, int)) else repr(k)] = self.decode(depth + 1)
                count += 1
            return m
        if major == 6:
            return self.decode(depth + 1)  # étiquette ignorée (ex. 18 = COSE_Sign1)
        raise ValueError("CBOR invalide")


def cbor_loads(data: bytes):
    try:
        return _Cbor(data).decode()
    except (ValueError, IndexError, StopIteration, struct.error):
        return None


# --------------------------------------------------------------------------- JUMBF / C2PA

def _boxes(buf: bytes, start: int, end: int):
    i = start
    while i + 8 <= end:
        size = int.from_bytes(buf[i:i + 4], "big")
        typ = buf[i + 4:i + 8].decode("latin-1")
        head = 8
        if size == 1:
            size, head = int.from_bytes(buf[i + 8:i + 16], "big"), 16
        elif size == 0:
            size = end - i
        if size < head or i + size > end:
            return
        yield typ, i + head, i + size
        i += size


def _superbox(buf: bytes, start: int, end: int, depth: int = 0) -> dict:
    node: dict = {"label": None, "children": [], "content": []}
    if depth > 12:
        return node
    for typ, s, e in _boxes(buf, start, end):
        if typ == "jumd" and e - s >= 17:
            toggles = buf[s + 16]
            if toggles & 0x02:
                z = buf.find(b"\x00", s + 17, e)
                node["label"] = buf[s + 17:z if z >= 0 else e].decode("utf-8", errors="replace")
        elif typ == "jumb":
            node["children"].append(_superbox(buf, s, e, depth + 1))
        else:
            node["content"].append((typ, buf[s:e]))
    return node


def _jpeg_jumbf(img: Image.Image) -> bytes | None:
    """Réassemble les segments APP11 (JPEG XT) qui portent la boîte JUMBF « c2pa »."""
    parts: dict[int, list[tuple[int, bytes]]] = {}
    for marker, payload in getattr(img, "applist", []):
        if marker != "APP11" or len(payload) < 16 or payload[:2] != b"JP":
            continue
        instance = int.from_bytes(payload[2:4], "big")
        seq = int.from_bytes(payload[4:8], "big")
        parts.setdefault(instance, []).append((seq, payload[8:]))
    for chunks in parts.values():
        chunks.sort()
        first = chunks[0][1]
        if b"jumdc2pa" not in first[:64]:
            continue
        # chaque segment suivant répète l'en-tête de boîte (LBox + TBox, 8 octets) : on le saute
        return first + b"".join(c[8:] for _, c in chunks[1:])
    return None


def _raw_jumbf(data: bytes) -> bytes | None:
    """PNG (chunk caBX), WebP, HEIF… : la boîte JUMBF est d'un seul tenant dans le fichier."""
    k = data.find(b"jumdc2pa")
    while k >= 0:
        start = k - 12  # [LBox jumb][TBox jumb][LBox jumd] « jumd »
        if start >= 0 and data[start + 4:start + 8] == b"jumb":
            size = int.from_bytes(data[start:start + 4], "big")
            if 16 < size <= min(MAX_C2PA, len(data) - start):
                return data[start:start + size]
        k = data.find(b"jumdc2pa", k + 1)
    return None


def _find(node: dict, prefix: str) -> list[dict]:
    return [c for c in node["children"] if (c["label"] or "").startswith(prefix)]


def _content(node: dict, typ: str) -> bytes | None:
    return next((b for t, b in node["content"] if t == typ), None)


def _assertion(node: dict):
    if (b := _content(node, "cbor")) is not None:
        return cbor_loads(b)
    if (b := _content(node, "json")) is not None:
        try:
            return json.loads(b.decode("utf-8", errors="replace"))
        except ValueError:
            return None
    return None


COSE_ALG = {-7: "ES256", -35: "ES384", -36: "ES512", -37: "PS256", -38: "PS384", -39: "PS512", -8: "Ed25519"}


def _signer(sig: dict) -> dict:
    cose = _assertion(sig)
    if not isinstance(cose, list) or len(cose) < 4:
        return {}
    prot = cbor_loads(cose[0]) if isinstance(cose[0], bytes) and cose[0] else {}
    prot = prot if isinstance(prot, dict) else {}
    unprot = cose[1] if isinstance(cose[1], dict) else {}
    out: dict = {}
    if prot.get(1) in COSE_ALG:
        out["algorithm"] = COSE_ALG[prot[1]]
    # x5chain : étiquette 33 (en-tête protégé) ou texte « x5chain » (en-tête non protégé, anciens manifestes)
    chain = prot.get(33) or unprot.get(33) or prot.get("x5chain") or unprot.get("x5chain")
    if "sigTst" in unprot or "sigTst2" in unprot:
        out["timestamped"] = True  # horodatage RFC 3161 présent (non vérifié)
    certs = chain if isinstance(chain, list) else [chain] if isinstance(chain, bytes) else []
    if certs and isinstance(certs[0], bytes):
        try:
            from cryptography import x509
            from cryptography.x509.oid import NameOID
            cert = x509.load_der_x509_certificate(certs[0])

            def name(n, oid):
                a = n.get_attributes_for_oid(oid)
                return a[0].value if a else None
            out.update({
                "common_name": name(cert.subject, NameOID.COMMON_NAME),
                "organization": name(cert.subject, NameOID.ORGANIZATION_NAME),
                "issuer": name(cert.issuer, NameOID.ORGANIZATION_NAME) or name(cert.issuer, NameOID.COMMON_NAME),
                "valid_from": cert.not_valid_before_utc.date().isoformat(),
                "valid_until": cert.not_valid_after_utc.date().isoformat(),
                "chain_length": len(certs),
            })
        except Exception:  # certificat illisible : on garde le reste du manifeste
            out["certificate"] = "illisible"
    return {k: v for k, v in out.items() if v is not None}


def _agent(v) -> str | None:
    if isinstance(v, str):
        return v
    if isinstance(v, dict):
        return " ".join(str(v[k]) for k in ("name", "version") if v.get(k)) or None
    return None


def read_c2pa(img: Image.Image, data: bytes) -> dict:
    """Manifeste C2PA (Content Credentials) : présent / absent, signataire déclaré, outil, actions. Non vérifié."""
    if img.format == "JPEG":
        buf = _jpeg_jumbf(img)
    else:
        buf = _raw_jumbf(data[:MAX_C2PA * 4])
    if not buf:
        return {"present": False}
    try:
        store = _superbox(buf, 8, len(buf))
    except (IndexError, ValueError):
        return {"present": True, "error": "manifeste illisible"}
    manifests = [c for c in store["children"] if c["label"]]
    if not manifests:
        return {"present": True, "error": "manifeste vide ou illisible"}
    active = manifests[-1]  # le manifeste actif est le dernier du magasin
    out: dict = {"present": True, "verified": False, "manifests": len(manifests), "label": active["label"]}
    claim_box = next(iter(_find(active, "c2pa.claim")), None)
    claim = _assertion(claim_box) if claim_box else None
    if isinstance(claim, dict):
        gen = claim.get("claim_generator")
        info = claim.get("claim_generator_info")
        if isinstance(info, list) and info:
            info = info[0]
        out["generator"] = _agent(gen) or _agent(info)
        for k in ("dc:title", "dc:format"):
            if claim.get(k):
                out[k.split(":")[1]] = str(claim[k])
    sig_box = next(iter(_find(active, "c2pa.signature")), None)
    if sig_box:
        out["signer"] = _signer(sig_box)
    actions, sources, ingredients = [], set(), 0
    for store_box in _find(active, "c2pa.assertions"):
        for a in store_box["children"]:
            label = a["label"] or ""
            if label.startswith("c2pa.ingredient"):
                ingredients += 1
            if not label.startswith("c2pa.actions"):
                continue
            body = _assertion(a)
            for act in (body or {}).get("actions", []) if isinstance(body, dict) else []:
                if not isinstance(act, dict):
                    continue
                src = act.get("digitalSourceType")
                if isinstance(src, str):
                    sources.add(src)
                actions.append({k: v for k, v in {
                    "action": act.get("action"), "software": _agent(act.get("softwareAgent")),
                    "when": act.get("when"), "source": src.rsplit("/", 1)[-1] if isinstance(src, str) else None,
                }.items() if v})
    out["actions"] = actions[:20]
    out["ingredients"] = ingredients
    out["digital_source_types"] = sorted(sources)
    return {k: v for k, v in out.items() if v not in (None, "", [])} | {"present": True, "verified": False}


# --------------------------------------------------------------------------- marqueurs d'IA générative

AI_SOURCES = {
    "trainedalgorithmicmedia": "média généré par un modèle entraîné (IA générative)",
    "compositewithtrainedalgorithmicmedia": "composition incluant des éléments générés par IA",
    "algorithmicmedia": "média produit par un algorithme (sans modèle entraîné)",
    "compositesynthetic": "composition incluant des éléments synthétiques",
}
AI_TOOLS = re.compile(r"midjourney|dall[\s·.\-]?e|firefly|stable[\s_-]?diffusion|novelai|comfyui|automatic1111|"
                      r"invokeai|leonardo\.ai|ideogram|imagen|gemini|chatgpt|openai|bing image creator|flux\.1|"
                      r"\bsdxl\b|grok|krea|runway", re.I)
PNG_AI_KEYS = {"parameters": "paramètres de génération (Stable Diffusion WebUI / Forge)",
               "prompt": "graphe de génération ComfyUI", "workflow": "workflow ComfyUI",
               "invokeai_metadata": "métadonnées InvokeAI", "sd-metadata": "métadonnées InvokeAI (ancien)",
               "Dream": "métadonnées InvokeAI (ancien)"}


def ai_markers(img: Image.Image, exif: dict, xmp: dict, iptc: dict, c2pa: dict) -> list[dict]:
    """Marqueurs déclaratifs d'IA générative trouvés dans le fichier (chaque entrée : où, quoi, extrait)."""
    found: list[dict] = []

    def add(where: str, what: str, value: str | None = None):
        item = {"where": where, "what": what}
        if value:
            item["value"] = value[:300]
        found.append(item)

    for src in ([xmp.get("Iptc4xmpExt:DigitalSourceType")] if xmp.get("Iptc4xmpExt:DigitalSourceType") else []) \
            + list(c2pa.get("digital_source_types", [])):
        if isinstance(src, list):
            src = " ".join(src)
        key = str(src).rstrip("/").rsplit("/", 1)[-1].lower()
        if key in AI_SOURCES:
            add("IPTC DigitalSourceType" if src in str(xmp.get("Iptc4xmpExt:DigitalSourceType")) else "C2PA",
                AI_SOURCES[key], str(src))
    text = getattr(img, "text", None) or {}
    if img.format == "PNG":
        for k, label in PNG_AI_KEYS.items():
            if k in text and str(text[k]).strip():
                add(f"PNG « {k} »", label, str(text[k]))
    for where, value in (("EXIF Software", exif.get("Software")), ("XMP CreatorTool", xmp.get("xmp:CreatorTool")),
                         ("IPTC Programme", iptc.get("Programme")), ("C2PA générateur", c2pa.get("generator")),
                         ("PNG Software", text.get("Software") if isinstance(text, dict) else None)):
        if isinstance(value, str) and AI_TOOLS.search(value):
            add(where, "outil d'IA générative cité", value)
    comment = exif.get("UserComment") or ""
    if "Steps:" in comment and "Sampler:" in comment:
        add("EXIF UserComment", "paramètres de génération (Stable Diffusion)", comment)
    for act in c2pa.get("actions", []):
        if isinstance(act.get("software"), str) and AI_TOOLS.search(act["software"]):
            add("C2PA action", f"action « {act.get('action', '?')} » par un outil d'IA", act["software"])
    seen, unique = set(), []
    for f in found:
        key = (f["where"], f["what"])
        if key not in seen:
            seen.add(key)
            unique.append(f)
    return unique
