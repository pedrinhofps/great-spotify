from base64 import b64encode
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from great_spotify.mpris_state import Capabilities, MediaState
from great_spotify.personal_commands import PersonalCommands
from great_spotify.personal_store import PersonalStore, document, export_document
from great_spotify.personalization import (FORMAT, PersonalizationError, compatibility, profile, resolve,
                                          compose_theme, merge)
from great_spotify.render import VisualEngine
from great_spotify.runtime import HostSession, load_manifest
from great_spotify.settings import ACTION_PREFIX, read_settings
from great_spotify.visual_assets import AssetStore, InvalidImage

SVG = b'<svg xmlns="http://www.w3.org/2000/svg" width="40" height="40"><rect width="40" height="40" fill="#123456"/></svg>'
THEME = {"enabled": True, "replaceCover": False,
         "visual": {"backgroundMode": "gradient", "backgroundColor": "#061227",
                    "textColor": "#ffffff", "symbolSize": 100,
                    "controls": {"indicatorColor": "#fcba00"}}}


class Inheritance(unittest.TestCase):
    def test_opt_in_and_property_precedence_keep_functional_options(self):
        raw = {"schemaVersion": 2, "volumeStep": 7, "volumeLimit": 81,
               "visual": {"schemaVersion": 1, "symbolSize": 50, "backgroundColor": "#ffffff"},
               "themeLink": {"follow": True, "overrides": ["symbolSize"]}}
        settings = read_settings(raw, ACTION_PREFIX + "volumeup")
        result = resolve(settings, "volumeup", THEME)
        self.assertEqual(result.appearance.symbol_size, 50)
        self.assertEqual(result.appearance.background_mode, "gradient")
        self.assertEqual(result.appearance.background_color, "#061227")
        self.assertEqual(result.options.to_host(), {"volumeStep": 7, "volumeLimit": 81})
        self.assertIs(resolve(settings, "volumeup", {**THEME, "enabled": False}), settings)
        raw.pop("themeLink")
        local = read_settings(raw, ACTION_PREFIX + "volumeup")
        self.assertIs(resolve(local, "volumeup", THEME), local)

    def test_preserves_cover_unless_explicitly_replaced(self):
        raw = {"schemaVersion": 1, "showProgress": True, "showArtist": True, "pauseDarken": 80}
        protected = compose_theme("playpause", raw, THEME["visual"], False)
        self.assertEqual(protected["backgroundMode"], "cover")
        self.assertEqual(protected["pauseDarken"], 80)
        replaced = compose_theme("playpause", raw, THEME["visual"], True)
        self.assertEqual(replaced["backgroundMode"], "gradient")
        self.assertTrue(replaced["showProgress"])
        self.assertTrue(replaced["showArtist"])
        self.assertEqual(compose_theme("playpause", raw, {"backgroundColor": "#000000"}, True)
                         ["backgroundMode"], "cover")

    def test_cross_action_copy_preserves_semantics_and_directional_limits(self):
        source = {"visual": {"schemaVersion": 1, "backgroundColor": "#142030",
                             "symbol": {"asset": "a" * 64}, "text": "Próxima"},
                  "UUID": "privado", "token": "segredo", "debugLogging": True}
        clipped = profile("next", source, "all")
        patch, ignored = compatibility(clipped, "previous", "all")
        self.assertEqual(patch["visual"]["backgroundColor"], "#142030")
        self.assertNotIn("symbol", patch["visual"])
        self.assertIn("visual.symbol", ignored)
        self.assertIn("visual.text", ignored)
        self.assertNotIn("segredo", repr(clipped))
        self.assertNotIn("privado", repr(clipped))
        volume = profile("volumeup", {"volumeStep": 5, "volumeLimit": 86}, "behavior")
        self.assertEqual(compatibility(volume, "volumedown", "all"), ({"volumeStep": 5}, ["volumeLimit"]))
        self.assertEqual(compatibility(volume, "volumeup", "all"), ({"volumeStep": 5, "volumeLimit": 86}, []))
        self.assertEqual(compatibility(clipped, "next", "visual")[0]["visual"]["symbol"]["asset"], "a" * 64)

    def test_state_and_indicator_are_reused_without_functional_writes(self):
        raw = {"repeatMode": "all", "schemaVersion": 2, "themeLink": {"follow": True}}
        original = read_settings(raw, ACTION_PREFIX + "repeat")
        theme = {**THEME, "visual": {"controls": {"indicatorColor": "#ff0000", "on": {"color": "#aa22cc"}}}}
        result = resolve(original, "repeat", theme)
        self.assertEqual(result.control_visual.indicator_color, "#ff0000")
        self.assertEqual(result.control_visual.looks[1].color, "#aa22cc")
        self.assertIs(original.options, result.options)


