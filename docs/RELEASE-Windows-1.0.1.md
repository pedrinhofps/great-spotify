# Great Spotify 1.0.1 — Windows Edition

**Windows x64** · [ZIP](https://github.com/pedrinhofps/great-spotify/releases/download/windows-v1.0.1/Great-Spotify-1.0.1-Windows-x64.zip) · [SHA-256](https://github.com/pedrinhofps/great-spotify/releases/download/windows-v1.0.1/Great-Spotify-1.0.1-Windows-x64.zip.sha256) · [Linux 1.0.1](https://github.com/pedrinhofps/great-spotify/releases/tag/v1.0.1)

## Português brasileiro

As 11 ações do Great Spotify chegam ao Taurilanzi no Windows. A versão 1.0.1 preserva os UUIDs, os controles locais e as correções da candidata 1.1.0. O instalador Linux permanece o mesmo.

- **Teclas e painel** — a capa dinâmica acompanha a faixa. Ajuste o escurecimento e o símbolo no Play/Pause, ou use uma cor, gradiente ou imagem. A Wide Key pode exibir outra fonte de mídia sem mudar o destino dos controles.
- **D200X** — no Windows, associe comandos independentes a cada direção, ao pressionar e ao soltar. O volume interno experimental usa a barra local do Spotify Desktop. Confira a saída neste computador antes de usar. A barra pode sumir ao minimizar ou controlar um aparelho remoto via Connect.
- **Conta opcional** — conecte pelo navegador com OAuth PKCE. O Windows escolhe uma porta livre e protege a sessão com DPAPI. Confirme o computador para usar Curtir e Playlists. A identificação da faixa contempla diferenças de duração por arredondamento e exige conferência antes de curtir ou descurtir. Playlists solicita o primeiro item. Os recursos da Web API dependem de acesso, permissões e cotas. O início da reprodução exige Premium.

### Instalação e migração

Faça uma cópia do perfil e mantenha o Spotify conectado. O Taurilanzi usa o Python integrado e o runtime do ZIP. O executável não tem assinatura digital. Confira o SHA-256 e importe o ZIP inteiro em **Plugins → Install plugin → Install by hand → Install from a file…**.

- **Preview Windows** — remova somente Great Spotify pelo gerenciador e aguarde o encerramento antes de importar.
- **Candidata 1.1.0 com `launch.py`** — importe a 1.0.1 diretamente. O número menor alinha as plataformas. No Taurilanzi 2026.1223.2019, mudar a versão basta para recarregar o plugin.
- **Windows 1.0.1 já instalado** — não repita a importação da mesma versão.

A troca entre versões do novo formato preservou 16 atribuições no ensaio com D200X e D200 virtuais. A prova física da Preview 5 na D200X não cobre o novo ZIP.

[Instalação](https://github.com/pedrinhofps/great-spotify/blob/windows-v1.0.1/docs/INSTALACAO-WINDOWS.md) · [Atualização e recuperação](https://github.com/pedrinhofps/great-spotify/blob/windows-v1.0.1/docs/ATUALIZAR.md) · [Client ID e privacidade](https://github.com/pedrinhofps/great-spotify/blob/windows-v1.0.1/docs/SPOTIFY.md)

## English

All 11 Great Spotify actions are now available for Taurilanzi on Windows. Version 1.0.1 retains the UUIDs, local controls and fixes from the 1.1.0 candidate. The plugin interface is in Brazilian Portuguese. The Linux installer is unchanged.

- **Keys and display** — dynamic artwork follows the track. Adjust dimming and the play/pause symbol, or use a color, gradient or custom image. The Wide Key can show a different media source while controls stay on Spotify.
- **D200X** — on Windows, map each direction, press and release separately. Experimental internal volume uses Spotify Desktop’s local slider. Check that this computer is the active output first. The slider may disappear when minimized or control a remote Connect device.
- **Optional account** — sign in through your browser using OAuth PKCE. Windows selects a free port and protects the session with DPAPI. Confirm the computer for likes and playlists. Track identification accounts for duration rounding and rechecks the track before liking or unliking. Playlists requests the first item. Web API features depend on access, permissions and quotas. Starting playback requires Premium.

### Installation and migration

Back up your profile and stay signed in to Spotify. Taurilanzi uses its built-in Python and the bundled runtime. The executable is unsigned. Check the SHA-256 and import the whole ZIP through **Plugins → Install plugin → Install by hand → Install from a file…**.

- **Windows Preview** — remove only Great Spotify in the plugin manager and wait for it to exit before importing.
- **1.1.0 candidate with `launch.py`** — import 1.0.1 directly. The lower number aligns both platforms. Taurilanzi 2026.1223.2019 reloads the plugin when its version changes.
- **Windows 1.0.1 already installed** — skip reimporting the same version.

Direct updates between different versions in the new format preserved 16 bindings on virtual D200X and D200 devices. Physical testing of Preview 5 on the D200X did not cover this ZIP.

[Installation](https://github.com/pedrinhofps/great-spotify/blob/windows-v1.0.1/docs/INSTALL-WINDOWS.md) · [Update and recovery](https://github.com/pedrinhofps/great-spotify/blob/windows-v1.0.1/docs/UPDATE.md) · [Client ID and privacy](https://github.com/pedrinhofps/great-spotify/blob/windows-v1.0.1/docs/SPOTIFY.en.md)

## Windows x64 · 31,503,309 bytes · `windows-v1.0.1`

```text
b61062fd8cb92e0d4632b57d461e000963893a4e4ad4913b03dab1361499046c  Great-Spotify-1.0.1-Windows-x64.zip
```

[Código do plugin / Plugin source · MIT](https://github.com/pedrinhofps/great-spotify/blob/windows-v1.0.1/LICENSE) · [MPRIS Now Playing](https://github.com/pedrinhofps/great-spotify/blob/windows-v1.0.1/plugin/io.github.pedrinhofps.greatspotify.sdPlugin/THIRD_PARTY_NOTICES.md)

As dependências têm licenças próprias. Consulte `THIRD_PARTY_NOTICES.md` e `licenses/components.json` no ZIP. Projeto independente, sem afiliação com Spotify, Ulanzi ou Taurilanzi.

Dependencies retain their own licenses. See `THIRD_PARTY_NOTICES.md` and `licenses/components.json` in the ZIP. Independent project, unaffiliated with Spotify, Ulanzi or Taurilanzi.
