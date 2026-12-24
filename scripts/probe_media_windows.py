"""Sonda GSMTC somente leitura. Não imprime IDs, estado, posição ou metadados."""
import asyncio
from collections import Counter
from contextlib import ExitStack
import json
import sys


def category(source):
    app = source.casefold()
    if app in {"spotify", "spotify.exe", "spotifyab.spotifymusic_zpdnekdrzrea0!spotify"}:
        return "spotify"
    if "spotify" in app:
        return "possible_spotify"
    if any(tag in app for tag in ("chrome", "firefox", "msedge", "brave", "opera")):
        return "browser"
    return "other"


async def snapshot(session):
    info = session.get_playback_info()
    timeline = session.get_timeline_properties()
    meta = await asyncio.wait_for(session.try_get_media_properties_async(), 5)
    result = {key: bool(getattr(meta, key, "").strip()) for key in ("artist", "album_title", "title")}
    result.update(
        status_known=info.playback_status is not None,
        shuffle_known=info.is_shuffle_active is not None,
        repeat_known=info.auto_repeat_mode is not None,
        duration_positive=timeline.end_time > timeline.start_time,
        position_in_bounds=timeline.start_time <= timeline.position <= timeline.end_time,
        seek_range=timeline.max_seek_time > timeline.min_seek_time,
        thumbnail=meta.thumbnail is not None,
        enabled={name: getattr(info.controls, "is_" + name + "_enabled")
                 for name in ("play", "pause", "play_pause_toggle", "next", "previous",
                              "playback_position", "shuffle", "repeat")},
    )
    if meta.thumbnail:
        try:
            stream = await asyncio.wait_for(meta.thumbnail.open_read_async(), 5)
            try:
                result["nonempty_stream"] = stream.size > 0
            finally:
                stream.close()
        except Exception as error:
            result["thumbnail_error"] = type(error).__name__
    return result


async def observe(manager, seconds):
    loop = asyncio.get_running_loop()
    changed = asyncio.Event()
    events = Counter()
    report = {"seconds": seconds, "events": events, "samples": []}

    def subscribe(stack, obj, name):
        def count(*_):
            events[name] += 1
            if name == "sessions_changed":
                loop.call_soon_threadsafe(changed.set)
        token = getattr(obj, "add_" + name)(count)
        stack.callback(getattr(obj, "remove_" + name), token)

    with ExitStack() as subscriptions:
        subscribe(subscriptions, manager, "sessions_changed")
        subscribe(subscriptions, manager, "current_session_changed")
        deadline = loop.time() + seconds
        live = subscriptions.enter_context(ExitStack())
        while True:
            changed.clear()
            live.close()
            sessions = list(manager.get_sessions())
            sample = {"sources": Counter(category(s.source_app_user_model_id) for s in sessions),
                      "spotify": []}
            report["samples"].append(sample)
            for session in sessions:
                if category(session.source_app_user_model_id) != "spotify":
                    continue
                try:
                    for name in ("playback_info_changed", "timeline_properties_changed", "media_properties_changed"):
                        subscribe(live, session, name)
                    sample["spotify"].append(await snapshot(session))
                except Exception as error:
                    sample["spotify"].append({"error": type(error).__name__})
            remaining = deadline - loop.time()
            if remaining <= 0:
                break
            try:
                await asyncio.wait_for(changed.wait(), remaining)
            except asyncio.TimeoutError:
                break
        report["final_sources"] = Counter(category(s.source_app_user_model_id) for s in manager.get_sessions())
    return report


async def main():
    from winrt.windows.media.control import GlobalSystemMediaTransportControlsSessionManager

    manager = await asyncio.wait_for(GlobalSystemMediaTransportControlsSessionManager.request_async(), 5)
    return await observe(manager, 12)


if __name__ == "__main__":
    try:
        print(json.dumps(asyncio.run(main()), indent=2))
    except Exception as error:
        sys.exit(type(error).__name__)
