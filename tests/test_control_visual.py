"""Pixels, estado confirmado, ciclo de vida e feedback dos controles."""

from dataclasses import replace
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile
from unittest.mock import Mock, patch

from great_spotify.appearance import Appearance, ImageLayer
from great_spotify.control_visual import ControlVisual, Feedback, control_frame
from great_spotify.mpris import CommandResult
from great_spotify.mpris_state import Capabilities, Loop, MediaState, Playback
from great_spotify.render import SYMBOLS, Surface, VisualEngine, VisualState
from great_spotify.runtime import HostSession, load_manifest
from great_spotify.settings import ACTION_PREFIX, read_settings
from great_spotify.visual_assets import AssetStore

from scripts.package import build
from test_visual import SPLIT, pixels


class ControlPixels(unittest.TestCase):
    def setUp(self):
        scratch = TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.engine = VisualEngine(AssetStore(Path(scratch.name)))
        self.appearance = Appearance(radius=0, background_mode="transparent", text_color="#ffeeaa", text_size=18)

    def project(self, kind, state, config, step=None, feedback=Feedback()):
        return control_frame(kind, state, ControlVisual.read(config, kind), step, feedback)

    def picture(self, kind, current, state=VisualState.READY, style=None):
        return self.engine.frame(Surface.LCD, kind, style or self.appearance, state, control=current)

    def test_volume_bar_uses_observed_width_and_keeps_step_independent(self):
        settings = {"controls": {"volumeMode": "always", "showStep": True, "showBar": True,
                                 "barColor": "rgb(12,200,55)", "barWidth": 8}}
        for key, volume, step in (("volumeup", .27, 11), ("volumedown", .78, 3)):
            with self.subTest(key=key):
                config = self.project(key, MediaState(volume=volume), settings, step)
                self.assertEqual(config.lines, (f"{volume:.0%}", f"Passo {step} p.p."))
                _, rgba = pixels(self.picture(key, config))
                self.assertEqual(rgba(15, 180), (12, 200, 55, 255))
                self.assertLess(rgba(170, 180)[3], 70)
                self.assertEqual(rgba(15, 177)[3], 0)
                self.assertTrue(any(rgba(x, y) == (255, 238, 170, 255)
                                    for y in range(117, 170) for x in range(60, 136)))
        self.assertEqual(self.project("volumeup", MediaState(volume=1.2), settings, 100).bar[0], 172)

    def test_temporary_volume_uses_only_observed_value_and_excludes_mute(self):
        raw = {"controls": {"volumeMode": "pressed", "showStep": True}}
        state = MediaState(volume=.372)
        self.assertEqual(self.project("volumeup", state, raw, 7).lines, ("Passo 7 p.p.",))
        flash = Feedback(temporary_volume=True)
        self.assertEqual(self.project("volumeup", state, raw, 7, flash).lines, ("37%", "Passo 7 p.p."))
        self.assertEqual(self.project("mute", state, raw, 7, flash).lines, ())
        missing = self.project("volumedown", MediaState(), raw, 5, flash)
        self.assertEqual(missing.lines, ("Passo 5 p.p.",))
        self.assertIsNone(missing.bar)

    def test_mute_independent_icons_colors_text_and_images(self):
        image = self.engine.import_image(SPLIT)
        settings = {"controls": {"showStateText": True, "volumeMode": "always",
                                 "off": {"text": "Sem áudio", "color": "#cdaa77", "opacity": 0},
                                 "on": {"text": "É música", "color": "#ffffff"}},
                    "stateOn": {"asset": image, "scale": 105}}
        active = self.project("mute", MediaState(volume=.43), settings)
        inactive = self.project("mute", MediaState(volume=0.), settings)
        self.assertEqual((active.symbol, inactive.symbol), ("sound", "mute"))
        self.assertEqual((active.image.asset, inactive.image.asset), (image, ""))
        self.assertEqual((active.color, inactive.color, inactive.opacity), ("#ffffff", "#cdaa77", 100))
        self.assertEqual((active.lines, inactive.lines), (("É música", "43%"), ("Sem áudio", "0%")))
        self.assertNotEqual(self.picture("mute", active), self.picture("mute", inactive))

    def test_shuffle_light_position_glow_and_state_alpha(self):
        settings = {"controls": {"indicator": True, "indicatorSize": 14, "indicatorX": 77,
                                 "indicatorY": 24, "indicatorColor": "#11cc88", "glow": True,
                                 "off": {"opacity": 55}, "on": {"opacity": 100}}}
        off = self.project("shuffle", MediaState(shuffle=False), settings)
        on = self.project("shuffle", MediaState(shuffle=True), settings)
        _, dark = pixels(self.picture("shuffle", off))
        _, bright = pixels(self.picture("shuffle", on))
        self.assertEqual(bright(147, 51), (17, 204, 136, 255))
        self.assertLess(dark(147, 51)[3], 50)
        self.assertEqual(dark(105, 53)[3], 0)
        self.assertGreater(bright(105, 53)[3], 10)
        self.assertEqual(off.glow, "")
        self.assertEqual(on.glow, "#11cc88")

    def test_shuffle_states_are_distinct_without_activation_light_or_text(self):
        raw = {"controls": {"indicator": False}}
        off = self.project("shuffle", MediaState(shuffle=False), raw)
        on = self.project("shuffle", MediaState(shuffle=True), raw)
        self.assertIsNone(off.light)
        self.assertIsNone(on.light)
        self.assertEqual((off.symbol, on.symbol), ("shuffle-off", "shuffle"))
        self.assertNotEqual(self.picture("shuffle", off), self.picture("shuffle", on))

    def test_repeat_symbols_are_distinct_and_custom_images_take_priority(self):
        raw = {"controls": {"showStateText": True, "indicator": False}}
        projected = [self.project("repeat", MediaState(loop=loop), raw) for loop in Loop]
        self.assertEqual({frame.symbol for frame in projected}, {"repeat-off", "repeat", "repeat-one"})
        self.assertEqual(len({self.picture("repeat", frame) for frame in projected}), 3)
        custom = self.engine.import_image(SPLIT)
        raw["stateOne"] = {"asset": custom}
        target = self.project("repeat", MediaState(loop=Loop.ONE), raw)
        self.assertEqual(target.image.asset, custom)
        self.assertNotEqual(self.picture("repeat", target), self.picture("repeat", projected[-1]))
        self.assertIsNone(self.project("repeat", MediaState(), raw))

    def test_pressure_and_error_have_distinct_renders(self):
        own = self.engine.import_image(SPLIT)
        style = replace(self.appearance, unavailable=ImageLayer(own), unsupported=ImageLayer(own, scale=140))
        statuses = (
            Feedback(), Feedback(pulse=65), Feedback("Falha no comando", "error"),
        )
        rendered = [self.picture("previous", self.project("previous", MediaState(), {}, feedback=state), style=style)
                    for state in statuses]
        rendered += [self.picture("previous", None, state, style) for state in
                     (VisualState.UNAVAILABLE, VisualState.UNSUPPORTED)]
        self.assertEqual(len(set(rendered)), 5)
        _, neutral = pixels(rendered[1])
        _, error = pixels(rendered[2])
        r, g, b, _ = neutral(4, 80)
        self.assertGreater(min(r, g, b), 0)
        self.assertLessEqual(max(r, g, b) - min(r, g, b), 4)
        self.assertGreater(error(4, 80)[0], error(4, 80)[1])

    def test_development_package_includes_every_runtime_symbol(self):
        with TemporaryDirectory() as temp:
            archive, _ = build(Path(temp))
            with ZipFile(archive) as package:
                files = set(package.namelist())
        for symbol in SYMBOLS:
            self.assertTrue(any(member.endswith(f"/assets/{symbol}.svg") for member in files), symbol)

    def test_normalization_round_trip_preserves_behavior_and_legacy_appearance(self):
        legacy = {"schemaVersion": 2, "volumeStep": 9, "volumeLimit": 77, "debugLogging": True,
                  "visual": {"schemaVersion": 1, "radius": 38, "backgroundColor": "#423441"}}
        first = read_settings(legacy, ACTION_PREFIX + "volumeup")
        self.assertIsNone(first.control_visual)
        legacy["visual"]["controls"] = {"showBar": True, "volumeMode": "pressed", "volumeMs": 600,
                                         "animationMs": -40, "barColor": "#nnn"}
        configured = read_settings(legacy, ACTION_PREFIX + "volumeup")
        self.assertEqual(configured.options, first.options)
        self.assertEqual(configured.appearance, first.appearance)
        self.assertEqual(configured.control_visual.animation_ms, 240)
        self.assertEqual(read_settings(configured.to_host(), ACTION_PREFIX + "volumeup"), configured)
        repeat = read_settings({"visual": {"schemaVersion": 1, "stateOne": {"asset": "b" * 64}}},
                               ACTION_PREFIX + "repeat")
        self.assertEqual(repeat.to_host()["visual"]["stateOne"]["asset"], "b" * 64)


