# Third-party notices for the Linux ZIP

The plugin's source, inspector and original generated artwork are covered by the MIT license in `LICENSE`. The release ZIP does not bundle Python, native libraries, fonts, players, Taurilanzi or an Ulanzi SDK. Dependencies are loaded from the operating system; `djpeg` is invoked as a separate process. No dependency code was copied into the plugin during release preparation.

## Direct runtime dependencies

| Component | Upstream license | Reference |
| --- | --- | --- |
| Python | PSF-2.0 and included component notices | [Python license](https://docs.python.org/3/license.html) |
| PyGObject | LGPL-2.1-or-later | [Project documentation](https://pygobject.gnome.org/) |
| Pycairo | LGPL-2.1-only OR MPL-1.1 | [Project documentation](https://pycairo.readthedocs.io/en/latest/) |
| GLib / GObject / Gio | LGPL-2.1-or-later | [COPYING](https://github.com/GNOME/glib/blob/main/COPYING) |
| Pango / PangoCairo | LGPL-2.0-or-later | [Source notice](https://github.com/GNOME/pango/blob/main/pango/pango.h) |
| Cairo | LGPL-2.1-only OR MPL-1.1 | [Project license statement](https://www.cairographics.org/) |
| GDK 3 / GdkPixbuf | LGPL-2.1-or-later | [GTK 3 COPYING](https://gitlab.gnome.org/GNOME/gtk/-/blob/gtk-3-24/COPYING) · [GdkPixbuf COPYING](https://gitlab.gnome.org/GNOME/gdk-pixbuf/-/blob/master/COPYING) |
| librsvg | LGPL-2.1-or-later | [librsvg COPYING.LIB](https://gitlab.gnome.org/GNOME/librsvg/-/blob/main/COPYING.LIB) |
| libsoup 3 | LGPL-2.0-or-later | [COPYING](https://raw.githubusercontent.com/GNOME/libsoup/master/COPYING) |
| libjpeg-turbo (`djpeg`; `cjpeg` in tests) | IJG and BSD-3-Clause; component notices also apply | [License summary](https://github.com/libjpeg-turbo/libjpeg-turbo/blob/main/LICENSE.md) |

The D-Bus daemon used by the session and private-bus tests is distributed separately (AFL-2.1 OR GPL-2.0-or-later in the reviewed distribution package). `playerctl` is an optional diagnostic utility, not a plugin runtime dependency. Fonts and transitive native libraries retain their own licenses and are not distributed here.

## Release review

For v1.0.0, the MIT file was checked for the permission grant, copyright notice and warranty disclaimer. It retains the existing `2026 MPRIS Now Playing contributors` attribution. Direct dependency license declarations were checked against upstream sources and installed distribution metadata. This inventory describes the source-only plugin distribution; it is not a complete inventory of the operating system or host application.

No conflicting requirement was identified for distributing this plugin's own source under MIT while using separately installed dependencies. MIT does not relicense those dependencies. Any future bundle containing dependency binaries, modified libraries or fonts must include their applicable notices and satisfy their redistribution/source requirements.

## Incorporação pelo Great Spotify

O Great Spotify adapta o launcher Linux, o transporte WebSocket, o contrato do
inspector e partes de `nowplaying/mpris.py` do MPRIS Now Playing 1.0.0 para
descoberta por nome MPRIS, sinais D-Bus, leitura de metadados e posição
monotônica. O aviso de
copyright dos colaboradores e a licença MIT acompanham este pacote.
O ícone é original do Great Spotify. As dependências
nativas são carregadas do sistema. O contorno arredondado e a leitura
das dimensões JPG adaptam padrões de `nowplaying/visual.py` e
`nowplaying/artwork.py` do mesmo projeto MIT. Os SVGs em `assets/` são
desenhos originais do Great Spotify sob a licença deste pacote. O
Spotify Enhanced foi consultado como referência visual. Seus arquivos,
seu código e a marca do Spotify não são incorporados nestes SVGs.

O Great Spotify adapta de `nowplaying/artwork.py` o carregamento em worker,
cancelamento com prazo e cache limitado. As imagens das amostras do
Play/Pause são arte original do Great Spotify sob a licença deste pacote.

O Great Spotify incorpora a disposição da Wide Key, o disco de fallback, a
formatação dos tempos e a seleção MPRIS do MPRIS Now Playing 1.0.0,
adaptadas de `nowplaying/visual.py`, `nowplaying/mpris.py` e do inspector.
A referência de origem é o ZIP fornecido, SHA-256
`714ec6379872236b6ffaf795e7c3293e0769ec79bd1db761e7dec56a0deeb611`.
O pacote continua sob MIT e usa o motor e o inspector do Great Spotify.
