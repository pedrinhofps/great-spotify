"""Contrato PKCE usado pelos dois listeners de loopback."""
from base64 import b64encode, urlsafe_b64encode
from hashlib import sha256
from hmac import compare_digest
import re
import secrets
from urllib.parse import parse_qs, urlencode


from .spotify_models import ACCOUNTS

LOOPBACK = "127.0.0.1"
PORT = 8765
CALLBACK = "/callback"
REDIRECT_URI = f"http://{LOOPBACK}:{PORT}{CALLBACK}"
AUTHORIZATION_SECONDS = 180
SAFE_PARAMETER = re.compile(r"[\x21-\x7e]{1,2048}")
RESPONSE_FIELDS = frozenset({"state", "code", "error", "error_description", "error_uri"})
CALLBACK_SCRIPT = "history.replaceState(null,'','/callback');"
SCRIPT_HASH = b64encode(sha256(CALLBACK_SCRIPT.encode()).digest()).decode()


def challenge(verifier):
    return urlsafe_b64encode(sha256(verifier.encode("ascii")).digest()).rstrip(b"=").decode("ascii")


def callback_values(query, state):
    if not query or len(query) > 4096 or re.search(r"%(?![0-9a-fA-F]{2})", query):
        return None
    try:
        fields = parse_qs(query, keep_blank_values=True, strict_parsing=True, max_num_fields=8,
                          errors="strict")
    except (ValueError, UnicodeError):
        return None
    if any(len(values) != 1 for values in fields.values()) or any(
            key in fields and not SAFE_PARAMETER.fullmatch(fields[key][0]) for key in ("code", "state", "error")):
        return None
    candidate = fields.get("state", [""])[0]
    if not compare_digest(candidate, state):
        return None
    # Extensões OAuth não participam da troca do código.
    known = fields.keys() & RESPONSE_FIELDS
    if known == {"state", "code"}:
        return "code", fields["code"][0]
    if "error" in known and "code" not in known:
        return "error", "denied" if fields["error"][0] == "access_denied" else "authorization_failed"
    return None


def authorization_url(client_id, redirect_uri, scopes, state, verifier):
    query = {"response_type": "code", "client_id": client_id,
             "redirect_uri": redirect_uri, "state": state,
             "code_challenge_method": "S256", "code_challenge": challenge(verifier)}
    if scopes:
        query["scope"] = " ".join(sorted(scopes))
    return ACCOUNTS + "/authorize?" + urlencode(query)
