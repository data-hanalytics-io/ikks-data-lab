"""Authentification Google par utilisateur.

Chaque collaborateur s'authentifie avec son propre compte Google via un flux
OAuth « installed app » : le serveur ouvre le navigateur, l'utilisateur accepte,
le jeton est mis en cache sur son poste. Toutes les requêtes BigQuery partent
ensuite avec son identité, donc l'IAM BigQuery et les audit logs GCP reflètent
la vraie personne — aucun compte de service partagé, aucune clé JSON.
"""

from __future__ import annotations

import contextlib
import json
import logging
import os
import stat
import sys
import threading
import time
from dataclasses import dataclass
from typing import Any

import google.auth
from google.auth.exceptions import GoogleAuthError, RefreshError
from google.auth.transport.requests import AuthorizedSession, Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow

from .config import Settings

logger = logging.getLogger(__name__)

USERINFO_URL = "https://www.googleapis.com/oauth2/v3/userinfo"

AUTH_URI = "https://accounts.google.com/o/oauth2/auth"
TOKEN_URI = "https://oauth2.googleapis.com/token"


class AuthError(RuntimeError):
    """Erreur d'authentification destinée à être affichée à l'utilisateur."""


class LoginRequired(AuthError):
    """Aucun jeton valide en cache : l'utilisateur doit lancer le tool `auth_login`."""


@dataclass
class AuthState:
    email: str | None
    scopes: tuple[str, ...]
    expires_at: float | None
    source: str  # "oauth_cache" | "oauth_login" | "adc"


