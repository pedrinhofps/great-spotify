"""Ponte de personalização do Property Inspector, com prévias de aplicação."""

from dataclasses import dataclass
from uuid import uuid4

import cairo

from .appearance import ASSET_ID
from .personalization import (MODES, PersonalizationError, applicable_fields, asset_refs,
                              canonical_visual, compatibility, compose_theme, merge, name, profile, require)
from .personal_store import PersonalStore, document, export_document
from .protocol import png_uri
from .visual_assets import MAX_UPLOAD, png_bytes, InvalidImage


@dataclass
class Candidate:
    token: str
    action: str
    revision: int
    patch: dict
    images: dict


class PersonalCommands:
    def __init__(self, assets, preview):
        self.store = PersonalStore(assets)
        self.assets = assets
        self.preview = preview
        self.clipboard = None
        self.candidates: dict[str, Candidate] = {}

    def active_state(self, active):
        state = self.store.list(active)
        state["clipboard"] = self.clipboard is not None
        return state

    def remember(self, raw):
        # Protege até referências recebidas do host fora dos fluxos de cópia do editor.
        assets = {asset for asset in asset_refs(raw)
                  if self.store.data["images"].get(asset, {}).get("unissued") and not self.assets.was_issued(asset)}
        if assets:
            with self.assets.locked():
                self.assets.mark_issued(assets)

    def _candidate(self, context, kind, revision, current, patch, images, ignored):
        visual = merge(current.get("visual") or {"schemaVersion": 1}, patch["visual"]) if "visual" in patch else None
        needed = set(asset_refs(patch))
        require(all(asset in images or self.assets.get(asset) is not None for asset in needed),
                "Uma imagem da configuração está ausente ou inválida.")
        images = {asset: images[asset] for asset in needed if asset in images}
        token = uuid4().hex
        png = self.preview(kind, visual, images, patch.get("volumeStep", current.get("volumeStep"))) if visual else None
        self.candidates.pop(context, None)
        if len(self.candidates) >= 8:
            self.candidates.pop(next(iter(self.candidates)))
        self.candidates[context] = Candidate(token, kind, revision, patch, images)
        return {"token": token, "ignored": list(ignored), "patch": patch,
                "image": png_uri(png) if png else "", "type": "action"}

    def run(self, context, kind, message, active):
        operation = message.get("operation")
        state = self.store.data
        revision = message.get("revision")
        if operation == "list":
            self.store.data, self.store.status = self.store.load()
            return {"state": self.active_state(active), "fields": applicable_fields(kind)}
        if operation == "thumbnail":
            asset = message.get("asset")
            image = self.assets.get(asset)
            require(image is not None, "Imagem ausente ou inválida.")
            scale = min(1, 88 / max(image.get_width(), image.get_height()))
            thumbnail = cairo.ImageSurface(cairo.FORMAT_ARGB32, max(1, round(image.get_width() * scale)),
                                           max(1, round(image.get_height() * scale)))
            canvas = cairo.Context(thumbnail)
            canvas.scale(scale, scale)
            canvas.set_source_surface(image)
            canvas.paint()
            return {"thumbnail": png_uri(png_bytes(thumbnail)), "asset": asset}
        current = message.get("settings", {})
        require(isinstance(current, dict))
        mode = message.get("mode", "all")
        require(mode in MODES)
        if operation == "copy":
            clip = profile(kind, current, mode)
            self.clipboard = clip
            return {"copied": True}
        if operation == "export":
            item = message.get("target")
            require(item in ("appearance", "action"))
            data = profile(kind, current, "visual" if item == "appearance" else "all")
            return {"json": export_document(item, data, self.assets)}
        if operation == "preview":
            target = message.get("target")
            images = {}
            if target == "clipboard":
                require(self.clipboard is not None, "Copie a configuração de um botão primeiro.")
                data = self.clipboard
            elif target == "json":
                imported, data, images = document(message.get("json"), self.assets)
                if imported == "preset":
                    data = data["data"]
                elif imported == "theme":
                    data = {"theme": data}
            else:
                raise PersonalizationError("Selecione uma configuração.")
            if "theme" in data:
                theme = data["theme"]
                original = current.get("visual")
                base = canonical_visual(kind, original)
                effective = compose_theme(kind, base, theme["visual"], theme["replaceCover"])
                visual = self._difference(base, effective)
                patch = {"visual": {"schemaVersion": 1, **visual}} if visual else {}
                ignored = ()
            else:
                patch, ignored = compatibility(data, kind, mode if target == "clipboard" else "all")
            return self._candidate(context, kind, state["revision"], current, patch, images, ignored)
        if operation == "apply":
            candidate = self.candidates.get(context)
            require(candidate is not None and candidate.action == kind and candidate.token == message.get("token"),
                    "Prévia expirada. Gere outra antes de aplicar.")
            require(candidate.revision == state["revision"], "A personalização mudou. Gere outra prévia.")
            patch = candidate.patch
            if candidate.images or set(asset_refs(patch)):
                with self.store.locked():
                    fresh, _ = self.store.load()
                    require(fresh["revision"] == candidate.revision, "A personalização mudou. Gere outra prévia.")
                    with self.assets.install(candidate.images):
                        self.assets.mark_issued(set(asset_refs(patch)))
            self.candidates.pop(context, None)
            return {"applied": patch, "assetsChanged": bool(candidate.images)}
        if operation in ("image-import", "image-rename", "image-remove", "image-select"):
            return self._image(message, active)
        raise PersonalizationError("Operação de personalização desconhecida.")

    @staticmethod
    def _difference(original, changed):
        result = {}
        for key, value in changed.items():
            old = original.get(key)
            if isinstance(value, dict) and isinstance(old, dict):
                inner = PersonalCommands._difference(old, value)
                if inner:
                    result[key] = inner
            elif value != old:
                result[key] = value
        return result

    def _image(self, message, active):
        from base64 import b64decode

        operation, revision = message["operation"], message.get("revision")
        asset = message.get("asset")
        if operation == "image-import":
            encoded = message.get("data")
            require(isinstance(encoded, str) and len(encoded) <= 4 * ((MAX_UPLOAD + 2) // 3),
                    "O arquivo excede o limite de 768 KiB do inspector.")
            try:
                content = b64decode(encoded, validate=True)
            except ValueError as error:
                raise InvalidImage("Imagem Base64 inválida.") from error
            require(len(content) <= MAX_UPLOAD, "O arquivo excede o limite de 768 KiB do inspector.")
            asset, png = self.assets.canonical(content)

            def change(new):
                if asset not in new["images"]:
                    new["images"][asset] = {
                        "name": name(message.get("name")), "unissued": asset not in self.assets.inventory(),
                    }
            self.store.commit(revision, change, images={asset: png})
            return {"changed": True, "asset": asset, "assetsChanged": True}

        require(isinstance(asset, str) and ASSET_ID.fullmatch(asset))
        require(self.assets.get(asset) is not None, "Imagem ausente ou inválida.")
        if operation == "image-select":
            with self.store.locked(), self.assets.locked():
                self.assets.mark_issued((asset,))
            return {"selected": asset}

        def change(new):
            if operation == "image-rename":
                item = new["images"].get(asset, {})
                new["images"][asset] = {**item, "name": name(message.get("name"))}
            else:
                require(asset not in active, "A imagem é usada por um botão ativo.")
                new["images"].pop(asset, None)

        self.store.commit(revision, change, remove=asset if operation == "image-remove" else None)
        return {"changed": True}
