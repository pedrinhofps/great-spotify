"""Fontconfig privado compartilhado pelo plugin e pelas provas."""
import ctypes
import os
from pathlib import Path
import sys


def configure(*, windows=False):
    if not getattr(sys, "frozen", False):
        root = Path(__file__).resolve().parents[1]
        sys.path.insert(0, str(next((root / "plugin").glob("*.sdPlugin"))))
        return
    base = Path(sys._MEIPASS)
    fonts = base / "fonts"
    if not (fonts / "NotoSans-Regular.ttf").is_file():
        raise FileNotFoundError("Fontes privadas ausentes.")
    # UCRT lê caminhos de fonte via API estreita. Resolver a grafia curta
    # se necessário e recusar fallback silencioso para outra família.
    if not str(fonts).isascii():
        short = ctypes.create_unicode_buffer(32768)
        size = ctypes.windll.kernel32.GetShortPathNameW(str(fonts), short, len(short))
        if not 0 < size < len(short) or not short.value.isascii():
            raise RuntimeError("O Fontconfig requer um caminho de fonte ASCII ou nome curto NTFS.")
        fonts = Path(short.value)
    os.environ["PANGOCAIRO_BACKEND"] = "fc"
    library = ctypes.CDLL(str(base / "libfontconfig-1.dll"))
    library.FcConfigCreate.restype = ctypes.c_void_p
    config = ctypes.c_void_p(library.FcConfigCreate())
    rules = (b'<fontconfig><match><test name="family"><string>Sans</string></test>'
             b'<edit name="family" mode="prepend"><string>Noto Sans</string></edit></match></fontconfig>')
    if not config or not library.FcConfigParseAndLoadFromMemory(config, rules, 1):
        raise RuntimeError("Configuração de fontes inválida.")
    for font in sorted(fonts.glob("*.ttf")):
        if not library.FcConfigAppFontAddFile(config, font.as_posix().encode("ascii")):
            raise RuntimeError("Fonte privada indisponível.")
    if windows:
        # Só ler fontes do sistema. Não copiar nem redistribuir os TTF do Windows.
        directory = Path(os.environ["SystemRoot"]) / "Fonts"
        for stem in ("segoeui", "segoeuib", "consola", "consolab"):
            path = directory / (stem + ".ttf")
            if path.is_file() and str(path).isascii():
                library.FcConfigAppFontAddFile(config, path.as_posix().encode("ascii"))
    if not library.FcConfigSetCurrent(config):
        raise RuntimeError("Falha ao selecionar as fontes privadas.")
