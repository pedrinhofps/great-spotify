"""Pixels, arquivos importados e simulação da ação visual de referência."""

import base64
import json
import struct
import tempfile
import unittest
from dataclasses import replace
from io import BytesIO
from pathlib import Path
from unittest.mock import Mock

import cairo

from great_spotify.appearance import Appearance, ImageLayer
from great_spotify.mpris_state import Capabilities, MediaState
from great_spotify.render import SYMBOLS, Surface, VisualEngine, VisualState
from great_spotify.runtime import HostSession, NEXT, load_manifest
from great_spotify.settings import read_settings
from great_spotify.visual_assets import AssetStore, GdkPixbuf, InvalidImage, decode_image, png_bytes

SVG = b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 200 100">%s</svg>'
SPLIT = SVG % (b'<rect width="100" height="100" fill="#ff0000"/>'
               b'<rect x="100" width="100" height="100" fill="#0000ff"/>')


def pixels(frame):
    result = cairo.ImageSurface.create_from_png(BytesIO(frame))
    data = result.get_data()

    def rgba(x, y):
        pixel = struct.unpack_from("=I", data, y * result.get_stride() + 4 * x)[0]
        return tuple((pixel >> offset) & 255 for offset in (16, 8, 0, 24))

    return (result.get_width(), result.get_height()), rgba


class VisualTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.store = AssetStore(self.root / "assets")
        self.engine = VisualEngine(self.store)

    def test_square_wide_alpha_rounded_corners_and_symbol_color(self):
        style = Appearance(background_color="#182438", radius=32, symbol_color="#fd8d52")
        for surface in Surface:
            with self.subTest(surface=surface):
                (width, height), rgba = pixels(self.engine.frame(surface, "next", style))
                center = width // 2
                self.assertEqual((width, height), surface.value)
                self.assertEqual(rgba(0, 0), (0, 0, 0, 0))
                self.assertEqual(rgba(center, 16), (24, 36, 56, 255))
                self.assertEqual(rgba(center - 10, 98), (253, 141, 82, 255))

    def test_gradient_directions_and_transparent_background(self):
        horizontal = Appearance(background_mode="gradient", background_color="#ff0000",
                                gradient_color="#0000ff", gradient_angle=0, radius=0)
        _, rgba = pixels(self.engine.frame(Surface.LCD, "next", horizontal))
        self.assertGreater(rgba(3, 5)[0], 245)
        self.assertGreater(rgba(192, 5)[2], 245)
        _, vertical = pixels(self.engine.frame(Surface.LCD, "next", replace(horizontal, gradient_angle=90)))
        self.assertGreater(vertical(12, 3)[0], 245)
        self.assertGreater(vertical(12, 192)[2], 245)
        _, transparent = pixels(self.engine.frame(Surface.LCD, "next", replace(horizontal, background_mode="transparent")))
        self.assertEqual(transparent(12, 3), (0, 0, 0, 0))
        self.assertEqual(transparent(80, 98)[3], 255)

    def test_layers_scale_fit_crop_offsets_opacity_and_replacement(self):
        asset = self.engine.import_image(SPLIT)
        style = Appearance(background_mode="transparent", radius=0, symbol=ImageLayer(asset=asset))
        _, fit = pixels(self.engine.frame(Surface.LCD, "next", style))
        self.assertEqual(fit(70, 98), (255, 0, 0, 255))
        self.assertEqual(fit(120, 98), (0, 0, 255, 255))
        self.assertEqual(fit(70, 68)[3], 0)
        cropped = replace(style, symbol=ImageLayer(asset=asset, crop=True, opacity=50, x=15, scale=130))
        _, crop = pixels(self.engine.frame(Surface.LCD, "next", cropped))
        self.assertAlmostEqual(crop(70, 68)[3], 128, delta=1)
        self.assertEqual(crop(100, 98)[2], 0)
        self.assertGreater(crop(125, 98)[2], 120)
        multi = replace(style, background=ImageLayer(asset=asset, crop=True, opacity=25))
        _, layers = pixels(self.engine.frame(Surface.LCD, "next", multi))
        self.assertEqual(layers(70, 98), (255, 0, 0, 255))
        self.assertAlmostEqual(layers(12, 12)[3], 64, delta=1)

    def test_symbols_text_and_states_change_frames_without_mutating_other_instances(self):
        style = Appearance()
        frames = {self.engine.frame(Surface.LCD, symbol, style) for symbol in SYMBOLS}
        self.assertEqual(len(frames), len(SYMBOLS))
        ready = self.engine.frame(Surface.LCD, "next", style)
        self.assertIs(self.engine.frame(Surface.LCD, "next", style), ready)
        self.assertNotEqual(self.engine.frame(Surface.LCD, "next", replace(style, text="Próxima • ♪", font="Serif")), ready)
        self.assertNotEqual(self.engine.frame(Surface.LCD, "next", style, VisualState.UNAVAILABLE),
                            self.engine.frame(Surface.LCD, "next", style, VisualState.UNSUPPORTED))
        asset = self.engine.import_image(SPLIT)
        custom = replace(style, unavailable=ImageLayer(asset=asset))
        self.assertEqual(self.engine.frame(Surface.LCD, "next", custom), ready)
        _, rgba = pixels(self.engine.frame(Surface.LCD, "next", custom, VisualState.UNAVAILABLE))
        self.assertEqual(rgba(71, 80), (255, 0, 0, 255))

    def test_canonical_imports_persist_and_cache_shared_pixels(self):
        svg = self.engine.import_image(SPLIT)
        self.assertEqual(svg, self.engine.import_image(SPLIT))
        self.assertIs(self.store.get(svg), self.store.get(svg))
        self.assertIsNotNone(AssetStore(self.store.root).get(svg))
        for kind in ("png", "jpeg", "webp"):
            with self.subTest(kind=kind):
                pix = GdkPixbuf.Pixbuf.new(GdkPixbuf.Colorspace.RGB, False, 8, 64, 40)
                pix.fill(0x5588cbff)
                success, data = pix.save_to_bufferv(kind, [], [])
                self.assertTrue(success)
                photo = self.store.get(self.engine.import_image(data))
                self.assertEqual((photo.get_width(), photo.get_height()), (64, 40))
        self.assertIsNone(self.store.get("../../privado"))

    def test_malformed_images_pixel_budget_and_unsafe_svg(self):
        huge = bytearray(png_bytes(cairo.ImageSurface(cairo.FORMAT_ARGB32, 1, 1)))
        struct.pack_into(">II", huge, 16, 5000, 5000)
        for data in (
            b"nao-imagem", b"\x89PNG\r\n\x1a\n", bytes(huge), b"GIF89a",
            b"<?xml version='1.0'?><!DOCTYPE svg [<!ENTITY segredo SYSTEM 'file:///etc/passwd'>]>" + SVG % b"&segredo;",
            SVG % b"<script>alert(1)</script>", SVG % b'<rect onload="alert(1)" width="50" height="50"/>',
            SVG % b'<image href="https://example.invalid/photo.png"/>',
            SVG % b'<use href="#local"/>', SVG % b'<style>@import "https://example.invalid/x";</style>',
            SVG % b'<rect width="200" height="100" style="fill:url(file:///etc/passwd)"/>',
            SVG % b'<rect width="200" height="100" fill="url(#ausente)"/>',
            SVG % b'<rect width="200" height="100" fill="url(https://example.invalid/x)"/>',
            SVG % b'<rect width="200" height="100" transform="scale(1e500)"/>',
        ):
            with self.subTest(data=data[:65]), self.assertRaises(InvalidImage):
                self.engine.import_image(data)
        self.assertFalse(self.store.root.exists())
        gradient = SVG % (b'<defs><linearGradient id="local"><stop offset="0" stop-color="#ffffff"/>'
                          b'<stop offset="1" stop-color="#000000"/></linearGradient></defs>'
                          b'<rect width="200" height="100" fill="url(#local)"/>')
        self.assertEqual(decode_image(gradient).get_width(), 200)

    def test_webp_canvas_matches_coded_frame_before_decoding(self):
        pix = GdkPixbuf.Pixbuf.new(GdkPixbuf.Colorspace.RGB, False, 8, 64, 40)
        pix.fill(0x5588cbff)
        success, data = pix.save_to_bufferv("webp", [], [])
        self.assertTrue(success)
        frame = data[12:]
        if frame.startswith(b"VP8X"):
            frame = frame[18:]
        small_canvas = b"VP8X" + struct.pack("<I", 10) + b"\0" * 10
        content = b"WEBP" + small_canvas + frame
        with self.assertRaisesRegex(InvalidImage, "inconsistentes"):
            decode_image(b"RIFF" + struct.pack("<I", len(content)) + content)

    def test_visual_schema_preserves_functional_settings_and_refuses_future_style(self):
        style = Appearance(text="Música nova", symbol_size=122, symbol=ImageLayer(scale=130, opacity=38))
        a = read_settings({"schemaVersion": 1, "debugLogging": True, "revision": 3, "visual": style.to_host()}, NEXT)
        b = read_settings({"debug": True}, NEXT)
        self.assertEqual(a.appearance, style)
        self.assertEqual(a.to_host()["visual"], style.to_host())
        self.assertEqual(a.revision, 3)
        self.assertTrue(b.debug_logging)
        self.assertIsNone(b.appearance)
        future = read_settings({"schemaVersion": 1, "visual": {"schemaVersion": 99}}, NEXT)
        self.assertFalse(future.visual_compatible)
        volume = read_settings({"schemaVersion": 2, "volumeStep": 7, "volumeLimit": 80,
                                "visual": style.to_host()}, NEXT.replace("next", "volumeup"))
        self.assertEqual(volume.to_host(), {"schemaVersion": 2, "debugLogging": False, "revision": 0,
                                           "volumeStep": 7, "volumeLimit": 80, "visual": style.to_host()})

    def test_extended_style_normalizes_rgb_and_rejects_invalid_geometry(self):
        style = Appearance.read({"schemaVersion": 1, "backgroundColor": "rgb(17, 33, 255)",
                                 "symbolColor": "256,0,0", "textColor": "0, 16, 32",
                                 "symbolAlign": "right", "symbolX": -20, "symbolY": 101,
                                 "symbolRotation": 89, "textAlign": [], "textVisible": False})
        self.assertEqual((style.background_color, style.symbol_color, style.text_color), ("#1121ff", "#f0f2f5", "#001020"))
        self.assertEqual((style.symbol_x, style.symbol_y, style.symbol_rotation), (-20, 0, 89))
        self.assertEqual((style.symbol_align, style.text_align, style.text_visible), ("right", "center", False))
        self.assertEqual(Appearance.read(style.to_host()), style)

    def test_extended_background_and_symbol_transform_preserve_alpha_and_shift_pixels(self):
        style = Appearance(background_color="#804020", background_opacity=50, background_darken=50, radius=0)
        _, filled = pixels(self.engine.frame(Surface.LCD, "next", style))
        # Cairo armazena RGB pré-multiplicado pelo alfa.
        self.assertEqual(filled(18, 18), (32, 16, 8, 128))
        transparent = replace(style, background_mode="transparent", symbol_align="left", symbol_opacity=50,
                              symbol_rotation=90, symbol_x=10, symbol_y=-15)
        _, moved = pixels(self.engine.frame(Surface.LCD, "next", transparent))
        self.assertEqual(moved(98, 98)[3], 0)
        self.assertEqual(moved(70, 62)[3], 128)
        self.assertEqual(moved(18, 18), (0, 0, 0, 0))
        with_text = replace(transparent, text="Faixa", text_align="left", text_x=15, text_y=-10)
        hidden = replace(with_text, text_visible=False)
        self.assertNotEqual(self.engine.frame(Surface.LCD, "next", with_text),
                            self.engine.frame(Surface.LCD, "next", hidden))


class VisualProtocolTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.engine = VisualEngine(AssetStore(Path(temp.name)))
        self.sent = []
        self.media = Mock(available=True, state=MediaState(capabilities=Capabilities(True, frozenset({"Next"}))))
        self.host = HostSession(load_manifest(), lambda p: self.sent.append(p) or True, visual=self.engine,
                                media=self.media, lcd_enabled=True)
        self.host.open("greatspotify")

    def send(self, event, context=None, **fields):
        self.host.receive(json.dumps({"event": event, "context": context, **fields}).encode())

    def connect(self, name="Ulanzi D200X", device="dock"):
        self.send("deviceDidConnect", device=device, deviceInfo={
            "name": name, "type": 0, "size": {"columns": 5, "rows": 3},
        })

    def show(self, context, column, row, device="dock", width=196):
        self.send("willAppear", context, action=NEXT, device=device, payload={
            "coordinates": {"column": column, "row": row}, "controller": "Keypad",
            "width": width, "height": 196,
        })

    def images(self):
        return [p for p in self.sent if p["event"] == "setImage"]

    def test_square_updates_only_on_frame_changes_and_disappears(self):
        self.connect()
        self.show("square", 1, 0)
        self.assertEqual(len(self.images()), 1)
        style = Appearance(symbol_color="#ff0000")
        self.send("didReceiveSettings", "square", action=NEXT, payload={
            "settings": {"schemaVersion": 1, "revision": 1, "visual": style.to_host()},
        })
        self.assertEqual(len(self.images()), 2)
        self.host._media_changed(self.media.state)
        self.assertEqual(len(self.images()), 2)
        self.media.available = False
        self.host._media_changed(self.media.state)
        self.assertEqual(len(self.images()), 3)
        self.send("willDisappear", "square", action=NEXT)
        self.host._media_changed(self.media.state)
        self.assertEqual(len(self.images()), 3)
        self.assertTrue(all(p["context"] == "square" for p in self.images()))

    def test_fallback_encoder_ambiguous_unknown_and_disconnected_are_blocked(self):
        self.connect("Nome personalizado", device="renamed")
        self.show("unknown-model", 1, 0, device="renamed")
        self.connect()
        for column, row, width in ((0, 0, 196), (2, 3, 196), (4, 3, 196), (3, 2, 452), (4, 2, 196)):
            self.show(f"pos-{column}-{row}", column, row, width=width)
        self.show("unknown-device", 2, 1, device="outro")
        self.assertEqual(self.images(), [])
        self.show("square", 1, 0)
        self.send("deviceDidDisconnect", device="dock")
        self.media.available = False
        self.host._media_changed(self.media.state)
        self.assertEqual(len(self.images()), 1)

    def test_device_reconnect_restores_only_placements_still_visible(self):
        self.show("square", 1, 0)
        self.show("gone", 2, 0)
        self.show("origin", 0, 0)
        self.show("encoder", 2, 3)
        self.assertEqual(self.images(), [])
        self.connect()
        self.assertCountEqual([p["context"] for p in self.images()], ["gone", "square"])
        self.send("keyDown", "square", action=NEXT)
        before_disconnect = len(self.images())
        self.send("deviceDidDisconnect", device="dock")
        self.assertFalse(self.host.contexts["square"].pressed)
        self.send("willDisappear", "gone", action=NEXT)
        self.host._media_changed(self.media.state)
        self.assertEqual(len(self.images()), before_disconnect)
        self.connect("Nome personalizado")
        self.assertEqual(len(self.images()), before_disconnect)
        self.connect()
        self.connect()
        self.assertEqual([p["context"] for p in self.images()][before_disconnect:], ["square"])

    def test_inspector_preview_and_import_never_grant_lcd(self):
        self.connect()
        self.show("physical", 2, 3)
        self.send("sendToPlugin", "physical", action=NEXT, payload={
            "command": "visual-import", "request": 1, "data": base64.b64encode(SPLIT).decode(),
        })
        asset = self.sent[-1]["payload"]["visualImport"]["asset"]
        self.send("sendToPlugin", "physical", action=NEXT, payload={
            "command": "visual-preview", "request": 2, "visual": Appearance(symbol=ImageLayer(asset=asset)).to_host(),
        })
        preview = self.sent[-1]["payload"]["visualPreview"]
        self.assertEqual(preview["request"], 2)
        png = base64.b64decode(preview["image"].split(",")[1])
        self.assertEqual(pixels(png)[0], (196, 196))
        self.assertEqual(self.images(), [])

    def test_inspector_can_preview_before_will_appear_and_stops_after_close(self):
        command = {"command": "visual-preview", "request": 1, "visual": None}
        self.send("sendToPlugin", "square", action=NEXT, payload=command)
        self.assertEqual(len(self.sent), 1)
        self.send("propertyInspectorDidAppear", "square", action=NEXT)
        self.send("sendToPlugin", "square", action=NEXT, payload=command)
        self.assertIn("visualPreview", self.sent[-1]["payload"])
        self.send("propertyInspectorDidDisappear", "square", action=NEXT)
        self.send("sendToPlugin", "square", action=NEXT, payload=command)
        self.assertEqual(len(self.sent), 2)
        self.assertEqual(self.images(), [])

    def test_other_local_actions_reuse_preview_and_publish_only_on_qualified_lcd(self):
        from great_spotify.runtime import LIKE, PLAYLIST, VISUAL_ACTIONS

        self.connect()
        for index, action in enumerate(VISUAL_ACTIONS):
            if action in (NEXT, LIKE, PLAYLIST, "io.github.pedrinhofps.greatspotify.playpause"):
                continue
            with self.subTest(action=action):
                context = f"square-{index}"
                self.send("willAppear", context, action=action, device="dock", payload={
                    "coordinates": {"column": 1, "row": 0}, "controller": "Keypad", "width": 196, "height": 196,
                })
                count_before = len(self.images())
                self.assertTrue(any(packet["context"] == context for packet in self.images()))
                style = Appearance(symbol_opacity=75)
                self.send("didReceiveSettings", context, action=action, payload={"settings": {
                    "revision": 1, "visual": style.to_host(),
                }})
                self.assertEqual(len(self.images()), count_before + 1)
                self.send("sendToPlugin", context, action=action, payload={
                    "command": "visual-preview", "request": 1, "visual": style.to_host(), "state": "ready",
                })
                output = self.sent[-1]["payload"]["visualPreview"]
                self.assertTrue(output["lcd"])
                frame = self.engine.frame(Surface.LCD, VISUAL_ACTIONS[action], style, VisualState.READY)
                self.assertEqual(base64.b64decode(output["image"].split(",")[1]), frame)

    def test_actual_preview_is_invalidated_only_when_media_state_changes(self):
        self.send("propertyInspectorDidAppear", "pi", action=NEXT)
        self.send("sendToPlugin", "pi", action=NEXT, payload={
            "command": "visual-preview", "request": 1, "visual": None, "state": "actual",
        })
        self.host._media_changed(self.media.state)
        self.assertEqual(len(self.sent), 2)
        self.media.available = False
        self.host._media_changed(self.media.state)
        self.assertEqual(self.sent[-1]["payload"], {"visualStateChanged": True})
        self.host._media_changed(self.media.state)
        self.assertEqual(len(self.sent), 3)
        self.send("propertyInspectorDidDisappear", "pi", action=NEXT)
        self.media.available = True
        self.host._media_changed(self.media.state)
        self.assertEqual(len(self.sent), 3)
        self.assertEqual(self.images(), [])
