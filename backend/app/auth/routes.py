import hmac
import logging
import re
import ssl
import urllib.parse
import uuid
from datetime import datetime, timezone

import httpx
from fastapi import APIRouter, Cookie, Depends, HTTPException, Query, Request
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app import config
from app.auth.security import (
    consume_oauth_state,
    create_access_token,
    create_oauth_state,
    decode_access_token,
    hash_password,
    require_user,
    verify_password,
)
from app.auth.rate_limit import limiter
from app.db.database import get_db
from app.db.models import ClassRoom, RevokedToken, User

logger = logging.getLogger("codecheck.auth")
router = APIRouter(prefix="/api/auth", tags=["Authentification"])
# Utilise le magasin de certificats systeme (Windows/macOS/Linux) avec verification TLS stricte
_SYSTEM_SSL_CONTEXT = ssl.create_default_context()


class TeacherRegisterRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    full_name: str = Field(min_length=2, max_length=120)
    email: str = Field(min_length=5, max_length=180)
    password: str = Field(min_length=6, max_length=128)
    invite_code: str = Field(default="", max_length=80)
    class_code: str | None = Field(default=None, max_length=40)
    class_name: str | None = Field(default=None, max_length=160)


class TeacherLoginRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    email: str = Field(min_length=1, max_length=180)
    password: str = Field(min_length=1, max_length=128)


class GithubDemoLoginRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    github_login: str = Field(min_length=2, max_length=80)
    full_name: str | None = Field(default=None, max_length=120)


class UserPublic(BaseModel):
    id: str
    role: str
    full_name: str
    email: str | None = None
    github_login: str | None = None
    avatar_url: str | None = None
    classes: list[dict] = []


class AuthTokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserPublic


def _serialize_user(user: User) -> UserPublic:
    return UserPublic(
        id=user.id,
        role=user.role,
        full_name=user.full_name,
        email=user.email,
        github_login=user.github_login,
        avatar_url=user.avatar_url,
        classes=[{"id": c.id, "code": c.code, "name": c.name} for c in (user.classes or [])],
    )


# Inscription enseignant protegee par code d'invitation (empeche un etudiant de se creer un compte prof)
@router.post("/register", response_model=AuthTokenResponse)
@limiter.limit("5/minute")
def register_teacher(request: Request, payload: TeacherRegisterRequest, db: Session = Depends(get_db)):
    expected_code = (config.TEACHER_INVITE_CODE or "").strip()
    if not expected_code or not hmac.compare_digest(payload.invite_code.strip(), expected_code):
        raise HTTPException(
            status_code=403,
            detail="Code d'invitation enseignant invalide ou manquant. Demandez le code à l'administration.",
        )

    email_norm = payload.email.strip().lower()
    if "@" not in email_norm:
        raise HTTPException(status_code=400, detail="Adresse email invalide.")

    existing = db.scalar(select(User).where(User.email == email_norm))
    if existing:
        raise HTTPException(status_code=409, detail="Un compte enseignant existe déjà avec cet email.")

    user = User(
        id=str(uuid.uuid4()),
        role="teacher",
        full_name=payload.full_name.strip(),
        email=email_norm,
        password_hash=hash_password(payload.password),
    )
    db.add(user)
    db.flush()

    if payload.class_code and payload.class_code.strip():
        code_norm = payload.class_code.strip().upper()
        if db.scalar(select(ClassRoom).where(ClassRoom.code == code_norm)):
            raise HTTPException(status_code=409, detail=f"Le code de classe `{code_norm}` est déjà utilisé.")
        db.add(
            ClassRoom(
                id=str(uuid.uuid4()),
                code=code_norm,
                name=(payload.class_name or f"Classe {code_norm}").strip(),
                teacher_id=user.id,
            )
        )

    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=409,
            detail="Cet email ou ce code de classe est déjà utilisé.",
        ) from exc
    db.refresh(user)
    token = create_access_token(user.id, user.role, {"email": user.email})
    return AuthTokenResponse(access_token=token, user=_serialize_user(user))


