<p align="center"><strong>Português brasileiro</strong>　·　<a href="README.en.md">English</a></p>

<p align="center"><img src="docs/assets/banner.png" width="100%" alt="Great Spotify · Taurilanzi · Windows + Linux · Ulanzi D200X &amp; D200"></p>

<p align="center">
<a href="docs/RELEASE-Windows-1.0.1.md"><img src="docs/assets/version.svg" alt="Great Spotify 1.0.1"></a>
<img src="docs/assets/platform.svg" alt="Ulanzi D200X + D200">
<a href="docs/SPOTIFY.md"><img src="docs/assets/runtime.svg" alt="OAuth PKCE"></a>
<a href="LICENSE"><img src="docs/assets/license.svg" alt="MIT"></a>
</p>

<p align="center"><strong>Veja a faixa na Wide Key, ajuste o volume no dial e curta a música com um toque.</strong><br>Onze ações para o Taurilanzi, com ícones lilás e ajustes independentes por tecla.</p>

<p align="center">
<a href="https://github.com/pedrinhofps/great-spotify/releases/download/v1.0.1/Great-Spotify-1.0.1-Windows-x64.zip"><img src="docs/assets/download-windows.svg" alt="Baixar · Windows x64 1.0.1"></a>
<a href="https://github.com/pedrinhofps/great-spotify/releases/download/v1.0.1/Great-Spotify-1.0.1.zip"><img src="docs/assets/download-linux.svg" alt="Baixar · Linux 1.0.1"></a>
</p>

<p align="center"><a href="https://github.com/pedrinhofps/great-spotify/releases/download/v1.0.1/Great-Spotify-1.0.1-Windows-x64.zip.sha256">SHA-256 · Windows</a>　·　<a href="https://github.com/pedrinhofps/great-spotify/releases/download/v1.0.1/Great-Spotify-1.0.1.zip.sha256">SHA-256 · Linux</a>　·　<a href="https://github.com/pedrinhofps/great-spotify/releases/download/v1.0.1/Great-Spotify-1.0.1-Windows-sources.zip">Fontes das dependências Windows</a></p>

<p align="center"><a href="docs/INSTALACAO-WINDOWS.md">Instalar no Windows</a>　·　<a href="docs/INSTALACAO.md">Instalar no Linux</a>　·　<a href="docs/ATUALIZAR.md">Atualização segura</a>　·　<a href="docs/SPOTIFY.md">Spotify &amp; Client ID</a>　·　<a href="docs/RELEASE-Windows-1.0.1.md">Notas da versão</a></p>

**Como instalar** — confira o SHA-256 e importe o ZIP inteiro no Taurilanzi. Se já usa uma Preview no Windows, [remova o plugin pelo gerenciador](docs/ATUALIZAR.md) antes de importar.

## Primeira tecla

