"""Verifica as guardas do executor com player e editor simulados."""

import argparse
from dataclasses import dataclass
import re
import sys
from urllib.parse import urlsplit

import integracao_inspector as editor
from integracao_spotify import Blocked, GLib, Spotify, require, wait_for

PAGE = "Página 2"
POSITION_TOLERANCE = 250_000
THRESHOLD_MODE = "Usar o tempo de reprodução"
EXERCISES = {
    "proxima": ("Próxima faixa", {}),
    "limiar": ("Faixa anterior", {"Ao pressionar": THRESHOLD_MODE, "Reiniciar a partir de (segundos)": "5"}),
    "reiniciar": ("Faixa anterior", {"Ao pressionar": "Reiniciar a faixa atual"}),
    "anterior": ("Faixa anterior", {"Ao pressionar": "Solicitar a faixa anterior"}),
    "playpause": ("Reproduzir / pausar", {}),
    "aleatorio": ("Aleatório", {}),
}


def track_input(value):
    if value.startswith("https://open.spotify.com/track/"):
        value = urlsplit(value).path.removeprefix("/track/")
    value = value.removeprefix("spotify:track:")
    if not re.fullmatch(r"[A-Za-z0-9]{22}", value):
        raise argparse.ArgumentTypeError("Use um ID, URI ou link oficial de faixa do Spotify.")
    return value


def track_id(metadata):
    # O Spotify pode expor o ID MPRIS como URI ou como caminho de objeto.
    match = re.fullmatch(r"(?:spotify:track:|/com/spotify/track/)([A-Za-z0-9]{22})",
                         str(metadata.get("mpris:trackid", "")))
    return match[1] if match else None


@dataclass(frozen=True)
class Sample:
    track: str | None
    position: int
    status: str
    duration: int


def sample(spotify):
    require(spotify.owner_now() == spotify.owner, "O dono do Spotify mudou durante o ensaio.")
    before = spotify.read("Metadata")
    position = spotify.read("Position")
    status = spotify.read("PlaybackStatus")
    after = spotify.read("Metadata")
    require(before.get("mpris:trackid") == after.get("mpris:trackid"), "Faixa mudou durante a leitura.")
    return Sample(track_id(after), position, status, after.get("mpris:length") or 0)


def observe(spotify, expected_track, *, near=None, status=None):
    current = None

    def matches():
        nonlocal current
        try:
            current = sample(spotify)
        except AssertionError:
            if spotify.owner_now() != spotify.owner:
                raise
            return False
        return (current.track == expected_track
                and (near is None or abs(current.position - near) < POSITION_TOLERANCE)
                and (status is None or current.status == status))

    wait_for(matches, "A releitura não confirmou a identidade, posição ou estado esperados.")
    return current


def selected_key(app, key, page=PAGE):
    if editor.unique(app, "Concluir", "button"):
        raise Blocked("Feche o inspector antes do ensaio.")
    editor.select_key(app, page, key)
    label = f"Tecla {key} · {page}"

    def find_title():
        titles = []
        for node in editor.nodes(app):
            try:
                if node.get_role_name() == "paragraph" and editor.showing(node):
                    if (node.get_name() or editor.Atspi.Text.get_text(node, 0, -1)) == label:
                        titles.append(node)
            except GLib.Error:
                continue
        return titles[0] if len(titles) == 1 else None

    title = editor.wait_for(find_title, f"A tecla selecionada na página {page}")
    panel = title
    while panel is not None:
        test = editor.unique(panel, "Testar tecla", "button")
        if test is not None:
            return editor.wait_for(
                lambda: test if test.get_state_set().contains(editor.Atspi.StateType.SENSITIVE) else None,
                "Testar tecla habilitado para a configuração salva",
            )
        panel = panel.get_parent()
    raise Blocked("A tecla selecionada não está pronta para o teste do editor.")


def report(label, observed, tracks):
    index = tracks.index(observed.track) + 1
    print(f"PASSOU · {label} · ID confirmado da faixa {index}, posição {observed.position / 1e6:.3f} s, "
          f"{observed.status}", flush=True)


def pause(spotify, track):
    current = observe(spotify, track)
    if current.status == "Playing":
        spotify.player_call("Pause")
    return observe(spotify, track, status="Paused")


def seek(spotify, track, position):
    current = pause(spotify, track)
    if current.position != position:
        spotify.player_call("Seek", GLib.Variant("(x)", (position - current.position,)))
    return observe(spotify, track, near=position, status="Paused")


