"""Testes unitários e simulação do contrato .sdPlugin, sem sockets."""

import base64
import json
import logging
import os
import subprocess
import tempfile
import unittest
from io import BytesIO
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

from great_spotify.__main__ import host_options
from great_spotify.diagnostics import missing_dependencies
from great_spotify.protocol import MAX_PACKET_BYTES, decode
from great_spotify.render import Surface, render
from great_spotify.runtime import HostSession, PLUGIN_DIRECTORY, load_manifest
from great_spotify.settings import MAX_REVISION, Settings, read_settings
from scripts.diagnostico_lcd import pattern
from scripts.package import PACKAGE_FILES, build

NAMESPACE = "io.github.pedrinhofps.greatspotify"
NEXT = f"{NAMESPACE}.next"
WIDE = f"{NAMESPACE}.widekey"
RAISE_VOLUME = f"{NAMESPACE}.volumeup"


def wire(event, context, action=None, **payload):
    message = {"event": event, "context": context, "payload": payload}
    if action is not None:
        message["action"] = action
    return json.dumps(message).encode()


class ProtocolTests(unittest.TestCase):
    def test_host_arguments(self):
        argv = [
            "-port", "54321", "-pluginUUID", "id opaco",
            "-registerEvent", "registerPlugin", "-info", '{"device":[]}',
        ]
        self.assertEqual(host_options(argv).port, 54321)
        for invalid in (
            [], argv + ["-outro"], argv[:1] + ["65536"] + argv[2:],
            argv[:1] + ["não"] + argv[2:], argv[:3] + ["\x00"] + argv[4:],
            argv[:5] + ["registerPropertyInspector"] + argv[6:],
        ):
            with self.subTest(argv=invalid):
                self.assertIsNone(host_options(invalid))

    def test_wire_decodes_known_event(self):
        message = decode(wire("willAppear", "chave/1", NEXT, settings={}))
        self.assertEqual((message.event, message.context, message.action),
                         ("willAppear", "chave/1", NEXT))
        self.assertEqual(message.payload, {"settings": {}})

    def test_invalid_messages(self):
        invalid = (
            b"{", b"[]", b'{"event": ["keyDown"]}', b"{}",
            b'{"event":"keyDown","context":"\xff"}',
            b"[" * 5000 + b"]" * 5000,
            b'{"event":"keyDown","context":"id","action":null}',
            b'{"event":"keyDown","context":"id","payload":null}',
            b'{"event":"keyDown","context":"id","payload":{"value":NaN}}',
            wire("willAppear", "id", NEXT, settings=[]),
            wire("didReceiveSettings", "id"),
            wire("didReceiveSettings", "id", values={}),
            wire("keyDown", " "), wire("keyDown", "x" * 513), wire("keyDown", "id\x1b"),
            wire("keyDown", "\ud800"),
            wire("dialrotate", "encoder", NEXT, rotateEvent="left"),
            b" " * (MAX_PACKET_BYTES + 1),
        )
        for data in invalid:
            with self.subTest(data=data[:100]):
                self.assertIsNone(decode(data))

    def test_catalog_icons_are_separate_from_key_images(self):
        manifest = load_manifest()
        self.assertEqual(manifest["Icon"], "icon")
        self.assertEqual(manifest["CategoryIcon"], "icon")
        icons = set()
        for action in manifest["Actions"]:
            name = action["UUID"].removeprefix(NAMESPACE + ".")
            self.assertEqual(action["Icon"], f"catalog/{name}")
            self.assertEqual([state["Image"] for state in action["States"]], ["icon"])
            asset = action["Icon"] + ".svg"
            self.assertIn(asset, PACKAGE_FILES)
            icons.add((PLUGIN_DIRECTORY / asset).read_bytes())
        self.assertEqual(len(icons), 11)

    def test_manifest_and_license(self):
        manifest = load_manifest()
        self.assertEqual(manifest["UUID"], NAMESPACE)
        self.assertEqual(manifest["CodePathLin"], "run-plugin")
        self.assertEqual(manifest["OS"], [{"Platform": "linux"}])
        self.assertEqual(manifest["SDKVersion"], 2)
        self.assertEqual(manifest["Version"], "1.0.1")
        self.assertEqual(len(manifest["Actions"]), 11)
        self.assertEqual(len({action["UUID"] for action in manifest["Actions"]}), 11)
        for action in manifest["Actions"]:
            self.assertTrue(action["UUID"].startswith(NAMESPACE + "."))
            self.assertEqual(action["Controllers"], ["Keypad"])
            self.assertFalse(action["SupportedInMultiActions"])
            self.assertTrue((PLUGIN_DIRECTORY / action["PropertyInspectorPath"]).is_file())
            self.assertTrue((PLUGIN_DIRECTORY / (action["States"][0]["Image"] + ".png")).is_file())
        license_text = (PLUGIN_DIRECTORY / "LICENSE").read_text()
        self.assertIn("MIT License", license_text)
        self.assertIn("Copyright (c) 2026 MPRIS Now Playing contributors", license_text)
        self.assertTrue(os.access(PLUGIN_DIRECTORY / "run-plugin", os.X_OK))


