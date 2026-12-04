"""Domaine -> empreinte du site web, lue comme le ferait un navigateur.

Requêtes envoyées (toutes publiques et standard, aucune exploration de chemins) :
- UNE requête GET vers https://domaine/ (repli http:// si https ne répond pas), redirections suivies une à une ;
- /robots.txt, /.well-known/security.txt (RFC 9116, repli /security.txt) et le sitemap annoncé
  (sinon /sitemap.xml) : fichiers faits pour être lus par des robots.

On en tire : serveur, technologies (en-têtes, cookies, meta generator, scripts connus), WAF / CDN,
en-têtes de sécurité présents ou absents, chaîne de redirections, titre, identifiants de suivi
(Google Analytics / Tag Manager : pivot vers d'autres sites du même propriétaire).
Les chemins listés dans robots.txt sont seulement affichés, jamais visités.
Protection SSRF : chaque hôte (et chaque redirection) doit résoudre vers des IP publiques.
"""
from __future__ import annotations

import html as htmllib
import re
from urllib.parse import urljoin, urlsplit

import httpx

from app.core import store
from app.core.icons import UA, _is_public_host
from app.core.models import InputType, Query, Result
from app.core.registry import module

TTL = 12 * 3600
MAX_PAGE = 600_000
MAX_TEXT = 200_000
MAX_LIST = 40
BROWSER = {"User-Agent": UA, "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
           "Accept-Language": "fr-FR,fr;q=0.9,en;q=0.8"}

SECURITY_HEADERS = {
    "strict-transport-security": "HSTS", "content-security-policy": "CSP", "x-frame-options": "X-Frame-Options",
    "x-content-type-options": "X-Content-Type-Options", "referrer-policy": "Referrer-Policy",
    "permissions-policy": "Permissions-Policy", "cross-origin-opener-policy": "COOP",
}

# (nom d'en-tête, fragment de valeur ou "" pour toute valeur, WAF / CDN)
WAF_HEADERS = [
    ("cf-ray", "", "Cloudflare"), ("server", "cloudflare", "Cloudflare"), ("x-amz-cf-id", "", "Amazon CloudFront"),
    ("x-amz-cf-pop", "", "Amazon CloudFront"), ("via", "cloudfront", "Amazon CloudFront"),
    ("server", "akamaighost", "Akamai"), ("akamai-grn", "", "Akamai"), ("x-akamai-transformed", "", "Akamai"),
    ("server", "akamai", "Akamai"), ("x-sucuri-id", "", "Sucuri"), ("server", "sucuri", "Sucuri"),
    ("x-iinfo", "", "Imperva Incapsula"), ("x-cdn", "imperva", "Imperva Incapsula"),
    ("x-cdn", "incapsula", "Imperva Incapsula"), ("x-fastly-request-id", "", "Fastly"),
    ("x-served-by", "cache-", "Fastly"), ("fastly-debug-digest", "", "Fastly"), ("x-azure-ref", "", "Azure Front Door"),
    ("x-msedge-ref", "", "Azure CDN"), ("x-vercel-id", "", "Vercel"), ("x-nf-request-id", "", "Netlify"),
    ("server", "netlify", "Netlify"), ("x-github-request-id", "", "GitHub Pages"), ("server", "ddos-guard", "DDoS-Guard"),
    ("server", "bunnycdn", "BunnyCDN"), ("server", "gcore", "G-Core"), ("x-77-cache", "", "CDN77"),
    ("x-cache", "cloudfront", "Amazon CloudFront"), ("server", "google frontend", "Google Cloud"),
    ("server", "gws", "Google"), ("x-goog-generation", "", "Google Cloud Storage"), ("server", "amazons3", "Amazon S3"),
    ("x-varnish", "", "Varnish"), ("server", "big-ip", "F5 BIG-IP"), ("x-wa-info", "", "F5 BIG-IP ASM"),
    ("x-denied-reason", "", "WAF (accès refusé)"), ("server", "stackpath", "StackPath"), ("x-hw", "", "StackPath"),
]

