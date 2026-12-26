# Changelog

## 1.0.1 · Windows Edition · `windows-v1.0.1`

[Notas da versão / Release notes](docs/RELEASE-Windows-1.0.1.md)

### Português brasileiro

- Windows x64 com 11 ações visíveis, reprodução local por GSMTC, capas dinâmicas e painel independente na Wide Key. O instalador Linux 1.0.1 permanece inalterado.
- Editor de quatro movimentos por dial na D200X no Windows. Atribuições legadas do encoder são preservadas. Volume interno experimental pela barra do Spotify Desktop, com passos, limites e restauração.
- OAuth PKCE com porta dinâmica no Windows e autorização persistente por DPAPI. Curtir e Playlists conferem o computador e a faixa. Corrigida a identificação de faixas pausadas com diferença de duração arredondada.
- Execução do plugin Windows em cópia verificada fora da pasta do importador. A candidata 1.1.0 com `launch.py` aceita a 1.0.1 por sobreposição. Para migrar de uma Preview, siga a [remoção e nova importação](docs/ATUALIZAR.md).

### English

- Windows x64 with 11 visible actions, local playback via GSMTC, dynamic cover art and an independent Wide Key display. The Linux 1.0.1 installer is unchanged.
- Four movements per D200X dial in the Windows editor. Legacy encoder bindings are preserved. Experimental internal volume uses Spotify Desktop’s slider with separate steps, limits and restore behavior.
- OAuth PKCE with a dynamic Windows port and persistent authorization through DPAPI. Likes and playlists verify the computer and track. Fixed identification of paused tracks with rounded duration differences.
- The Windows plugin runs from a verified copy outside the importer’s folder. The 1.1.0 candidate with `launch.py` supports direct replacement with 1.0.1. To migrate from a Preview, follow the [removal and reimport steps](docs/UPDATE.md).

## 1.0.1 · Linux · Action Icons · `v1.0.1`

### Português brasileiro

Cada uma das 11 ações agora tem um ícone lilás próprio no gerenciador de plugins e em **Escolher o tipo de tecla**. Fica mais fácil distinguir, por exemplo, aumentar e diminuir o volume antes de atribuir uma tecla.

O ícone do Great Spotify, a aparência dos LCDs, as capas e as configurações foram preservados. Para atualizar a 1.0.0, importe **Great-Spotify-1.0.1.zip** diretamente no Taurilanzi, sem extrair ou desinstalar a versão anterior.

### English

Each of the 11 actions now has its own lilac icon in the plugin manager and key type picker. You can tell volume up from volume down at a glance before assigning a key.

The Great Spotify icon, LCD visuals, cover art and settings are unchanged. To upgrade from 1.0.0, import **Great-Spotify-1.0.1.zip** directly into Taurilanzi without extracting it or uninstalling the previous version.

## 1.0.0 · Linux · Great Spotify 1.0 · `v1.0.0`

### Português brasileiro

Primeira versão pública para o Taurilanzi no Linux, com 11 ações para a Ulanzi D200 e D200X.

- Oito controles locais via MPRIS para reprodução, navegação, volume, silêncio, aleatório e repetição.
- Curtir música e Playlists pela Spotify Web API opcional, com OAuth PKCE e armazenamento via Secret Service.
- Mídia na Wide Key com prioridade de players, capa, título, artista, tempos e progresso.
- Prévia e salvamento por tecla, símbolos, fontes, fundos, biblioteca de imagens e transferência de ajustes por JSON.

**Limites** · A interface está em português brasileiro. O conteúdo depende do player. A API depende da autorização, do acesso e das cotas. A reprodução conectada requer Premium. Nomes personalizados podem impedir o envio de imagens a teclas quadradas. A validação virtual não garante o comportamento físico.

### English

First public release for Taurilanzi on Linux, with 11 actions for the Ulanzi D200 and D200X.

- Eight local MPRIS controls for playback, navigation, volume, mute, shuffle and repeat.
- Like Track and Playlists through the optional Spotify Web API, with OAuth PKCE and Secret Service storage.
- Wide Key media display with player priority, artwork, title, artist, timing and progress.
- Per-key preview and autosave, symbols, fonts, backgrounds, an image library and JSON settings transfer.

**Limitations** · The interface is in Brazilian Portuguese. Content depends on the player. API features depend on authorization, access and quotas. Connected playback requires Premium. Custom device names may prevent square key images. Virtual testing does not establish physical behavior.