class SettingsTests(unittest.TestCase):
    def test_migration_discards_unknown_fields(self):
        old = {"debug": True, "token": "dado de teste"}
        self.assertEqual(read_settings(old).to_host(), {
            "schemaVersion": 1, "debugLogging": True, "revision": 0,
        })
        self.assertIn("token", old)
        self.assertEqual(read_settings({}), Settings())
        self.assertEqual(read_settings({"schemaVersion": 0, "debug": True}), Settings(True))

    def test_current_validation(self):
        stable = {"schemaVersion": 1, "debugLogging": "true", "revision": -2}
        self.assertEqual(read_settings(stable), Settings())
        self.assertEqual(read_settings({"schemaVersion": 1, "revision": True}), Settings())
        self.assertEqual(read_settings({"schemaVersion": 1, "revision": MAX_REVISION + 1}), Settings())
        self.assertEqual(read_settings(Settings(True, MAX_REVISION).to_host()), Settings(True, MAX_REVISION))
        self.assertEqual(read_settings({"schemaVersion": 1.0, "revision": 2.0}), Settings(False, 2))
        self.assertEqual(read_settings({"schemaVersion": 1, "revision": 1.5}), Settings())

    def test_future_unknown_or_invalid_versions(self):
        for version in (False, 1.5, "1", -1, 2, None):
            with self.subTest(version=version):
                self.assertIsNone(read_settings({"schemaVersion": version, "debugLogging": True}))


