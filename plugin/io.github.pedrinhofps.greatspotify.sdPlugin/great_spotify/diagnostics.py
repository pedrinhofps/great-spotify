"""Checagem das dependências da base, sem iniciar o plugin ou chamar D-Bus."""

from importlib import import_module
import sys

REQUIREMENTS = (
    ("Pycairo", "cairo", None),
    ("PyGObject", "gi", None),
    ("Gio", "Gio", "2.0"),
    ("GLib", "GLib", "2.0"),
    ("libsoup 3", "Soup", "3.0"),
    ("Pango", "Pango", "1.0"),
    ("PangoCairo", "PangoCairo", "1.0"),
    ("GDK 3", "Gdk", "3.0"),
    ("GdkPixbuf", "GdkPixbuf", "2.0"),
    ("librsvg", "Rsvg", "2.0"),
)


def missing_dependencies() -> list[str]:
    missing = []
    if sys.version_info < (3, 10):
        missing.append("Python 3.10 ou superior")
    gi = None
    for label, module, version in REQUIREMENTS:
        try:
            if version is None:
                imported = import_module(module)
                if module == "gi":
                    gi = imported
                    gi.require_foreign("cairo")
            elif gi is not None:
                gi.require_version(module, version)
                import_module(f"gi.repository.{module}")
            else:
                missing.append(label)
        except (ImportError, ValueError, OSError):
            missing.append(label)
    return missing
