# Great Spotify 1.1.0 — Windows & Linux

**v1.1.0 · Candidata para avaliação / Release candidate for review**

## Português brasileiro

A versão 1.1.0 leva as 11 ações do Great Spotify ao Taurilanzi no Windows x64. No Linux, os controles continuam usando MPRIS. A interface do plugin permanece em português brasileiro.

- **Teclas e painel** — a capa dinâmica acompanha a faixa. Ajuste o escurecimento e o símbolo no Play/Pause, ou use uma cor, gradiente ou imagem. A Wide Key pode exibir outra fonte de mídia sem mudar o destino dos controles.
- **D200X** — no Windows, associe comandos independentes a cada direção, ao pressionar e ao soltar. O volume interno experimental usa a barra local do Spotify Desktop. Confira a saída neste computador antes de usar. A barra pode sumir ao minimizar ou controlar um aparelho remoto via Connect.
- **Conta opcional** — conecte pelo navegador com OAuth PKCE. O Windows escolhe uma porta livre e protege a sessão com DPAPI. Confirme o computador para usar Curtir e Playlists. A identificação da faixa contempla diferenças de duração por arredondamento e exige conferência antes de curtir ou descurtir. Playlists solicita o primeiro item. Os recursos da Web API dependem de acesso, permissões e cotas. O início da reprodução exige Premium.
- **Atualização no Windows** — quem usa uma Preview precisa remover somente Great Spotify no gerenciador, aguardar o encerramento e importar o novo ZIP. Preserve a conta conectada. A 1.1.0 mantém as bibliotecas carregadas fora da pasta substituída pelo importador.

**Como instalar.** Faça uma cópia do perfil, confira o SHA-256 do arquivo e importe o ZIP inteiro no Taurilanzi. O Windows usa o Python do host e o runtime incluído no ZIP. O Linux usa bibliotecas do sistema. O executável Windows da candidata não tem assinatura digital.

**Cobertura.** O proprietário confirmou a Preview 5 na D200X física, inclusive Curtir. A cobertura da D200 é virtual. No Taurilanzi Windows 2026.1223.2019, a troca direta entre pacotes do novo formato preservou 16 atribuições, seus ajustes e o arquivo de autorização de teste protegido por DPAPI. Os dois modelos ainda precisam de validação física da candidata. A versão pública Linux continua na [1.0.1](https://github.com/pedrinhofps/great-spotify/releases/tag/v1.0.1) até a validação nativa da 1.1.0.

[Windows](INSTALACAO-WINDOWS.md) · [Linux](INSTALACAO.md) · [Atualização e recuperação](ATUALIZAR.md) · [Client ID e privacidade](SPOTIFY.md)

## English

Version 1.1.0 brings all 11 Great Spotify actions to Taurilanzi on Windows x64. Linux retains MPRIS controls. The plugin interface remains in Brazilian Portuguese.

- **Keys and display** — dynamic artwork follows the track. Adjust dimming and the play/pause symbol, or use a color, gradient or custom image. The Wide Key can show a different media source while controls stay on Spotify.
- **D200X** — on Windows, map each direction, press and release separately. Experimental internal volume uses Spotify Desktop’s local slider. Check that this computer is the active output first. The slider may disappear when minimized or control a remote Connect device.
- **Optional account** — sign in through your browser using OAuth PKCE. Windows selects a free port and protects the session with DPAPI. Confirm the computer for likes and playlists. Track identification accounts for duration rounding and rechecks the track before liking or unliking. Playlists requests the first item. Web API features depend on access, permissions and quotas. Starting playback requires Premium.
- **Windows updates** — Preview users should remove only Great Spotify in the manager, wait for it to exit, then import the new ZIP. Stay signed in. Version 1.1.0 keeps loaded libraries outside the folder replaced by the importer.

**Installation.** Back up your profile, check the SHA-256 and import the whole ZIP into Taurilanzi. Windows uses the host’s Python and the bundled runtime. Linux uses system libraries. The Windows candidate executable is unsigned.

**Coverage.** The owner confirmed Preview 5 on a physical D200X, including likes. D200 coverage is virtual. On Taurilanzi for Windows 2026.1223.2019, direct replacement between packages in the new format preserved 16 assignments, their settings and a test authorization file protected by DPAPI. Physical testing of the candidate is pending for both models. The public Linux release remains [1.0.1](https://github.com/pedrinhofps/great-spotify/releases/tag/v1.0.1) pending native validation of 1.1.0.

[Windows](INSTALL-WINDOWS.md) · [Linux](INSTALL.md) · [Update and recovery](UPDATE.md) · [Client ID and privacy](SPOTIFY.en.md)

## Arquivos da candidata / Candidate files

| Plataforma / Platform | ZIP | Bytes |
| --- | --- | ---: |
| Windows x64 | `Great-Spotify-1.1.0-Windows-x64.zip` | 31471280 |
| Linux | `Great-Spotify-1.1.0-Linux.zip` | 196747 |

**SHA-256** · `.zip.sha256` · `SHA256SUMS.txt`

```text
d63c4869a2023c449d0821a29b6539ba4c81b718b8d629a115c743fb072ff59f  Great-Spotify-1.1.0-Windows-x64.zip
01445fe0490d9f2b3f0a089af255a1e734574695ae946b13def2ad7edfbed564  Great-Spotify-1.1.0-Linux.zip
```

[MIT](../LICENSE) · [MPRIS Now Playing](../plugin/io.github.pedrinhofps.greatspotify.sdPlugin/THIRD_PARTY_NOTICES.md)

No ZIP Windows, consulte `THIRD_PARTY_NOTICES.md` e `licenses/components.json` para as licenças, versões e origens dos componentes incluídos. Projeto independente, sem afiliação com Spotify, Ulanzi ou Taurilanzi.

In the Windows ZIP, see `THIRD_PARTY_NOTICES.md` and `licenses/components.json` for bundled component licenses, versions and sources. Independent project, unaffiliated with Spotify, Ulanzi or Taurilanzi.
