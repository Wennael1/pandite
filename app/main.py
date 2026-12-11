"""Application FastAPI : API + page web."""
from __future__ import annotations

import asyncio
import json
import logging
import time
from datetime import datetime, timezone
from concurrent.futures import ThreadPoolExecutor
from contextlib import aclosing, asynccontextmanager
from pathlib import Path
from typing import Annotated, Literal

import httpx
from anyio import CancelScope
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi import Path as PathParam, Query as QueryParam
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from starlette.datastructures import UploadFile
from starlette.formparsers import FormParser, MultiPartException, MultiPartParser

from app.ai_routes import router as ai_router
from app.auth_routes import router as auth_router
from app.auth_routes import secure_cookie
from app.dork_routes import router as dork_router
from app.evidence_routes import router as evidence_router
from app.investigation_routes import router as investigation_router
from app.persona_routes import router as persona_router
from app.core import access, audit, auth, config, ghunt, imint, imint_context, report_pdf, store, wikimedia
from app.core.exclusions import EXCLUDED_SITES
from app.core.observations import observe
from app.core.http import install_shared_ssl_context
from app.core.icons import get_icon, purge_icons
from app.core.inputs import parse_input
from app.core.models import InputType, Pivot, Query, Result
from app.core.registry import discover, modules_for
from app.core.request_limits import install_request_limits
from app.core.investigation import investigate
from app.core.status import INFO_MODULES, LINK_MODULES
from app.core.sessions import COOKIE, KEYS, OAUTH_KEY_LABELS, Session, SessionActivity, migrate_secrets, new_sid, set_current, valid_sid

logging.basicConfig(level=logging.INFO)
install_shared_ssl_context()
STATIC = Path(__file__).parent / "static"
PURGE_INTERVAL = 3600
access.check_uvicorn_cli()


def purge_expired() -> None:
    store.purge()
    purge_icons()
    imint.image_history.purge()


async def periodic_purge(stop: asyncio.Event) -> None:
    while True:
        try:
            await asyncio.wait_for(stop.wait(), timeout=PURGE_INTERVAL)
            return
        except TimeoutError:
            try:
                await asyncio.to_thread(purge_expired)
            except Exception:
                logging.getLogger(__name__).exception("échec de la purge des données expirées")
TOOLS_FILE = STATIC.parent / "resources" / "tools.json"


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.tools = json.loads(TOOLS_FILE.read_text(encoding="utf-8"))
    # threads : DNS de httpx + modules synchrones (curl_cffi de user-scanner) ; 20 par défaut, affamé sinon
    executor = ThreadPoolExecutor(max_workers=128, thread_name_prefix="pandite")
    asyncio.get_running_loop().set_default_executor(executor)
    stop = asyncio.Event()
    janitor = None
    try:
        install_request_limits()
        discover()
        migrate_secrets()
        store.init()
        await store.run(auth.initialize)
        purge_icons(legacy=True)
        janitor = asyncio.create_task(periodic_purge(stop))
        async with httpx.AsyncClient(timeout=15, follow_redirects=True) as client:
            app.state.client = client
            yield
    finally:
        stop.set()
        if janitor is not None:
            await janitor
        executor.shutdown(wait=False, cancel_futures=True)


app = FastAPI(title="PANDITE", lifespan=lifespan)
app.add_middleware(SessionActivity)
app.include_router(auth_router)
app.mount("/static", StaticFiles(directory=STATIC), name="static")


# en-têtes ajoutés à toutes les réponses :
# - no-referrer : un clic vers un profil trouvé ne transmet pas l'adresse de la page (qui peut contenir la cible) ;
# - nosniff / DENY : pas d'interprétation hasardeuse des fichiers, pas d'affichage dans une page tierce.
SECURITY_HEADERS = {"Referrer-Policy": "no-referrer", "X-Content-Type-Options": "nosniff", "X-Frame-Options": "DENY"}


PUBLIC_PATHS = {
    "/connexion", "/mentions-legales", "/api/connexion",
    "/static/style.css", "/static/comptes.css", "/static/theme.js", "/static/auth.js",
    "/static/connexion.js", "/static/legal.js",
    "/static/theme.css", "/static/shell.js",
    "/static/fonts/InterVariable.woff2", "/static/fonts/JetBrainsMonoVariable.woff2",
}