class FakeHostTests(unittest.TestCase):
    def setUp(self):
        self.sent = []
        self.presses = []
        self.session = HostSession(
            load_manifest(), self.send,
            lambda name, binding: self.presses.append((name, binding.action)),
        )
        self.assertTrue(self.session.open("uuid fornecido pelo controlador"))

    def send(self, packet):
        self.sent.append(packet)
        return True

    def receive(self, *args, **kwargs):
        self.session.receive(wire(*args, **kwargs))

    def test_register_only_once(self):
        self.assertEqual(self.sent, [{"event": "registerPlugin", "uuid": "uuid fornecido pelo controlador"}])
        self.assertFalse(self.session.open("outro"))
        self.assertEqual(len(self.sent), 1)

    def test_no_action_before_appearance_or_after_disappearance(self):
        self.receive("keyDown", "tecla", NEXT)
        self.receive("willAppear", "tecla", "outro.plugin")
        self.receive("keyDown", "tecla", NEXT)
        self.assertFalse(self.presses)
        self.receive("willAppear", "tecla", NEXT)
        first_binding = self.session.contexts["tecla"]
        self.receive("willDisappear", "tecla", WIDE)
        self.assertIs(self.session.contexts["tecla"], first_binding)
        self.receive("willDisappear", "tecla")
        self.receive("keyDown", "tecla", NEXT)
        self.assertFalse(self.presses)
        self.receive("willAppear", "tecla", WIDE)
        self.receive("keyDown", "tecla", NEXT)
        self.receive("keyDown", "tecla", WIDE)
        self.assertEqual(self.presses, [("tecla", WIDE)])
        self.assertFalse(self.session.present_lcd("tecla", first_binding, b"quadro obsoleto"))

    def test_lcd_wide_and_encoder_pairs_are_discrete(self):
        targets = [
            ("tecla", NEXT), ("wide", WIDE), ("enc-press", NEXT),
            ("enc-release", NEXT), ("enc-left", f"{NAMESPACE}.volumedown"),
            ("enc-right", RAISE_VOLUME),
        ]
        for name, action in targets:
            self.receive("willAppear", name, action)
            self.receive("keyDown", name)
            self.receive("willAppear", name, action)
            self.receive("keyDown", name, action)
            self.receive("keyUp", name, action)
            self.receive("keyUp", name, action)
        self.assertEqual(self.presses, targets)
        for _ in range(35):
            self.receive("keyDown", "enc-right", RAISE_VOLUME)
            self.receive("keyUp", "enc-right", RAISE_VOLUME)
        self.assertEqual(self.presses[len(targets):], [("enc-right", RAISE_VOLUME)] * 35)
        self.assertEqual(len(self.sent), 1)

    def test_distinct_contexts_isolate_settings_and_discard_stale_echo(self):
        self.receive("willAppear", "enc-press", NEXT, settings={"debug": True})
        self.receive("willAppear", "enc-release", NEXT, settings={})
        self.assertEqual(self.session.contexts["enc-press"].settings, Settings(True))
        self.assertEqual(self.session.contexts["enc-release"].settings, Settings())
        self.receive("didReceiveSettings", "enc-release", settings=Settings(True, 2).to_host())
        self.receive("didReceiveSettings", "enc-release", settings=Settings(False, 1).to_host())
        self.receive("didReceiveSettings", "enc-release", WIDE, settings=Settings(False, 3).to_host())
        self.assertEqual(self.session.contexts["enc-release"].settings, Settings(True, 2))
        self.assertEqual(self.session.contexts["enc-press"].settings, Settings(True))
        self.receive("didReceiveSettings", "enc-release", settings={"schemaVersion": 10, "debugLogging": True})
        self.receive("didReceiveSettings", "enc-release", settings=Settings(True, 3).to_host())
        self.assertIsNone(self.session.contexts["enc-release"].settings)
        self.assertEqual(len(self.sent), 1)

    def test_host_persistence_and_v0_to_v1_migration_after_reconnect(self):
        self.receive("willAppear", "tecla", NEXT, settings={"debug": True})
        current = self.session.contexts["tecla"].settings
        with tempfile.TemporaryDirectory() as directory:
            store = Path(directory) / "settings-do-host-simulado.json"
            host_payload = current.to_host()  # Corpo que o inspector envia em setSettings.
            self.receive("didReceiveSettings", "tecla", settings=host_payload)
            store.write_text(json.dumps({"tecla": host_payload, "outra": {}}), encoding="utf-8")
            self.session.disconnect()
            self.assertTrue(self.session.open("outra conexão"))
            for name, settings in json.loads(store.read_text(encoding="utf-8")).items():
                self.receive("willAppear", name, NEXT, settings=settings)
        self.assertEqual(self.session.contexts["tecla"].settings, Settings(True))
        self.assertEqual(self.session.contexts["outra"].settings, Settings())

    def test_inspector_diagnostic_only_for_active_context(self):
        self.receive("sendToPlugin", "oculto", NEXT, command="diagnostico")
        self.receive("willAppear", "tecla", NEXT, settings={})
        self.receive("sendToPlugin", "tecla", WIDE, command="diagnostico")
        self.receive("sendToPlugin", "tecla", NEXT, command={})
        self.assertEqual(len(self.sent), 1)
        self.receive("sendToPlugin", "tecla", NEXT, command="diagnostico")
        self.assertEqual(self.sent[-1], {
            "event": "sendToPropertyInspector", "context": "tecla",
            "payload": {"diagnostico": {"versao": "1.0.1", "configuracao": "carregada"}},
        })
        self.receive("didReceiveSettings", "tecla", settings={"schemaVersion": 999})
        self.receive("sendToPlugin", "tecla", NEXT, command="diagnostico")
        self.assertEqual(self.sent[-1]["payload"]["diagnostico"]["configuracao"], "versao-incompativel")

    def test_debug_is_per_context_and_does_not_log_input(self):
        self.receive("willAppear", "contexto-a", NEXT, settings=Settings(True).to_host())
        self.receive("willAppear", "contexto-b", NEXT, settings={})
        with self.assertNoLogs("great_spotify.runtime", level=logging.INFO):
            self.receive("keyDown", "contexto-b", NEXT, arbitrary="valor privado de teste")
        with self.assertLogs("great_spotify.runtime", level=logging.INFO) as captured:
            self.receive("keyDown", "contexto-a", NEXT, arbitrary="valor privado de teste")
        self.assertEqual([record.getMessage() for record in captured.records],
                         ["Depuração. Pressão recebida no contexto ativo."])

    def test_invalid_settings_do_not_reset_context(self):
        self.receive("willAppear", "tecla", NEXT, settings=Settings(True, 3).to_host())
        self.receive("didReceiveSettings", "tecla", settings=None)
        self.receive("didReceiveSettings", "tecla")
        self.assertEqual(self.session.contexts["tecla"].settings, Settings(True, 3))

    def test_disconnect_clears_contexts_and_inhibits_dispatch(self):
        self.receive("willAppear", "wide", WIDE)
        self.receive("keyDown", "wide", WIDE)
        self.session.disconnect()
        self.session.disconnect()
        self.receive("keyUp", "wide", WIDE)
        self.receive("keyDown", "wide", WIDE)
        self.assertFalse(self.session.contexts)
        self.assertEqual(self.presses, [("wide", WIDE)])
        self.assertFalse(self.session.connected)

    def test_send_failure_disconnects(self):
        self.receive("willAppear", "tecla", NEXT)
        self.session.send = lambda packet: False
        self.receive("sendToPlugin", "tecla", NEXT, command="diagnostico")
        self.assertFalse(self.session.contexts)
        self.assertFalse(self.session.connected)

    def test_frame_message_for_explicit_lcd_only(self):
        self.session.lcd_enabled = True
        self.session.receive(json.dumps({"event": "deviceDidConnect", "device": "dock", "deviceInfo": {
            "name": "Ulanzi D200X", "type": 0, "size": {"columns": 5, "rows": 3},
        }}).encode())
        placement = json.loads(wire("willAppear", "square", NEXT, controller="Keypad", width=196, height=196,
                                    coordinates={"column": 1, "row": 0}))
        placement["device"] = "dock"
        self.session.receive(json.dumps(placement).encode())
        binding = self.session.contexts["square"]
        png = render(Surface.LCD, "LCD", "Layout de teste")
        self.assertTrue(self.session.present_lcd("square", binding, png))
        frame = self.sent[-1]
        self.assertEqual(frame["event"], "setImage")
        self.assertEqual(frame["context"], "square")
        self.assertEqual(frame["payload"]["target"], 0)
        header, data = frame["payload"]["image"].split(",", 1)
        self.assertEqual(header, "data:image/png;base64")
        self.assertEqual(base64.b64decode(data), png)
        self.receive("willDisappear", "square", NEXT)
        self.assertFalse(self.session.present_lcd("square", binding, png))

    def test_geometry_alone_never_triggers_an_image(self):
        for label, action, width in (("encoder", RAISE_VOLUME, 196), ("quadrado", NEXT, 196), ("wide", WIDE, 452)):
            with self.subTest(label=label):
                self.receive("willAppear", label, action, controller="Keypad", width=width, height=196)
                self.receive("keyDown", label, action)
                self.receive("keyUp", label, action)
                self.receive("sendToPlugin", label, action, command="diagnostico")
                self.assertIn(label, self.session.contexts)
                self.assertEqual(self.sent[-1]["event"], "sendToPropertyInspector")
        self.assertFalse(any(packet["event"] == "setImage" for packet in self.sent))


