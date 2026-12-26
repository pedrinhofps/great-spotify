[← Great Spotify](../README.md)　·　[English](INSTALL.md)

# Instalar no Linux

**A versão pública Linux continua na 1.0.1.** O ZIP 1.1.0 é uma candidata que aguarda validação em sessão Linux nativa. Confira as [notas de versão](RELEASE-1.1.0.md) e a [atualização segura](ATUALIZAR.md).

## Antes de começar

Use o [Taurilanzi com suporte à Ulanzi](https://github.com/pedrinhofps/taurilanzi) e o cliente do Spotify na mesma sessão gráfica com D-Bus. O plugin usa Python 3.10 ou mais recente do sistema. Leia [acesso e privacidade](SPOTIFY.md) antes de instalar.

No CachyOS e no Arch Linux, o comando abaixo consulta os pacotes locais. Se faltar algum, procure o nome indicado no gerenciador de pacotes da distribuição.

```sh
pacman -Q python python-gobject python-cairo glib2 cairo pango gtk3 gdk-pixbuf2 librsvg libsoup3 libjpeg-turbo dbus
```

GTK 3 fornece GDK. Pango inclui PangoCairo. JPEG usa `djpeg` e WebP requer um decodificador GdkPixbuf compatível. Para guardar a autorização, use `libsecret` com o Secret Service desbloqueado, como o KWallet com essa interface ativa. Node.js só é usado em testes.

## 1 · Baixe e confira

Em [Releases](https://github.com/pedrinhofps/great-spotify/releases/tag/v1.0.1), abra **Assets**. Para a versão 1.0.1, salve **Great-Spotify-1.0.1.zip** e **Great-Spotify-1.0.1.zip.sha256** juntos. Os arquivos automáticos **Source code** são para desenvolvimento. Na pasta de downloads, execute

```sh
sha256sum -c Great-Spotify-1.0.1.zip.sha256
unzip -tq Great-Spotify-1.0.1.zip
```

Prossiga apenas se o hash conferir e o ZIP estiver íntegro. O checksum é opcional para o importador.

Para avaliar a candidata, substitua o nome do ZIP nos dois comandos por `Great-Spotify-1.1.0-Linux.zip` e use o checksum correspondente. Nesse caso, confira a versão 1.1.0 no gerenciador.

## 2 · Importe um único arquivo

1. Abra **Taurilanzi** pelo menu de aplicativos do Linux. Selecione a D200 ou D200X.
2. Na lateral, clique em **Instalar plugin**. No canto inferior esquerdo da loja, abra **Instalar manualmente → Instalar de um arquivo…**.
3. Confira a origem antes de confirmar **Instalar**. O plugin executa código local. Escolha o ZIP sem extrair e clique em **Abrir**. Confira **Great Spotify 1.0.1** no gerenciador.

## 3 · Configure sua primeira tecla

Abra o Spotify. Na página do dispositivo, escolha uma tecla quadrada livre, por exemplo a segunda → **Escolher o tipo de tecla → Great Spotify → Reproduzir / pausar**. Abra **Configurar**, confira a prévia e aguarde o salvamento antes de clicar em **Concluir**. Para o painel horizontal, escolha **Mídia na Wide Key**. Na D200X, configure os giros e a pressão pelo próprio host. O editor de quatro movimentos mostrado no README é específico do Windows.

## Atualizar ou voltar

Guarde o ZIP anterior e seu checksum. Exporte ajustes importantes em JSON e faça uma cópia do perfil antes da troca. O JSON do botão não cobre todo o perfil nem a autorização. Importe o novo ZIP pelo mesmo menu e confirme a substituição. Aguarde o gerenciador mostrar a nova versão antes de abrir o catálogo. Durante a importação, os ícones anteriores ainda podem aparecer. Confira uma atribuição existente.

Para voltar, importe o ZIP anterior de versão diferente. Dados mais novos podem ser ignorados. Se o host recusar a troca, preserve a instalação e registre a mensagem. Se a versão já estiver correta e a ação parada, tente **Reiniciar** somente no item Great Spotify. Evite apagar o plugin ou editar o manifesto.

Para conferir as bibliotecas a partir do código-fonte, execute `plugin/io.github.pedrinhofps.greatspotify.sdPlugin/run-plugin --diagnostico`. O diagnóstico não inicia a reprodução.

## Solução de problemas

- **Sem resposta** — confirme que o Spotify está na mesma sessão gráfica e publica MPRIS. O volume depende de o player permitir alterar o nível interno.
- **Sem imagem** — mantenha o nome padrão `Ulanzi D200` ou `Ulanzi D200X` e evite a primeira posição. O navegador pode aparecer na Wide Key de forma independente.
- **Conexão perdida** — desbloqueie o Secret Service e confira [autorização e privacidade](SPOTIFY.md).