@app.middleware("http")
async def session_cookie(request: Request, call_next):
    """Vérifie l'accès avant d'ouvrir la session des comptes et de l'accord du visiteur."""
    path = request.scope["path"]
    if path in PUBLIC_PATHS:
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-cache" if path.startswith("/static/") else "no-store"
    else:
        state = await store.run(auth.state, request.cookies.get(auth.COOKIE))
        setup = not state.has_password and access.requires_setup(request.scope.get("server"))
        if setup or (state.enabled and not state.authenticated):
            if path == "/api" or path.startswith("/api/"):
                response = JSONResponse({"detail": "Connexion requise."}, status_code=401)
            else:
                response = RedirectResponse("/connexion", status_code=303)
        else:
            sid = request.cookies.get(COOKIE)
            is_new = not valid_sid(sid)
            if is_new:
                sid = new_sid()
            request.state.session = Session(sid)
            set_current(request.state.session)
            response = await call_next(request)
            if is_new and not (request.method == "DELETE" and path == "/api/me"):
                response.set_cookie(COOKIE, sid, max_age=365 * 86400, httponly=True, samesite="lax",
                                    secure=secure_cookie(request))
        response.headers.setdefault("Cache-Control", "no-store")
    for name, value in SECURITY_HEADERS.items():
        response.headers.setdefault(name, value)
    return response


class SearchRequest(BaseModel):
    query: str
    mode: Literal["simple", "advanced"] = "simple"
    type: InputType | None = None  # None = détection automatique
    # None = tous les modules actifs
    modules: list[Annotated[str, Field(min_length=1, max_length=100)]] | None = Field(default=None, max_length=150)
    hypothesis: bool = False  # lancement manuel d’un pivot proposé
    ancestor_keys: list[Annotated[str, Field(min_length=1, max_length=500)]] = Field(default_factory=list, max_length=100)


class SearchResponse(BaseModel):
    query: Query
    modules: list[str]
    results: list[Result]
    proposed_pivots: list[Pivot] = Field(default_factory=list)
    history_id: int | None = None  # recherche rangée dans l'historique (journal d'audit, comparaison)


def require_terms(request: Request) -> None:
    """Aucune recherche tant que le visiteur n'a pas accepté les conditions d'utilisation (usage légal)."""
    if not request.state.session.terms_accepted():
        raise HTTPException(status_code=403, detail="conditions d'utilisation non acceptées : "
                                                    "acceptez-les sur la page d'accueil avant toute recherche")


app.include_router(persona_router, dependencies=[Depends(require_terms)])
app.include_router(dork_router, dependencies=[Depends(require_terms)])
app.include_router(evidence_router, dependencies=[Depends(require_terms)])
app.include_router(investigation_router)
app.include_router(ai_router, dependencies=[Depends(require_terms)])


def _prepare(req: SearchRequest):
    if len(req.query) > 500:
        raise HTTPException(422, "La cible doit contenir au maximum 500 caractères.")
    try:
        query = parse_input(req.query, req.type)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))
    only = set(req.modules) if req.modules else None
    return query, modules_for(query.type, only), only


@app.get("/", include_in_schema=False)
async def index(request: Request):
    session = request.state.session
    google = "connected" if session.google() else "available" if ghunt.available() else ""
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    html = html.replace('data-google=""', f'data-google="{google}"', 1)
    if session.terms_accepted():
        html = html.replace('data-terms-accepted="false"', 'data-terms-accepted="true"', 1)
    return HTMLResponse(html)


@app.get("/outils", include_in_schema=False)
async def tools_page():
    return FileResponse(STATIC / "outils.html")


@app.get("/dorks", include_in_schema=False)
async def dorks_page():
    return FileResponse(STATIC / "dorks.html")


@app.get("/personas", include_in_schema=False)
async def personas_page():
    return FileResponse(STATIC / "personas.html")


@app.get("/historique", include_in_schema=False)
async def history_page():
    return FileResponse(STATIC / "historique.html")


@app.get("/rapport", include_in_schema=False)
async def report_page():
    return FileResponse(STATIC / "rapport.html")


@app.get("/modules", include_in_schema=False)
async def modules_page():
    return FileResponse(STATIC / "modules.html")