class EnvironmentTests(unittest.TestCase):
    def test_dependency_diagnostic_does_not_include_local_exception(self):
        with patch("great_spotify.diagnostics.import_module", side_effect=ImportError("valor privado")):
            missing = missing_dependencies()
        self.assertIn("Pycairo", missing)
        self.assertIn("PyGObject", missing)
        self.assertIn("libsoup 3", missing)
        self.assertNotIn("valor privado", " ".join(missing))

    def test_render_opaque_png_in_both_sizes(self):
        import cairo

        for surface in Surface:
            with self.subTest(surface=surface):
                png = render(surface, "Mídia ・ São Paulo 日本語" * 20, "Composição de teste\x00")
                image = cairo.ImageSurface.create_from_png(BytesIO(png))
                self.assertEqual((image.get_width(), image.get_height()), surface.value)
                self.assertEqual(image.get_format(), cairo.FORMAT_RGB24)
                pixels = memoryview(image.get_data()).cast("I")[:]
                self.assertGreater(len(set(pixels)), 1)

    def test_diagnostic_patterns_fit_both_screen_geometries(self):
        import cairo

        for surface in Surface:
            with self.subTest(surface=surface):
                width, height = surface.value
                image = cairo.ImageSurface.create_from_png(BytesIO(pattern(surface)))
                self.assertEqual((image.get_width(), image.get_height()), (width, height))
                self.assertEqual(image.get_format(), cairo.FORMAT_RGB24)
                pixels = memoryview(image.get_data()).cast("I")
                stride = image.get_stride() // 4

                def rgb(x, y):
                    pixel = pixels[y * stride + x]
                    return tuple((pixel >> shift) & 255 for shift in (16, 8, 0))

                markers = (
                    (14, 14, (245, 82, 77)), (width - 15, 14, (67, 222, 146)),
                    (14, height - 15, (79, 161, 251)), (width - 15, height - 15, (253, 200, 82)),
                )
                for x, y, expected in markers:
                    self.assertTrue(all(abs(actual - reference) <= 2 for actual, reference in zip(rgb(x, y), expected)))
                self.assertEqual(rgb(4, height // 2), rgb(width - 5, height // 2))
                self.assertGreater(min(rgb(4, height // 2)), 220)
                background = rgb(width - 12, height // 2)
                self.assertTrue(any(rgb(x, y) != background for x in range(16, width - 16) for y in range(72, 125)))

    def test_reproducible_zip_and_launcher(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            one, checksum = build(root / "one")
            two, _ = build(root / "two")
            self.assertEqual(one.name, "Great-Spotify-1.0.1-Linux.zip")
            self.assertEqual(one.read_bytes(), two.read_bytes())
            self.assertTrue(checksum.read_text().endswith(f"  {one.name}\n"))
            with ZipFile(one) as package:
                prefix = PLUGIN_DIRECTORY.name + "/"
                self.assertEqual(package.namelist(), [prefix + name for name in sorted(PACKAGE_FILES)])
                self.assertIsNone(package.testzip())
                mode = package.getinfo(prefix + "run-plugin").external_attr >> 16
                self.assertEqual(mode & 0o777, 0o755)
                package.extractall(root / "isolado")
            launcher = root / "isolado" / prefix / "run-plugin"
            if os.name == "nt":
                self.assertTrue(launcher.read_bytes().startswith(b"#!/bin/sh\n"))
                return  # Execução do launcher POSIX é exercitada no Linux.
            launcher.chmod(mode & 0o777)
            result = subprocess.run([str(launcher), "--diagnostico"], cwd=root, capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout.strip(), "Dependências do Great Spotify disponíveis.")


if __name__ == "__main__":
    unittest.main()