# (nom de cookie : préfixe en minuscules, technologie)
COOKIES = [
    ("phpsessid", "PHP"), ("jsessionid", "Java"), ("asp.net_sessionid", "ASP.NET"), ("aspsessionid", "ASP classique"),
    ("laravel_session", "Laravel"), ("xsrf-token", "Laravel / Angular"), ("ci_session", "CodeIgniter"),
    ("wordpress_", "WordPress"), ("wp-settings", "WordPress"), ("_shopify", "Shopify"), ("cart_sig", "Shopify"),
    ("__cf_bm", "Cloudflare"), ("cf_clearance", "Cloudflare"), ("awsalb", "AWS Load Balancer"),
    ("awselb", "AWS Load Balancer"), ("bigipserver", "F5 BIG-IP"), ("incap_ses", "Imperva Incapsula"),
    ("visid_incap", "Imperva Incapsula"), ("csrftoken", "Django"), ("django_language", "Django"),
    ("connect.sid", "Express (Node.js)"), ("_rails", "Ruby on Rails"), ("prestashop-", "PrestaShop"),
    ("frontend_cid", "Magento"), ("mage-", "Magento"), ("sess", "Drupal"),
    ("_wixsession", "Wix"), ("__hstc", "HubSpot"), ("_ga", "Google Analytics"),
    ("_fbp", "Facebook Pixel"), ("cookieconsent", "Cookie Consent"), ("didomi_token", "Didomi"),
    ("axeptio", "Axeptio"), ("ak_bmsc", "Akamai Bot Manager"), ("bm_sz", "Akamai Bot Manager"),
    ("__ddg", "DDoS-Guard"), ("sucuri_cloudproxy", "Sucuri"),
]

# (motif dans le HTML, technologie)
BODY = [
    (r"/wp-content/|/wp-includes/", "WordPress"), (r"cdn\.shopify\.com|Shopify\.theme", "Shopify"),
    (r"static\.wixstatic\.com|wix-bolt|_wixCIDX", "Wix"), (r"squarespace\.com|static1\.squarespace", "Squarespace"),
    (r"/sites/default/files|Drupal\.settings|drupal-settings-json", "Drupal"), (r"/media/jui/|/components/com_", "Joomla"),
    (r"__NEXT_DATA__|/_next/static", "Next.js"), (r"__NUXT__|/_nuxt/", "Nuxt"), (r"ng-version=", "Angular"),
    (r"data-reactroot|react-dom", "React"), (r"data-v-[0-9a-f]{8}|vue(\.min)?\.js", "Vue.js"),
    (r"gatsby-", "Gatsby"), (r"webflow\.(com|io)|data-wf-page", "Webflow"), (r"prestashop", "PrestaShop"),
    (r"Mage\.Cookies|/static/version\d+/frontend/", "Magento"), (r"googletagmanager\.com/gtm\.js", "Google Tag Manager"),
    (r"google-analytics\.com|googletagmanager\.com/gtag", "Google Analytics"), (r"connect\.facebook\.net", "Facebook Pixel"),
    (r"hotjar\.com", "Hotjar"), (r"matomo\.js|piwik\.js", "Matomo"), (r"plausible\.io/js", "Plausible"),
    (r"cdn\.jsdelivr\.net", "jsDelivr"), (r"cdnjs\.cloudflare\.com", "cdnjs"), (r"bootstrap(\.min)?\.(css|js)", "Bootstrap"),
    (r"recaptcha", "Google reCAPTCHA"), (r"hcaptcha\.com", "hCaptcha"),
    (r"challenges\.cloudflare\.com/turnstile", "Cloudflare Turnstile"), (r"js\.stripe\.com", "Stripe"),
    (r"paypal\.com/sdk", "PayPal"), (r"js\.hs-scripts\.com|js\.hsforms\.net", "HubSpot"),
    (r"widget\.intercom\.io", "Intercom"), (r"client\.crisp\.chat", "Crisp"), (r"static\.zdassets\.com", "Zendesk"),
    (r"ghost-(sdk|portal)", "Ghost"), (r"/typo3conf/|/typo3temp/", "TYPO3"),
]
JQUERY_RE = re.compile(r"jquery[.-]?(\d+\.\d+(?:\.\d+)?)?(?:\.min)?\.js", re.I)
TITLE_RE = re.compile(r"<title[^>]*>(.*?)</title>", re.S | re.I)
GENERATOR_RE = re.compile(r"""<meta[^>]+name=["']generator["'][^>]*content=["']([^"']+)""", re.I)
GENERATOR_RE2 = re.compile(r"""<meta[^>]+content=["']([^"']+)["'][^>]*name=["']generator["']""", re.I)
TRACKING_RE = re.compile(r"\b(UA-\d{4,10}-\d{1,4}|G-[A-Z0-9]{6,12}|GTM-[A-Z0-9]{4,9}|AW-\d{6,12}|ca-pub-\d{10,20})\b")
LOC_RE = re.compile(r"<loc>\s*([^<\s]+)\s*</loc>", re.I)


def server_info(headers: httpx.Headers) -> dict:
    out = {}
    for h in ("server", "x-powered-by", "x-aspnet-version", "x-aspnetmvc-version", "x-generator", "x-runtime",
              "x-drupal-cache", "x-shopify-stage", "x-wix-request-id", "via", "x-cache"):
        if headers.get(h):
            out[h] = headers[h][:120]
    return out