@app.get("/api/tools")
async def tools_catalog(request: Request):
    return request.app.state.tools


@app.get("/api/icon/{domain}", include_in_schema=False)
async def icon(domain: str, request: Request):
    require_terms(request)
    got = await get_icon(domain)
    if not got:
        raise HTTPException(status_code=404)
    data, media_type = got
    return Response(data, media_type=media_type, headers={
        "Cache-Control": "private, no-store",
        # un SVG tiers ouvert directement ne doit rien pouvoir exécuter sur notre origine
        "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; sandbox",
        "X-Content-Type-Options": "nosniff",
    })


@app.post("/api/detect")
async def detect_private(req: SearchRequest):
    return await detect(req.query, req.type)


@app.get("/api/detect")
async def detect(q: str, type: InputType | None = None):
    """Type détecté pour l'aperçu de l'interface (même logique que la recherche)."""
    if len(q) > 500:
        return {"type": None, "error": "La cible doit contenir au maximum 500 caractères."}
    try:
        query = parse_input(q, type)
    except ValueError as e:
        return {"type": None, "error": str(e)}
    return {"type": query.type, "value": query.value, "keyword": query.keyword}


def _account_need(account: str, optional: bool = False) -> dict | None:
    """Compte ou clé du visiteur dont le module se sert (page Modules : lien vers « Mes comptes »)."""
    if not account:
        return None
    labels = {"google": "Compte Google", wikimedia.ACCOUNT: "Contact Wikimedia"}
    label = labels.get(account) or KEYS.get(account, (account,))[0]
    return {"name": account, "label": label, "required": not optional}


@app.get("/api/modules")
async def list_modules():
    return [
        {"name": m.name, "inputs": sorted(i.value for i in m.inputs), "enabled": m.enabled,
         "timeout": m.timeout, "description": m.description,
         "category": "link" if m.name in LINK_MODULES else "info" if m.name in INFO_MODULES else "account",
         "account": _account_need(m.account, m.account_optional)}
        for m in discover().values()
    ] + [
        # analyse d'image : traitement à part (POST /api/image), listé ici pour que l'interface l'affiche
        {"name": name, "inputs": ["image"], "enabled": True, "timeout": 30, "description": desc,
         "category": "info", "account": _account_need(wikimedia.ACCOUNT) if name == "image_nearby" else None}
        for name, desc in imint.COMPONENTS
    ]


def _apply_confirmations(results: list[Result], confirmations: dict) -> None:
    for r in results:
        c = confirmations.get(r.data.get("_id"))
        if c:
            r.confirmation, r.confirmation_reason = c["level"], c["reason"]


def _count_levels(summary: dict[str, int], confirmations: dict) -> None:
    """Résumé gardé dans l'historique : nombre de comptes par niveau de confirmation."""
    for c in confirmations.values():
        summary[c["level"]] = summary.get(c["level"], 0) + 1


def _relaunch(req: SearchRequest, query: Query) -> dict:
    return {"query": query.raw, "type": req.type, "mode": req.mode, "modules": req.modules,
            "keyword": query.keyword, "hypothesis": req.hypothesis, "ancestor_keys": req.ancestor_keys}


@app.post("/api/search", response_model=SearchResponse)
async def search(req: SearchRequest, request: Request):
    require_terms(request)
    query, specs, only = _prepare(req)
    session = request.state.session
    set_current(session)
    results: list[Result] = []
    modules = [s.name for s in specs]
    summary: dict[str, int] = {}
    started, t0 = time.time(), time.monotonic()
    proposed = []
    journal: list[dict] = []
    unshown: list[Result] = []
    audit.search_log.set(journal)
    events = investigate(query, specs, app.state.client, only, hypothesis=req.hypothesis,
                         ancestor_keys=req.ancestor_keys, record_health=True, unshown_observations=unshown)
    async with aclosing(events):
        async for ev in events:
            if ev.kind == "module":
                results.extend(ev.payload["results"])
            elif ev.kind == "confirm":
                results.extend(ev.payload["late_results"])
                proposed = ev.payload["proposed_pivots"]
                _count_levels(summary, ev.payload["confirmations"])
                _apply_confirmations(results, ev.payload["confirmations"])
            elif ev.kind == "pivots":
                modules += ev.payload["modules"]
    elapsed = round(time.monotonic() - t0, 2)
    response = SearchResponse(query=query, modules=modules, results=results, proposed_pivots=proposed)
    payload = response.model_dump(mode="json", exclude={"history_id"})
    payload.update(elapsed=elapsed, hypothesis=req.hypothesis, ancestor_keys=req.ancestor_keys)
    response.history_id = await store.history_add(session.sid, query.value, query.type.value, started, elapsed,
                                                  summary, journal, observe(results + unshown),
                                                  relaunch=_relaunch(req, query), results=payload)
    return response


