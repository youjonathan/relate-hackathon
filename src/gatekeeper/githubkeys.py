"""Reading GitHub for admission: a person's login, id and the signing keys their app registered.

Only the admission commands call this module (`docs/github-signin.md`). The gatekeeper, `up`,
sync, replay, rebuild and saved sessions never do: once a person is admitted their key sits in
the owner-signed slip and every copy checks signatures offline. Nothing here is printed or logged
that could hold a token.
"""

import base64
import binascii
import hashlib
import json
import os
import re
import shutil
import subprocess
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

API = "https://api.github.com"
API_ENV = "RELATE_GITHUB_API"  # tests only: the address of a stand-in GitHub on 127.0.0.1
TIMEOUT = 10  # seconds, for every request and every `gh` call
KEY_TITLE_PREFIX = "Relate "
MAX_PAGES = 20

_TYPE = b"ssh-ed25519"
_B64 = re.compile(r"[A-Za-z0-9+/]+={0,2}")
_LOGIN = re.compile(r"[A-Za-z0-9]+(?:-[A-Za-z0-9]+)*")
_REPO = re.compile(r"([A-Za-z0-9_.-]{1,100})/([A-Za-z0-9_.-]{1,100})")


class GitHubError(Exception):
    """GitHub could not be read, or gave something that cannot be used; the message says why."""


@dataclass(frozen=True)
class GitHubUser:
    login: str  # as GitHub spells it
    id: str  # the numeric id, as digits


@dataclass(frozen=True)
class RelateKey:
    id: int
    key: str  # `ssh-ed25519 <base64>`, no comment
    title: str
    created_at: str
    fingerprint: str  # `key_fingerprint(key)`


# ---- the key text ------------------------------------------------------------------------

def is_login(text: object) -> bool:
    """A GitHub login: 1 to 39 letters, digits and single hyphens, none at either end."""
    return isinstance(text, str) and len(text) <= 39 and _LOGIN.fullmatch(text) is not None


def parse_openssh_ed25519(text: object) -> bytes:
    """The 32 raw key bytes of `ssh-ed25519 <base64>` (one space, no comment, no other text).
    Strict: any other form raises GitHubError."""
    bad = GitHubError("not an SSH Ed25519 public key: it must be exactly `ssh-ed25519 ` and the "
                      "key's base64, with no comment")
    if not isinstance(text, str):
        raise bad
    kind, space, b64 = text.partition(" ")
    if kind != "ssh-ed25519" or not space or not _B64.fullmatch(b64):
        raise bad
    try:
        wire = base64.b64decode(b64, validate=True)
    except (binascii.Error, ValueError):
        raise bad from None
    if base64.b64encode(wire).decode("ascii") != b64:
        raise bad
    prefix = len(_TYPE).to_bytes(4, "big") + _TYPE + (32).to_bytes(4, "big")
    if len(wire) != len(prefix) + 32 or not wire.startswith(prefix):
        raise bad
    return wire[len(prefix):]


def key_fingerprint(text: str) -> str:
    """The first 16 hex characters of the SHA-256 of the raw 32-byte key, in four groups of four
    (the look of `passkeys.key_fingerprint`; the app works out the same)."""
    h = hashlib.sha256(parse_openssh_ed25519(text)).hexdigest()[:16]
    return " ".join(h[i:i + 4] for i in range(0, 16, 4))


def normal_fingerprint(text: str) -> str | None:
    """A typed fingerprint (any spacing or case) as `1a2b 3c4d 5e6f 7a8b`, or None."""
    h = re.sub(r"[\s-]", "", text).lower() if isinstance(text, str) else ""
    if not re.fullmatch(r"[0-9a-f]{16}", h):
        return None
    return " ".join(h[i:i + 4] for i in range(0, 16, 4))


# ---- the signature (offline: every copy checks it, nothing here calls GitHub) ---------------

SIGNED_PREFIX = b"relate-statement-v1\n"  # the key signs nothing else a copy would accept
SIG_BYTES = 64


def signed_bytes(statement: str) -> bytes:
    """The exact bytes a person's GitHub-registered key signs for a statement."""
    return SIGNED_PREFIX + statement.encode("utf-8")


def signature_problem(github_key: str, github_sig: str, statement: str) -> str | None:
    """None if `github_sig` (64 bytes, unpadded base64url) is the Ed25519 signature of
    `signed_bytes(statement)` by `github_key`; else why not, in plain words."""
    from . import passkeys  # passkeys reads nothing of this module; late, to keep imports light
    try:
        sig = passkeys.b64u_decode(github_sig, "GitHub signature")
    except passkeys.PasskeyError as e:
        return str(e)
    if len(sig) != SIG_BYTES:
        return "the GitHub signature is not 64 bytes"
    try:
        key = Ed25519PublicKey.from_public_bytes(parse_openssh_ed25519(github_key))
        key.verify(sig, signed_bytes(statement))
    except (GitHubError, ValueError):
        return "the GitHub key in the slip cannot be read"
    except InvalidSignature:
        return "the GitHub key's signature does not verify over this statement"
    return None


# ---- talking to GitHub -------------------------------------------------------------------

def api_base() -> str:
    return (os.environ.get(API_ENV) or API).rstrip("/")


