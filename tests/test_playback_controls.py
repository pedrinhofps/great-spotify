"""Ações através do HostSession com relógio e D-Bus simulados."""

from itertools import permutations
import os
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from great_spotify.controls import MAX_PENDING, PROPERTY_FRESH_SECONDS, PlaybackControls
from great_spotify.mpris import CommandResult, Failure, Interface, MprisService
from great_spotify.mpris_state import SPOTIFY, Loop, Playback
from great_spotify.runtime import HostSession, load_manifest
from great_spotify.settings import ACTION_PREFIX, read_settings
from great_spotify.volume_memory import VolumeMemory

from test_mpris import Clock, INTERFACE, MemoryBus, NEW_OWNER, OWNER, SPOTIFY_INSTANCE, metadata, properties


class PlaybackTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.memory = VolumeMemory(Path(temporary.name) / "estado")
        self.clock = Clock()
        self.connect_session()

    def connect_session(self):
        self.bus = MemoryBus()
        self.media = MprisService(self.bus, self.clock.schedule, lambda: self.clock.now)
        self.controls = PlaybackControls(self.media, self.memory)
        self.host = HostSession(
            load_manifest(), lambda _packet: True, media=self.media, controls=self.controls,
        )
        self.addCleanup(self.media.stop)
        self.addCleanup(self.host.disconnect)
        self.host.open("plugin simulado")
        self.media.start()

    def player(self, *, name=SPOTIFY, interface=INTERFACE, **overrides):
        self.media.bus_ready()
        self.bus.respond("ListNames", [name])
        self.bus.respond("GetNameOwner", OWNER)
        self.bus.respond("GetAll", properties(**overrides))
        self.bus.respond("Introspect", interface)

    def event(self, event, context, action, **payload):
        self.host.receive(json.dumps({
            "event": event, "context": context, "action": ACTION_PREFIX + action, "payload": payload,
        }).encode())

    def context(self, action, name=None, **options):
        name = name or action
        self.event("willAppear", name, action, settings={"schemaVersion": 2, **options} if options else {})
        return name

    def press(self, action, name=None):
        name = name or action
        self.event("keyDown", name, action)
        self.event("keyUp", name, action)

    def result(self, context):
        return self.host.contexts[context].last_result

    def calls(self, kind):
        return [(owner, args) for owner, member, args in self.bus.history if member == kind]

    def writes(self):
        return [args[2] for owner, args in self.calls("Set") if args[:2] == ("Volume", "d")]

    def accept_volume(self, volume, *, signal=True):
        self.assertEqual(self.writes()[-1], volume)
        if signal:
            self.bus.emit(Volume=volume)
        self.bus.respond("Set", owner=OWNER)
        if not signal:
            self.bus.respond("Get", volume, owner=OWNER)

    def test_play_pause_reads_shared_state_and_handles_absent_media_and_unavailable(self):
        self.context("playpause")
        self.press("playpause")
        self.assertEqual(self.result("playpause"), CommandResult.UNAVAILABLE)
        self.player(PlaybackStatus="Stopped", Metadata={}, Position=0)
        self.assertFalse(self.host.media.state.has_media)
        self.press("playpause")
        self.assertEqual(self.calls("Play"), [(OWNER, ())])
        self.bus.emit(PlaybackStatus="Playing", Metadata=metadata(), Position=0)
        self.bus.respond("Play")
        self.assertTrue(self.host.media.state.has_media)
        self.assertTrue(self.host.media.state.track.art_url)
        self.press("playpause")
        self.assertEqual(self.calls("Pause"), [(OWNER, ())])
        self.bus.emit(PlaybackStatus="Paused", Position=3_000_000)
        self.bus.respond("Pause")
        self.assertEqual(self.host.media.state.playback, Playback.PAUSED)
        self.bus.emit(CanPlay=False)
        self.press("playpause")
        self.assertEqual(self.result("playpause"), CommandResult.UNSUPPORTED)
        self.assertEqual(len(self.calls("Play")), 1)
        self.bus.disappear()
        self.assertEqual(self.host.media.state.playback, Playback.UNAVAILABLE)

    def test_play_pause_checks_state_before_a_second_toggle_when_no_signal_arrives(self):
        self.player()
        self.context("playpause")
        self.press("playpause")
        self.press("playpause")
        self.bus.respond("Pause")
        self.assertEqual(self.calls("Get")[-1], (OWNER, ("PlaybackStatus",)))
        self.bus.respond("Get", "Paused")
        self.assertEqual(len(self.calls("Play")), 1)
        self.bus.respond("Play")

    def test_next_obeys_capability_and_reports_command_error_and_track_updates(self):
        self.player(CanGoNext=False)
        self.context("next")
        self.press("next")
        self.assertEqual(self.result("next"), CommandResult.UNSUPPORTED)
        self.assertFalse(self.calls("Next"))
        self.bus.emit(CanGoNext=True)
        self.press("next")
        self.bus.respond("Next", failure=Failure.TIMEOUT)
        self.assertEqual(self.result("next"), CommandResult.TIMEOUT)
        self.assertEqual(len(self.calls("Next")), 1)
        self.press("next")
        self.bus.emit(Metadata=metadata("b"), Position=0)
        self.bus.respond("Next")
        self.assertEqual(self.result("next"), CommandResult.ACCEPTED)
        self.assertEqual(self.media.state.track.track_id, "/spotify/track/b")

    def test_previous_modes_and_inclusive_threshold(self):
        self.player(PlaybackStatus="Paused", Position=2_999_999)
        self.context("previous", "anterior", previousMode="previous")
        self.context("previous", "reinicio", previousMode="restart")
        self.context("previous", "limiar", previousMode="threshold", restartThresholdSeconds=3)
        self.press("previous", "anterior")
        self.bus.respond("Previous")
        self.press("previous", "limiar")
        self.bus.respond("Previous")
        self.assertEqual(len(self.calls("Previous")), 2)
        self.media.seeked(OWNER, 3_000_000)
        self.press("previous", "limiar")
        self.bus.respond("SetPosition")
        self.bus.emit(CanGoPrevious=False)
        self.press("previous", "reinicio")
        self.bus.respond("SetPosition")
        self.assertEqual(self.calls("SetPosition"), [(OWNER, ("/spotify/track/a", 0))] * 2)
        self.press("previous", "anterior")
        self.assertEqual(self.result("anterior"), CommandResult.UNSUPPORTED)
        self.assertEqual(len(self.calls("Previous")), 2)

    def test_restart_uses_relative_seek_when_absolute_track_id_is_unavailable(self):
        self.player(PlaybackStatus="Paused", Position=8_123_000,
                    Metadata={**metadata(), "mpris:trackid": "spotify:track:exemplo"})
        self.context("previous", previousMode="restart")
        self.press("previous")
        self.assertEqual(self.calls("Seek"), [(OWNER, (-8_123_000,))])
        self.bus.respond("Seek")
        self.bus.emit(CanSeek=False)
        self.press("previous")
        self.assertEqual(self.result("previous"), CommandResult.UNSUPPORTED)

    def test_missing_position_in_threshold_mode_and_no_media_for_restart(self):
        self.player(PlaybackStatus="Paused", Position=None)
        self.context("previous", "limiar", previousMode="threshold")
        self.context("previous", "reinicio", previousMode="restart")
        self.press("previous", "limiar")
        self.assertEqual(self.result("limiar"), CommandResult.NO_POSITION)
        self.assertFalse(self.calls("Previous"))
        self.bus.emit(Metadata={}, PlaybackStatus="Stopped")
        self.press("previous", "reinicio")
        self.assertEqual(self.result("reinicio"), CommandResult.NO_MEDIA)
        self.assertFalse(self.calls("SetPosition"))

    def test_volume_context_steps_and_limits_are_independent(self):
        self.player(Volume=0.5)
        self.context("volumeup", "direita", volumeStep=17, volumeLimit=65)
        self.context("volumeup", "tecla", volumeStep=2, volumeLimit=90)
        self.context("volumedown", "esquerda", volumeStep=100, volumeLimit=20)
        self.press("volumeup", "direita")
        self.accept_volume(0.65)
        self.press("volumeup", "direita")
        self.assertEqual(self.result("direita"), CommandResult.AT_LIMIT)
        self.press("volumeup", "tecla")
        self.accept_volume(0.67)
        self.press("volumedown", "esquerda")
        self.accept_volume(0.2)
        self.press("volumedown", "esquerda")
        self.assertEqual(self.result("esquerda"), CommandResult.AT_LIMIT)
        self.assertEqual(self.host.contexts["tecla"].settings.options.step, 2)
        self.assertEqual(self.host.media.state.volume, 0.2)
        self.assertEqual(self.writes(), [0.65, 0.67, 0.2])

    def test_limits_never_move_volume_in_the_opposite_direction(self):
        self.player(Volume=0.45)
        self.context("volumeup", volumeStep=10, volumeLimit=30)
        self.context("volumedown", volumeStep=10, volumeLimit=60)
        self.press("volumeup")
        self.press("volumedown")
        self.assertEqual(self.writes(), [])
        self.assertEqual(self.result("volumeup"), CommandResult.AT_LIMIT)
        self.assertEqual(self.result("volumedown"), CommandResult.AT_LIMIT)

    def test_rapid_encoder_burst_coalesces_steps_and_ignores_duplicate_downs(self):
        self.player(Volume=0.1)
        self.context("volumeup", "direita", volumeStep=1)
        for _ in range(50):
            self.event("keyDown", "direita", "volumeup")
            self.event("keyDown", "direita", "volumeup")
            self.event("keyUp", "direita", "volumeup")
        self.assertEqual(self.writes(), [0.11])
        self.clock.advance(0.04)
        self.accept_volume(0.11)
        self.assertEqual(self.writes(), [0.11, 0.6])
        self.clock.advance(0.04)
        self.accept_volume(0.6)
        self.assertEqual(self.media.state.volume, 0.6)
        self.assertAlmostEqual(self.clock.now, 0.08)
        self.assertFalse(self.calls("Get"))

    def test_encoder_events_keep_independent_destinations_through_burst_and_mute(self):
        self.player(Volume=0.45, Shuffle=False)
        self.context("volumeup", "direita", volumeStep=3, volumeLimit=50)
        self.context("volumedown", "esquerda", volumeStep=2, volumeLimit=34)
        self.context("mute", "pressionar")
        self.context("shuffle", "soltar")

        for _ in range(3):
            self.event("keyDown", "direita", "volumeup")
            self.event("keyDown", "direita", "volumeup")
            self.event("keyUp", "direita", "volumeup")
        self.press("volumedown", "esquerda")
        self.press("mute", "pressionar")
        self.press("shuffle", "soltar")
        self.press("volumedown", "esquerda")
        self.press("mute", "pressionar")
        self.press("shuffle", "soltar")

        for volume in (0.48, 0.50, 0.48, 0.0):
            self.accept_volume(volume)
        self.accept_mode("Shuffle", True)
        self.assertEqual(self.result("esquerda"), CommandResult.AT_LIMIT)
        self.accept_volume(0.48)
        self.accept_mode("Shuffle", False)
        self.bus.emit(Shuffle=True)
        self.press("shuffle", "soltar")
        self.accept_mode("Shuffle", False)
        self.assertEqual([args for _, args in self.calls("Set")], [
            ("Volume", "d", 0.48), ("Volume", "d", 0.50), ("Volume", "d", 0.48),
            ("Volume", "d", 0.0), ("Shuffle", "b", True), ("Volume", "d", 0.48), ("Shuffle", "b", False),
            ("Shuffle", "b", False),
        ])
        self.assertEqual(self.media.state.volume, 0.48)
        self.assertEqual(self.memory.read(), 0.48)

    def test_rapid_direction_changes_are_resolved_from_each_confirmed_value(self):
        self.player(Volume=0.5)
        self.context("volumeup", volumeStep=8)
        self.context("volumedown", volumeStep=3)
        for action in ("volumeup", "volumedown", "volumeup", "volumedown", "volumeup"):
            self.press(action)
        for expected in (0.58, 0.55, 0.63, 0.6, 0.68):
            self.accept_volume(expected)
        self.assertEqual(self.writes(), [0.58, 0.55, 0.63, 0.6, 0.68])

    def test_queued_events_keep_their_limit_and_step_when_context_changes(self):
        self.player(Volume=0.5)
        self.context("volumeup", volumeStep=10, volumeLimit=60)
        self.press("volumeup")
        self.press("volumeup")
        self.event("didReceiveSettings", "volumeup", "volumeup", settings={
            "schemaVersion": 2, "revision": 2, "volumeStep": 4, "volumeLimit": 70,
        })
        self.press("volumeup")
        self.accept_volume(0.6)
        self.accept_volume(0.64)
        self.assertEqual(self.writes(), [0.6, 0.64])

    def test_mute_is_an_ordered_boundary_and_restores_volume_from_another_context(self):
        self.player(Volume=0.4)
        self.context("volumeup", volumeStep=15)
        self.context("volumedown")
        self.context("mute", "pressionar")
        self.context("mute", "soltar")
        self.press("volumeup")
        self.press("mute", "pressionar")
        self.press("volumedown")
        self.press("mute", "soltar")
        self.accept_volume(0.55)
        self.accept_volume(0.0)
        self.assertEqual(self.result("volumedown"), CommandResult.AT_LIMIT)
        self.accept_volume(0.55)
        self.assertEqual(self.memory.read(), 0.55)

    def test_mute_fixed_mode_restores_explicit_value(self):
        self.player(Volume=0.33)
        self.context("mute", restoreMode="fixed", restoreVolume=72)
        self.press("mute")
        self.accept_volume(0.0)
        self.press("mute")
        self.accept_volume(0.72)
        self.assertEqual(self.memory.read(), 0.33)

    def test_silent_volume_changes_are_reconciled_once_when_samples_age(self):
        self.player(Volume=0.42)
        self.context("volumeup", volumeStep=3)
        self.clock.advance(PROPERTY_FRESH_SECONDS)
        self.press("volumeup")
        self.press("volumeup")
        self.assertEqual(self.calls("Get"), [(OWNER, ("Volume",))])
        self.assertEqual(self.writes(), [])
        self.bus.respond("Get", 0.3)
        self.accept_volume(0.33, signal=False)
        self.accept_volume(0.36, signal=False)
        self.assertEqual(len(self.calls("Get")), 3)
        self.assertEqual(self.media.state.volume, 0.36)

    def test_new_volume_signal_wins_over_delayed_reconciliation(self):
        self.player(Volume=0.25)
        self.context("volumeup", volumeStep=10)
        self.clock.advance(PROPERTY_FRESH_SECONDS)
        self.press("volumeup")
        self.bus.emit(Volume=0.65)
        self.bus.respond("Get", 0.25)
        self.accept_volume(0.75)

    def test_memory_persists_across_process_sessions_and_duplicate_zeroes_do_not_write(self):
        self.player(Volume=0.42)
        self.context("mute")
        with patch.object(self.memory, "write", wraps=self.memory.write) as save:
            self.press("mute")
            self.accept_volume(0.0)
            self.bus.emit(Volume=0.0)
            self.bus.emit(Volume=0.0)
            save.assert_called_once_with(0.42)
        if os.name == "posix":
            self.assertEqual(self.memory.path.stat().st_mode & 0o777, 0o600)
            self.assertEqual(self.memory.path.parent.stat().st_mode & 0o777, 0o700)
        self.host.disconnect()
        self.media.stop()
        self.connect_session()
        self.player(Volume=0.0)
        self.context("mute")
        self.press("mute")
        self.accept_volume(0.42)

    def test_external_unmute_followed_by_zero_replaces_memory_only_on_new_transition(self):
        self.player(Volume=0.42)
        self.context("mute")
        self.press("mute")
        self.accept_volume(0.0)
        self.bus.emit(Volume=0.61)
        self.assertEqual(self.memory.read(), 0.42)
        self.bus.emit(Volume=0.0)
        self.bus.emit(Volume=0.0)
        self.assertEqual(self.memory.read(), 0.61)
        self.press("mute")
        self.accept_volume(0.61)

    def test_no_arbitrary_restore_or_memory_leak_to_qualified_instance(self):
        self.player(name=SPOTIFY_INSTANCE, Volume=0.0)
        self.memory.write(0.26)
        self.context("mute")
        self.press("mute")
        self.assertEqual(self.result("mute"), CommandResult.NO_MEMORY)
        self.assertFalse(self.writes())
        self.bus.emit(Volume=0.4)
        self.press("mute")
        self.accept_volume(0.0)
        self.press("mute")
        self.accept_volume(0.4)
        self.assertEqual(self.memory.read(), 0.26)

    def test_owner_change_discards_pending_mutations_and_ignores_old_reply(self):
        self.player(Volume=0.2)
        self.context("volumeup")
        self.context("mute")
        self.press("volumeup")
        self.press("mute")
        self.media.owner_changed(SPOTIFY, OWNER, NEW_OWNER)
        self.assertEqual(self.result("volumeup"), CommandResult.STALE)
        self.assertEqual(self.result("mute"), CommandResult.STALE)
        self.bus.respond("Set", owner=OWNER)
        self.bus.respond("GetAll", properties(Volume=0.8), owner=NEW_OWNER)
        self.bus.respond("Introspect", INTERFACE, owner=NEW_OWNER)
        self.assertEqual(self.media.state.volume, 0.8)
        self.assertEqual(self.calls("Set"), [(OWNER, ("Volume", "d", 0.3))])

    def test_ambiguous_write_requires_new_read_and_does_not_retry_prior_step(self):
        self.player(Volume=0.4)
        self.context("volumeup", volumeStep=15)
        self.context("volumedown", volumeStep=5)
        self.press("volumeup")
        self.press("volumedown")
        self.bus.respond("Set", failure=Failure.TIMEOUT)
        self.assertEqual(self.result("volumeup"), CommandResult.TIMEOUT)
        self.assertEqual(len(self.calls("Set")), 1)
        self.assertEqual(self.calls("Get"), [(OWNER, ("Volume",))])
        self.bus.respond("Get", 0.55)
        self.accept_volume(0.5)
        self.assertEqual(self.writes(), [0.55, 0.5])

    def test_failed_volume_read_drops_dependent_operations_and_preserves_non_volume(self):
        self.player(Volume=0.4)
        self.context("volumeup")
        self.context("mute")
        self.context("next")
        self.clock.advance(PROPERTY_FRESH_SECONDS)
        self.press("volumeup")
        self.press("mute")
        self.press("next")
        self.bus.respond("Get", failure=Failure.TIMEOUT)
        self.bus.respond("Next")
        self.assertNotIn("Set", [call[1] for call in self.bus.history])
        self.assertEqual(self.result("mute"), CommandResult.TIMEOUT)
        self.assertEqual(self.result("next"), CommandResult.ACCEPTED)
        self.press("volumeup")
        self.bus.respond("Get", 0.25)
        self.accept_volume(0.35)

    def test_no_volume_without_capability_and_future_settings_disable_action(self):
        self.player(Volume=None)
        self.context("volumeup")
        self.press("volumeup")
        self.assertEqual(self.result("volumeup"), CommandResult.UNSUPPORTED)
        self.event("didReceiveSettings", "volumeup", "volumeup", settings={"schemaVersion": 3})
        self.bus.emit(Volume=0.4)
        self.press("volumeup")
        self.assertEqual(self.result("volumeup"), CommandResult.SETTINGS)
        self.assertEqual(self.writes(), [])

    def test_disconnect_during_volume_read_prevents_follow_up_write(self):
        self.player()
        self.context("volumeup")
        self.context("mute")
        self.clock.advance(PROPERTY_FRESH_SECONDS)
        self.press("volumeup")
        self.press("mute")
        self.host.disconnect()
        self.bus.respond("Get", 0.35)
        self.assertFalse(self.writes())
        self.assertEqual(self.host.contexts, {})

    def test_full_queue_reports_overflow_and_never_replays_accepted_nonidempotent_methods(self):
        self.player()
        self.context("next")
        self.context("next", "excesso")
        self.press("next")
        for _ in range(MAX_PENDING):
            self.press("next")
        self.press("next", "excesso")
        self.assertEqual(self.result("excesso"), CommandResult.QUEUE_FULL)
        for _ in range(MAX_PENDING + 1):
            self.bus.respond("Next", failure=Failure.TIMEOUT)
        self.assertEqual(len(self.calls("Next")), MAX_PENDING + 1)

    def test_incompatible_or_corrupted_memory_cannot_supply_arbitrary_volume(self):
        self.player(Volume=0.0)
        self.context("mute")
        self.memory.path.parent.mkdir()
        for data in ('{"version":2,"volume":0.42}', '{"version":1,"volume":true}', '{"version":1,"volume":NaN}'):
            self.memory.path.write_text(data, encoding="utf-8")
            self.press("mute")
            self.assertEqual(self.result("mute"), CommandResult.NO_MEMORY)
        self.assertFalse(self.writes())

    def test_mute_keeps_a_future_memory_document_and_restores_in_memory(self):
        self.player(Volume=0.42)
        self.context("mute")
        self.memory.path.parent.mkdir()
        future = '{"version":2,"volume":0.75}'
        self.memory.path.write_text(future, encoding="utf-8")
        self.press("mute")
        self.accept_volume(0.0)
        self.assertEqual(self.memory.path.read_text(encoding="utf-8"), future)
        self.press("mute")
        self.accept_volume(0.42)

    def accept_mode(self, name, value, *, signal=True):
        signature = "b" if name == "Shuffle" else "s"
        self.assertEqual(self.calls("Set")[-1], (OWNER, (name, signature, value)))
        if signal:
            self.bus.emit(**{name: value})
        self.bus.respond("Set", owner=OWNER)
        if not signal:
            self.assertEqual(self.calls("Get")[-1], (OWNER, (name,)))
            self.bus.respond("Get", value, owner=OWNER)

    def test_shuffle_alternates_only_after_confirmation_and_uses_external_updates(self):
        self.player(Shuffle=False)
        self.context("shuffle")
        self.press("shuffle")
        self.assertIs(self.media.state.shuffle, False)
        self.assertIsNone(self.result("shuffle"))
        self.accept_mode("Shuffle", True, signal=False)
        self.assertEqual(self.result("shuffle"), CommandResult.CONFIRMED)
        self.press("shuffle")
        self.accept_mode("Shuffle", False)
        self.bus.emit(Shuffle=True)
        self.press("shuffle")
        self.accept_mode("Shuffle", False)
        self.assertIs(self.media.state.shuffle, False)

    def test_repeat_default_runs_three_states_in_order_for_rapid_events(self):
        self.player(LoopStatus="None")
        self.context("repeat")
        for _ in range(3):
            self.press("repeat")
        self.assertIs(self.media.state.loop, Loop.OFF)
        for expected in ("Playlist", "Track", "None"):
            self.accept_mode("LoopStatus", expected)
            self.assertIs(self.media.state.loop, Loop(expected))
        self.assertEqual(self.result("repeat"), CommandResult.CONFIRMED)
        self.assertEqual(len(self.calls("Set")), 3)
        self.assertEqual(self.calls("Get"), [])

    def test_legacy_cycles_migrate_by_states_and_enter_at_first_when_excluded(self):
        self.player(LoopStatus="None")
        self.context("repeat", "personalizado", repeatOrder=["None", "Track", "Playlist"])
        self.press("repeat", "personalizado")
        self.accept_mode("LoopStatus", "Playlist")
        self.press("repeat", "personalizado")
        self.accept_mode("LoopStatus", "Track")

        for excluded, first, second in (("None", "Playlist", "Track"),
                                        ("Track", "None", "Playlist"),
                                        ("Playlist", "None", "Track")):
            with self.subTest(excluded=excluded):
                self.context("repeat", excluded, repeatOrder=[second, first])
                self.bus.emit(LoopStatus=excluded)
                self.press("repeat", excluded)
                self.accept_mode("LoopStatus", first)
                self.press("repeat", excluded)
                self.accept_mode("LoopStatus", second)

    def test_repeat_exclusive_modes_are_idempotent_and_use_separate_contexts(self):
        self.player(LoopStatus="None")
        self.context("repeat", "tudo", repeatMode="all")
        self.context("repeat", "uma", repeatMode="one")
        self.press("repeat", "tudo")
        self.press("repeat", "tudo")
        self.press("repeat", "uma")
        self.accept_mode("LoopStatus", "Playlist")
        self.accept_mode("LoopStatus", "Track")
        self.press("repeat", "uma")
        self.assertEqual(len(self.calls("Set")), 2)
        self.assertEqual(self.result("uma"), CommandResult.CONFIRMED)
        self.bus.emit(LoopStatus="None")
        self.press("repeat", "uma")
        self.accept_mode("LoopStatus", "Track", signal=False)

    def test_repeat_uses_newer_settings_from_the_press_before_delayed_notification(self):
        self.player(LoopStatus="None")
        self.context("repeat", revision=1)
        revised = {"schemaVersion": 2, "revision": 2, "repeatOrder": ["None", "Track"]}
        self.event("keyDown", "repeat", "repeat", settings=revised)
        self.event("keyUp", "repeat", "repeat")
        self.event("didReceiveSettings", "repeat", "repeat", settings={"schemaVersion": 2, "revision": 1})
        self.press("repeat")
        self.accept_mode("LoopStatus", "Track")
        self.accept_mode("LoopStatus", "None")

    def test_every_saved_repeat_order_updates_one_active_context(self):
        states = ("None", "Playlist", "Track")
        self.player(LoopStatus="None")
        self.context("repeat")
        orders = [*permutations(states, 3), *permutations(states, 2)]
        for revision, legacy in enumerate(orders, 1):
            order = tuple(state for state in states if state in legacy)
            self.event("didReceiveSettings", "repeat", "repeat", settings={
                "schemaVersion": 2, "revision": revision, "repeatOrder": list(legacy),
            })
            for current in states:
                with self.subTest(order=order, current=current):
                    self.bus.emit(LoopStatus=current)
                    expected = order[(order.index(current) + 1) % len(order)] if current in order else order[0]
                    self.press("repeat")
                    self.accept_mode("LoopStatus", expected)

    def test_missing_and_read_only_modes_are_distinct_from_spotify_unavailable(self):
        self.context("shuffle")
        self.context("repeat")
        self.press("shuffle")
        self.assertEqual(self.result("shuffle"), CommandResult.UNAVAILABLE)
        self.player(Shuffle=True, LoopStatus=None, interface=Interface(INTERFACE.methods, frozenset({"LoopStatus"})))
        self.press("shuffle")
        self.assertTrue(self.media.state.shuffle)
        self.assertEqual(self.result("shuffle"), CommandResult.UNSUPPORTED)
        self.press("repeat")
        self.bus.respond("Get", failure=Failure.UNSUPPORTED)
        self.assertEqual(self.result("repeat"), CommandResult.UNSUPPORTED)
        self.press("repeat")
        self.assertEqual(self.calls("Get"), [(OWNER, ("LoopStatus",))])
        self.assertFalse(self.calls("Set"))
        self.bus.emit(LoopStatus="Track")
        self.press("repeat")
        self.accept_mode("LoopStatus", "None")

    def test_unknown_modes_after_read_do_not_guess_even_in_exclusive_mode(self):
        self.player(Shuffle="incorreto", LoopStatus="desconhecido")
        self.context("shuffle")
        self.context("repeat", repeatMode="one")
        self.press("shuffle")
        self.bus.respond("Get", None)
        self.press("repeat")
        self.bus.respond("Get", "unsupported-mode")
        self.assertEqual(self.result("shuffle"), CommandResult.UNKNOWN_STATE)
        self.assertEqual(self.result("repeat"), CommandResult.UNKNOWN_STATE)
        self.assertFalse(self.calls("Set"))

    def test_repeat_timeout_only_reconciles_before_a_new_intent(self):
        self.player(LoopStatus="None")
        self.context("repeat")
        self.press("repeat")
        self.press("repeat")
        self.bus.respond("Set", failure=Failure.TIMEOUT)
        self.assertEqual(self.result("repeat"), CommandResult.TIMEOUT)
        self.assertEqual(self.calls("Set"), [(OWNER, ("LoopStatus", "s", "Playlist"))])
        self.assertEqual(self.calls("Get"), [(OWNER, ("LoopStatus",))])
        self.bus.respond("Get", "Playlist")
        self.accept_mode("LoopStatus", "Track")
        self.assertEqual(len(self.calls("Set")), 2)

    def test_unconfirmed_repeat_and_delayed_confirmation_do_not_overwrite_external_signal(self):
        self.player(LoopStatus="None")
        self.context("repeat")
        self.press("repeat")
        self.bus.respond("Set")
        self.bus.emit(LoopStatus="Track")
        self.bus.respond("Get", "Playlist")
        self.assertIs(self.media.state.loop, Loop.ONE)
        self.assertEqual(self.result("repeat"), CommandResult.UNCONFIRMED)
        self.assertEqual(len(self.calls("Set")), 1)

    def test_cached_shuffle_refresh_is_on_demand_and_newer_signal_wins(self):
        self.player(Shuffle=False)
        self.context("shuffle")
        self.clock.advance(PROPERTY_FRESH_SECONDS)
        self.assertFalse(self.calls("Get"))
        self.press("shuffle")
        self.bus.emit(Shuffle=True)
        self.bus.respond("Get", False)
        self.accept_mode("Shuffle", False)
        self.assertEqual(self.calls("Get"), [(OWNER, ("Shuffle",))])

    def test_new_shuffle_observation_also_supersedes_an_old_read_failure(self):
        self.player(Shuffle=False)
        self.context("shuffle")
        self.clock.advance(PROPERTY_FRESH_SECONDS)
        self.press("shuffle")
        self.bus.emit(Shuffle=True)
        self.bus.respond("Get", failure=Failure.TIMEOUT)
        self.accept_mode("Shuffle", False)
        self.assertEqual(self.result("shuffle"), CommandResult.CONFIRMED)

    def test_modes_in_queue_do_not_cross_owner_change_or_accept_old_signals(self):
        self.player(Shuffle=False, LoopStatus="None")
        self.context("shuffle")
        self.context("repeat")
        self.press("shuffle")
        self.press("repeat")
        self.bus.respond("Set", owner=OWNER)
        self.media.owner_changed(SPOTIFY, OWNER, NEW_OWNER)
        self.assertEqual(self.result("shuffle"), CommandResult.STALE)
        self.assertEqual(self.result("repeat"), CommandResult.STALE)
        self.bus.respond("GetAll", properties(LoopStatus="Track", Shuffle=False), owner=NEW_OWNER)
        self.bus.respond("Introspect", INTERFACE, owner=NEW_OWNER)
        self.bus.emit(owner=OWNER, Shuffle=True, LoopStatus="Playlist")
        self.bus.respond("Get", True, owner=OWNER)
        self.assertIs(self.media.state.shuffle, False)
        self.assertIs(self.media.state.loop, Loop.ONE)
        self.assertEqual(self.calls("Set"), [(OWNER, ("Shuffle", "b", True))])
        self.press("repeat")
        self.assertEqual(self.calls("Set")[-1], (NEW_OWNER, ("LoopStatus", "s", "None")))

    def test_volume_shuffle_play_mute_repeat_share_fifo_and_keep_group_boundaries(self):
        self.player(Volume=0.4)
        self.context("volumeup", volumeStep=10)
        self.context("mute")
        self.context("shuffle")
        self.context("playpause")
        self.context("repeat")
        for action in ("volumeup", "shuffle", "volumeup", "volumeup", "playpause", "mute", "repeat"):
            self.press(action)
        self.accept_volume(0.5)
        self.accept_mode("Shuffle", True)
        self.accept_volume(0.7)
        self.bus.emit(PlaybackStatus="Paused")
        self.bus.respond("Pause")
        self.accept_volume(0.0)
        self.accept_mode("LoopStatus", "Playlist")
        writes = [(member, args) for _, member, args in self.bus.history if member in ("Set", "Pause")]
        self.assertEqual(writes, [
            ("Set", ("Volume", "d", 0.5)), ("Set", ("Shuffle", "b", True)),
            ("Set", ("Volume", "d", 0.7)), ("Pause", ()), ("Set", ("Volume", "d", 0.0)),
            ("Set", ("LoopStatus", "s", "Playlist")),
        ])
        self.assertEqual(self.memory.read(), 0.7)

    def test_repeat_snapshots_context_options_and_duplicate_down_only_submits_once(self):
        self.player(LoopStatus="None")
        self.context("repeat", repeatMode="one")
        self.event("keyDown", "repeat", "repeat")
        self.event("keyDown", "repeat", "repeat")
        self.event("keyUp", "repeat", "repeat")
        self.press("repeat")
        self.event("didReceiveSettings", "repeat", "repeat", settings={
            "schemaVersion": 2, "revision": 5, "repeatMode": "all",
        })
        self.press("repeat")
        self.accept_mode("LoopStatus", "Track")
        self.accept_mode("LoopStatus", "Playlist")
        self.assertEqual(len(self.calls("Set")), 2)

    def test_mode_diagnostics_report_only_observed_mpris_state(self):
        self.player(Shuffle=False, LoopStatus="Track")
        self.context("shuffle")
        self.context("repeat")
        messages = []
        self.host.send = lambda packet: not messages.append(packet)
        self.press("shuffle")
        self.event("sendToPlugin", "shuffle", "shuffle", command="diagnostico")
        self.event("sendToPlugin", "repeat", "repeat", command="diagnostico")
        self.assertEqual(messages[0]["payload"]["diagnostico"]["estado"], "Aleatório inativo.")
        self.assertIn("Uma faixa", messages[1]["payload"]["diagnostico"]["estado"])
        self.accept_mode("Shuffle", True)
        self.event("sendToPlugin", "shuffle", "shuffle", command="diagnostico")
        self.assertEqual(messages[2]["payload"]["diagnostico"]["estado"], "Aleatório ativo.")