def return_to_middle(spotify, tracks, position):
    current = sample(spotify)
    require(current.track in tracks, "O Spotify saiu das três faixas autorizadas para o ensaio.")
    if current.track != tracks[1]:
        require(spotify.read("Shuffle") is False and spotify.read("LoopStatus") == "None",
                "Modos de reprodução mudaram antes da restauração do álbum.")
        seek(spotify, current.track, 0)
        spotify.player_call("Next" if current.track == tracks[0] else "Previous")
    return seek(spotify, tracks[1], position)


def restore(spotify, tracks, initial, properties):
    restored = True
    try:
        if len(tracks) == 1:
            current = seek(spotify, initial.track, initial.position)
        else:
            current = return_to_middle(spotify, tracks, initial.position)
        report("Faixa, posição e pausa restauradas", current, tracks)
    except (AssertionError, Blocked, GLib.Error):
        print("FALHOU · Restauração da faixa, posição ou pausa.", file=sys.stderr)
        restored = False
    for name, original in properties.items():
        try:
            if (len(tracks) == 3 or name == "Volume") and spotify.read(name) != original:
                spotify.write(name, original)
            spotify.expect(name, original)
            print(f"PASSOU · {name} confirmado no valor inicial")
        except (AssertionError, Blocked, GLib.Error):
            print(f"FALHOU · Restauração de {name}", file=sys.stderr)
            restored = False
    return restored


def exercise(spotify, app, keys, tracks, initial, properties):
    def press(button, status="Paused"):
        current = sample(spotify)
        require(current.track == initial.track and current.status == status,
                "O Spotify mudou durante a seleção da tecla. Despacho cancelado.")
        editor.click(button)

    def jump(name, label, target):
        seek(spotify, initial.track, 0)
        press(selected_key(app, keys[name]))
        report(label, observe(spotify, target, near=0), tracks)
        return_to_middle(spotify, tracks, 0)

    try:
        targets = {"Volume": min(properties["Volume"], 0.05)}
        if len(tracks) == 3:
            targets.update(Shuffle=False, LoopStatus="None")
        for name, value in targets.items():
            if properties[name] != value:
                spotify.write(name, value)
        if "proxima" in keys:
            jump("proxima", "Próxima faixa", tracks[2])
        if "limiar" in keys:
            jump("limiar", "Anterior abaixo de 5 s", tracks[0])
        for name, label in (("limiar", "Anterior acima de 5 s"), ("reiniciar", "Reiniciar faixa atual")):
            if name in keys:
                seek(spotify, initial.track, 6_000_000)
                press(selected_key(app, keys[name]))
                report(label, observe(spotify, initial.track, near=0, status="Paused"), tracks)
        if "anterior" in keys:
            jump("anterior", "Modo solicitar faixa anterior", tracks[0])
        if "playpause" in keys:
            seek(spotify, initial.track, 2_000_000)
            button = selected_key(app, keys["playpause"])
            press(button)
            report("Reproduzir", observe(spotify, initial.track, status="Playing"), tracks)
            press(button, "Playing")
            report("Pausar", observe(spotify, initial.track, status="Paused"), tracks)
        if "aleatorio" in keys:
            before = seek(spotify, initial.track, 0)
            for enabled in (True, False):
                press(selected_key(app, keys["aleatorio"]))
                spotify.expect("Shuffle", enabled)
                state = observe(spotify, initial.track, near=before.position, status="Paused")
                report(f"Aleatório {'ativo' if enabled else 'inativo'}", state, tracks)
    finally:
        failed = sys.exc_info()[0] is not None
        if not restore(spotify, tracks, initial, properties) and not failed:
            raise AssertionError("Restauração incompleta.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    context = parser.add_mutually_exclusive_group(required=True)
    context.add_argument("--faixas", nargs=3, type=track_input, metavar="FAIXA",
                         help="as três faixas consecutivas confirmadas no álbum, na ordem de reprodução")
    context.add_argument("--mesma-faixa", action="store_true",
                         help="usar a faixa pausada atual apenas para reiniciar e reproduzir/pausar")
    for name, (action, _) in EXERCISES.items():
        parser.add_argument(f"--{name}", type=int, choices=range(1, 14), metavar="TECLA",
                            help=f"tecla quadrada de teste com {action}, para o ensaio {name}")
    args = parser.parse_args()
    keys = {name: getattr(args, name) for name in EXERCISES if getattr(args, name) is not None}
    if args.mesma_faixa and keys.keys() - {"reiniciar", "playpause"}:
        parser.error("--mesma-faixa aceita apenas --reiniciar e --playpause.")
    if (args.faixas is not None and len(set(args.faixas)) != 3) or len(set(keys.values())) != len(keys):
        parser.error("Forneça faixas distintas e uma tecla distinta por ação ensaiada.")

    return Spotify()
