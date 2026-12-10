"""Métadonnées étendues (XMP, IPTC, C2PA, marqueurs IA) : images générées avec Pillow, aucune requête."""
import asyncio
import datetime as dt
import io
import struct

import pytest
from PIL import Image, PngImagePlugin

from app.core import imint, imint_meta, store


@pytest.fixture(autouse=True)
def no_network(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "DB_PATH", tmp_path / "pandite.db")

    async def fake_geocode(lat, lon, client):
        return None
    monkeypatch.setattr(imint, "reverse_geocode", fake_geocode)


# --- encodeur CBOR minimal (tests seulement) ---
def cbor(v) -> bytes:
    def head(major, n):
        if n < 24:
            return bytes([major << 5 | n])
        for info, size in ((24, 1), (25, 2), (26, 4), (27, 8)):
            if n < 1 << (8 * size):
                return bytes([major << 5 | info]) + n.to_bytes(size, "big")
        raise ValueError
    if v is None:
        return b"\xf6"
    if isinstance(v, bool):
        return b"\xf5" if v else b"\xf4"
    if isinstance(v, int):
        return head(0, v) if v >= 0 else head(1, -1 - v)
    if isinstance(v, bytes):
        return head(2, len(v)) + v
    if isinstance(v, str):
        b = v.encode()
        return head(3, len(b)) + b
    if isinstance(v, list):
        return head(4, len(v)) + b"".join(cbor(x) for x in v)
    if isinstance(v, dict):
        return head(5, len(v)) + b"".join(cbor(k) + cbor(x) for k, x in v.items())
    raise TypeError(v)


def box(typ: bytes, payload: bytes) -> bytes:
    return struct.pack(">I", 8 + len(payload)) + typ + payload


C2PA_UUID = bytes.fromhex("6332706100110010800000aa00389b71")  # type du magasin : commence par « c2pa »


def superbox(label: str, *children: bytes, uuid: bytes = b"\x00" * 16) -> bytes:
    jumd = box(b"jumd", uuid + b"\x03" + label.encode() + b"\x00")  # toggles : requestable + label
    return box(b"jumb", jumd + b"".join(children))


def self_signed_der() -> bytes:
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Exemple Signataire"),
                      x509.NameAttribute(NameOID.ORGANIZATION_NAME, "Exemple Org")])
    now = dt.datetime(2025, 1, 1, tzinfo=dt.timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
            .serial_number(1).not_valid_before(now).not_valid_after(now + dt.timedelta(days=365))
            .sign(key, hashes.SHA256()))
    from cryptography.hazmat.primitives.serialization import Encoding
    return cert.public_bytes(Encoding.DER)


def c2pa_store(generator="ExempleGen/1.0", source="http://cv.iptc.org/newscodes/digitalsourcetype/trainedAlgorithmicMedia"):
    claim = superbox("c2pa.claim", box(b"cbor", cbor({"claim_generator": generator, "dc:format": "image/png"})))
    cose = [cbor({1: -7, 33: self_signed_der()}), {}, None, b"\x00" * 64]
    sig = superbox("c2pa.signature", box(b"cbor", b"\xd2" + cbor(cose)))  # étiquette 18 (COSE_Sign1)
    actions = superbox("c2pa.actions", box(b"cbor", cbor({"actions": [
        {"action": "c2pa.created", "digitalSourceType": source, "softwareAgent": {"name": "Exemple IA", "version": "2"}},
    ]})))
    assertions = superbox("c2pa.assertions", actions, superbox("c2pa.ingredient", box(b"cbor", cbor({}))))
    manifest = superbox("urn:uuid:00000000-0000-0000-0000-000000000000", assertions, claim, sig)
    return superbox("c2pa", manifest, uuid=C2PA_UUID)


def png_bytes(text: dict | None = None, extra_chunk: bytes | None = None) -> bytes:
    info = PngImagePlugin.PngInfo()
    for k, v in (text or {}).items():
        info.add_text(k, v)
    buf = io.BytesIO()
    Image.new("RGB", (32, 32), (10, 200, 30)).save(buf, "PNG", pnginfo=info)
    data = buf.getvalue()
    if extra_chunk:  # chunk caBX inséré avant IEND (CRC non vérifié par Pillow pour les chunks inconnus)
        import zlib
        chunk = struct.pack(">I", len(extra_chunk)) + b"caBX" + extra_chunk
        chunk += struct.pack(">I", zlib.crc32(b"caBX" + extra_chunk))
        iend = data.rfind(b"IEND") - 4
        data = data[:iend] + chunk + data[iend:]
    return data


XMP = """<x:xmpmeta xmlns:x="adobe:ns:meta/"><rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">
<rdf:Description xmlns:xmp="http://ns.adobe.com/xap/1.0/" xmlns:dc="http://purl.org/dc/elements/1.1/"
 xmlns:Iptc4xmpExt="http://iptc.org/std/Iptc4xmpExt/2008-02-29/" xmlns:photoshop="http://ns.adobe.com/photoshop/1.0/"
 xmlns:xmpMM="http://ns.adobe.com/xap/1.0/mm/" xmlns:stEvt="http://ns.adobe.com/xap/1.0/sType/ResourceEvent#"
 xmp:CreatorTool="Outil Exemple 3.1" photoshop:City="Villeinventée"
 Iptc4xmpExt:DigitalSourceType="http://cv.iptc.org/newscodes/digitalsourcetype/trainedAlgorithmicMedia">
<dc:creator><rdf:Seq><rdf:li>Auteur Fictif</rdf:li></rdf:Seq></dc:creator>
<xmpMM:History><rdf:Seq><rdf:li stEvt:action="saved" stEvt:softwareAgent="Retoucheur 2" stEvt:when="2025-01-02T10:00:00"/></rdf:Seq></xmpMM:History>
</rdf:Description></rdf:RDF></x:xmpmeta>"""