# Connexion enseignant (email + mot de passe ; alias /teacher/login conserve pour compatibilite PR #7)
@router.post("/login", response_model=AuthTokenResponse)
@router.post("/teacher/login", response_model=AuthTokenResponse)
@limiter.limit("5/minute")
def login_teacher(request: Request, payload: TeacherLoginRequest, db: Session = Depends(get_db)):
    email_norm = payload.email.strip().lower()
    user = db.scalar(select(User).where(User.email == email_norm, User.role == "teacher"))
    if not user or not verify_password(payload.password, user.password_hash):
        raise HTTPException(status_code=401, detail="Email ou mot de passe incorrect.")

    token = create_access_token(user.id, user.role, {"email": user.email})
    return AuthTokenResponse(access_token=token, user=_serialize_user(user))


# Profil de l'utilisateur connecte (etudiant GitHub ou enseignant)
@router.get("/me", response_model=UserPublic)
def get_me(user: User = Depends(require_user)):
    return _serialize_user(user)


@router.post("/logout")
@limiter.limit("10/minute")
def logout(
    request: Request,
    current_user: User = Depends(require_user),
    db: Session = Depends(get_db),
):
    authorization = request.headers.get("authorization", "")
    parts = authorization.strip().split(" ", 1)
    if len(parts) != 2 or parts[0].lower() != "bearer":
        raise HTTPException(status_code=401, detail="Authentification requise.")
    try:
        payload = decode_access_token(parts[1])
    except ValueError as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc
    jti = str(payload.get("jti") or "")
    if not jti:
        return {"status": "ok"}
    expires_at = datetime.fromtimestamp(int(payload.get("exp", 0)), tz=timezone.utc)
    db.add(RevokedToken(jti=jti, expires_at=expires_at))
    db.commit()
    return {"status": "ok"}


_GITHUB_LOGIN_RE = re.compile(r"^[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,37}[a-zA-Z0-9])?$")


def _is_github_oauth_configured() -> bool:
    return bool(
        config.GITHUB_CLIENT_ID
        and config.GITHUB_CLIENT_SECRET
        and not config.GITHUB_CLIENT_ID.startswith("your_")
    )


# Indique au front si les identifiants OAuth GitHub sont configures
@router.get("/github/status")
def github_oauth_status():
    configured = _is_github_oauth_configured()
    login_url = "/api/auth/github/login"
    if configured and config.GITHUB_REDIRECT_URI:
        parsed_cb = urllib.parse.urlparse(config.GITHUB_REDIRECT_URI)
        if parsed_cb.scheme and parsed_cb.netloc:
            login_url = f"{parsed_cb.scheme}://{parsed_cb.netloc}/api/auth/github/login"
    return {
        "configured": configured,
        "demo_auth_enabled": (
            config.ALLOW_DEMO_AUTH
            and config.is_demo_environment()
            and not configured
        ),
        "login_url": login_url,
    }


OAUTH_STATE_COOKIE_NAME = "cc_oauth_state"


# Redirige l'etudiant vers GitHub OAuth
@router.get("/github/login")
def github_login(request: Request):
    if (
        not config.GITHUB_CLIENT_ID
        or not config.GITHUB_CLIENT_SECRET
        or config.GITHUB_CLIENT_ID.startswith("your_")
    ):
        raise HTTPException(
            status_code=503,
            detail=(
                "GitHub OAuth n'est pas encore configuré sur le serveur "
                "(ajoutez GITHUB_CLIENT_ID et GITHUB_CLIENT_SECRET dans backend/.env)."
            ),
        )

    state = create_oauth_state()
    params = urllib.parse.urlencode(
        {
            "client_id": config.GITHUB_CLIENT_ID,
            "redirect_uri": config.GITHUB_REDIRECT_URI,
            "scope": "read:user",
            "state": state,
        }
    )
    resp = RedirectResponse(url=f"https://github.com/login/oauth/authorize?{params}", status_code=302)
    is_secure = (request.url.scheme == "https") or config.GITHUB_REDIRECT_URI.lower().startswith("https://")
    resp.set_cookie(
        key=OAUTH_STATE_COOKIE_NAME,
        value=state,
        max_age=600,
        httponly=True,
        samesite="lax",
        secure=is_secure,
        path="/api/auth/github",
    )
    return resp