class Stores(unittest.TestCase):
    def setUp(self):
        scratch = TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        self.assets = AssetStore(self.root / "assets")
        self.preview = Mock(return_value=b"quadro")
        self.service = PersonalCommands(self.assets, self.preview)
        self.store = self.service.store

    def command(self, operation, context="tecla", kind="next", active=(), **payload):
        return self.service.run(context, kind, {"operation": operation, "revision": self.store.data["revision"],
                                                **payload}, active)

    def upload(self, svg=SVG):
        return self.command("image-import", data=b64encode(svg).decode(), name="Minha arte")["asset"]

    def test_retired_operations_cannot_modify_or_offer_shared_theme_and_presets(self):
        before = self.store.data.copy()
        for operation, payload in (
            ("theme", {"enabled": True}), ("preset-create", {"name": "Minha prévia"}),
            ("preset-edit", {}), ("preset-rename", {}), ("preset-duplicate", {}), ("preset-delete", {}),
            ("preview", {"target": "preset"}), ("export", {"target": "theme"}), ("export", {"target": "preset"}),
        ):
            with self.subTest(operation=operation, payload=payload), self.assertRaises(PersonalizationError):
                self.command(operation, **payload)
        self.assertEqual(PersonalStore(self.assets).data, before)
        state = self.command("list")["state"]
        self.assertNotIn("theme", state)
        self.assertNotIn("presets", state)


    def test_image_library_deduplicates_renames_and_removes_proven_unused(self):
        asset = self.upload()
        self.assertEqual(asset, self.upload())
        self.assertEqual(len(self.assets.inventory()), 1)
        self.command("image-rename", asset=asset, name="Estampa")
        self.assertEqual(self.command("list")["state"]["images"][0]["name"], "Estampa")
        self.assertEqual(self.command("list")["state"]["images"][0]["usage"], "free")
        self.assertTrue(self.command("thumbnail", asset=asset)["thumbnail"].startswith("data:image/png;"))
        self.command("image-remove", asset=asset)
        self.assertEqual(self.assets.inventory(), {})

    def test_active_theme_preset_inactive_and_legacy_use_protect_images(self):
        asset, preset_asset, issued = [
            self.upload(SVG.replace(b"#123456", color))
            for color in (b"#123456", b"#123457", b"#123458")
        ]
        theme = {**THEME, "visual": {"background": {"asset": asset}}}
        preset = {"name": "Com imagem", "data": {"theme": {**theme, "visual": {"background": {"asset": preset_asset}}}}}
        self.store.commit(self.store.data["revision"], lambda raw: raw.update(theme=theme, presets={"legacy": preset}))
        usages = {item["id"]: item["usage"] for item in self.command("list")["state"]["images"]}
        for shared in (asset, preset_asset):
            self.assertEqual(usages[shared], "shared")
            with self.assertRaises(PersonalizationError):
                self.command("image-remove", asset=shared)
        with self.assertRaises(PersonalizationError):
            self.command("image-remove", asset=issued, active={issued})
        self.assertEqual(self.command("image-select", asset=issued)["selected"], issued)
        self.assertEqual({item["id"]: item["usage"] for item in self.store.list()["images"]}[issued], "unknown")
        with self.assertRaises(PersonalizationError):
            self.command("image-remove", asset=issued)
        old = self.assets.import_image(SVG.replace(b"#123456", b"#654321"))
        with self.assertRaises(PersonalizationError):
            self.command("image-remove", asset=old)


    def test_storage_quota_and_failed_writes_leave_state_and_images_unchanged(self):
        asset = self.upload()
        before = self.store.path.read_bytes()
        with patch("great_spotify.visual_assets.STORAGE_MAX", 32):
            with self.assertRaises(InvalidImage):
                self.upload(SVG.replace(b"#123456", b"#654321"))
        write = self.store._write
        def interrupted(path, data):
            if path == self.store.path:
                raise OSError("gravação interrompida")
            write(path, data)
        with patch.object(self.store, "_write", side_effect=interrupted):
            with self.assertRaises(OSError):
                self.upload(SVG.replace(b"#123456", b"#654321"))
            with self.assertRaises(OSError):
                self.command("image-remove", asset=asset)
        self.assertEqual(list(self.assets.inventory()), [asset])
        self.assertEqual(self.store.path.read_bytes(), before)

    def test_restart_recovers_removal_interrupted_before_catalog_commit(self):
        asset = self.upload()
        path = self.assets.root / (asset + ".png")
        pending = path.with_suffix(".removendo")
        path.replace(pending)
        self.assertIn(asset, PersonalStore(self.assets).data["images"])
        self.assertTrue(path.is_file())
        self.assertFalse(pending.exists())

    def test_stale_updates_minor_migration_invalid_backup_and_future_readonly(self):
        self.store.path.write_text(json.dumps({"version": 0, "theme": {"visual": {"radius": 10}},
                                               "ext": {"object": True}}))
        self.store.data, _ = self.store.load()
        updated = PersonalStore(self.assets)
        self.upload()
        with self.assertRaises(PersonalizationError):
            updated.commit(0, lambda data: data["images"].clear())
        self.assertTrue(PersonalStore(self.assets).data["ext"]["object"])
        self.store.path.write_text("{incompleto")
        self.assertEqual(PersonalStore(self.assets).status, "backup")
        self.store.path.write_text('{"version":999}')
        newer = PersonalStore(self.assets)
        self.assertEqual(newer.status, "incompatible")
        with self.assertRaises(PersonalizationError):
            newer.commit(0, lambda data: data.clear())
        self.assertEqual(self.store.path.read_text(), '{"version":999}')

    def test_json_preview_reads_embedded_png_without_install_then_apply(self):
        asset = self.upload()
        settings = {"visual": {"schemaVersion": 1, "background": {"asset": asset}},
                    "volumeStep": 4, "token": "segredo", "device": "privado"}
        as_text = self.command("export", kind="volumeup", target="action", settings=settings)["json"]
        self.assertNotIn("segredo", as_text)
        destination = AssetStore(self.root / "outra" / "assets")
        receiving = PersonalCommands(destination, self.preview)
        current = {"visual": {"schemaVersion": 1}, "volumeStep": 11}
        candidate = receiving.run("outro", "volumedown", {"operation": "preview", "target": "json",
                                   "json": as_text, "settings": current}, ())
        self.assertEqual(destination.inventory(), {})
        self.assertIn(asset, self.preview.call_args.args[2])
        with self.assertRaises(PersonalizationError):
            receiving.run("errado", "volumedown", {"operation": "apply", "token": candidate["token"]}, ())
        returned = receiving.run("outro", "volumedown", {"operation": "apply", "token": candidate["token"]}, ())
        self.assertEqual(returned["applied"]["visual"]["background"]["asset"], asset)
        self.assertEqual(returned["applied"]["volumeStep"], 4)
        self.assertIn("volumeLimit", candidate["ignored"])
        self.assertEqual(self.assets.read_png(asset), destination.read_png(asset))

    def test_wide_copy_and_portable_document_keep_wide_fields(self):
        asset = self.upload()
        look = {"schemaVersion": 1, "backgroundMode": "image", "background": {"asset": asset},
                "wideLayout": "reverse", "wideOverflow": "scroll", "wideTitleSize": 35}
        settings = {"visual": look, "widePlayerMode": "preferred", "widePreferred": "firefox",
                    "wideAnimationMs": 500}
        self.command("copy", kind="widekey", mode="visual", settings=settings)
        copied = self.command("preview", context="quadrada", target="clipboard")
        self.assertIn("visual.wideLayout", copied["ignored"])
        self.assertEqual(copied["patch"]["visual"]["background"]["asset"], asset)

        exported = self.command("export", kind="widekey", target="action", settings=settings)["json"]
        destination = AssetStore(self.root / "outra" / "assets")
        receiving = PersonalCommands(destination, self.preview)
        candidate = receiving.run("nova", "widekey", {"operation": "preview", "target": "json", "json": exported}, ())
        self.assertEqual(destination.inventory(), {})
        imported = receiving.run("nova", "widekey", {"operation": "apply", "token": candidate["token"]}, ())["applied"]
        fresh = read_settings({"schemaVersion": 2, **imported}, ACTION_PREFIX + "widekey")
        self.assertEqual(fresh.options.preferred, "firefox")
        self.assertEqual(fresh.options.animation_ms, 500)
        self.assertEqual(fresh.wide_style.to_host()["wideTitleSize"], 35)
        self.assertEqual(fresh.wide_style.base.background.asset, asset)
        self.assertEqual(self.assets.read_png(asset), destination.read_png(asset))

    def test_invalid_and_legacy_documents(self):
        asset = self.upload()
        style = {"action": "next", "visual": {"schemaVersion": 1, "background": {"asset": asset}}}
        raw = {"format": FORMAT, "version": 0, "kind": "appearance", "data": style}
        self.assertEqual(document(json.dumps(raw), self.assets)[0], "appearance")
        invalid = [
            {**raw, "version": 99}, {**raw, "version": True},
            {**raw, "version": 1, "images": {}},
            {**raw, "images": {asset: b64encode(b"GIF89").decode()}},
            {**raw, "data": {"action": "next", "visual": {"schemaVersion": 1, "font": 4}}},
            {**raw, "data": {"action": "next", "visual": {"schemaVersion": 1, "path": "/tmp/imagem"}}},
            {**raw, "images": {asset: "%%%%"}},
        ]
        before = self.assets.inventory()
        for case in invalid:
            with self.subTest(case=case), self.assertRaises((PersonalizationError, InvalidImage)):
                document(json.dumps(case), self.assets)
        for malformed in ('{"version":0,"version":0}', '"' + "x" * 700_000 + '"'):
            with self.assertRaises(PersonalizationError):
                document(malformed, self.assets)
        self.assertEqual(self.assets.inventory(), before)

    def test_legacy_theme_and_preset_documents_import_as_local_appearance(self):
        asset = self.upload()
        theme = {**THEME, "visual": {"background": {"asset": asset, "vendor": 7}, "radius": 5}}
        preset = {"name": "Compartilhado", "data": {"theme": theme}}
        profile_preset = {"name": "Próxima", "data": profile("next", {"visual": {"schemaVersion": 1,
                                                                              "radius": 5}}, "visual")}
        cases = (("theme", theme, asset), ("preset", preset, asset), ("preset", profile_preset, None))
        for kind, data, expected_asset in cases:
            with self.subTest(kind=kind, expected_asset=expected_asset):
                output = export_document(kind, data, self.assets)
                self.assertNotIn("vendor", output)
                destination = AssetStore(self.root / kind / str(expected_asset) / "assets")
                receiving = PersonalCommands(destination, self.preview)
                candidate = receiving.run("nova", "next", {"operation": "preview", "target": "json",
                                                             "json": output}, ())
                self.assertEqual(candidate["type"], "action")
                self.assertEqual(destination.inventory(), {})
                patch = receiving.run("nova", "next", {"operation": "apply", "token": candidate["token"]}, ())["applied"]
                self.assertEqual(patch["visual"]["radius"], 5)
                if expected_asset:
                    self.assertEqual(patch["visual"]["background"]["asset"], expected_asset)
                    self.assertEqual(destination.read_png(expected_asset), self.assets.read_png(expected_asset))
                self.assertFalse(receiving.store.path.exists())


    def test_stale_preview_cannot_apply_after_shared_write(self):
        self.command("copy", mode="visual")
        candidate = self.command("preview", target="clipboard")
        self.upload()
        with self.assertRaises(PersonalizationError):
            self.command("apply", token=candidate["token"])


