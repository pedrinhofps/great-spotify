"""Testes unitários do estado e simulações do serviço em um barramento em memória."""

import heapq
import json
import unittest
from dataclasses import FrozenInstanceError
from unittest.mock import Mock

from great_spotify.mpris import (
    CONFIRMATION_RECHECK_SECONDS, POSITION_SECONDS, RETRY_SECONDS,
    CommandResult, Failure, Interface, MprisService,
)
from great_spotify.mpris_state import CONTROL_FLAGS, OPTIONAL_WRITES, PREFIX, SPOTIFY, Loop, Playback
from great_spotify.runtime import HostSession, load_manifest

VLC = PREFIX + "vlc"
SPOTIFY_INSTANCE = SPOTIFY + ".instance42"
OWNER = ":1.20"
NEW_OWNER = ":1.21"
INTERFACE = Interface(frozenset(CONTROL_FLAGS), frozenset(OPTIONAL_WRITES))


def metadata(track="a"):
    return {
        "mpris:trackid": "/spotify/track/" + track,
        "mpris:length": 180_000_000,
        "mpris:artUrl": "https://example.invalid/capa/" + track,
        "xesam:title": "Faixa " + track,
        "xesam:artist": ["Artista A", "Artista B"],
        "xesam:album": "Álbum",
    }


def properties(**overrides):
    return {
        "PlaybackStatus": "Playing", "Metadata": metadata(), "Rate": 1.0,
        "Position": 5_000_000, "Volume": 0.42, "Shuffle": False, "LoopStatus": "None",
        "CanControl": True, **dict.fromkeys(CONTROL_FLAGS.values(), True), **overrides,
    }


class Clock:
    def __init__(self):
        self.now = 0
        self.pending = []
        self.serial = 0

    def schedule(self, delay, callback):
        self.serial += 1
        item = [self.now + delay, self.serial, callback]
        heapq.heappush(self.pending, item)

        def cancel():
            item[2] = None

        return cancel

    def advance(self, seconds=0):
        end = self.now + seconds
        while self.pending and self.pending[0][0] <= end:
            self.now, _, callback = heapq.heappop(self.pending)
            if callback is not None:
                callback()
        self.now = end


class MemoryBus:
    def __init__(self):
        self.history = []
        self.pending = []
        self.starts = self.stops = 0

    def start(self, service):
        self.service = service
        self.starts += 1

    def stop(self):
        self.stops += 1

    def call(self, owner, method, args, reply):
        self.history.append((owner, method, args))
        self.pending.append((owner, method, args, reply))

    def respond(self, method, value=None, failure=None, *, owner=None):
        for index, (destination, member, _args, reply) in enumerate(self.pending):
            if method == member and (owner is None or owner == destination):
                self.pending.pop(index)
                reply(value, failure)
                return
        raise AssertionError(f"Nenhuma chamada pendente para {method}")

    def count(self, method):
        return sum(member == method for _, member, _ in self.history)

    def emit(self, *, owner=OWNER, invalidated=(), **changes):
        self.service.properties_changed(owner, changes, invalidated)

    def appear(self, name=SPOTIFY, owner=OWNER):
        self.service.owner_changed(name, "", owner)

    def disappear(self, name=SPOTIFY, owner=OWNER):
        self.service.owner_changed(name, owner, "")


