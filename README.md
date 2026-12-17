<p align="center"><strong>🇧🇷 Português</strong>　·　<a href="README.en.md">🇺🇸 English</a></p>

<p align="center"><img src="docs/assets/banner.png" width="100%" alt="Great Spotify para Taurilanzi no Linux, com painel de mídia e controles no D200 e D200X"></p>

<p align="center">
<a href="CHANGELOG.md"><img src="docs/assets/version.svg" alt="Plugin 1.0.1"></a>
<img src="docs/assets/platform.svg" alt="Linux · D200 / D200X">
<img src="docs/assets/runtime.svg" alt="Python 3.10+">
<a href="LICENSE"><img src="docs/assets/license.svg" alt="MIT"></a>
</p>

<p align="center"><strong>Controle o Spotify sem sair do que está fazendo.</strong><br>Onze ações para o Taurilanzi. Veja a faixa na Wide Key, ajuste o volume pelo encoder e deixe uma playlist a uma tecla de distância.</p>

<p align="center"><strong><a href="https://github.com/pedrinhofps/great-spotify/releases/download/v1.0.1/Great-Spotify-1.0.1.zip">↓ Baixar Great Spotify 1.0.1 para Linux</a></strong>　·　<a href="https://github.com/pedrinhofps/great-spotify/releases/latest">Última versão e SHA-256</a></p>