class SearchStream(StreamingResponse):
    async def stream_response(self, send):
        try:
            await super().stream_response(send)
        finally:
            # La déconnexion peut survenir pendant l'envoi d'un lot, générateur suspendu.
            with CancelScope(shield=True):
                await self.body_iterator.aclose()


@app.post("/api/search/stream")
async def search_stream(req: SearchRequest, request: Request):
    """NDJSON : `start`, puis `module` (un par module terminé), `pivots` (relances lancées),
    `confirm` (confirmations finales), et `done`."""
    require_terms(request)
    query, specs, only = _prepare(req)
    session = request.state.session

    async def gen():
        set_current(session)  # le générateur tourne hors du contexte de la requête
        loop = asyncio.get_running_loop()
        t0, started = loop.time(), time.time()
        summary: dict[str, int] = {}
        journal: list[dict] = []
        audit.search_log.set(journal)  # chaque exécution de module y ajoute son entrée (runner.py)
        collected: list[Result] = []
        unshown: list[Result] = []
        finished = False
        snapshot = {"query": query.model_dump(mode="json"), "modules": [s.name for s in specs],
                    "hypothesis": req.hypothesis, "ancestor_keys": req.ancestor_keys, "module_elapsed": {}}
        try:
            yield json.dumps({"type": "start", "query": query.model_dump(mode="json"),
                              "modules": [s.name for s in specs]}) + "\n"
            async with aclosing(_stream_events(req, query, specs, only, loop, t0, summary, collected, unshown, snapshot)) as lines:
                async for line in lines:
                    yield line
            finished = True
        finally:
            if not finished:
                # Recherche annulée (navigateur fermé, bouton Annuler) : rangée quand même, marquée « annulée ».
                with CancelScope(shield=True):
                    await store.history_add(session.sid, query.value, query.type.value, started,
                                            round(loop.time() - t0, 2), summary, journal, observe(collected + unshown),
                                            cancelled=True, relaunch=_relaunch(req, query))
        elapsed = round(loop.time() - t0, 2)
        snapshot.update(elapsed=elapsed, results=[r.model_dump(mode="json") for r in collected])
        with CancelScope(shield=True):
            history_id = await store.history_add(session.sid, query.value, query.type.value, started, elapsed, summary,
                                                 journal, observe(collected + unshown), relaunch=_relaunch(req, query),
                                                 results=snapshot)
        yield json.dumps({"type": "done", "elapsed": elapsed, "history_id": history_id}) + "\n"

    return SearchStream(gen(), media_type="application/x-ndjson")


async def _stream_events(req, query, specs, only, loop, t0, summary, collected, unshown, snapshot):
    """Lignes NDJSON `module`, `pivots` et `confirm` d'une enquête (voir search_stream)."""
    events = investigate(query, specs, app.state.client, only, hypothesis=req.hypothesis,
                         ancestor_keys=req.ancestor_keys, record_health=True, unshown_observations=unshown)
    async with aclosing(events):
        async for ev in events:
            if ev.kind == "pivots":
                snapshot["modules"].extend(ev.payload["modules"])
                snapshot["pivots"] = ev.payload["pivots"]
            if ev.kind == "confirm":
                snapshot.update({key: ev.payload[key] for key in ("pivots", "proposed_pivots", "incomplete")
                                 if key in ev.payload})
                _count_levels(summary, ev.payload["confirmations"])
                collected.extend(ev.payload["late_results"])
                _apply_confirmations(collected, ev.payload["confirmations"])
                ev.payload["late_results"] = [r.model_dump(mode="json") for r in ev.payload["late_results"]]
            if ev.kind == "module":
                collected.extend(ev.payload["results"])
                snapshot["module_elapsed"][ev.payload["module"]] = ev.payload["elapsed"]
                yield json.dumps({"type": "module", "module": ev.payload["module"],
                                  "elapsed": round(loop.time() - t0, 2),
                                  "results": [r.model_dump(mode="json") for r in ev.payload["results"]]}) + "\n"
            else:
                yield json.dumps({"type": ev.kind, **ev.payload}) + "\n"