class ControlSessions(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.out = []
        self.now = 10.
        self.state = MediaState(playback=Playback.PLAYING, volume=.45, shuffle=False, loop=Loop.OFF,
                                capabilities=Capabilities(True, frozenset({"Next", "Previous"}),
                                                          frozenset({"Volume", "Shuffle", "LoopStatus"})))
        self.media = Mock(available=True, state=self.state)
        self.commands = Mock()
        self.timer = patch("great_spotify.runtime.GLib.timeout_add", return_value=21)
        self.cancel = patch("great_spotify.runtime.GLib.source_remove")
        self.add_timer = self.timer.start()
        self.remove_timer = self.cancel.start()
        self.addCleanup(self.timer.stop)
        self.addCleanup(self.cancel.stop)
        self.host = HostSession(load_manifest(), lambda packet: self.out.append(packet) or True,
                                media=self.media, controls=self.commands, lcd_enabled=True,
                                visual=VisualEngine(AssetStore(Path(temp.name))), clock=lambda: self.now)
        self.host.open("greatspotify")
        self.send("deviceDidConnect", device="dock",
                  deviceInfo={"name": "Ulanzi D200X", "type": 0, "size": {"columns": 5, "rows": 3}})

    def send(self, event, name="one", kind="volumeup", **fields):
        self.host.receive(json.dumps({"event": event, "context": name, "action": ACTION_PREFIX + kind, **fields}).encode())

    def show(self, name="one", kind="volumeup", coordinate=(1, 0), **raw):
        self.send("willAppear", name, kind, device="dock", payload={"controller": "Keypad", "width": 196,
                  "height": 196, "coordinates": dict(zip(("column", "row"), coordinate)),
                  "settings": {"schemaVersion": 1, "visual": {"schemaVersion": 1, "controls": raw}}})

    def frames(self, name="one"):
        return [p["payload"]["image"] for p in self.out if p["event"] == "setImage" and p["context"] == name]

    def external(self, **change):
        self.media.state = replace(self.media.state, **change)
        self.host._media_changed(self.media.state)

    def advance(self, seconds):
        self.now += seconds
        self.host._effect_tick()

    def callback(self):
        return self.commands.submit.call_args.args[-1]

    def test_pressure_waits_for_real_result_and_failure_never_changes_shuffle(self):
        self.show(kind="shuffle", showStateText=True, feedbackMs=250)
        off = self.frames()[-1]
        self.send("keyDown", kind="shuffle")
        pressed = self.frames()[-1]
        self.assertNotEqual(pressed, off)
        self.assertFalse(self.media.state.shuffle)
        effect = self.host.contexts["one"].effect
        self.assertEqual(effect.label, "")
        self.callback()(CommandResult.DENIED)
        self.assertEqual(effect.tone, "error")
        self.assertEqual(self.frames()[-1], pressed)
        self.advance(.05)
        self.assertNotEqual(self.frames()[-1], pressed)
        self.assertFalse(self.media.state.shuffle)
        self.advance(.3)
        self.assertEqual(self.frames()[-1], off)
        self.assertIsNone(self.host.effect_source)
        self.external(shuffle=True)
        self.assertNotEqual(self.frames()[-1], off)

    def test_temporary_volume_starts_on_press_renews_after_confirmation_and_expires(self):
        self.show(volumeMode="pressed", volumeMs=650, feedbackMs=0, animate=False)
        baseline = self.frames()[-1]
        self.send("keyDown")
        self.assertNotEqual(self.frames()[-1], baseline)
        self.add_timer.assert_called_with(650, self.host._effect_tick)
        count = len(self.frames())
        self.external(volume=.45)
        self.assertEqual(len(self.frames()), count)
        self.now += .8
        self.external(volume=.55)
        self.callback()(CommandResult.CONFIRMED)
        self.assertEqual(self.host.contexts["one"].effect.volume_end, self.now + .65)
        self.assertNotEqual(self.frames()[-1], baseline)
        self.advance(.66)
        self.assertEqual(self.frames()[-1], baseline)

    def test_multiple_contexts_share_timer_and_settings_without_duplicate_frames(self):
        self.show("one", feedbackMs=0, animationMs=500)
        self.show("two", coordinate=(2, 0), animate=False, feedbackMs=0, volumeMode="always")
        self.show("three", coordinate=(3, 0), feedbackMs=0, animationMs=500)
        initial = self.frames("two")[-1]
        self.send("keyDown")
        self.send("keyDown", "three")
        self.assertEqual(self.host.effect_source, 21)
        self.add_timer.assert_called_with(50, self.host._effect_tick)
        self.remove_timer.assert_called_with(21)
        self.external(volume=.67)
        self.assertNotEqual(self.frames("two")[-1], initial)
        counts = [len(self.frames(name)) for name in ("one", "three")]
        self.advance(.050)
        self.assertEqual([len(self.frames(name)) for name in ("one", "three")], [count + 1 for count in counts])
        callback = self.callback()
        self.send("willDisappear", "three")
        self.send("willDisappear", "one")
        self.assertIsNone(self.host.effect_source)
        count = len(self.out)
        callback(CommandResult.CONFIRMED)
        self.assertEqual(len(self.out), count)

    def test_success_keeps_internal_confirmation_without_extra_feedback(self):
        self.show(kind="repeat", feedbackMs=300)
        self.send("keyDown", kind="repeat")
        first = self.callback()
        self.send("keyUp", kind="repeat")
        self.send("keyDown", kind="repeat")
        second = self.callback()
        first(CommandResult.CONFIRMED)
        self.assertEqual(self.host.contexts["one"].effect.label, "")
        self.external(loop=Loop.ALL)
        self.advance(.05)
        updated = self.frames()[-1]
        second(CommandResult.CONFIRMED)
        binding = self.host.contexts["one"]
        self.assertIs(binding.last_result, CommandResult.CONFIRMED)
        self.assertEqual((binding.effect.label, binding.effect.tone, binding.effect.result_end), ("", "", 0))
        self.assertEqual(self.frames()[-1], updated)
        self.host.disconnect()
        self.assertIsNone(self.host.effect_source)
        self.assertFalse(self.host.contexts)

    def test_encoders_and_ambiguous_placement_do_not_schedule_or_publish(self):
        for context, destination in (("encoder", (2, 3)), ("first", (0, 0))):
            self.show(context, coordinate=destination, volumeMode="pressed")
            self.send("keyDown", context)
            self.callback()(CommandResult.CONFIRMED)
            self.assertEqual(self.frames(context), [])
        self.add_timer.assert_not_called()

    def test_playlist_lcd_keeps_only_the_partial_warning(self):
        self.show(kind="playlist")
        binding = self.host.contexts["one"]
        service = self.host.playlists = Mock()
        service.content.return_value = None
        service.status.return_value = "active"
        self.host._start_playlist("one", binding)
        service.start.call_args.args[-1]("started")
        self.assertEqual(binding.effect.label, "")
        self.assertIn("confirmada", binding.playlist_result)
        self.host._start_playlist("one", binding)
        service.start.call_args.args[-1]("partial", ("volume",))
        self.assertEqual(binding.effect.label, "Ajustes incompletos")
        self.assertIn("volume", binding.playlist_result)

    def test_unavailability_cancels_effect_and_second_ready_state_is_observed(self):
        self.show(kind="shuffle", showStateText=True)
        self.send("keyDown", kind="shuffle")
        self.assertIsNotNone(self.host.effect_source)
        live = self.frames()[-1]
        self.media.available = False
        self.external()
        self.assertIsNone(self.host.effect_source)
        unavailable = self.frames()[-1]
        self.assertNotEqual(unavailable, live)
        self.media.available = True
        self.external(capabilities=Capabilities())
        self.assertNotEqual(self.frames()[-1], unavailable)
        self.external(capabilities=self.state.capabilities, shuffle=True)
        self.assertNotEqual(self.frames()[-1], live)

    def test_actual_preview_on_external_update_and_example_stays_isolated(self):
        self.send("propertyInspectorDidAppear", "pi", "shuffle")
        base = {"command": "visual-preview", "request": 1, "visual": {"schemaVersion": 1,
                "controls": {"showStateText": True}}}
        self.send("sendToPlugin", "pi", "shuffle", payload={**base, "state": "actual"})
        self.external(shuffle=True)
        self.assertEqual(self.out[-1]["payload"], {"visualStateChanged": True})
        self.send("sendToPlugin", "pi", "shuffle", payload={**base, "request": 2, "state": "off"})
        self.assertEqual(self.out[-1]["payload"]["visualPreview"]["request"], 2)
        count = len(self.out)
        self.external(shuffle=False)
        self.assertEqual(len(self.out), count)
        self.assertEqual(self.frames("pi"), [])
        self.commands.submit.assert_not_called()