Abra o Spotify no computador. No [Taurilanzi](https://github.com/fstechlabs/taurilanzi), importe o ZIP inteiro e escolha a segunda tecla quadrada. Selecione **Great Spotify → Reproduzir / pausar**. A capa muda com a música. O símbolo sobreposto mostra a ação do próximo toque.

**Sem conectar a conta ao plugin**, use os oito controles locais e a Wide Key. O áudio continua no player. **Para Curtir e Playlists**, [conecte sua conta pelo navegador](docs/SPOTIFY.md). O acesso depende das permissões da conta. Iniciar uma playlist pela Web API exige Premium.

## As 11 ações

<p align="center">
<img src="plugin/io.github.pedrinhofps.greatspotify.sdPlugin/catalog/playpause.svg" width="46" alt="Reproduzir / pausar" title="Reproduzir / pausar">
<img src="plugin/io.github.pedrinhofps.greatspotify.sdPlugin/catalog/next.svg" width="46" alt="Próxima faixa" title="Próxima faixa">
<img src="plugin/io.github.pedrinhofps.greatspotify.sdPlugin/catalog/previous.svg" width="46" alt="Faixa anterior" title="Faixa anterior">
<img src="plugin/io.github.pedrinhofps.greatspotify.sdPlugin/catalog/volumeup.svg" width="46" alt="Aumentar volume" title="Aumentar volume">
<img src="plugin/io.github.pedrinhofps.greatspotify.sdPlugin/catalog/volumedown.svg" width="46" alt="Diminuir volume" title="Diminuir volume">
<img src="plugin/io.github.pedrinhofps.greatspotify.sdPlugin/catalog/mute.svg" width="46" alt="Silenciar" title="Silenciar">
<img src="plugin/io.github.pedrinhofps.greatspotify.sdPlugin/catalog/shuffle.svg" width="46" alt="Aleatório" title="Aleatório">
<img src="plugin/io.github.pedrinhofps.greatspotify.sdPlugin/catalog/repeat.svg" width="46" alt="Repetição" title="Repetição">
<img src="plugin/io.github.pedrinhofps.greatspotify.sdPlugin/catalog/like.svg" width="46" alt="Curtir música" title="Curtir música">
<img src="plugin/io.github.pedrinhofps.greatspotify.sdPlugin/catalog/playlist.svg" width="46" alt="Playlists" title="Playlists">
<img src="plugin/io.github.pedrinhofps.greatspotify.sdPlugin/catalog/widekey.svg" width="46" alt="Mídia na Wide Key" title="Mídia na Wide Key">
</p>

*Quadros do renderizador e capturas do Property Inspector com arte própria e dados fictícios. A interface do plugin está em português brasileiro.*

<table>
<thead><tr><th width="43%">Ações</th><th width="57%">Na tecla</th></tr></thead>
<tbody>
<tr>
<td><strong>01–03 · Reprodução</strong><br>Reproduza, pause ou avance. Ao voltar, escolha entre reiniciar e ir à faixa anterior conforme o tempo tocado.</td>
<td><img src="docs/assets/transport.png" width="100%" alt="Anterior, pausa sobre capa, retomar e próxima faixa"></td>
</tr>
<tr>
<td><strong>04–06 · Volume</strong><br>Aumente e diminua com passos e limites próprios. Silencie e restaure o nível anterior ou um valor fixo.</td>
<td><img src="docs/assets/levels.png" width="100%" alt="Aumentar, diminuir, som ativo e silenciado"></td>
</tr>
<tr>
<td><strong>07–08 · Modos</strong><br>Alterne o aleatório e escolha quais modos entram no ciclo de repetição, conforme o player.</td>
<td><img src="docs/assets/modes.png" width="100%" alt="Aleatório ativo e inativo, repetição desligada, de tudo ou de uma faixa"></td>
</tr>
<tr>
<td><strong>09–10 · Conta Spotify</strong><br>Curta ou descurta com consentimento. Escolha a playlist por lista, link ou URI. Cada toque pede a primeira faixa.</td>
<td><img src="docs/assets/library.png" width="100%" alt="Salvar, remover, playlist com capa e contagem de faixas"></td>
</tr>
</tbody>
</table>

### 11 · Mídia na Wide Key

Acompanhe o player ativo ou fixe outro, como o navegador. A seleção só afeta o painel de 452 × 196 pixels. As outras teclas continuam controlando o Spotify. Capa, tempos e progresso dependem da fonte.

<p align="center">
<img src="docs/assets/classic.png" width="48%" alt="Capa à esquerda e tempo decorrido">　<img src="docs/assets/reverse.png" width="48%" alt="Capa à direita com fonte serifada">
</p>

## Property Inspector

Abra **Configurar** na tecla. Em **Reproduzir / pausar**, ajuste o escurecimento da capa e o símbolo. Experimente também cor sólida, gradiente ou uma imagem sua. Personalize a fonte e confira os estados na prévia. Aguarde a confirmação do salvamento antes de fechar.

<p align="center">
<img src="docs/assets/play-pause-basico.png" width="48%" alt="Capa dinâmica no modo básico">　<img src="docs/assets/play-pause-avancado.png" width="48%" alt="Ajustes avançados em pausa">
</p>

### Encoders da D200X

No Windows, selecione o dial e abra **Press → Add action → Great Spotify**. Escolha uma ação quadrada e defina **Girar à esquerda**, **Girar à direita**, **Apertar** e **Soltar**. Deixe os giros nativos vazios. No Linux, faça as atribuições no próprio host. A D200 não possui encoders.

<p align="center">
<img src="docs/assets/encoder-volume.png" width="48%" alt="Volume com passos de 2 e 5 pontos e limites de 10% e 80%">　<img src="docs/assets/encoder-transport.png" width="48%" alt="Voltar, avançar, reproduzir ou pausar e soltar sem ação">
</p>

## Windows × Linux

| Recurso | Windows x64 | Linux |
| --- | --- | --- |
| Requisitos | Taurilanzi com Python integrado. Runtime do plugin incluído. | Python 3.10+, D-Bus e [bibliotecas do sistema](docs/INSTALACAO.md) |
| Controles e mídia | Sessão de mídia do Windows (GSMTC) | MPRIS |
| Volume interno | Barra local do Spotify Desktop, experimental | Propriedade de volume do Spotify via MPRIS |
| Conexão opcional | OAuth PKCE com porta dinâmica e DPAPI do usuário | OAuth PKCE na porta 8765 e Secret Service, inclusive KWallet compatível |
| Curtir e Playlists | Confirme este computador e uma faixa local verificável | Confira o aparelho de destino para Playlists |

**Volume no Windows.** Confirme no Spotify que a saída é este computador. A barra também pode controlar um aparelho remoto via Connect. O plugin não consegue distinguir esse caso. Se a barra sumir ao minimizar a janela, o controle fica indisponível.

**Cobertura.** O proprietário confirmou o uso da Preview 5 na D200X física, inclusive Curtir. A D200 foi exercitada virtualmente. A troca direta entre pacotes do novo formato preservou as 16 atribuições de teste no Taurilanzi Windows 2026.1223.2019. A edição Windows 1.0.1 ainda requer validação física nos dois modelos.

## FAQ

**A prévia aparece, mas o LCD fica vazio?** Use a segunda tecla. A origem (0,0) pode ser ambígua e os dials não recebem imagens. No Linux, mantenha o nome padrão da dock. Para remover títulos duplicados, desative **Mostrar texto** na tecla.

**A Wide Key mostra o navegador, mas as teclas não respondem?** Confira se o Spotify Desktop está aberto e expõe uma sessão de mídia. O painel pode acompanhar o navegador independentemente.

**Curtir está bloqueado?** Confira o [Client ID, a conta e o consentimento](docs/SPOTIFY.md). No Windows, verifique também o computador e a música identificada. Para erro 5 na atualização, siga a [recuperação](docs/ATUALIZAR.md).

## Desenvolvimento e créditos

A tag [`windows-v1.0.1`](https://github.com/pedrinhofps/great-spotify/tree/windows-v1.0.1) identifica o código Windows. Para reproduzir o pacote Linux publicado, use a tag original [`v1.0.1`](https://github.com/pedrinhofps/great-spotify/tree/v1.0.1).

No Linux, com as dependências do guia, Node.js e AT-SPI, use `bash scripts/test.sh` e `python3 scripts/package.py`. [Laboratório Windows](docs/WINDOWS.md) · [Changelog](CHANGELOG.md) · [Reportar problema](https://github.com/pedrinhofps/great-spotify/issues/new). Remova dados pessoais, identificadores e credenciais antes de anexar exemplos.

[Código do plugin · MIT](LICENSE) · [Licenças e créditos do Linux](plugin/io.github.pedrinhofps.greatspotify.sdPlugin/THIRD_PARTY_NOTICES.md). O ZIP Windows inclui as licenças em `THIRD_PARTY_NOTICES.md` e `licenses/`. Agradecemos aos colaboradores do **MPRIS Now Playing** pelo transporte, suporte MPRIS e base do painel. Projeto independente de pedrinhofps, sem afiliação com Spotify, Ulanzi ou Taurilanzi. A licença do código não concede direitos sobre marcas ou conteúdo musical.