def header_tech(headers: httpx.Headers) -> list[str]:
    tech = []
    powered = headers.get("x-powered-by", "")
    for frag, name in (("php", "PHP"), ("asp.net", "ASP.NET"), ("express", "Express (Node.js)"), ("next.js", "Next.js"),
                       ("wp engine", "WP Engine"), ("plesk", "Plesk"), ("servlet", "Java Servlet")):
        if frag in powered.lower():
            tech.append(name)
    if headers.get("x-drupal-cache") or "drupal" in headers.get("x-generator", "").lower():
        tech.append("Drupal")
    if headers.get("x-shopify-stage"):
        tech.append("Shopify")
    if headers.get("x-wix-request-id"):
        tech.append("Wix")
    if headers.get("x-aspnet-version"):
        tech.append("ASP.NET")
    server = headers.get("server", "").lower()
    for frag, name in (("nginx", "nginx"), ("apache", "Apache"), ("microsoft-iis", "IIS"), ("litespeed", "LiteSpeed"),
                       ("caddy", "Caddy"), ("openresty", "OpenResty"), ("envoy", "Envoy"), ("gunicorn", "Gunicorn")):
        if frag in server:
            tech.append(name)
    return tech


def waf_cdn(headers: httpx.Headers) -> list[str]:
    found = []
    for name, frag, label in WAF_HEADERS:
        v = headers.get(name)
        if v is not None and frag in v.lower() and label not in found:
            found.append(label)
    return found


def cookie_names(set_cookies: list[str]) -> list[str]:
    return list(dict.fromkeys(c.split("=", 1)[0].strip() for c in set_cookies if "=" in c))


def cookie_tech(names: list[str]) -> list[str]:
    out = []
    for n in names:
        low = n.lower()
        for prefix, tech in COOKIES:
            if low.startswith(prefix):
                if prefix == "sess" and not re.match(r"s?sess[0-9a-f]{32}", low):
                    continue  # Drupal : SESS + 32 hex
                out.append(tech)
                break
    return list(dict.fromkeys(out))


def body_tech(page: str) -> list[str]:
    out = [name for pat, name in BODY if re.search(pat, page, re.I)]
    m = JQUERY_RE.search(page)
    if m:
        out.append(f"jQuery {m.group(1)}" if m.group(1) else "jQuery")
    return list(dict.fromkeys(out))


def generator(page: str) -> str | None:
    m = GENERATOR_RE.search(page) or GENERATOR_RE2.search(page)
    return htmllib.unescape(m.group(1)).strip()[:120] if m else None


def title(page: str) -> str | None:
    m = TITLE_RE.search(page)
    return " ".join(htmllib.unescape(m.group(1)).split())[:150] or None if m else None


def tracking_ids(page: str) -> list[str]:
    return list(dict.fromkeys(TRACKING_RE.findall(page)))[:MAX_LIST]


def security_headers(headers: httpx.Headers, https: bool) -> tuple[list[str], list[str]]:
    present, missing = [], []
    for h, label in SECURITY_HEADERS.items():
        if h == "strict-transport-security" and not https:
            missing.append(label + " (site en http)")
        elif headers.get(h):
            present.append(label)
        else:
            missing.append(label)
    return present, missing


def parse_robots(text: str) -> dict:
    disallow, allow, sitemaps = [], [], []
    for line in text.splitlines():
        key, _, val = line.split("#", 1)[0].partition(":")
        key, val = key.strip().lower(), val.strip()
        if not val:
            continue
        if key == "disallow":
            disallow.append(val)
        elif key == "allow":
            allow.append(val)
        elif key == "sitemap":
            sitemaps.append(val)
    return {"disallow": list(dict.fromkeys(disallow))[:MAX_LIST], "disallow_count": len(set(disallow)),
            "sitemaps": list(dict.fromkeys(sitemaps))[:10]}


def parse_security_txt(text: str) -> dict:
    out: dict[str, list[str]] = {}
    for line in text.splitlines():
        key, _, val = line.partition(":")
        key = key.strip().lower()
        if key in ("contact", "expires", "policy", "acknowledgments", "preferred-languages", "hiring", "canonical",
                   "encryption") and val.strip():
            out.setdefault(key, []).append(val.strip())
    return out


def looks_like_text(r: httpx.Response, body: bytes) -> bool:
    """Un 200 « page d'accueil » renvoyé pour tout chemin inconnu n'est pas un robots.txt."""
    ctype = r.headers.get("content-type", "").lower()
    return "html" not in ctype and not body.lstrip()[:15].lower().startswith((b"<!doctype", b"<html"))