def jpeg_with_xmp(xmp: str = XMP) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (32, 32)).save(buf, "JPEG", xmp=xmp.encode())
    return buf.getvalue()


def test_xmp_fields_history_and_ai_source():
    img = Image.open(io.BytesIO(jpeg_with_xmp()))
    x = imint_meta.read_xmp(img)
    assert x["xmp:CreatorTool"] == "Outil Exemple 3.1" and x["dc:creator"] == "Auteur Fictif"
    assert x["photoshop:City"] == "Villeinventée"
    assert x["xmpMM:History"] == [{"action": "saved", "softwareAgent": "Retoucheur 2", "when": "2025-01-02T10:00:00"}]
    marks = imint_meta.ai_markers(img, {}, x, {}, {})
    assert any(m["where"] == "IPTC DigitalSourceType" and "IA" in m["what"] for m in marks)


def test_xmp_with_entities_is_refused():
    bomb = '<!DOCTYPE x [<!ENTITY a "aaaa">]>' + XMP
    assert "_error" in imint_meta.read_xmp(Image.open(io.BytesIO(jpeg_with_xmp(bomb))))


def test_png_generation_parameters_are_ai_markers():
    data = png_bytes({"parameters": "a cat\nSteps: 20, Sampler: Euler a", "Software": "ComfyUI"})
    d = asyncio.run(imint.analyze(data, None))
    wheres = {m["where"] for m in d["meta"]["ai_markers"]}
    assert "PNG « parameters »" in wheres and "PNG Software" in wheres
    assert d["meta"]["c2pa"] == {"present": False}


def test_plain_image_has_no_marker():
    d = asyncio.run(imint.analyze(png_bytes(), None))
    assert d["meta"]["ai_markers"] == [] and d["meta"]["c2pa"]["present"] is False
    assert "ne prouve rien" in d["meta"]["note"]


def test_c2pa_manifest_in_png_signer_and_actions():
    d = asyncio.run(imint.analyze(png_bytes(extra_chunk=c2pa_store()), None))
    c = d["meta"]["c2pa"]
    assert c["present"] is True and c["verified"] is False
    assert c["generator"] == "ExempleGen/1.0" and c["ingredients"] == 1
    assert c["signer"]["common_name"] == "Exemple Signataire" and c["signer"]["algorithm"] == "ES256"
    assert c["actions"][0]["action"] == "c2pa.created" and c["actions"][0]["software"] == "Exemple IA 2"
    assert any(m["where"] == "C2PA" for m in d["meta"]["ai_markers"])


def test_c2pa_in_jpeg_app11_segments_reassembled():
    jumbf = c2pa_store(source="http://cv.iptc.org/newscodes/digitalsourcetype/digitalCapture")
    half = len(jumbf) // 2
    first, second = jumbf[:half], jumbf[:8] + jumbf[half:]  # chaque segment répète l'en-tête de boîte
    segs = b""
    for seq, part in ((1, first), (2, second)):
        payload = b"JP" + (1).to_bytes(2, "big") + seq.to_bytes(4, "big") + part
        segs += b"\xff\xeb" + (len(payload) + 2).to_bytes(2, "big") + payload
    buf = io.BytesIO()
    Image.new("RGB", (16, 16)).save(buf, "JPEG")
    data = buf.getvalue()
    data = data[:2] + segs + data[2:]
    c = asyncio.run(imint.analyze(data, None))["meta"]["c2pa"]
    assert c["present"] and c["generator"] == "ExempleGen/1.0"
    assert c["digital_source_types"] == ["http://cv.iptc.org/newscodes/digitalsourcetype/digitalCapture"]


def test_broken_c2pa_does_not_break_analysis():
    d = asyncio.run(imint.analyze(png_bytes(extra_chunk=b"\x00\x00\x00\x20jumb\x00\x00\x00\x10jumdc2pa" + b"\xff" * 8), None))
    assert d["meta"]["c2pa"]["present"] is True


def test_cbor_decoder_bounds():
    assert imint_meta.cbor_loads(cbor({"a": [1, -2, "x", b"\x01"]})) == {"a": [1, -2, "x", b"\x01"]}
    assert imint_meta.cbor_loads(b"\x9f" * 100) is None  # trop profond / tronqué
    assert imint_meta.cbor_loads(b"\x5a\xff\xff\xff\xff") is None  # longueur hors fichier


def test_user_comment_sd_parameters():
    exif = Image.Exif()
    exif.get_ifd(0x8769)[0x9286] = b"UNICODE\x00" + "Steps: 30, Sampler: DPM".encode("utf-16-le")
    buf = io.BytesIO()
    Image.new("RGB", (16, 16)).save(buf, "JPEG", exif=exif)
    d = asyncio.run(imint.analyze(buf.getvalue(), None))
    assert "Steps: 30" in d["exif"]["UserComment"]
    assert any(m["where"] == "EXIF UserComment" for m in d["meta"]["ai_markers"])


def test_meta_values_are_json_safe():
    assert imint._jsonable({"a": b"\x00\x01", "b": [float("nan"), 1.5], 3: {"c": object}}) == \
        {"a": "<2 octets>", "b": [None, 1.5], "3": {"c": "<class 'object'>"}}