# Callback GitHub OAuth : echange le code, cree/maj l'etudiant et renvoie un JWT au front
@router.get("/github/callback")
def github_callback(
    code: str = Query(...),
    state: str = Query(...),
    oauth_state_cookie: str | None = Cookie(default=None, alias=OAUTH_STATE_COOKIE_NAME),
    db: Session = Depends(get_db),
):
    if (
        not oauth_state_cookie
        or not hmac.compare_digest(oauth_state_cookie, state)
        or not consume_oauth_state(state)
    ):
        raise HTTPException(status_code=400, detail="Paramètre state OAuth invalide, déjà utilisé ou expiré.")

    try:
        token_resp = httpx.post(
            "https://github.com/login/oauth/access_token",
            headers={"Accept": "application/json"},
            data={
                "client_id": config.GITHUB_CLIENT_ID,
                "client_secret": config.GITHUB_CLIENT_SECRET,
                "code": code,
                "redirect_uri": config.GITHUB_REDIRECT_URI,
            },
            verify=_SYSTEM_SSL_CONTEXT,
            timeout=15.0,
        )
        token_data = token_resp.json()
        access_token = token_data.get("access_token")
        if not access_token:
            raise HTTPException(status_code=400, detail="Impossible d'obtenir le jeton GitHub.")

        user_resp = httpx.get(
            "https://api.github.com/user",
            headers={
                "Authorization": f"Bearer {access_token}",
                "Accept": "application/vnd.github+json",
            },
            verify=_SYSTEM_SSL_CONTEXT,
            timeout=15.0,
        )
        if user_resp.status_code != 200:
            raise HTTPException(status_code=400, detail="Impossible de lire le profil GitHub.")
        gh_user = user_resp.json()
    except HTTPException:
        raise
    except Exception as exc:
        logger.warning("Erreur reseau GitHub OAuth : %s", exc)
        raise HTTPException(status_code=502, detail="Erreur de communication avec GitHub.") from exc

    if not isinstance(gh_user, dict) or not gh_user.get("id"):
        raise HTTPException(status_code=502, detail="Réponse de profil GitHub invalide.")

    github_id = str(gh_user["id"])
    github_login = (gh_user.get("login") or f"github_{github_id}").strip()[:100]
    full_name = (gh_user.get("name") or github_login).strip()[:120]
    avatar_url = gh_user.get("avatar_url")

    user = db.scalar(select(User).where(User.github_id == github_id))
    if user is None:
        user = User(
            id=str(uuid.uuid4()),
            role="student",
            full_name=full_name,
            github_id=github_id,
            github_login=github_login,
            # Securite B55 : ne pas stocker de jeton OAuth GitHub en clair en base
            github_access_token=None,
            avatar_url=avatar_url,
        )
        db.add(user)
    else:
        user.full_name = full_name
        user.github_login = github_login
        user.github_access_token = None
        user.avatar_url = avatar_url

    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=409,
            detail="Cet email ou ce code de classe est déjà utilisé.",
        ) from exc
    db.refresh(user)

    jwt_token = create_access_token(user.id, "student", {"github_login": user.github_login})
    # Securite B37 : transmettre le JWT dans le fragment (#token=) pour eviter les fuites Referer/logs serveur
    redirect_url = f"{config.FRONTEND_ORIGIN.rstrip('/')}/#token={urllib.parse.quote(jwt_token)}"
    resp = RedirectResponse(url=redirect_url, status_code=302)
    resp.delete_cookie(key=OAUTH_STATE_COOKIE_NAME, path="/api/auth/github")
    return resp