class AffectedContexts(unittest.TestCase):
    def test_legacy_appearance_matches_runtime_without_writing_profile_or_store(self):
        with TemporaryDirectory() as scratch:
            assets = AssetStore(Path(scratch) / "assets")
            packets = []
            service = HostSession(load_manifest(), lambda item: packets.append(item) or True,
                                  visual=VisualEngine(assets), media=Mock(available=True, state=MediaState(
                                      capabilities=Capabilities(True, frozenset({"Next"})))), lcd_enabled=True)
            self.addCleanup(service.disconnect)
            service.open("registro")
            store = service.personal.store
            asset = assets.import_image(SVG)
            store.commit(0, lambda fields: fields.update(theme={
                **THEME, "visual": {**THEME["visual"], "background": {"asset": asset}, "font": "DejaVu Serif"},
            }))
            before = store.path.read_bytes()

            def incoming(event, action, context, payload=None):
                service.receive(json.dumps({"event": event, "action": action, "context": context,
                                            "payload": payload or {}}).encode())

            for kind in ("next", "playpause", "repeat", "widekey", "like", "playlist"):
                with self.subTest(kind=kind):
                    action = ACTION_PREFIX + kind
                    raw = {"visual": {"schemaVersion": 1, "symbolSize": 42, "vendor": {"preservado": 3}},
                           "themeLink": {"follow": True, "overrides": ["symbolSize"]}}
                    incoming("propertyInspectorDidAppear", action, kind)
                    incoming("sendToPlugin", action, kind, {"command": "legacy-appearance", "request": 3, "settings": raw})
                    result = packets[-1]["payload"]["legacyAppearance"]
                    self.assertEqual(result["request"], 3)
                    self.assertEqual(result["visual"]["vendor"], {"preservado": 3})
                    self.assertEqual(result["visual"]["font"], "DejaVu Serif")
                    expected = resolve(read_settings(raw, action), kind, store.data["theme"])
                    local = read_settings(merge(raw, {"visual": result["visual"], "themeLink": {"follow": False}}), action)
                    self.assertEqual(local.to_host()["visual"], expected.to_host()["visual"])
                    self.assertFalse(local.follow_theme)
            self.assertEqual(store.path.read_bytes(), before)
            self.assertFalse(any(packet["event"] == "setSettings" for packet in packets))