class MprisTests(unittest.TestCase):
    def setUp(self):
        self.bus = MemoryBus()
        self.clock = Clock()
        self.media = MprisService(self.bus, self.clock.schedule, lambda: self.clock.now)
        self.media.start()
        self.addCleanup(self.media.stop)

    def discover(self, names):
        self.media.bus_ready()
        self.bus.respond("ListNames", names)

    def ready(self, props=None, interface=INTERFACE):
        self.discover([SPOTIFY])
        self.bus.respond("GetNameOwner", OWNER)
        self.bus.respond("GetAll", properties() if props is None else props)
        self.bus.respond("Introspect", interface, None if interface else Failure.UNSUPPORTED)

    def test_session_bus_and_spotify_unavailable_until_discovery(self):
        self.assertEqual(self.media.state.playback, Playback.UNAVAILABLE)
        self.assertIn("D-Bus", self.media.state.status)
        done = Mock()
        self.media.play_pause(done)
        done.assert_called_once_with(CommandResult.UNAVAILABLE)
        self.discover([VLC, PREFIX + "spotifyd", "org.example.NotMpris"])
        self.assertEqual(self.media.players, frozenset({VLC, PREFIX + "spotifyd"}))
        self.assertEqual(self.media.state.player, "")
        self.assertIn("Spotify indisponível", self.media.state.status)
        self.clock.advance(120)
        self.assertEqual(self.bus.history, [("", "ListNames", ())])

    def test_discovery_prefers_canonical_spotify_with_multiple_players(self):
        self.discover([VLC, SPOTIFY_INSTANCE, PREFIX + "playerctld", SPOTIFY])
        self.assertEqual(self.bus.history[-1], ("", "GetNameOwner", (SPOTIFY,)))
        self.bus.respond("GetNameOwner", OWNER)
        self.bus.respond("GetAll", properties())
        self.bus.respond("Introspect", INTERFACE)
        self.bus.emit(owner=NEW_OWNER, PlaybackStatus="Paused", Volume=0.8)
        self.assertEqual(self.media.state.player, SPOTIFY)
        self.assertEqual(self.media.state.playback, Playback.PLAYING)
        self.assertEqual(self.media.state.volume, 0.42)
        self.assertEqual(self.bus.count("GetNameOwner"), 1)

    def test_qualified_spotify_instances_have_stable_order_and_failover(self):
        other = SPOTIFY + ".instance100"
        self.discover([VLC, SPOTIFY_INSTANCE, other])
        self.assertEqual(self.media.state.player, other)
        self.bus.respond("GetNameOwner", failure=Failure.MISSING)
        self.assertEqual(self.media.state.player, SPOTIFY_INSTANCE)
        self.bus.respond("GetNameOwner", OWNER)
        self.bus.respond("GetAll", properties(PlaybackStatus="Paused"))
        self.bus.appear(owner=NEW_OWNER)
        self.assertEqual(self.media.state.playback, Playback.UNAVAILABLE)
        self.bus.respond("GetAll", properties(), owner=NEW_OWNER)
        self.assertEqual(self.media.state.player, SPOTIFY)
        self.bus.disappear(owner=NEW_OWNER)
        self.assertEqual(self.media.state.player, SPOTIFY_INSTANCE)

    def test_signals_during_discovery_keep_current_names_and_owner(self):
        self.media.bus_ready()
        self.bus.disappear(VLC)
        self.bus.appear(owner=NEW_OWNER)
        self.bus.respond("ListNames", [VLC])
        self.assertEqual(self.media.players, frozenset({SPOTIFY}))
        self.assertEqual(self.bus.count("GetNameOwner"), 0)
        self.bus.respond("GetAll", properties(), owner=NEW_OWNER)
        self.assertEqual(self.media.state.playback, Playback.PLAYING)

    def test_discovery_and_owner_transient_failures_use_controlled_retry(self):
        self.media.bus_ready()
        self.bus.respond("ListNames", failure=Failure.TIMEOUT)
        self.clock.advance(RETRY_SECONDS - 1)
        self.assertEqual(self.bus.count("ListNames"), 1)
        self.clock.advance(1)
        self.bus.respond("ListNames", [SPOTIFY])
        self.bus.respond("GetNameOwner", failure=Failure.TIMEOUT)
        self.clock.advance(RETRY_SECONDS)
        self.bus.respond("GetNameOwner", OWNER)
        self.bus.respond("GetAll", failure=Failure.TIMEOUT)
        self.assertIn("ler o estado", self.media.state.status)
        self.clock.advance(RETRY_SECONDS)
        self.bus.respond("GetAll", properties())
        self.assertEqual(self.media.state.playback, Playback.PLAYING)
        self.assertEqual(self.bus.count("GetAll"), 2)

    def test_track_change_clears_old_position_and_reanchors(self):
        self.ready()
        state = self.media.state
        self.assertEqual(
            (state.track.title, state.track.artist, state.track.album, state.track.track_id,
             state.track.art_url, state.track.duration_us),
            ("Faixa a", "Artista A, Artista B", "Álbum", "/spotify/track/a",
             "https://example.invalid/capa/a", 180_000_000),
        )
        self.clock.advance(2)
        self.assertEqual(self.media.position_us(), 7_000_000)
        self.bus.emit(Metadata=metadata("b"))
        self.assertEqual(self.media.state.track.title, "Faixa b")
        self.assertIsNone(self.media.position_us())
        self.clock.advance()
        self.assertEqual(self.bus.history[-1], (OWNER, "Get", ("Position",)))
        self.bus.respond("Get", 123_000)
        self.assertEqual(self.media.position_us(), 123_000)

    def test_track_and_seek_signals_supersede_reply_from_old_position(self):
        self.ready()
        self.bus.emit(Metadata=metadata("b"))
        self.clock.advance()
        self.bus.emit(Metadata=metadata("c"))
        self.media.seeked(OWNER, 927_000)
        self.bus.respond("Get", 23_000_000)
        self.clock.advance()
        self.assertEqual(self.media.position_us(), 927_000)
        self.assertEqual(self.bus.count("Get"), 1)

    def test_track_change_without_seeked_reschedules_an_in_flight_read(self):
        self.ready()
        self.bus.emit(Metadata=metadata("b"))
        self.clock.advance()
        self.bus.emit(Metadata=metadata("c"))
        self.bus.respond("Get", 90_000_000)
        self.assertIsNone(self.media.position_us())
        self.clock.advance()
        self.bus.respond("Get", 12_000)
        self.assertEqual(self.media.position_us(), 12_000)

    def test_initial_read_does_not_override_metadata_received_during_load(self):
        self.discover([SPOTIFY])
        self.bus.respond("GetNameOwner", OWNER)
        self.bus.emit(Metadata=metadata("b"))
        self.bus.respond("GetAll", properties())
        self.assertEqual(self.media.state.track.track_id, "/spotify/track/b")
        self.assertIsNone(self.media.position_us())
        self.clock.advance()
        self.bus.respond("Get", 100_000)
        self.assertEqual(self.media.position_us(), 100_000)

    def test_external_volume_shuffle_and_loop_notifications(self):
        self.ready()
        receive = Mock()
        self.media.subscribe(receive)
        self.bus.emit(Volume=0.8, Shuffle=True, LoopStatus="Playlist")
        state = self.media.state
        self.assertEqual((state.volume, state.shuffle, state.loop), (0.8, True, Loop.ALL))
        receive.assert_called_once_with(state)
        self.bus.emit(LoopStatus="Track")
        self.assertEqual(self.media.state.loop, Loop.ONE)
        self.bus.emit(LoopStatus="None")
        self.assertEqual(self.media.state.loop, Loop.OFF)
        self.assertEqual(self.bus.count("Get"), 0)
        self.assertEqual(self.bus.count("GetAll"), 1)

    def test_reproduction_states_and_position_follow_external_transitions(self):
        self.ready()
        self.clock.advance(2)
        self.bus.emit(PlaybackStatus="Paused")
        self.assertEqual(self.media.state.playback, Playback.PAUSED)
        self.clock.advance()
        self.bus.respond("Get", 7_000_000)
        self.clock.advance(90)
        self.assertEqual(self.media.position_us(), 7_000_000)
        self.assertEqual(self.bus.count("Get"), 1)
        self.bus.emit(PlaybackStatus="Playing")
        self.clock.advance()
        self.bus.respond("Get", 7_000_000)
        self.clock.advance(1)
        self.assertEqual(self.media.position_us(), 8_000_000)
        self.bus.emit(PlaybackStatus="Stopped", Position=0)
        self.clock.advance(90)
        self.assertEqual(self.media.state.playback, Playback.STOPPED)
        self.assertEqual(self.media.position_us(), 0)
        self.assertEqual(self.bus.count("Get"), 2)

    def test_missing_and_invalid_properties_do_not_become_false_states_or_capabilities(self):
        self.ready({
            "PlaybackStatus": ["Playing"], "Metadata": {
                "xesam:title": 42, "xesam:artist": [False, "  Artista  "],
                "mpris:trackid": "/org/mpris/MediaPlayer2/TrackList/NoTrack",
                "mpris:length": True, "mpris:artUrl": ["incompleto"],
            },
            "CanControl": True, "CanPlay": 1, "CanGoNext": "true",
            "Position": -1, "Volume": float("nan"), "Shuffle": 0, "LoopStatus": {},
        })
        state = self.media.state
        self.assertEqual(state.playback, Playback.UNAVAILABLE)
        self.assertIn("válido", state.status)
        self.assertEqual(state.track.artist, "Artista")
        self.assertEqual((state.track.title, state.track.album, state.track.track_id, state.track.art_url), ("",) * 4)
        self.assertEqual((state.track.duration_us, state.volume, state.shuffle, state.loop), (None,) * 4)
        self.assertIsNone(self.media.position_us())
        self.assertFalse(state.capabilities.methods)
        self.assertFalse(state.capabilities.writable)
        self.clock.advance(120)
        self.assertEqual(self.bus.count("Get"), 0)

    def test_writes_require_valid_value_and_declared_access(self):
        interface = Interface(frozenset({"Play", "Next"}), frozenset({"Shuffle", "LoopStatus"}))
        props = properties(PlaybackStatus="Paused")
        del props["LoopStatus"]
        self.ready(props, interface)
        state = self.media.state
        self.assertEqual(state.capabilities.methods, frozenset({"Play", "Next"}))
        self.assertEqual(state.capabilities.writable, frozenset({"Shuffle"}))
        self.assertEqual(state.volume, 0.42)
        done = Mock()
        self.media.set_volume(0.3, done)
        done.assert_called_once_with(CommandResult.UNSUPPORTED)
        self.assertEqual(self.bus.count("Set"), 0)
        self.bus.emit(CanControl=False)
        self.assertFalse(self.media.state.capabilities.can_control)
        self.assertEqual(self.media.state.capabilities.methods, frozenset())

    def test_without_introspection_read_values_and_flags_remain_available(self):
        self.ready(interface=None)
        self.assertEqual(self.media.state.volume, 0.42)
        self.assertTrue(self.media.state.capabilities.allows("Next"))
        self.assertFalse(self.media.state.capabilities.allows("Volume"))

    def test_invalidations_are_coalesced_and_stale_values_do_not_overwrite_signals(self):
        self.ready()
        self.bus.emit(invalidated=("Volume", "Unused"), Shuffle=True)
        self.bus.emit(invalidated=("LoopStatus",))
        self.assertIsNone(self.media.state.volume)
        self.assertIsNone(self.media.state.loop)
        self.assertTrue(self.media.state.shuffle)
        self.clock.advance()
        self.bus.emit(Volume=0.81)
        self.bus.respond("GetAll", properties(LoopStatus="Playlist", Shuffle=True))
        self.assertEqual(self.media.state.volume, 0.81)
        self.assertEqual(self.media.state.loop, Loop.ALL)
        self.assertEqual(self.bus.count("GetAll"), 2)

    def test_invalidation_during_refresh_fetches_once_more(self):
        self.ready()
        self.bus.emit(invalidated=("Volume",))
        self.clock.advance()
        self.bus.emit(invalidated=("Shuffle", "LoopStatus"))
        self.bus.respond("GetAll", properties(Volume=0.25))
        self.assertEqual(self.media.state.volume, 0.25)
        self.assertIsNone(self.media.state.shuffle)
        self.clock.advance()
        self.bus.respond("GetAll", properties(Volume=0.25, Shuffle=True, LoopStatus="Track"))
        self.assertEqual(self.media.state.loop, Loop.ONE)
        self.assertTrue(self.media.state.shuffle)
        self.assertEqual(self.bus.count("GetAll"), 3)

    def test_signal_that_resolves_an_invalidation_avoids_a_read(self):
        self.ready()
        self.bus.emit(invalidated=("Volume",))
        self.bus.emit(Volume=0.7)
        self.clock.advance()
        self.assertEqual(self.media.state.volume, 0.7)
        self.assertEqual(self.bus.count("GetAll"), 1)

    def test_player_restart_ignores_old_replies_and_never_replays_command(self):
        self.ready()
        done = Mock()
        self.media.next(done)
        self.media.owner_changed(SPOTIFY, OWNER, NEW_OWNER)
        self.assertEqual(self.media.state.playback, Playback.UNAVAILABLE)
        self.assertEqual(self.media.state.track.title, "")
        self.assertIsNone(self.media.state.volume)
        done.assert_called_once_with(CommandResult.STALE)
        self.bus.respond("Next", owner=OWNER)
        self.bus.emit(owner=OWNER, PlaybackStatus="Stopped", Volume=0.9)
        self.bus.respond("GetAll", properties(Metadata=metadata("b")), owner=NEW_OWNER)
        self.bus.respond("Introspect", INTERFACE, owner=NEW_OWNER)
        self.assertEqual(self.media.state.track.title, "Faixa b")
        self.assertEqual(self.media.state.volume, 0.42)
        self.assertEqual(self.bus.count("Next"), 1)
        self.bus.disappear(owner=NEW_OWNER)
        self.assertEqual(self.media.state.player, "")
        done.assert_called_once()

    def test_bus_disconnect_and_reconnect_discards_pending_reads_and_timers(self):
        self.ready()
        self.clock.advance(POSITION_SECONDS)
        self.media.bus_lost()
        self.assertEqual(self.media.players, frozenset())
        self.bus.respond("Get", 20_000_000)
        self.clock.advance(POSITION_SECONDS * 2)
        self.assertEqual(self.bus.count("Get"), 1)
        self.media.bus_ready()
        self.bus.respond("ListNames", [SPOTIFY])
        self.bus.respond("GetNameOwner", NEW_OWNER)
        self.bus.respond("GetAll", properties(Volume=0.2))
        self.assertEqual(self.media.state.volume, 0.2)
        self.media.stop()
        self.assertEqual(self.media.state.playback, Playback.UNAVAILABLE)
        self.assertEqual(self.bus.stops, 1)

    def test_play_pause_next_previous_and_seek_use_verified_capabilities(self):
        self.ready()
        done = Mock()
        self.media.play_pause(done)
        self.assertEqual(self.bus.history[-1], (OWNER, "Pause", ()))
        self.bus.respond("Pause")
        done.assert_called_once_with(CommandResult.ACCEPTED)
        self.assertEqual(self.media.state.playback, Playback.PLAYING)
        self.bus.emit(PlaybackStatus="Paused", Position=5_000_000)
        for command, method, args in (
            (self.media.play_pause, "Play", ()),
            (self.media.next, "Next", ()),
            (self.media.previous, "Previous", ()),
            (lambda callback: self.media.seek(-10_000, callback), "Seek", (-10_000,)),
            (lambda callback: self.media.set_position(0, callback), "SetPosition", ("/spotify/track/a", 0)),
        ):
            done.reset_mock()
            command(done)
            self.assertEqual(self.bus.history[-1], (OWNER, method, args))
            self.bus.respond(method)
            done.assert_called_once_with(CommandResult.ACCEPTED)

    def test_seek_inputs_and_stale_absolute_track_are_handled(self):
        self.ready()
        for command, value in (
            (self.media.seek, True), (self.media.seek, 2**63), (self.media.set_position, -1),
            (self.media.set_position, 181_000_000), (self.media.set_volume, -0.3),
            (self.media.set_volume, 1.01), (self.media.set_volume, "0.5"),
            (self.media.set_shuffle, 1), (self.media.set_loop, "Track"),
        ):
            with self.subTest(command=command.__name__, value=value):
                done = Mock()
                command(value, done)
                done.assert_called_once_with(CommandResult.INVALID)
        done = Mock()
        self.media.set_position(0, done)
        self.bus.emit(Metadata=metadata("b"))
        self.bus.respond("SetPosition")
        done.assert_called_once_with(CommandResult.STALE)
        self.bus.emit(Metadata={"mpris:trackid": "spotify:track:opaque"})
        self.assertEqual(self.media.state.track.track_id, "spotify:track:opaque")
        self.assertFalse(self.media.state.capabilities.allows("SetPosition"))

    def test_property_writes_confirm_by_signal_or_one_read_and_skip_unchanged(self):
        self.ready()
        done = Mock()
        self.media.set_volume(0.5, done)
        self.assertEqual(self.media.state.volume, 0.42)
        self.assertEqual(self.bus.history[-1], (OWNER, "Set", ("Volume", "d", 0.5)))
        self.bus.emit(Volume=0.5)
        self.bus.respond("Set")
        done.assert_called_once_with(CommandResult.CONFIRMED)
        self.assertEqual(self.bus.count("Get"), 0)
        self.media.set_volume(0.5, done)
        self.assertEqual(self.bus.count("Set"), 1)
        done.reset_mock()
        self.media.set_loop(Loop.ALL, done)
        self.assertEqual(self.bus.history[-1], (OWNER, "Set", ("LoopStatus", "s", "Playlist")))
        self.bus.respond("Set")
        self.assertEqual(self.bus.history[-1], (OWNER, "Get", ("LoopStatus",)))
        self.bus.respond("Get", "Playlist")
        done.assert_called_once_with(CommandResult.CONFIRMED)
        self.assertEqual(self.media.state.loop, Loop.ALL)

    def test_write_that_was_ignored_or_superseded_has_no_false_success(self):
        self.ready()
        done = Mock()
        self.media.set_shuffle(True, done)
        self.bus.respond("Set")
        self.bus.respond("Get", False)
        self.clock.advance(CONFIRMATION_RECHECK_SECONDS)
        self.bus.respond("Get", False)
        done.assert_called_once_with(CommandResult.UNCONFIRMED)
        self.assertFalse(self.media.state.shuffle)
        done.reset_mock()
        self.media.set_volume(0.8, done)
        self.bus.respond("Set")
        self.bus.emit(Volume=0.6)
        self.bus.respond("Get", 0.8)
        done.assert_called_once_with(CommandResult.UNCONFIRMED)
        self.assertEqual(self.media.state.volume, 0.6)

    def test_volume_write_accepts_player_quantization_but_mute_requires_zero(self):
        self.ready()
        done = Mock()
        observed = 0.790005340658
        self.media.set_volume(0.79, done)
        self.bus.respond("Set")
        self.bus.respond("Get", observed)
        done.assert_called_once_with(CommandResult.CONFIRMED)
        self.assertEqual(self.media.state.volume, observed)

        done.reset_mock()
        self.media.set_volume(0, done)
        self.bus.respond("Set")
        self.bus.respond("Get", 1 / 65535)
        done.assert_called_once_with(CommandResult.UNCONFIRMED)

    def test_property_can_be_confirmed_after_initial_read_returns_previous_value(self):
        self.ready()
        done = Mock()
        self.media.set_shuffle(True, done)
        self.bus.respond("Set")
        self.bus.respond("Get", False)
        done.assert_not_called()
        self.clock.advance(CONFIRMATION_RECHECK_SECONDS)
        self.bus.respond("Get", True)
        done.assert_called_once_with(CommandResult.CONFIRMED)
        self.assertEqual(self.bus.count("Set"), 1)

    def test_pending_confirmation_is_cancelled_when_spotify_disappears(self):
        self.ready()
        done = Mock()
        self.media.set_shuffle(True, done)
        self.bus.respond("Set")
        self.bus.respond("Get", False)
        self.bus.disappear()
        self.clock.advance(CONFIRMATION_RECHECK_SECONDS)
        done.assert_called_once_with(CommandResult.STALE)
        self.assertEqual(self.bus.count("Get"), 1)

    def test_command_failures_are_typed_and_no_writes_are_retried(self):
        self.ready()
        done, busy = Mock(), Mock()
        self.media.next(done)
        self.media.previous(busy)
        busy.assert_called_once_with(CommandResult.BUSY)
        self.bus.respond("Next", failure=Failure.TIMEOUT)
        done.assert_called_once_with(CommandResult.TIMEOUT)
        self.media.set_volume(0.2, done)
        self.bus.respond("Set", failure=Failure.DENIED)
        self.assertEqual(done.call_args.args, (CommandResult.DENIED,))
        self.assertFalse(self.media.state.capabilities.allows("Volume"))
        self.assertEqual(self.media.state.volume, 0.42)
        self.media.previous(done)
        self.bus.respond("Previous", failure=Failure.UNSUPPORTED)
        self.assertFalse(self.media.state.capabilities.allows("Previous"))
        self.media.seek(1, done)
        self.bus.respond("Seek", failure=Failure.OTHER)
        self.assertEqual(done.call_args.args, (CommandResult.FAILED,))
        self.assertEqual(self.bus.count("Set"), 1)
        self.assertEqual(self.bus.count("Next"), 1)

    def test_contexts_share_a_single_state_and_subscription_work(self):
        self.ready()
        snapshots = []

        def on_press(_, context):
            snapshots.append((context.action, session.media.state))

        manifest = load_manifest()
        session = HostSession(manifest, lambda _: True, on_press, media=self.media)
        session.open("plugin em teste")
        for count, action in enumerate(item["UUID"] for item in manifest["Actions"][:2]):
            for event in ("willAppear", "keyDown"):
                session.receive(json.dumps({"event": event, "action": action, "context": f"botão {count}"}).encode())
        self.assertEqual(len(snapshots), 2)
        self.assertNotEqual(snapshots[0][0], snapshots[1][0])
        self.assertIs(snapshots[0][1], snapshots[1][1])
        with self.assertRaises(FrozenInstanceError):
            snapshots[0][1].volume = 0.9
        first, second = Mock(), Mock()
        cancel = self.media.subscribe(first)
        self.media.subscribe(second)
        self.bus.emit(Volume=0.3)
        self.assertIs(first.call_args.args[0], second.call_args.args[0])
        cancel()
        self.bus.emit(Volume=0.45)
        self.assertEqual(first.call_count, 1)
        self.assertEqual(second.call_count, 2)
        self.media.start()
        self.assertEqual(self.bus.starts, 1)
        self.assertEqual(self.bus.count("GetAll"), 1)

    def test_duplicate_updates_and_position_samples_avoid_redundant_work(self):
        self.ready()
        receive = Mock()
        self.media.subscribe(receive)
        self.bus.appear()
        self.bus.emit(Metadata=metadata(), Volume=0.42, PlaybackStatus="Playing")
        self.bus.emit(invalidated=("Unused",))
        self.bus.appear(VLC)
        self.clock.advance(20)
        self.media.seeked(OWNER, 25_000_000)
        self.clock.advance(10)
        self.assertEqual(self.media.position_us(), 35_000_000)
        receive.assert_not_called()
        self.assertEqual(self.bus.count("GetAll"), 1)
        self.assertEqual(self.bus.count("Get"), 0)
        self.clock.advance(20)
        self.bus.respond("Get", 55_025_000)
        receive.assert_not_called()
        self.assertEqual(self.bus.count("Get"), 1)
        self.assertEqual(self.bus.count("ListNames"), 1)

    def test_position_poll_stops_when_property_becomes_unsupported(self):
        self.ready()
        self.clock.advance(POSITION_SECONDS)
        self.bus.respond("Get", failure=Failure.UNSUPPORTED)
        self.assertIsNone(self.media.position_us())
        self.clock.advance(POSITION_SECONDS * 3)
        self.assertEqual(self.bus.count("Get"), 1)
        self.media.seeked(OWNER, 8_000_000)
        self.clock.advance(POSITION_SECONDS)
        self.assertEqual(self.bus.count("Get"), 2)

    def test_position_is_bounded_by_duration_and_handles_negative_rate(self):
        self.ready(properties(Position=179_000_000))
        self.clock.advance(2)
        self.assertEqual(self.media.position_us(), 180_000_000)
        self.bus.emit(Position=1_000_000, Rate=-1.0)
        self.clock.advance(3)
        self.assertEqual(self.media.position_us(), 0)


if __name__ == "__main__":
    unittest.main()
