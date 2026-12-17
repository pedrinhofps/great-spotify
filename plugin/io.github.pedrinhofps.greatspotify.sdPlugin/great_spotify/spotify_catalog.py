"""Seleção e metadados mínimos do catálogo público do Spotify."""

from dataclasses import dataclass, replace
import re
from urllib.parse import urlsplit

from .appearance import plain_text
from .artwork import spotify_artwork_url
from .spotify_api import next_query
from .spotify_http import HttpResult

CONTENT_URI = re.compile(r"spotify:(playlist|album|track):([a-zA-Z0-9]{22})")
CONTENT_LINK = re.compile(r"/(?:intl-[a-zA-Z]{2}(?:-[a-zA-Z]{2})?/)?(playlist|album|track)/([a-zA-Z0-9]{22})/?")
PRIVATE = frozenset({"playlist-read-private"})
COLLABORATIVE = frozenset({"playlist-read-collaborative"})
SAVED = frozenset({"user-library-read"})
PAGE = 10
MAX_BROWSE_OFFSET = 990
MAX_ITEM_PAGES = 8
ITEM_PAGE = 20


def content_uri(value):
    if not isinstance(value, str) or len(value) > 1024:
        return ""
    value = value.strip()
    if CONTENT_URI.fullmatch(value):
        return value
    if any(ord(char) < 33 or ord(char) == 127 for char in value):
        return ""
    try:
        link = urlsplit(value)
    except ValueError:
        return ""
    match = CONTENT_LINK.fullmatch(link.path)
    if link.scheme == "https" and link.netloc == "open.spotify.com" and not link.fragment and match:
        return f"spotify:{match[1]}:{match[2]}"
    return ""


def typed_uri(value, kind=""):
    match = CONTENT_URI.fullmatch(value) if isinstance(value, str) else None
    return value if match and (not kind or match[1] == kind) else ""


def nonnegative(value):
    return value if type(value) is int and 0 <= value <= 2**31 - 1 else None


def cover_url(images):
    for image in images[:8] if isinstance(images, list) else ():
        url = image.get("url") if isinstance(image, dict) else None
        if address := spotify_artwork_url(url):
            return address
    return ""


@dataclass(frozen=True)
class Content:
    uri: str
    name: str = ""
    cover: str = ""
    total: int | None = None
    snapshot: str = ""
    track_total: int | None = None
    available: bool | None = None

    def public(self):
        _, kind, identifier = self.uri.split(":")
        return {"uri": self.uri, "name": self.name, "url": f"https://open.spotify.com/{kind}/{identifier}",
                "total": self.total, "tracks": self.track_total, "available": self.available}


def parse_content(data, *, with_cover=False):
    if not isinstance(data, dict) or not (uri := typed_uri(data.get("uri"))):
        return None
    _, kind, identifier = uri.split(":")
    if data.get("type") != kind or data.get("id", identifier) != identifier:
        return None
    items = data.get("items", data.get("tracks"))
    album = data.get("album")
    images = album.get("images") if kind == "track" and isinstance(album, dict) else data.get("images")
    snapshot = data.get("snapshot_id")
    snapshot = snapshot if isinstance(snapshot, str) and len(snapshot) <= 128 else ""
    tracks = nonnegative(data.get("total_tracks")) if kind == "album" else None
    total = nonnegative(items.get("total")) if kind == "playlist" and isinstance(items, dict) else tracks
    available = False if data.get("is_playable") is False or data.get("restrictions") else None
    if data.get("is_playable") is True and available is None:
        available = True
    return Content(uri, plain_text(data.get("name"), 160), cover_url(images) if with_cover else "",
                   total, snapshot, tracks, available)


@dataclass(frozen=True)
class ContextTrack:
    uri: str
    name: str
    position: int
    duration: int | None
    playable: bool
    original: str
    is_music: bool | None
    unavailable: bool = False

    def public(self):
        return {"uri": self.original or self.uri, "name": self.name, "position": self.position}


def parse_item(raw, position, playlist):
    value = raw
    if playlist and isinstance(raw, dict):
        value = raw.get("item", raw.get("track"))
    if not isinstance(value, dict):
        return ContextTrack("", "", position, None, False, "", None)
    kind = value.get("type")
    music = kind == "track" if kind in ("track", "episode") else None
    uri = typed_uri(value.get("uri"), "track") if music else ""
    linked = value.get("linked_from")
    original = typed_uri(linked.get("uri"), "track") if isinstance(linked, dict) else ""
    local = value.get("is_local") is True or playlist and raw.get("is_local") is True
    unavailable = local or value.get("is_playable") is False or bool(value.get("restrictions")) or music is False
    playable = bool(uri and not unavailable and value.get("is_playable") is True)
    return ContextTrack(uri, plain_text(value.get("name"), 160), position, nonnegative(value.get("duration_ms")),
                        playable, original, music, unavailable)


