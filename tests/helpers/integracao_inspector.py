"""Auxiliares do teste de seleção de teclas."""

import sys
import time

from gi.repository import GLib

if sys.platform == "linux":
    import gi
    gi.require_version("Atspi", "2.0")
    from gi.repository import Atspi
else:
    # Estes testes substituem a navegação do editor e o objeto Atspi.
    Atspi = None


class Blocked(RuntimeError):
    pass


def nodes(root, depth=0):
    if root is None or depth > 22:
        return
    yield root
    try:
        children = [root.get_child_at_index(index) for index in range(root.get_child_count())]
    except GLib.Error:
        return
    for child in children:
        yield from nodes(child, depth + 1)


def showing(node):
    return node.get_state_set().contains(Atspi.StateType.SHOWING)


def matches(root, name, role=None):
    result = []
    for node in nodes(root):
        try:
            if node.get_name() == name and (role is None or node.get_role_name() == role) and showing(node):
                result.append(node)
        except GLib.Error:
            # O iframe pode desaparecer durante a leitura da árvore.
            continue
    return result


def unique(root, name, role=None):
    found = matches(root, name, role)
    return found[0] if len(found) == 1 else None


def wait_for(find, label):
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        result = find()
        if result is not None:
            return result
        time.sleep(0.08)
    raise Blocked(f"{label} não apareceu de forma inequívoca na interface.")


def click(node):
    if node.get_role_name() != "button" or node.get_n_actions() != 1 or not node.do_action(0):
        raise Blocked("O controle esperado não aceitou a ação de acessibilidade.")


def select_key(app, page, key):
    anchor = wait_for(lambda: unique(app, f"Opções de {page}", "combo box"), "A página selecionada")
    panel = anchor.get_parent()
    while panel is not None and panel.get_role_name() != "panel":
        panel = panel.get_parent()
    button = unique(panel, f"Tecla {key}", "button")
    if button is None:
        raise Blocked("A tecla solicitada não foi identificada dentro do painel da página.")
    click(button)
