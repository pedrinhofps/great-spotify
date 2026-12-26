[← Great Spotify](../README.md) · [English](UPDATE.md)

# Atualizar e recuperar a instalação

Antes da troca, faça uma cópia do perfil e guarde o ZIP anterior com seu checksum. Exporte em JSON os ajustes que quiser conferir. O JSON de uma tecla cobre apenas parte do perfil. Mantenha a mesma conta de usuário do sistema e **não desconecte o Spotify para atualizar**.

Confirme a origem, o sistema operacional, o SHA-256 e a versão do novo ZIP. O importador espera uma versão diferente. Feche o Property Inspector e aguarde o fim da importação sem interromper o host.

## Windows · de uma Preview para a 1.0.1

1. No gerenciador do Taurilanzi, abra **Great Spotify → Remove → Remove the plugin?**. Remova apenas esse plugin. **Restart** volta a iniciá-lo.
2. Espere a entrada desaparecer. No Gerenciador de Tarefas, confira se `GreatSpotify.exe` terminou.
3. [Importe o ZIP Windows 1.0.1](INSTALACAO-WINDOWS.md) inteiro. Aguarde **Running**. Confira uma tecla já atribuída, os movimentos do dial e **Conta Spotify**.

O Taurilanzi Windows 2026.1223.2019 tenta apagar arquivos instalados antes de encerrar o processo antigo. O Windows impede a remoção do executável ou das DLLs em uso. O erro 5 pode ocorrer depois da exclusão de outros arquivos. Por isso, a última remoção manual da Preview é importante.

## Windows · da candidata 1.1.0 para a 1.0.1 e próximas atualizações

**Se o pacote instalado já usa `launch.py`, importe a 1.0.1 por cima.** A numeração foi alinhada à do Linux. O [importador](https://github.com/fstechlabs/taurilanzi/blob/9cb107381f91101a743a1bc6e12c9a5fdd5440af/src-tauri/src/plugins/install.rs) aceita a troca e o [serviço do Taurilanzi 2026.1223.2019](https://github.com/fstechlabs/taurilanzi/blob/9cb107381f91101a743a1bc6e12c9a5fdd5440af/src-tauri/src/plugins/service.rs) compara pasta e versão por igualdade. Uma versão menor também aciona a recarga. Reimportar a mesma versão na mesma pasta pode deixar o plugin parado. Se já usa a 1.0.1, não é preciso reinstalar. Se a versão instalada for uma Preview ou se houver dúvida sobre o formato, siga a remoção acima.

O host inicia o plugin pelo Python integrado. O executável e as DLLs rodam em uma cópia local identificada pelo conteúdo, fora da pasta substituída pelo importador. O iniciador verifica a cópia, prepara uma nova quando necessário e tenta remover versões antigas. Os dados de conta ficam separados.

Para trocar entre pacotes com esse formato, abra **Plugins → Install plugin → Install by hand → Install from a file…** e selecione o novo ZIP. Confirme a substituição, aguarde a nova versão em **Running** e confira as atribuições. A troca dos arquivos pelo host pode ficar incompleta se for interrompida.

**Evidência de laboratório.** No Taurilanzi Windows 2026.1223.2019 com D200X e D200 virtuais, a importação direta sobre a Preview 5 reproduziu o erro 5. Após a migração, o gerenciador trocou a 1.1.0 por outra versão de teste e voltou à 1.1.0 sem remoção. As 16 atribuições, seus ajustes e um arquivo DPAPI com dados fictícios foram preservados. O ensaio não usou autorização pessoal do Spotify. Outras versões do host podem se comportar de forma diferente.

Reserve espaço para o pacote instalado e até duas cópias locais do runtime durante a substituição.

### Erro 5 ou importação interrompida

1. Pare de tentar importar por cima. Saia completamente do Taurilanzi, inclusive da bandeja, e aguarde o término do plugin.
2. Reabra o Taurilanzi. Se o item ainda estiver listado e incompleto, remova somente Great Spotify pelo gerenciador. Aguarde o encerramento. Se ele sumiu, siga para a instalação limpa.
3. Importe o ZIP conferido. Se o problema persistir, preserve o perfil, os dados do aplicativo e a mensagem do erro. Mantenha a conta conectada. Evite apagar pastas ou alterar permissões.
4. Para voltar a uma Preview, remova a versão atual pelo gerenciador e importe o ZIP Windows anterior. Dados mais novos podem ser ignorados.

## Linux

Com o ZIP da nova versão, siga o [mesmo menu de instalação](INSTALACAO.md) e confirme a substituição. Preserve o Secret Service acessível. Aguarde a versão aparecer antes de reabrir o catálogo. Para voltar, use o ZIP Linux anterior de versão diferente. Se a troca for recusada, preserve a instalação e anote a mensagem.

## Depois de atualizar

- Confira a versão no gerenciador e o comportamento de uma atribuição existente.
- Abra o inspector, confirme os ajustes de imagem e, na D200X, os movimentos configurados.
- Confira **Conta Spotify**. Se o ID de dispositivo mudou, confirme o computador correto novamente. Atualize a autorização apenas se o inspector indicar falta de permissões. Veja o [guia da conta](SPOTIFY.md).
- Em caso de divergência, guarde a cópia anterior do perfil e os dois instaladores. Registre o modelo e as versões, sem dados pessoais.