# Connexion etudiant de demonstration (uniquement si OAuth non configure ET ALLOW_DEMO_AUTH=true)
# Verifie obligatoirement l'existence reelle du compte sur l'API publique GitHub !
@router.post("/github/demo", response_model=AuthTokenResponse)
@limiter.limit("5/minute")
def github_demo_login(request: Request, payload: GithubDemoLoginRequest, db: Session = Depends(get_db)):
    if _is_github_oauth_configured():
        raise HTTPException(
            status_code=403,
            detail="GitHub OAuth est actif : utilisez la connexion officielle GitHub (/api/auth/github/login).",
        )
    if not config.ALLOW_DEMO_AUTH:
        raise HTTPException(status_code=403, detail="Connexion de démonstration désactivée.")
    if not config.is_demo_environment():
        raise HTTPException(
            status_code=403,
            detail="Connexion de démonstration réservée aux environnements de développement/demo.",
        )

    login_clean = payload.github_login.strip().lstrip("@")
    if not _GITHUB_LOGIN_RE.match(login_clean):
        raise HTTPException(
            status_code=400,
            detail="Format d'identifiant GitHub invalide.",
        )

    # Verification reelle aupres de l'API GitHub (rejette les comptes inexistants)
    try:
        gh_resp = httpx.get(
            f"https://api.github.com/users/{login_clean}",
            headers={"Accept": "application/vnd.github+json"},
            verify=_SYSTEM_SSL_CONTEXT,
            timeout=10.0,
        )
    except Exception as exc:
        logger.warning("Verification GitHub impossible pour %s : %s", login_clean, exc)
        raise HTTPException(
            status_code=503,
            detail="Impossible de vérifier ce compte auprès de GitHub (réseau indisponible).",
        ) from exc

    if gh_resp.status_code == 404:
        raise HTTPException(
            status_code=404,
            detail=f"Le compte GitHub « {login_clean} » n'existe pas sur github.com.",
        )
    if gh_resp.status_code != 200:
        raise HTTPException(
            status_code=503,
            detail="Impossible de vérifier ce compte auprès de GitHub pour le moment.",
        )

    try:
        gh_data = gh_resp.json()
    except Exception as exc:
        logger.warning("Reponse JSON GitHub invalide pour %s : %s", login_clean, exc)
        raise HTTPException(
            status_code=502,
            detail="Réponse de profil GitHub invalide.",
        ) from exc

    if not isinstance(gh_data, dict) or not gh_data.get("id"):
        raise HTTPException(
            status_code=502,
            detail="Réponse de profil GitHub invalide.",
        )

    github_id = str(gh_data["id"])[:64]
    canonical_login = str(gh_data.get("login") or login_clean).strip()[:100]
    resolved_name = str(payload.full_name or gh_data.get("name") or canonical_login).strip()[:120]
    avatar_url = str(gh_data.get("avatar_url") or f"https://github.com/{canonical_login}.png").strip()[:500]

    user = db.scalar(select(User).where(User.github_id == github_id))
    if user is None:
        user = User(
            id=str(uuid.uuid4()),
            role="student",
            full_name=resolved_name,
            github_id=github_id,
            github_login=canonical_login,
            avatar_url=avatar_url,
        )
        db.add(user)
    else:
        user.github_login = canonical_login
        user.avatar_url = avatar_url
        # Securite B03 : en mode demo, ne jamais ecraser le nom complet d'un compte existant
        if not (user.full_name or "").strip() and (payload.full_name or "").strip():
            user.full_name = (payload.full_name or "").strip()[:120]

    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=409,
            detail="Cet email ou ce code de classe est déjà utilisé.",
        ) from exc
    db.refresh(user)
    token = create_access_token(user.id, "student", {"github_login": user.github_login})
    return AuthTokenResponse(access_token=token, user=_serialize_user(user))


# Liste les depots publics GitHub de l'etudiant connecte pour faciliter la soumission
@router.get("/github/repos")
def list_student_github_repos(user: User = Depends(require_user)):
    if user.role != "student" or not user.github_login:
        return []
    headers = {"Accept": "application/vnd.github+json"}
    if user.github_access_token:
        headers["Authorization"] = f"Bearer {user.github_access_token}"
    try:
        resp = httpx.get(
            f"https://api.github.com/users/{user.github_login}/repos",
            params={"sort": "updated", "per_page": 15},
            headers=headers,
            timeout=6.0,
        )
        if resp.status_code != 200:
            return []
        return [
            {
                "name": r.get("name"),
                "full_name": r.get("full_name"),
                "html_url": r.get("html_url"),
                "language": r.get("language"),
            }
            for r in resp.json()
            if not r.get("private")
        ]
    except Exception:
        return []