@app.get("/api/health/sites")
async def health_sites():
    return {"days": store.SITE_HEALTH_DAYS, "sites": await store.site_health()}


@app.get("/api/history")
async def history(request: Request, limit: Annotated[int, QueryParam(ge=1, le=500)] = 50,
                  offset: Annotated[int, QueryParam(ge=0, le=2**63 - 1)] = 0):
    """Recherches passées de CE navigateur seulement (les plus récentes d'abord)."""
    return await store.history_list(request.state.session.sid, limit, offset)


@app.get("/api/history/{history_id}/results")
async def history_results(history_id: Annotated[int, PathParam(ge=1, le=2**63 - 1)], request: Request):
    payload = await store.history_results(request.state.session.sid, history_id)
    if payload is None:
        raise HTTPException(404, "Résultats introuvables dans votre historique.")
    return {**payload, "history_id": history_id}


@app.get("/api/history/{history_id}/relaunch")
async def history_relaunch(history_id: Annotated[int, PathParam(ge=1, le=2**63 - 1)], request: Request):
    require_terms(request)
    row = await store.history_get(request.state.session.sid, history_id)
    if row is None:
        raise HTTPException(404, "Recherche introuvable.")
    return row["relaunch"] or {"query": row["query"], "type": row["type"], "mode": "simple"}


@app.delete("/api/history/{history_id}", status_code=204)
async def history_delete(history_id: Annotated[int, PathParam(ge=1, le=2**63 - 1)], request: Request):
    """Supprime une recherche de l'historique de CE navigateur (et son journal d'audit)."""
    if not await store.history_delete(request.state.session.sid, history_id):
        raise HTTPException(status_code=404, detail="recherche introuvable")
    return Response(status_code=204)


class ReportPdfRequest(BaseModel):
    html: str = Field(max_length=report_pdf.MAX_HTML)
    title: str = Field("", max_length=200)
    classification: str = Field("", max_length=100)


@app.post("/api/report/pdf")
async def report_to_pdf(req: ReportPdfRequest, request: Request):
    """Rapport (HTML fabriqué par l'interface) -> PDF A4, rendu hors ligne par Chromium."""
    require_terms(request)
    if not report_pdf.available():
        raise HTTPException(status_code=503, detail="Chromium n'est pas installé sur le serveur")
    try:
        pdf = await asyncio.wait_for(report_pdf.html_to_pdf(req.html, req.title, req.classification), 60)
    except Exception as e:
        logging.getLogger(__name__).exception("échec du rapport PDF")
        raise HTTPException(status_code=502, detail=f"génération du PDF impossible ({type(e).__name__})")
    return Response(pdf, media_type="application/pdf",
                    headers={"Content-Disposition": 'attachment; filename="rapport-osint.pdf"'})


# ---------- Cadre légal : conditions d'utilisation, mentions, effacement des données ----------

@app.get("/mentions-legales", include_in_schema=False)
async def legal_page():
    return FileResponse(STATIC / "mentions-legales.html")


@app.get("/api/terms")
async def terms_state(request: Request):
    return {"accepted": request.state.session.terms_accepted(), "version": config.TERMS_VERSION,
            "history_days": config.HISTORY_DAYS,
            "excluded_sites": {name: sorted(sites) for name, sites in EXCLUDED_SITES.items()}}


@app.post("/api/terms")
async def accept_terms(request: Request):
    request.state.session.accept_terms(datetime.now(timezone.utc).isoformat(timespec="seconds"))
    return {"accepted": True, "version": config.TERMS_VERSION}


@app.delete("/api/me")
async def erase_me(request: Request):
    """Droit à l'effacement : historique, personas, contact Wikimedia, clés, session Google et accord."""
    session: Session = request.state.session
    await store.session_delete(session.sid)
    session.erase()
    imint.image_history.erase(session.sid)
    response = Response(status_code=204)
    response.delete_cookie(COOKIE, httponly=True, samesite="lax", secure=secure_cookie(request))
    return response


