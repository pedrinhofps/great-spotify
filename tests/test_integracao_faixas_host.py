"""Regressões do executor de faixas sem acesso à sessão gráfica."""

from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch

if sys.platform != "linux":
    raise unittest.SkipTest("Executor de integração Linux com AT-SPI e MPRIS.")

with patch.object(sys, "path", [str(Path(__file__).resolve().parents[1] / "tests/helpers"), *sys.path]):
    import integracao_faixas_host as runner


class HostPlaybackTests(unittest.TestCase):
    def setUp(self):
        self.spotify = Mock()
        self.tracks = ("primeira", "segunda", "terceira")
        self.before = runner.Sample(track="segunda", position=0, status="Paused", duration=120_000_000)
        self.properties = {"Volume": 0.05, "Shuffle": False, "LoopStatus": "None"}
        self.keys = {"proxima": 7}

    def test_track_change_during_gui_navigation_cancels_dispatch_before_click(self):
        outside = runner.Sample(track="fora do álbum", position=0, status="Paused", duration=120_000_000)
        with (patch.object(runner, "seek"), patch.object(runner, "selected_key"),
              patch.object(runner, "sample", return_value=outside),
              patch.object(runner.editor, "click") as click,
              patch.object(runner, "restore", return_value=True) as restore):
            with self.assertRaisesRegex(AssertionError, "Despacho cancelado"):
                runner.exercise(self.spotify, None, self.keys, self.tracks, self.before, self.properties)
        click.assert_not_called()
        restore.assert_called_once_with(self.spotify, self.tracks, self.before, self.properties)

    def test_failed_restoration_preserves_original_dispatch_error(self):
        with (patch.object(runner, "seek"), patch.object(runner, "selected_key"),
              patch.object(runner, "sample", return_value=self.before),
              patch.object(runner.editor, "click", side_effect=runner.editor.Blocked("AT-SPI interrompido")),
              patch.object(runner, "restore", return_value=False) as restore):
            with self.assertRaisesRegex(runner.editor.Blocked, "AT-SPI interrompido"):
                runner.exercise(self.spotify, None, self.keys, self.tracks, self.before, self.properties)
        restore.assert_called_once()

    def test_failed_restoration_marks_an_otherwise_completed_run_as_failed(self):
        with patch.object(runner, "restore", return_value=False):
            with self.assertRaisesRegex(AssertionError, "Restauração incompleta"):
                runner.exercise(self.spotify, None, {}, self.tracks, self.before, self.properties)

    def test_editor_title_can_be_exposed_as_paragraph_text(self):
        title = Mock()
        title.get_role_name.return_value = "paragraph"
        title.get_name.return_value = ""
        button = Mock()
        button.get_state_set.return_value.contains.return_value = True
        with (patch.object(runner.editor, "unique", side_effect=[None, button]),
              patch.object(runner.editor, "select_key"), patch.object(runner.editor, "nodes", return_value=[title]),
              patch.object(runner.editor, "showing", return_value=True),
              patch.object(runner.editor, "Atspi") as atspi):
            atspi.Text.get_text.return_value = "Tecla 7 · Página 2"
            self.assertIs(runner.selected_key(Mock(), 7), button)
        atspi.Text.get_text.assert_called_once_with(title, 0, -1)

    def test_same_track_restoration_does_not_navigate_or_write_unchanged_modes(self):
        properties = {"Volume": 0.05, "Shuffle": True, "LoopStatus": "Track"}
        self.spotify.read.side_effect = properties.__getitem__
        with (patch.object(runner, "seek", return_value=self.before) as seek,
              patch.object(runner, "return_to_middle") as return_to_middle,
              patch.object(runner, "report"), patch("builtins.print")):
            runner.exercise(self.spotify, None, {}, (self.before.track,), self.before, properties)
        seek.assert_called_once_with(self.spotify, self.before.track, self.before.position)
        return_to_middle.assert_not_called()
        self.spotify.write.assert_not_called()

    def test_same_track_restoration_does_not_override_external_shuffle_change(self):
        self.spotify.read.side_effect = {**self.properties, "Shuffle": True}.__getitem__
        self.spotify.expect.side_effect = [None, AssertionError("Aleatório mudou fora do ensaio"), None]
        with patch.object(runner, "seek", return_value=self.before), patch("builtins.print"):
            self.assertFalse(runner.restore(self.spotify, (self.before.track,), self.before, self.properties))
        self.spotify.expect.assert_any_call("Shuffle", False)
        self.spotify.write.assert_not_called()

    def test_same_track_cli_rejects_controls_that_can_reorder_the_queue(self):
        for option in ("--proxima", "--limiar", "--anterior", "--aleatorio"):
            with (self.subTest(option=option), patch.object(sys, "argv", ["script", "--mesma-faixa", option, "7"]),
                  patch.object(sys, "stderr"), patch.object(runner, "Spotify") as spotify):
                with self.assertRaises(SystemExit) as blocked:
                    runner.main()
                self.assertEqual(blocked.exception.code, 2)
                spotify.assert_not_called()