class SpotifyCatalog:
    def __init__(self, api):
        self.api = api

    def details(self, uri, callback, cancel, *, cover=False, fresh=False):
        _, kind, identifier = uri.split(":")
        query = {"fields": "id,uri,type,name,snapshot_id,images,items(total)"} if kind == "playlist" else None

        def received(result):
            if result.error:
                callback(result)
                return
            item = parse_content(result.data, with_cover=cover)
            if item is None or item.uri != uri:
                callback(HttpResult(error="invalid_response"))
            elif kind == "playlist" and cover and not item.cover:
                def fallback(image_result):
                    url = cover_url(image_result.data) if not image_result.error else ""
                    callback(HttpResult(data=replace(item, cover=url)))

                self.api.request("GET", f"/playlists/{identifier}/images", fallback, cancel=cancel,
                                 cache_seconds=0 if fresh else 10)
            else:
                callback(HttpResult(data=item))

        self.api.request("GET", f"/{kind}s/{identifier}", received, query=query, cancel=cancel,
                         cache_seconds=0 if fresh else 10)

    def my_playlists(self, callback, cancel):
        path = "/me/playlists"
        limit = 50
        initial = {"limit": limit, "offset": 0}

        def page(params, offset):
            def received(result):
                if result.error:
                    callback(result)
                    return
                data = result.data
                if (not isinstance(data, dict) or data.get("offset") != offset or "next" not in data
                        or not isinstance(data.get("items"), list) or len(data["items"]) > limit):
                    callback(HttpResult(error="invalid_response"))
                    return
                items = data["items"]
                results = []
                for raw in items:
                    item = parse_content(raw)
                    if item is not None and typed_uri(item.uri, "playlist"):
                        results.append({"uri": item.uri, "name": item.name})

                following = data["next"]
                if following is not None:
                    try:
                        next_params = next_query(following, path, initial)
                        next_offset = offset + len(items)
                        if (not items or next_offset > 100000 or next_params.get("offset") != str(next_offset)
                                or next_params.get("limit") != str(limit)):
                            raise ValueError
                    except (TypeError, ValueError, UnicodeError):
                        callback(HttpResult(error="invalid_response"))
                        return
                if items and not results:
                    callback(HttpResult(error="invalid_response"))
                    return

                callback(HttpResult(data={"results": results, "more": following is not None}))
                if following is not None and not cancel.is_cancelled():
                    page(next_params, next_offset)

            self.api.request("GET", path, received, query=params, scopes=PRIVATE, cancel=cancel)

        page(initial, 0)

    def browse(self, mode, term, offset, callback, cancel, *, fresh=False):
        scopes, container = frozenset(), None
        query = {"limit": PAGE, "offset": offset}
        if mode == "mine":
            path, scopes = "/me/playlists", PRIVATE
        elif mode == "saved":
            path, scopes = "/me/tracks", SAVED
        else:
            path = "/search"
            query.update(type=mode, q=term)
            container = mode + "s"

        def received(result):
            if result.error:
                callback(result)
                return
            page = result.data
            if container and isinstance(page, dict):
                page = page.get(container)
            if not isinstance(page, dict) or not isinstance(page.get("items"), list):
                callback(HttpResult(error="invalid_response"))
                return
            items = page["items"][:PAGE]
            if mode == "saved":
                items = [raw.get("track") for raw in items if isinstance(raw, dict)]
            expected = {"mine": "playlist", "saved": "track"}.get(mode, mode)
            items = [item for raw in items if (item := parse_content(raw)) and typed_uri(item.uri, expected)]
            if mode in ("mine", "saved") and term:
                items = [item for item in items if term.casefold() in item.name.casefold()]
            following = offset + PAGE if page.get("next") and offset < MAX_BROWSE_OFFSET else None
            callback(HttpResult(data={"results": [item.public() for item in items], "next": following}))

        self.api.request("GET", path, received, query=query, scopes=scopes, cancel=cancel,
                         cache_seconds=0 if fresh or scopes else 10)

    def items(self, uri, callback, cancel, *, first_only=False):
        _, kind, identifier = uri.split(":")
        playlist = kind == "playlist"
        path = f"/playlists/{identifier}/items" if playlist else f"/albums/{identifier}/tracks"
        query = {"limit": ITEM_PAGE, "offset": 0}
        if playlist:
            query["additional_types"] = "track,episode"
            fields = "type,uri,name,is_local,is_playable,linked_from(uri),restrictions,duration_ms"
            query["fields"] = f"items(is_local,item({fields}),track({fields})),offset,total,next"
        scopes = PRIVATE if playlist else frozenset()
        seen = []

        def page(params, offset, left):
            def received(result):
                if result.error:
                    callback(result)
                    return
                data = result.data
                if (not isinstance(data, dict) or data.get("offset") != offset
                        or not isinstance(data.get("items"), list) or "next" not in data
                        or len(data["items"]) > ITEM_PAGE):
                    callback(HttpResult(error="invalid_response"))
                    return
                seen.extend(parse_item(raw, offset + index, playlist) for index, raw in enumerate(data["items"]))
                following = data["next"]
                if following is None or first_only or left == 1:
                    total = nonnegative(data.get("total"))
                    complete = following is None and total is not None and total == len(seen)
                    callback(HttpResult(data=(tuple(seen), total, complete)))
                    return
                next_offset = offset + len(data["items"])
                try:
                    new_params = next_query(following, path, query)
                    if (new_params.get("offset") != str(next_offset) or next_offset <= offset
                            or new_params.get("limit") != str(ITEM_PAGE)):
                        raise ValueError
                except (TypeError, ValueError, UnicodeError):
                    callback(HttpResult(error="invalid_response"))
                    return
                page(new_params, next_offset, left - 1)

            self.api.request("GET", path, received, query=params, scopes=scopes, cancel=cancel)

        page(query, 0, MAX_ITEM_PAGES)
