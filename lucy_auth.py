import json
import os
import time

import requests

import test_config
from get_lucy_token import get_lucy_id_token_details


# ============================================================
# LUCY AUTHENTICATION
# ============================================================
# Getting a usable Lucy token is two steps:
#
#   1. Capture an Auth0 id_token from a real browser login
#      (get_lucy_token.py).
#   2. Exchange it at /api/qna/start for an authToken, which is
#      what the Lucy APIs accept as x-auth-token.
#
# The two tokens have very different scopes and lifetimes, and
# both are cached on disk:
#
#   id_token   user scoped, valid for 24 hours, costs a browser
#              login to obtain
#   authToken  company scoped, short lived, costs one cheap HTTP
#              call once an id_token is in hand
#
# Caching the id_token is what keeps a multi-customer run down to
# a single login: each further customer only needs another call
# to /api/qna/start. Caching on disk rather than in memory
# matters because run_all.py launches every stage as its own
# process.
#
# The cache file holds live credentials. Keep it out of source
# control.


TOKEN_CACHE_FILE = ".lucy_auth_cache.json"

# Conservative reuse window, well inside the session lifetime
TOKEN_TTL_SECONDS = 20 * 60

# Auth0 reports 24 hours. Half a day is used instead so a long
# run cannot have the token expire underneath it, and a login is
# never more than a working day old.
BEARER_MAX_TTL_SECONDS = 12 * 60 * 60

# Retire the token before Auth0 does, not at the same moment
BEARER_SAFETY_MARGIN_SECONDS = 5 * 60


def _load_cache():

    if not os.path.exists(TOKEN_CACHE_FILE):
        return {}

    try:

        with open(TOKEN_CACHE_FILE, "r", encoding="utf-8") as f:
            cache = json.load(f)

    except Exception:
        return {}

    if not isinstance(cache, dict):
        return {}

    # Tokens used to be stored without an environment. There is no way
    # to tell which environment those belong to, so they are dropped
    # rather than guessed at, and the next save writes a clean file.
    return {"environments": cache.get("environments", {})}


def _save_cache(cache):

    with open(TOKEN_CACHE_FILE, "w", encoding="utf-8") as f:
        json.dump(cache, f)


def _environment_cache(cache):
    """Tokens are per environment: a prod login is no use on dev."""

    return (
        cache
        .setdefault("environments", {})
        .setdefault(test_config.LUCY_ENVIRONMENT, {})
    )


def _load_cached_token(company_id):

    entry = (
        _environment_cache(_load_cache())
        .get("companies", {})
        .get(str(company_id))
    )

    if not entry:
        return None

    age = time.time() - entry.get("created", 0)

    if age > TOKEN_TTL_SECONDS:

        print(
            "Cached Lucy token is",
            int(age / 60),
            "minutes old, getting a new one."
        )

        return None

    print(
        "Reusing cached Lucy token (",
        int(age),
        "seconds old )."
    )

    return entry.get("authToken")


def _save_cached_token(company_id, auth_token):

    cache = _load_cache()

    environment = _environment_cache(cache)

    environment.setdefault("companies", {})[str(company_id)] = {
        "authToken": auth_token,
        "created": time.time()
    }

    _save_cache(cache)


# ------------------------------------------------------------
# Auth0 bearer
# ------------------------------------------------------------

def _load_cached_bearer():

    entry = _environment_cache(_load_cache()).get("auth0")

    if not entry:
        return None

    remaining = entry.get("expires_at", 0) - time.time()

    if remaining <= 0:

        print("Cached Auth0 login has expired, a new one is needed.")

        return None

    print(
        "Reusing the Auth0 login from this session (valid for another",
        f"{remaining / 3600:.1f} hours )."
    )

    return entry.get("id_token")


def _save_cached_bearer(id_token, expires_in):

    try:
        lifetime = int(expires_in)

    except (TypeError, ValueError):
        lifetime = BEARER_MAX_TTL_SECONDS

    lifetime = min(
        lifetime - BEARER_SAFETY_MARGIN_SECONDS,
        BEARER_MAX_TTL_SECONDS
    )

    lifetime = max(lifetime, 60)

    cache = _load_cache()

    _environment_cache(cache)["auth0"] = {
        "id_token": id_token,
        "expires_at": time.time() + lifetime
    }

    _save_cache(cache)

    print(
        "Auth0 login cached for the next",
        f"{lifetime / 3600:.1f} hours,",
        "so other customers in this run will not need another login."
    )


def _forget_cached_bearer():

    cache = _load_cache()

    if _environment_cache(cache).pop("auth0", None) is not None:
        _save_cache(cache)


def get_bearer_token(force_new=False):
    """Return an Auth0 id_token, logging in only when necessary.

    Returns (token, came_from_cache) so the caller can tell a stale
    cached token apart from a fresh one that was rejected.
    """

    if not force_new:

        cached = _load_cached_bearer()

        if cached:
            return cached, True

    print("\n================================")
    print("LUCY LOGIN REQUIRED")
    print("================================")

    print("Environment:", test_config.LUCY_ENVIRONMENT)

    details = get_lucy_id_token_details()

    if not details:
        return None, False

    _save_cached_bearer(details["id_token"], details.get("expires_in"))

    return details["id_token"], False


def start_qna_session(bearer_token, company_id):
    """Exchange an Auth0 id_token for a Lucy authToken."""

    headers = {
        "Authorization": f"Bearer {bearer_token}",
        "Accept": "application/json, text/plain, */*",
        "Content-Type": "text/plain"
    }

    payload = {
        "user": test_config.LUCY_USER,
        "conn": test_config.LUCY_CONNECTION,
        "firstname": test_config.LUCY_USER.split("@")[0],
        "lastname": "",
        "company": company_id,
        "sourceid": ""
    }

    try:

        response = requests.post(
            test_config.QNA_START_URL,
            headers=headers,
            json=payload,
            timeout=60
        )

    except requests.RequestException as e:

        print("ERROR calling QNA start:", e)

        return None

    print("QNA Start Status:", response.status_code)

    if response.status_code != 200:

        print("QNA Start Response:", response.text[:500])

        return None

    try:

        data = response.json()

    except Exception as e:

        print("QNA response was not valid JSON:", e)

        return None

    return data.get("authToken")


def get_lucy_auth_token(company_id=None, force_new=False):
    """Return a usable Lucy authToken for the given company."""

    company_id = (
        company_id
        if company_id is not None
        else test_config.require_company_id()
    )

    if not force_new:

        cached = _load_cached_token(company_id)

        if cached:
            return cached

    print("\n================================")
    print("GETTING FRESH LUCY AUTHENTICATION")
    print("================================")

    bearer_token, from_cache = get_bearer_token()

    if not bearer_token:

        print("\nERROR: Could not obtain an Auth0 token.")

        return None

    print("\n================================")
    print("STARTING LUCY QNA SESSION")
    print("================================")

    auth_token = start_qna_session(bearer_token, company_id)

    # A cached login can be revoked or invalidated server side. One
    # retry with a real login separates that from a genuine failure,
    # instead of every remaining customer failing the same way.
    if not auth_token and from_cache:

        print(
            "\nThe cached Auth0 login was not accepted. "
            "Logging in again."
        )

        _forget_cached_bearer()

        bearer_token, _ = get_bearer_token(force_new=True)

        if bearer_token:
            auth_token = start_qna_session(bearer_token, company_id)

    if not auth_token:

        print("\nERROR: authToken was not returned by /api/qna/start.")

        return None

    print("\nFresh Lucy authToken received: True")

    _save_cached_token(company_id, auth_token)

    return auth_token