class GoogleAuthManager:
    """Fournit des credentials Google, en les rafraîchissant ou en les créant au besoin."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._lock = threading.Lock()
        self._credentials: Credentials | None = None
        self._email: str | None = None
        self._source: str = "none"

    # ------------------------------------------------------------------ API

    def credentials(self) -> Credentials:
        """Retourne des credentials utilisables, sans jamais ouvrir de navigateur.

        Lève `LoginRequired` si une interaction utilisateur est nécessaire, pour
        que l'agent puisse proposer explicitement `auth_login` au lieu de faire
        surgir une fenêtre de navigateur au milieu d'une analyse.
        """
        with self._lock:
            return self._ensure_credentials()

    def login(self) -> AuthState:
        """Lance le flux OAuth interactif (ouverture du navigateur) et met le jeton en cache."""
        with self._lock:
            if self._settings.auth_mode == "adc":
                self._ensure_credentials()
                return self.state_locked()
            creds = self._run_installed_app_flow()
            self._credentials = creds
            self._source = "oauth_login"
            self._email = self._resolve_email(creds)
            self._save_token(creds, self._email)
            return self.state_locked()

    def logout(self) -> bool:
        """Supprime le jeton en cache. Retourne True si un jeton existait."""
        with self._lock:
            self._credentials = None
            self._email = None
            self._source = "none"
            path = self._settings.token_path
            if path.exists():
                path.unlink()
                return True
            return False

    def state(self) -> AuthState:
        with self._lock:
            with contextlib.suppress(AuthError):
                self._ensure_credentials()
            return self.state_locked()

    def current_email(self) -> str | None:
        """Email du compte actuellement chargé, sans déclencher d'appel réseau."""
        return self._email

    def state_locked(self) -> AuthState:
        creds = self._credentials
        expires_at = None
        if creds is not None and getattr(creds, "expiry", None) is not None:
            expires_at = creds.expiry.timestamp()
        return AuthState(
            email=self._email,
            scopes=tuple(getattr(creds, "scopes", None) or ()),
            expires_at=expires_at,
            source=self._source,
        )

    # -------------------------------------------------------------- interne

    def _ensure_credentials(self) -> Credentials:
        if self._settings.auth_mode == "adc":
            if self._credentials is None:
                self._credentials = self._load_adc()
                self._source = "adc"
                self._email = self._resolve_email(self._credentials)
            return self._credentials

        if self._credentials is None:
            self._credentials = self._load_cached_token()
            if self._credentials is not None:
                self._source = "oauth_cache"

        creds = self._credentials
        if creds is None:
            raise LoginRequired(
                "Aucune session Google active. Lancez le tool `auth_login` pour vous "
                "authentifier avec votre compte Google IKKS (le navigateur va s'ouvrir)."
            )

        if not creds.valid:
            if creds.expired and creds.refresh_token:
                try:
                    creds.refresh(Request())
                except RefreshError as exc:
                    self._credentials = None
                    raise LoginRequired(
                        "Votre session Google a expiré ou a été révoquée. Relancez "
                        "`auth_login` pour vous réauthentifier."
                    ) from exc
                self._save_token(creds, self._email)
            else:
                self._credentials = None
                raise LoginRequired(
                    "Session Google invalide. Lancez `auth_login` pour vous authentifier."
                )

        if self._email is None:
            self._email = self._resolve_email(creds)
        return creds

    def _load_adc(self) -> Credentials:
        try:
            creds, _ = google.auth.default(scopes=list(self._settings.scopes))
        except GoogleAuthError as exc:
            raise AuthError(
                "Aucune Application Default Credential trouvée. Exécutez "
                "`gcloud auth application-default login` ou passez "
                "IKKS_BQ_AUTH_MODE=oauth."
            ) from exc
        if not creds.valid:
            creds.refresh(Request())
        return creds

    def _client_config(self) -> dict[str, Any]:
        settings = self._settings
        if settings.oauth_client_file is not None:
            if not settings.oauth_client_file.exists():
                raise AuthError(
                    f"Fichier client OAuth introuvable : {settings.oauth_client_file}. "
                    "Voir mcp_server/README.md, section « Créer le client OAuth »."
                )
            raw = json.loads(settings.oauth_client_file.read_text(encoding="utf-8"))
            # Les fichiers téléchargés depuis la console GCP encapsulent la config
            # sous la clé `installed` (application de bureau) ou `web`.
            for key in ("installed", "web"):
                if key in raw:
                    return {"installed": raw[key]}
            return {"installed": raw}

        if not settings.oauth_client_id or not settings.oauth_client_secret:
            raise AuthError(
                "Client OAuth non configuré. Renseignez IKKS_BQ_OAUTH_CLIENT_ID et "
                "IKKS_BQ_OAUTH_CLIENT_SECRET (ou IKKS_BQ_OAUTH_CLIENT_FILE) dans la "
                "configuration du serveur MCP. Voir mcp_server/README.md."
            )
        return {
            "installed": {
                "client_id": settings.oauth_client_id,
                "client_secret": settings.oauth_client_secret,
                "auth_uri": AUTH_URI,
                "token_uri": TOKEN_URI,
                "redirect_uris": ["http://localhost"],
            }
        }

    def _run_installed_app_flow(self) -> Credentials:
        flow = InstalledAppFlow.from_client_config(
            self._client_config(), scopes=list(self._settings.scopes)
        )
        # `run_local_server` écrit sur stdout, ce qui corromprait le flux JSON-RPC
        # du transport stdio : on redirige vers stderr le temps du flux.
        with contextlib.redirect_stdout(sys.stderr):
            creds = flow.run_local_server(
                port=0,
                open_browser=True,
                timeout_seconds=self._settings.login_timeout_seconds,
                authorization_prompt_message=(
                    "Ouverture du navigateur pour l'authentification Google IKKS : {url}"
                ),
                success_message=(
                    "Authentification réussie. Vous pouvez fermer cet onglet et "
                    "revenir dans Claude."
                ),
            )
        if creds is None:
            raise AuthError(
                "Flux OAuth interrompu ou expiré "
                f"(délai de {self._settings.login_timeout_seconds}s). Relancez `auth_login`."
            )
        return creds

    def _load_cached_token(self) -> Credentials | None:
        path = self._settings.token_path
        if not path.exists():
            return None
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            logger.warning("Jeton en cache illisible (%s), il sera recréé", path)
            return None

        self._email = payload.get("email")
        try:
            creds = Credentials.from_authorized_user_info(
                payload, scopes=list(self._settings.scopes)
            )
        except ValueError:
            logger.warning("Jeton en cache incomplet (%s), il sera recréé", path)
            return None

        # Un jeton obtenu avec un jeu de scopes plus restreint que celui demandé
        # aujourd'hui doit être redemandé.
        granted = set(payload.get("scopes") or ())
        if not set(self._settings.scopes).issubset(granted):
            logger.info("Scopes du jeton en cache insuffisants, réauthentification requise")
            return None
        return creds

    def _save_token(self, creds: Credentials, email: str | None) -> None:
        path = self._settings.token_path
        path.parent.mkdir(parents=True, exist_ok=True)
        os.chmod(path.parent, stat.S_IRWXU)

        payload = json.loads(creds.to_json())
        if email:
            payload["email"] = email
        payload["saved_at"] = time.time()

        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        os.chmod(tmp, stat.S_IRUSR | stat.S_IWUSR)
        tmp.replace(path)

    def _resolve_email(self, creds: Credentials) -> str | None:
        """Résout l'adresse email du porteur du jeton (best effort)."""
        id_token = getattr(creds, "id_token", None)
        if id_token:
            with contextlib.suppress(Exception):
                from google.auth import jwt

                claims = jwt.decode(id_token, verify=False)
                email = claims.get("email")
                if email:
                    return email
        with contextlib.suppress(Exception):
            session = AuthorizedSession(creds)
            response = session.get(USERINFO_URL, timeout=10)
            if response.ok:
                return response.json().get("email")
        return None