async def fetch(client: httpx.AsyncClient, url: str, limit: int) -> tuple[list[str], httpx.Response, bytes] | None:
    """GET (comme un navigateur) avec redirections vérifiées une à une. (chaîne d'URL, réponse, octets) ou None."""
    chain = [url]
    for _ in range(6):
        parts = urlsplit(url)
        if parts.scheme not in ("http", "https") or not parts.hostname or not await _is_public_host(parts.hostname):
            return None
        async with client.stream("GET", url, headers=BROWSER, follow_redirects=False, timeout=12) as r:
            if r.is_redirect and "location" in r.headers:
                url = urljoin(url, r.headers["location"])
                chain.append(url)
                continue
            buf = bytearray()
            async for chunk in r.aiter_bytes():
                buf += chunk
                if len(buf) >= limit:
                    break
            return chain, r, bytes(buf[:limit])
    return None


def decode(raw: bytes, r: httpx.Response) -> str:
    enc = r.charset_encoding or "utf-8"
    try:
        return raw.decode(enc, errors="replace")
    except LookupError:
        return raw.decode("utf-8", errors="replace")


async def _text_file(client: httpx.AsyncClient, url: str, limit: int = MAX_TEXT) -> str | None:
    try:
        got = await fetch(client, url, limit)
    except httpx.HTTPError:
        return None
    if not got or got[1].status_code != 200 or not looks_like_text(got[1], got[2]):
        return None
    return decode(got[2], got[1])


def analyze_page(chain: list[str], r: httpx.Response, raw: bytes) -> dict:
    page = decode(raw, r)
    final = chain[-1]
    cookies = cookie_names(r.headers.get_list("set-cookie"))
    tech = header_tech(r.headers) + cookie_tech(cookies) + body_tech(page)
    gen = generator(page)
    if gen:
        tech.insert(0, gen)
    present, missing = security_headers(r.headers, final.startswith("https://"))
    data: dict = {"url_finale": final, "http_status": r.status_code}
    if len(chain) > 1:
        data["redirections"] = chain
    if title(page):
        data["titre"] = title(page)
    if server_info(r.headers):
        data["serveur"] = server_info(r.headers)
    if gen:
        data["generator"] = gen
    if tech:
        data["technologies"] = list(dict.fromkeys(tech))[:MAX_LIST]
    if waf_cdn(r.headers):
        data["waf_cdn"] = waf_cdn(r.headers)
    if cookies:
        data["cookies"] = cookies[:MAX_LIST]
    data["entetes_securite_presents"] = present
    data["entetes_securite_absents"] = missing
    ids = tracking_ids(page)
    if ids:
        data["identifiants_de_suivi"] = ids
    if r.status_code in (403, 429, 503) and data.get("waf_cdn"):
        data["note"] = "page d'accueil bloquée par un WAF / anti-bot : technologies probablement incomplètes"
    return data


async def fingerprint(client: httpx.AsyncClient, domain: str) -> dict | None:
    got = None
    for scheme in ("https", "http"):
        try:
            got = await fetch(client, f"{scheme}://{domain}/", MAX_PAGE)
        except httpx.HTTPError:
            got = None
        if got:
            break
    if not got:
        return None
    data = analyze_page(*got)
    parts = urlsplit(data["url_finale"])
    origin = f"{parts.scheme}://{parts.netloc}"

    robots = await _text_file(client, origin + "/robots.txt")
    sitemaps: list[str] = []
    if robots is not None:
        rb = parse_robots(robots)
        sitemaps = rb.pop("sitemaps")
        data["robots_txt"] = rb
    sec = await _text_file(client, origin + "/.well-known/security.txt")
    if sec is None:
        sec = await _text_file(client, origin + "/security.txt")
    parsed_sec = parse_security_txt(sec) if sec else {}
    if parsed_sec:
        data["security_txt"] = parsed_sec
    sm_url = sitemaps[0] if sitemaps else origin + "/sitemap.xml"
    sm = await _text_file(client, sm_url, 1_000_000)
    if sm and "<loc>" in sm.lower():
        locs = LOC_RE.findall(sm)
        data["sitemap"] = {"url": sm_url, "entrees": len(locs), "exemples": locs[:10]}
        if len(sitemaps) > 1:
            data["sitemap"]["autres"] = sitemaps[1:]
    elif sitemaps:
        data["sitemap"] = {"annonces": sitemaps}
    return data


@module(name="web_fingerprint", inputs={InputType.DOMAIN}, timeout=45,
        description="Empreinte du site : serveur, technologies, WAF/CDN, en-têtes de sécurité, robots.txt, security.txt, sitemap")
async def run(query: Query, client: httpx.AsyncClient) -> list[Result]:
    domain = query.value
    base = dict(module="web_fingerprint", platform=f"Site web {domain}", category="info", domain=domain,
                url=f"https://{domain}/")
    data = await store.cache_get("web_fingerprint", domain)
    if data is None:
        data = await fingerprint(client, domain)
        if data is None:
            return [Result(**base, exists=None,
                           error="site injoignable (connexion refusée, timeout, ou hôte non public)")]
        await store.cache_set("web_fingerprint", domain, data, TTL)
    return [Result(**base, exists=True, data=data)]