[Instalação](docs/INSTALACAO.md) · [Funcionalidades](#funcionalidades) · [Galeria](#galeria) · [Wide Key](#wide-key) · [Configuração](#configuração) · [Spotify Web API](docs/SPOTIFY.md) · [FAQ](#faq) · [Reportar problema](https://github.com/pedrinhofps/great-spotify/issues/new)

## Funcionalidades

**Comece sem conectar uma conta ao plugin.** Abra o Spotify no computador e adicione Reproduzir / pausar. Oito ações controlam o cliente local via MPRIS, a interface de mídia do Linux. A Wide Key também pode acompanhar outros players.

**Conecte a Web API se precisar de Curtir música ou Playlists.** Confira os [requisitos de acesso e privacidade](docs/SPOTIFY.md) antes de instalar. O áudio continua no player.

### Ícones das ações

Cada ação tem um símbolo próprio no catálogo do Taurilanzi. Os ícones ajudam a identificar a ação antes de atribuí-la a uma tecla ou ao encoder. A aparência dos LCDs continua personalizável.

<p align="center">
<img src="plugin/io.github.pedrinhofps.greatspotify.sdPlugin/catalog/playpause.svg" width="48" alt="Reproduzir / pausar" title="Reproduzir / pausar">
<img src="plugin/io.github.pedrinhofps.greatspotify.sdPlugin/catalog/next.svg" width="48" alt="Próxima faixa" title="Próxima faixa">
<img src="plugin/io.github.pedrinhofps.greatspotify.sdPlugin/catalog/previous.svg" width="48" alt="Faixa anterior" title="Faixa anterior">
<img src="plugin/io.github.pedrinhofps.greatspotify.sdPlugin/catalog/volumeup.svg" width="48" alt="Aumentar volume" title="Aumentar volume">
<img src="plugin/io.github.pedrinhofps.greatspotify.sdPlugin/catalog/volumedown.svg" width="48" alt="Diminuir volume" title="Diminuir volume">
<img src="plugin/io.github.pedrinhofps.greatspotify.sdPlugin/catalog/mute.svg" width="48" alt="Silenciar" title="Silenciar">
<img src="plugin/io.github.pedrinhofps.greatspotify.sdPlugin/catalog/shuffle.svg" width="48" alt="Aleatório" title="Aleatório">
<img src="plugin/io.github.pedrinhofps.greatspotify.sdPlugin/catalog/repeat.svg" width="48" alt="Repetição" title="Repetição">
<img src="plugin/io.github.pedrinhofps.greatspotify.sdPlugin/catalog/like.svg" width="48" alt="Curtir música" title="Curtir música">
<img src="plugin/io.github.pedrinhofps.greatspotify.sdPlugin/catalog/playlist.svg" width="48" alt="Playlists" title="Playlists">
<img src="plugin/io.github.pedrinhofps.greatspotify.sdPlugin/catalog/widekey.svg" width="48" alt="Mídia na Wide Key" title="Mídia na Wide Key">
</p>

[As 11 ações no gerenciador](docs/assets/catalog-manager.png) · [Escolher o tipo de tecla](docs/assets/catalog-chooser.png) · [Fim da lista com a Wide Key](docs/assets/catalog-list.png)

## Galeria

*Quadros do renderizador do plugin com músicas fictícias e arte própria. As imagens mostram a saída do software. A interface está em português brasileiro.*

### 01–03　Reprodução

![Anterior, pausa durante a reprodução, retomar em pausa e próxima faixa](docs/assets/transport.png)

A capa acompanha a música. Em **Faixa anterior**, escolha voltar, reiniciar ou decidir pelo tempo já tocado.

### 04–06　Volume e silêncio

![Aumentar em três pontos, diminuir em oito, som ativo e silenciado](docs/assets/levels.png)

Defina passos e limites independentes para cada sentido do encoder. Mostre a barra sempre ou durante o ajuste. Silenciar pode restaurar o nível anterior ou um valor fixo.

### 07–08　Aleatório e repetição

![Aleatório desligado e ligado, repetição desligada, de tudo e de uma faixa](docs/assets/modes.png)

Veja o modo confirmado pelo player. Se você só usa duas opções de repetição, escolha uma sequência que pule a terceira.

### 09–10　Biblioteca e playlists

![Adicionar ou remover dos favoritos, playlist com capa e contagem de faixas](docs/assets/library.png)

Com autorização, alterne o estado da música salva. Escolha uma playlist pela lista ou pelo link e confira o dispositivo de reprodução. Cada pressão solicita a primeira faixa. O resultado depende do acesso da conta e do Spotify Connect.

## Wide Key

**11　Mídia na Wide Key** reúne capa, título, artista, barra de progresso e tempos em 452 × 196 pixels. Escolha um player fixo, defina prioridades como `spotify, firefox` ou acompanhe quem está tocando. Essa escolha afeta apenas o painel.

<img src="docs/assets/classic.png" width="49%" alt="Clássico com capa à esquerda"> <img src="docs/assets/reverse.png" width="49%" alt="Capa à direita e fonte serifada">
<img src="docs/assets/center.png" width="49%" alt="Texto centralizado"> <img src="docs/assets/compact.png" width="49%" alt="Volume, modos e tempo restante">

## Configuração

Abra **Configurar** na tecla. O Property Inspector salva as alterações válidas por atribuição. Experimente Capa dinâmica, Cor sólida, Gradiente ou Imagem personalizada em Reproduzir / pausar.

<img src="docs/assets/play-pause-basico.png" width="49%" alt="Básico · prévia com capa dinâmica"> <img src="docs/assets/play-pause-avancado.png" width="49%" alt="Avançado · prévia em pausa">

<details>
<summary>Ver ajustes de volume, player, layout, fontes e cores</summary>

<img src="docs/assets/volume.png" width="49%" alt="Passo e limite de volume"> <img src="docs/assets/wide.png" width="49%" alt="Prioridade MPRIS">
<img src="docs/assets/type.png" width="49%" alt="Layout da Wide Key"> <img src="docs/assets/typography.png" width="49%" alt="Fonte, tamanho e seletores de cor">

</details>

*Capturas do editor real em um D200X virtual.* Use **Personalização compartilhada** para copiar e colar ajustes, transferir JSON com prévia ou reutilizar imagens da biblioteca. Aplique efeitos de capa somente em arte que permita essas alterações.

## Instalação e compatibilidade

1. Confira as [dependências e o guia de instalação](docs/INSTALACAO.md). Baixe o ZIP do plugin em [Releases](https://github.com/pedrinhofps/great-spotify/releases/latest).
2. No [Taurilanzi](https://github.com/pedrinhofps/taurilanzi), abra **Instalar plugin → Instalar manualmente → Instalar de um arquivo…** e escolha o ZIP intacto.
3. Escolha uma tecla, abra o catálogo e selecione **Great Spotify → Reproduzir / pausar**.

| Ambiente | Cobertura |
|---|---|
| Linux · CachyOS | Python 3.10+, D-Bus, GTK 3 e bibliotecas do sistema. Testes locais em Python e JavaScript. |
| D200X | Taurilanzi real e dispositivo virtual. Sem validação física desta versão. |
| D200 | Play/Pause e Wide Key em dispositivo virtual com nome padrão. Sem teste físico desta versão. |

## FAQ

**Não responde?** Confira se o cliente local está aberto na mesma sessão e publica MPRIS. O navegador pode aparecer na Wide Key sem aceitar os comandos destinados ao Spotify.

**A prévia aparece, mas a tecla fica sem imagem?** O LCD quadrado depende do nome exato `Ulanzi D200` ou `Ulanzi D200X`. Sufixos, nomes personalizados e a primeira posição da grade podem impedir a imagem. Experimente outra posição. A Wide Key usa a posição horizontal.

**Sem capa ou com texto duplicado?** Verifique se o player fornece arte. Para remover o título extra do host, desative **Mostrar texto** na tecla. O encoder físico não recebe imagens.

**Preciso reconectar?** Veja [autorização, cofre e erros da API](docs/SPOTIFY.md). Para trocar de versão, siga a [atualização e recuperação](docs/INSTALACAO.md).

## Desenvolvimento

Com as dependências do guia, Node.js e AT-SPI, execute na raiz. Os testes usam dados fictícios e D-Bus privado.

```sh
bash scripts/test.sh
python3 scripts/package.py
```

[Histórico](CHANGELOG.md) · [Reportar problema](https://github.com/pedrinhofps/great-spotify/issues/new) — inclua modelo, versões e passos para reproduzir. Remova credenciais, identificadores, caminhos e dados pessoais.

## Licença e créditos

[MIT](LICENSE) · Obrigado aos colaboradores do **MPRIS Now Playing** pelo transporte, pelo suporte MPRIS e pela base do painel. [Atribuições completas](plugin/io.github.pedrinhofps.greatspotify.sdPlugin/THIRD_PARTY_NOTICES.md) · [MPRIS](https://specifications.freedesktop.org/mpris/latest/) · [Taurilanzi](https://github.com/pedrinhofps/taurilanzi)

Projeto independente de pedrinhofps, sem afiliação com Spotify, Ulanzi ou Taurilanzi e sem aprovação oficial dessas organizações.
