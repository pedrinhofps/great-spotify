"""Tipos e validação de URLs independentes de Gio, libsoup e Cairo."""
from dataclasses import dataclass, field
import re
from urllib.parse import parse_qsl, urlencode, urlsplit

ACCOUNTS = "https://accounts.spotify.com"
API = "https://api.spotify.com"
CDN_HOSTS = frozenset({"i.scdn.co", "image-cdn-ak.spotifycdn.com", "image-cdn-fa.spotifycdn.com"})
CDN_PATH = re.compile(r"/image/[a-fA-F0-9]{24,128}")
MOSAIC_PATH = re.compile(r"/(?:60|300|640)/[a-fA-F0-9]{160}")
PATH = re.compile(r"/[A-Za-z0-9_-]+(?:/[A-Za-z0-9_-]+){0,7}")
PARAMETER = re.compile(r"[A-Za-z][A-Za-z0-9_]{0,39}")
MAX_QUERY = 8192
PAGE_PARAMETERS = frozenset({"offset", "limit", "after", "before"})


def make_url(path, query):
    if not isinstance(path, str) or len(path) > 256 or not PATH.fullmatch(path):
        raise ValueError("Endpoint inválido.")
    if query is None:
        query = {}
    if not isinstance(query, dict) or len(query) > 24:
        raise ValueError("Consulta inválida.")
    for key, value in query.items():
        if (not isinstance(key, str) or not PARAMETER.fullmatch(key)
                or type(value) not in (str, int) or len(str(value)) > 4096
                or any(ord(char) < 32 or ord(char) == 127 for char in str(value))):
            raise ValueError("Parâmetro inválido.")
    parameters = urlencode(sorted(query.items()))
    if len(parameters) > MAX_QUERY:
        raise ValueError("Consulta excede o limite.")
    return API + "/v1" + path + ("?" + parameters if parameters else "")


def next_query(url, path, initial):
    if not isinstance(url, str) or len(url) > MAX_QUERY or any(ord(char) < 32 for char in url):
        raise ValueError("Página inválida.")
    target = urlsplit(url)
    if target.scheme != "https" or target.netloc != "api.spotify.com" or target.path != "/v1" + path or target.fragment:
        raise ValueError("Página de origem inesperada.")
    pairs = parse_qsl(target.query, keep_blank_values=True, strict_parsing=True,
                      max_num_fields=24, errors="strict")
    params = dict(pairs)
    fixed = {k: str(v) for k, v in (initial or {}).items() if k not in PAGE_PARAMETERS}
    if len(pairs) != len(params) or {k: v for k, v in params.items() if k not in PAGE_PARAMETERS} != fixed:
        raise ValueError("Parâmetros de página inválidos.")
    make_url(path, params)
    return params


def spotify_artwork_url(url: object) -> str:
    if not isinstance(url, str) or not 0 < len(url) < 2048 or any(ord(c) < 33 for c in url):
        return ""
    try:
        parsed = urlsplit(url)
        host = parsed.hostname
        if (parsed.scheme == "https" and not parsed.query and not parsed.fragment
                and parsed.netloc.lower() in (host, f"{host}:443")
                and ((host in CDN_HOSTS and CDN_PATH.fullmatch(parsed.path))
                     or (host == "mosaic.scdn.co" and MOSAIC_PATH.fullmatch(parsed.path)))):
            return f"https://{host}{parsed.path}"
    except ValueError:
        pass
    return ""


@dataclass(frozen=True)
class HttpResult:
    data: object = field(default=None, repr=False)
    error: str = ""
    retry_after: float | None = None
    cache_seconds: int | None = None
    status: int | None = None