# ---------- « Mes comptes » : comptes et clés du visiteur ----------

@app.get("/comptes", include_in_schema=False)
async def accounts_page():
    return FileResponse(STATIC / "comptes.html")


@app.get("/api/account")
async def account(request: Request):
    """État des connexions du visiteur ; les secrets ne sont jamais renvoyés."""
    s: Session = request.state.session
    keys = s.keys()
    return {
        "google": s.google(),
        "ghunt_available": ghunt.available(),
        "keys": [{"name": n, "label": label, "help_url": url, "why": why, "set": n in keys, "testable": n == "github",
                  "client_label": OAUTH_KEY_LABELS.get(n)}
                 for n, (label, url, why) in KEYS.items()],
    }


class GoogleLogin(BaseModel):
    token: str


@app.post("/api/account/google")
async def google_login(body: GoogleLogin, request: Request):
    require_terms(request)
    if not body.token.strip():
        raise HTTPException(status_code=422, detail="collez le code GHunt Companion ou le jeton oauth2_4/…")
    result = await ghunt.login(request.state.session, body.token)
    if not result.get("ok"):
        raise HTTPException(status_code=400, detail=result.get("error") or "connexion refusée")
    return {"email": result.get("email"), "name": result.get("name")}


@app.delete("/api/account/google")
async def google_logout(request: Request):
    request.state.session.forget_google()
    return {"ok": True}


class KeyValue(BaseModel):
    value: str


WIKIMEDIA_CONTACT_PATH = "/api/account/wikimedia"


@app.get(WIKIMEDIA_CONTACT_PATH, dependencies=[Depends(require_terms)])
async def wikimedia_contact(request: Request):
    return wikimedia.contact_status(request.state.session.wikimedia_contact())


@app.put(WIKIMEDIA_CONTACT_PATH, dependencies=[Depends(require_terms)])
async def save_wikimedia_contact(body: KeyValue, request: Request):
    try:
        contact = wikimedia.validate_contact(body.value)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    request.state.session.set_wikimedia_contact(contact)
    return wikimedia.contact_status(contact)


@app.delete(WIKIMEDIA_CONTACT_PATH, dependencies=[Depends(require_terms)])
async def delete_wikimedia_contact(request: Request):
    request.state.session.set_wikimedia_contact(None)
    return wikimedia.contact_status(None)


@app.put("/api/account/keys/{name}")
async def set_key(name: str, body: KeyValue, request: Request):
    if name not in KEYS:
        raise HTTPException(status_code=404, detail="clé inconnue")
    if len(body.value) > 1024:
        raise HTTPException(422, "La clé doit contenir au maximum 1 024 caractères.")
    value = body.value.strip()
    if any(not char.isascii() or not char.isprintable() or char.isspace() for char in value):
        raise HTTPException(422, "La clé doit contenir uniquement des caractères ASCII imprimables, sans espace.")
    if value and name in OAUTH_KEY_LABELS and (value.count(":") != 1 or not all(value.split(":"))):
        raise HTTPException(422, "Renseignez l’identifiant et le secret du client.")
    request.state.session.set_key(name, value or None)
    return {"ok": True}


@app.post("/api/account/keys/github/test")
async def test_github_key(request: Request):
    require_terms(request)
    session = request.state.session
    token = session.key("github")
    if not token:
        raise HTTPException(422, "Enregistrez d’abord un token GitHub.")
    try:
        # Cet endpoint GitHub ne débite pas le quota primaire ou le quota de recherche.
        response = await request.app.state.client.get(
            "https://api.github.com/rate_limit", headers={"Authorization": f"Bearer {token}"},
            timeout=5, follow_redirects=False)
    except httpx.HTTPError as exc:
        raise HTTPException(503, "GitHub est injoignable. Réessayez plus tard.") from exc
    if response.status_code == 401:
        raise HTTPException(422, "GitHub a refusé la clé enregistrée.")
    if response.status_code != 200:
        raise HTTPException(503, "GitHub n’a pas pu vérifier la clé. Réessayez plus tard.")
    if session.key("github") != token:
        raise HTTPException(409, "La clé a changé. Relancez le test.")
    return {"verified": True}