def gh_token() -> str | None:
    """The token `gh auth token` gives when `gh` is installed and logged in, else None. It only
    lifts the unauthenticated rate limit; it is never printed, logged or kept."""
    gh = shutil.which("gh")
    if gh is None:
        return None
    try:
        done = subprocess.run([gh, "auth", "token"], capture_output=True, text=True,
                              timeout=TIMEOUT, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        return None
    token = done.stdout.strip()
    return token if done.returncode == 0 and token and "\n" not in token else None


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None  # a redirect is an error here: the token never follows it somewhere else


def _get(url: str, token: str | None) -> tuple[object, str | None]:
    """(the JSON body, the next page's address) of one GET; GitHubError for anything else."""
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "relate-gatekeeper",
               "X-GitHub-Api-Version": "2022-11-28"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    opener = urllib.request.build_opener(_NoRedirect)
    try:
        with opener.open(urllib.request.Request(url, headers=headers), timeout=TIMEOUT) as r:
            body = r.read(5_000_000)
            link = r.headers.get("Link")
    except urllib.error.HTTPError as e:
        if e.code == 404:
            raise GitHubError("GitHub could not be read: it has no such user") from None
        if e.code in (403, 429):
            raise GitHubError(f"GitHub could not be read: it is limiting requests (HTTP {e.code});"
                              " wait a while, or log in with `gh auth login` to raise the "
                              "limit") from None
        raise GitHubError(f"GitHub could not be read: HTTP {e.code}") from None
    except (urllib.error.URLError, OSError, ValueError) as e:
        why = getattr(e, "reason", None) or e
        raise GitHubError(f"GitHub could not be read: {why}") from None
    try:
        data = json.loads(body)
    except ValueError:
        raise GitHubError("GitHub could not be read: it did not answer with JSON") from None
    return data, _next_link(link)


def _next_link(header: str | None) -> str | None:
    for part in (header or "").split(","):
        m = re.fullmatch(r'\s*<([^<>]*)>\s*;\s*rel="next"\s*', part)
        if m:
            return m[1]
    return None


def _need_login(login: object) -> str:
    if not is_login(login):
        raise GitHubError(f"{login!r} is not a GitHub login (1 to 39 letters, digits and single "
                          "hyphens)")
    return login


def read_user(login: str) -> GitHubUser:
    """The login (as GitHub spells it) and numeric id of `login`, from `GET /users/LOGIN`."""
    _need_login(login)
    data, _ = _get(f"{api_base()}/users/{login}", gh_token())
    got, uid = (data.get("login"), data.get("id")) if isinstance(data, dict) else (None, None)
    if (not is_login(got) or got.lower() != login.lower() or isinstance(uid, bool)
            or not isinstance(uid, int) or uid < 1):
        raise GitHubError("GitHub could not be read: its answer about the user was not "
                          "what was asked")
    return GitHubUser(got, str(uid))


def read_relate_keys(login: str) -> list[RelateKey]:
    """The SSH signing keys of `login` whose title starts with `Relate `, newest first (pages
    followed). Keys that are not plain Ed25519 keys are left out."""
    _need_login(login)
    base = api_base()
    token = gh_token()
    url: str | None = f"{base}/users/{login}/ssh_signing_keys?per_page=100"
    found: list[RelateKey] = []
    for _ in range(MAX_PAGES):
        data, nxt = _get(url, token)
        if not isinstance(data, list):
            raise GitHubError("GitHub could not be read: its list of keys was not a list")
        for item in data:
            if not isinstance(item, dict):
                continue
            title, key = item.get("title"), item.get("key")
            kid, made = item.get("id"), item.get("created_at")
            if (not isinstance(title, str) or not title.startswith(KEY_TITLE_PREFIX)
                    or isinstance(kid, bool) or not isinstance(kid, int)
                    or not isinstance(made, str) or not isinstance(key, str)):
                continue
            plain = " ".join(key.split()[:2])  # a comment after the key is dropped
            try:
                found.append(RelateKey(kid, plain, title, made, key_fingerprint(plain)))
            except GitHubError:
                continue
        if nxt is None:
            break
        if not nxt.startswith(base + "/"):
            raise GitHubError("GitHub could not be read: its next page was at another address")
        url = nxt
    else:
        raise GitHubError("GitHub could not be read: too many pages of keys")
    return sorted(found, key=lambda k: (k.created_at, k.id), reverse=True)


# ---- who can reach the repo (a warning only) -----------------------------------------------

def repo_of_remote(url: str) -> str | None:
    """`OWNER/REPO` from a git remote address of github.com, else None."""
    m = re.fullmatch(r"(?:https://(?:[^/@]+@)?github\.com/|git@github\.com:|ssh://git@github\.com/)"
                     r"([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+?)(?:\.git)?/?", url.strip())
    return f"{m[1]}/{m[2]}" if m else None


def check_repo_access(login: str, owner_repo: str) -> bool | None:
    """Whether `gh` says `login` can reach `owner_repo`: True (204), False (404), None (anything
    else, or `gh` missing or not logged in). Used only to warn."""
    if not is_login(login) or not _REPO.fullmatch(owner_repo or ""):
        return None
    gh = shutil.which("gh")
    if gh is None:
        return None
    try:
        done = subprocess.run([gh, "api", "--include", f"repos/{owner_repo}/collaborators/{login}"],
                              capture_output=True, text=True, timeout=TIMEOUT,
                              stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        return None
    m = re.match(r"HTTP/\S+\s+(\d{3})", done.stdout.lstrip())
    return {"204": True, "404": False}.get(m[1]) if m else None