class PlaybackSettingsTests(unittest.TestCase):
    def test_migrate_v0_v1_defaults_once_per_configurable_action(self):
        older = {"debug": True}
        self.assertEqual(read_settings(older, ACTION_PREFIX + "previous").to_host(), {
            "schemaVersion": 2, "debugLogging": True, "revision": 0,
            "previousMode": "previous", "restartThresholdSeconds": 3,
        })
        old = {"schemaVersion": 1, "revision": 8, "debugLogging": True, "volumeLimit": 2}
        self.assertEqual(read_settings(old, ACTION_PREFIX + "volumeup").to_host(), {
            "schemaVersion": 2, "debugLogging": True, "revision": 8, "volumeStep": 10, "volumeLimit": 100,
        })
        self.assertEqual(read_settings(old, ACTION_PREFIX + "next").to_host(), {
            "schemaVersion": 1, "debugLogging": True, "revision": 8,
        })

    def test_settings_validate_types_ranges_and_preserve_future_schema(self):
        raw = {"schemaVersion": 2, "revision": 1.0, "volumeStep": True, "volumeLimit": 101, "token": "fictício"}
        self.assertEqual(read_settings(raw, ACTION_PREFIX + "volumedown").to_host(), {
            "schemaVersion": 2, "debugLogging": False, "revision": 1, "volumeStep": 10, "volumeLimit": 0,
        })
        self.assertEqual(read_settings({
            "schemaVersion": 2, "previousMode": {}, "restartThresholdSeconds": -1,
        }, ACTION_PREFIX + "previous").options.threshold_seconds, 3)
        self.assertIsNone(read_settings({"schemaVersion": 3}, ACTION_PREFIX + "mute"))
        self.assertIsNone(read_settings({"schemaVersion": 2}, ACTION_PREFIX + "shuffle"))

    def test_repeat_migrates_and_keeps_shuffle_at_schema_one(self):
        previous = {"schemaVersion": 1, "revision": 7, "debugLogging": True}
        repeat = read_settings(previous, ACTION_PREFIX + "repeat")
        self.assertEqual(repeat.to_host(), {
            "schemaVersion": 2, "revision": 7, "debugLogging": True,
            "repeatMode": "cycle", "repeatOrder": ["None", "Playlist", "Track"],
        })
        self.assertEqual(read_settings(previous, ACTION_PREFIX + "shuffle").to_host(), previous)
        self.assertIsNone(read_settings({"schemaVersion": 3}, ACTION_PREFIX + "repeat"))

    def test_repeat_order_validation_defaults_safely_and_accepts_one_omission(self):
        for invalid in ([], ["Track"], ["Track", "Track"], ["Smart", "Track"],
                        ["None", "Playlist", "Track", "None"], ["Track", {}], "Track,None"):
            with self.subTest(value=invalid):
                raw = {"schemaVersion": 2, "repeatMode": "enabled", "repeatOrder": invalid}
                normalized = read_settings(raw, ACTION_PREFIX + "repeat").to_host()
                self.assertEqual(normalized["repeatOrder"], ["None", "Playlist", "Track"])
                self.assertEqual(normalized["repeatMode"], "cycle")
        raw = {"schemaVersion": 2, "repeatOrder": ["Track", "None"]}
        self.assertEqual(read_settings(raw, ACTION_PREFIX + "repeat").to_host()["repeatOrder"], ["None", "Track"])
