[← Great Spotify](../README.md)　·　[English](SPOTIFY.en.md)

# Spotify Web API · conexão opcional

**Sem login no plugin** você pode reproduzir ou pausar, avançar, voltar, aumentar e diminuir o volume, silenciar, alternar o aleatório e mudar a repetição. A Wide Key lê a sessão escolhida por GSMTC no Windows ou MPRIS no Linux. No Windows, o volume experimental requer a barra local do Spotify Desktop. Confirme que a saída é este computador antes de ajustar o volume. O cliente continua responsável pela reprodução e pelas restrições da conta.

**Com autorização** você pode consultar e alterar o estado de uma música salva, mostrar esse estado no painel do Spotify e selecionar e iniciar playlists acessíveis. O plugin não transmite áudio.

## Acesso e limites

O roteiro de cadastro é para uso pessoal e não comercial. No [nível Personal](https://developer.spotify.com/personal/documentation/web-api/concepts/access-tiers), o proprietário precisa de Premium e pode adicionar até cinco outras pessoas em **User Management**. Há cotas por conta e limites de frequência. O [controle de reprodução](https://developer.spotify.com/personal/documentation/web-api/reference/start-a-users-playback) requer Premium e um dispositivo elegível. Aplicativos oferecidos a um público amplo têm requisitos próprios de verificação e aprovação. Um Client ID pessoal não concede essa aprovação.

## Cadastro e autorização

1. Acesse o [Dashboard](https://developer.spotify.com/dashboard) na conta desejada. Escolha **Create app**. Informe nome próprio sem marcas, descrição e finalidade. Se o formulário pedir o produto, selecione **Web API**.
2. Adicione exatamente `http://127.0.0.1:8765/callback` em **Redirect URIs**. Salve depois de ler as condições. Use o endereço numérico, sem barra final. [Regras de retorno](https://developer.spotify.com/personal/documentation/web-api/concepts/redirect_uri)
3. Na [visão geral do aplicativo](https://developer.spotify.com/personal/documentation/web-api/concepts/apps), copie apenas o **Client ID**. No Taurilanzi, configure **Curtir música** ou **Playlists**, abra **Conta Spotify** e cole no campo **Client ID**. O fluxo OAuth PKCE dispensa Client Secret.
4. Clique em **Conectar conta Spotify**. No navegador do mesmo computador, confirme a conta e confira os seis escopos abaixo. Autorize e volte ao editor em até três minutos. Nunca compartilhe o endereço de retorno com seus parâmetros.
5. No Windows, reproduza uma música comum no Spotify Desktop deste computador, na mesma conta. Confira o dispositivo ativo do Spotify Connect em **Conta Spotify** e clique em **Confirmar este computador** apenas se coincidir. O plugin confere a faixa local e o dispositivo antes de alterar a biblioteca ou iniciar playlists. Uma mudança de ID pode exigir nova confirmação.
6. Marque **Permitir curtir e descurtir músicas nesta conta** para alterar a biblioteca. No Windows, Curtir por giro exige também consentimento na configuração do movimento. Em **Minhas playlists**, escolha um item ou use um link ou uma URI de playlist. Confira **Reprodução**. No Linux, selecione o dispositivo manualmente se o destino for ambíguo.
7. Depois de reabrir o plugin, confira se a conta continua conectada. Se a sessão for temporária, desbloqueie o cofre e reconecte. O plugin tenta recuperar a sessão salva na inicialização.

**Por que a porta mudou?** Mantenha `http://127.0.0.1:8765/callback` no Dashboard nos dois sistemas. O Windows solicita uma porta livre a cada tentativa pelo [PKCE em loopback](https://developer.spotify.com/personal/documentation/web-api/concepts/redirect_uri). O Linux usa a porta cadastrada. Mantenha o IP numérico e o caminho exatos.

## Permissões solicitadas em conjunto

- `user-library-read` + `user-library-modify` — consultar, salvar e remover músicas.
- `playlist-read-private` + `playlist-read-collaborative` — listar playlists privadas e colaborativas acessíveis.
- `user-read-playback-state` + `user-modify-playback-state` — consultar dispositivos e estado, iniciar ou ajustar a reprodução.

[Escopos oficiais](https://developer.spotify.com/personal/documentation/web-api/concepts/scopes) · Uma permissão não garante que o catálogo, as faixas ou as contagens estejam disponíveis para uma playlist de terceiros.

## Privacidade e desconexão

O plugin lê estado e metadados locais pela sessão de mídia do Windows ou pelo D-Bus do Linux e pode buscar capas nos endereços fornecidos pelo player. A conexão opcional envia solicitações diretamente ao Spotify para autorizar, identificar a conta, ler a biblioteca, escolher dispositivos e executar os comandos solicitados. O plugin não inclui telemetria nem recebe sua senha. O navegador gerencia os cookies do Spotify. Consulte a [política do Spotify](https://www.spotify.com/legal/privacy-policy/).

O Client ID, as preferências e os marcadores de consentimento ficam no computador. O Windows protege tokens persistentes com DPAPI do usuário. O Linux usa o Secret Service, inclusive KWallet compatível. Uma sessão temporária mantém tokens na memória. O plugin pode guardar a última faixa e posição de até 32 contextos vinculados à conta. O prazo de uso é de sete dias e a desconexão solicita a limpeza. Configurações e exportações podem identificar conteúdo escolhido. Revise-as antes de compartilhar.

Para retirar o consentimento de Curtir, desmarque a opção. Para encerrar a sessão, use **Conta Spotify → Desconectar conta**. Se a exclusão falhar, desbloqueie o cofre e confirme a limpeza. Revogue também o acesso em [Aplicativos da conta](https://www.spotify.com/account/apps/). Revise referências salvas em teclas e cópias exportadas separadamente.

## Problemas comuns

- **Retorno inválido ou porta ocupada** — compare a URI completa, aguarde a tentativa anterior expirar e tente novamente no mesmo computador.
- **401 / 403** — confira sessão, escopos, Premium, lista de usuários e acesso ao conteúdo. Reconecte se a autorização expirou.
- **429 ou cota esgotada** — aguarde o prazo indicado pelo serviço. Evite pressionar repetidamente.
- **Sem dispositivo** — abra o cliente, confira o Spotify Connect e escolha um destino disponível e sem restrições.
- **10048 ou 10013 no Windows** — a porta estava em uso ou o acesso foi negado. Cancele a tentativa, inicie outra e use apenas a nova aba do navegador. Mantenha a URI cadastrada e o firewall como estão.
- **Curtir bloqueado no Windows** — confira consentimento, computador ativo e faixa. Aguarde a sincronização entre reprodução local e conectada. Registre apenas a mensagem do inspector se persistir.