@app.delete("/api/account/keys/{name}")
async def delete_key(name: str, request: Request):
    if name not in KEYS:
        raise HTTPException(status_code=404, detail="clé inconnue")
    request.state.session.set_key(name, None)
    return {"ok": True}


# ---------- IMINT / GEOINT : analyse d'image (rien n'est enregistré) ----------

@app.get("/image", include_in_schema=False)
async def image_page():
    return FileResponse(STATIC / "image.html")


@app.post("/api/image")
async def image_analysis(request: Request):
    require_terms(request)
    sid = request.state.session.sid
    try:
        form = await image_form(request)
        try:
            file, url = form.get("file"), form.get("url")
            data = await file.read(imint.MAX_BYTES + 1) if isinstance(file, UploadFile) and file.filename else None
        finally:
            await form.close()
        if data is not None:
            return await imint.analyze(data, app.state.client, sid=sid)
        if isinstance(url, str) and url.startswith(("http://", "https://")):
            data = await imint.fetch_image(url)
            return await imint.analyze(data, app.state.client, source_url=url, sid=sid)
    except MultiPartException as e:
        raise HTTPException(status_code=422, detail=e.message)
    except (ValueError, httpx.HTTPError) as e:
        raise HTTPException(status_code=422, detail=str(e))
    raise HTTPException(status_code=422, detail="envoyez une image ou l'adresse (http…) d'une image")


class ImageMultipartParser(MultiPartParser):
    # Le flux borné ci-dessous reste sous le seuil de bascule sur disque.
    spool_max_size = imint.MAX_BYTES + 65536
    max_file_size = spool_max_size  # Nom utilisé par les versions précédentes de Starlette.


async def image_form(request: Request):
    async def limited_stream():
        length = 0
        async for chunk in request.stream():
            length += len(chunk)
            if length > ImageMultipartParser.spool_max_size:
                raise MultiPartException("image trop lourde (15 Mo max)")
            yield chunk

    if request.headers.get("content-type", "").startswith("multipart/form-data"):
        return await ImageMultipartParser(request.headers, limited_stream(), max_files=1, max_fields=2).parse()
    return await FormParser(request.headers, limited_stream()).parse()


class ImagePlace(BaseModel):
    lat: float = Field(ge=-90, le=90)
    lon: float = Field(ge=-180, le=180)


class ImageMoment(ImagePlace):
    when: str = Field(max_length=40)  # « AAAA-MM-JJTHH:MM » (+ offset) ou ISO avec fuseau / Z
    offset: str | None = Field(default=None, max_length=8)  # « +02:00 » si `when` n'a pas de fuseau


def _moment(req: ImageMoment) -> datetime:
    from app.core import imint_sun
    try:
        t = imint_sun.parse_when(req.when, req.offset)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))
    if t.tzinfo is None:
        raise HTTPException(status_code=422, detail="fuseau horaire requis (ex. +02:00) : sans lui, l'heure UTC est inconnue")
    return t


@app.post("/api/image/sun")
async def image_sun(req: ImageMoment, request: Request):
    """Position du soleil pour une heure saisie (hypothèse de l'utilisateur) : calcul local, aucune requête."""
    require_terms(request)
    try:
        return imint.sun_at(req.lat, req.lon, _moment(req))
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))


@app.post("/api/image/weather")
async def image_weather(req: ImageMoment, request: Request):
    """Météo historique (Open-Meteo) au lieu / à l'heure de la photo : requête externe, sur clic seulement."""
    require_terms(request)
    when = _moment(req)
    try:
        return await imint_context.weather(req.lat, req.lon, when, app.state.client)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))


class ImageNearby(ImagePlace):
    radius: int = Field(default=1000, ge=10, le=10_000)
    lang: str = Field(default="fr", pattern="^(fr|en)$")


@app.post("/api/image/nearby")
async def image_nearby(req: ImageNearby, request: Request):
    """Articles Wikipedia et photos Commons géolocalisés autour du point : requête externe, sur clic seulement."""
    require_terms(request)
    return await imint_context.nearby(req.lat, req.lon, None, req.radius, req.lang)  # client HTTP/2 dédié
