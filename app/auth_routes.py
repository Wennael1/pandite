"""Page de connexion et API de gestion de la protection."""
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.responses import FileResponse
from pydantic import BaseModel

from app.core import access, auth, config

router = APIRouter()
STATIC = Path(__file__).parent / "static"


def _ip(request: Request) -> str:
    return request.client.host if request.client else ""


def _can_create(request: Request) -> bool:
    return not access.requires_setup(request.scope.get("server")) or access.is_loopback(_ip(request))


def _json_only(request: Request) -> None:
    if request.headers.get("content-type", "").split(";", 1)[0].strip().lower() != "application/json":
        raise HTTPException(415, "Envoyez une requête JSON.")


def _call(operation, *args, **kwargs):
    try:
        return operation(*args, **kwargs)
    except auth.AuthError as exc:
        headers = {"Retry-After": str(exc.retry_after)} if exc.retry_after else None
        raise HTTPException(exc.status, str(exc), headers=headers) from exc


def secure_cookie(request: Request) -> bool:
    """Secure en HTTPS direct, via X-Forwarded-Proto d'un proxy déclaré, ou forcé par PANDITE_COOKIE_SECURE=1."""
    return config.COOKIE_SECURE or request.url.scheme == "https"


def _set_cookie(request: Request, response: Response, token: str, lifetime: int) -> None:
    response.set_cookie(auth.COOKIE, token, max_age=lifetime, httponly=True,
                        secure=secure_cookie(request), samesite="strict")


def _clear_cookie(request: Request, response: Response) -> None:
    response.delete_cookie(auth.COOKIE, httponly=True, secure=secure_cookie(request), samesite="strict")


@router.get("/connexion", include_in_schema=False)
def login_page():
    return FileResponse(STATIC / "connexion.html")


@router.get("/api/connexion")
def login_state(request: Request):
    state = auth.state(request.cookies.get(auth.COOKIE))
    return {"has_password": state.has_password, "enabled": state.enabled, "authenticated": state.authenticated,
            "can_create": not state.has_password and _can_create(request)}


class Login(BaseModel):
    password: str
    confirmation: str | None = None
    remember: bool = False


@router.post("/api/connexion", status_code=204)
def login(body: Login, request: Request, response: Response):
    _json_only(request)
    lifetime = auth.LONG_SESSION if body.remember else auth.SHORT_SESSION
    token = _call(auth.login, body.password, body.confirmation, lifetime, _ip(request), _can_create(request))
    _set_cookie(request, response, token, lifetime)


@router.post("/api/deconnexion", status_code=204)
def logout(request: Request, response: Response):
    _json_only(request)
    auth.logout(request.cookies.get(auth.COOKIE))
    _clear_cookie(request, response)


class PasswordChange(BaseModel):
    current: str
    password: str
    confirmation: str


@router.put("/api/securite/mot-de-passe", status_code=204)
def change_password(body: PasswordChange, request: Request):
    _json_only(request)
    _call(auth.update, request.cookies.get(auth.COOKIE), _ip(request), body.current,
          new=body.password, confirmation=body.confirmation)


class ProtectionChange(BaseModel):
    enabled: bool
    current: str


@router.put("/api/securite/protection", status_code=204)
def change_protection(body: ProtectionChange, request: Request, response: Response):
    _json_only(request)
    token = _call(auth.update, request.cookies.get(auth.COOKIE), _ip(request), body.current, enabled=body.enabled)
    if token:
        _set_cookie(request, response, token, auth.SHORT_SESSION)
    elif not body.enabled:
        _clear_cookie(request, response)
