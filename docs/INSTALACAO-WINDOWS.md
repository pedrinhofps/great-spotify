# Great Spotify 1.1.0 Windows Preview 2

Para uso pessoal no Taurilanzi Windows x64. O login passa a usar uma porta livre. Se já tem um aplicativo no Dashboard, mantenha o Client ID e a URI cadastrada.

**O controle local de volume é experimental.** Aumentar, Diminuir e Silenciar tentam ajustar diretamente a barra do Spotify Desktop por acessibilidade. Sem mixer, volume geral, Web API ou login do plugin. Nenhum passo foi confirmado no aplicativo real. Com o cliente minimizado a barra pode desaparecer.

## Testar no Taurilanzi

1. Deixe o Spotify Desktop aberto, com a barra visível, pausado e em volume baixo. Confirme que a saída do Spotify é **este computador**. A barra pode controlar outro dispositivo pelo Connect e o plugin não consegue distinguir esse caso. Não teste com reprodução remota.
2. Coloque **Diminuir volume** em uma tecla fora da origem, com passo 10 e mínimo 0. Se estiver em 20%, pressione uma vez e observe se a barra vai para 10%. Espere dois segundos. Se funcionar, confira também os passos 5 e 1 separadamente. Volte ao volume inicial pela barra após cada tentativa.
3. Para o encoder, em **Press** escolha **Silenciar** e use **Completar volume e mudo**. Confira os dois sentidos e a pressão antes de girar. O mudo solicita zero. A restauração usa o último valor positivo observado antes do zero ou o valor fixo configurado.
4. O inspector mostra o nível relido ou o aviso de falha. Se a barra não se mover, não insista em giros. Confira o nível manualmente antes de retomar a reprodução. Não há restauração automática ao sair.

Pacote de desenvolvimento sem assinatura digital. O executável foi testado em ambiente isolado com host simulado. As orientações de importação vêm dos ensaios da Preview 1 no Taurilanzi 2026.1223.2019. O D200X físico e o login com conta real ainda não foram validados nesta versão.

## Instalar

1. Guarde uma cópia do seu perfil e do instalador anterior. Se o Great Spotify já aparece em **Plugins**, siga primeiro o procedimento de atualização abaixo.
2. Em **Plugins → Install plugin → Install by hand → Install from a file…**, escolha `Great-Spotify-1.1.0-preview.2-Windows-x64.zip` diretamente. Confira a origem e confirme a importação. Não extraia o arquivo. O pacote inclui o executável e o runtime.
3. Aguarde **Great Spotify → Running**. Abra o Spotify no PC. Para começar, use **Reproduzir / pausar** em uma tecla quadrada diferente da primeira, pois a posição (0,0) fica sem imagem dinâmica por segurança. Escolha **Mídia na Wide Key** para a faixa horizontal.

SHA-256 do ZIP de 42.801.674 bytes

`de16922c98d46d6122012c7c6c5a392ca7bcbd20de37e0708ad036420f63d7ce`

## Configurar o D200X

Selecione um dial. Em **Press → Add action → Great Spotify**, escolha uma ação quadrada. Abra **Girar à esquerda**, **Girar à direita**, **Apertar** ou **Soltar** e escolha um comando por movimento. Por exemplo, use Faixa anterior, Próxima faixa, Reproduzir/Pausar e Nenhuma ação, nessa ordem. Deixe os giros nativos vazios para evitar comandos simultâneos. O editor do host reúne pressão e soltura em um único teste. O D200 não tem dials.

O seletor de método de volume foi removido. Perfis antigos conservam passos, limites, restauração, aparência e atribuições. A chave de método é ignorada e descartada ao salvar. O botão **Completar volume e mudo** só preenche movimentos livres. O controle depende da disponibilidade da barra. Os números no editor são configurações ou exemplos visuais.

Qualquer uma das dez ações quadradas abre o editor de movimentos quando atribuída ao dial. Confira as quatro linhas antes de usar. O nome escolhido em Press identifica a entrada no catálogo. As linhas determinam os comandos. O host admite apenas um plugin por dial. Mapas da ação experimental **Encoder do Spotify** continuam editáveis nas atribuições antigas.

## Conectar o Spotify

1. No [Dashboard do Spotify](https://developer.spotify.com/dashboard), crie ou abra seu aplicativo com Web API. Salve a URI exata `http://127.0.0.1:8765/callback`. Copie apenas o **Client ID**.
2. Abra **Conta Spotify** no inspector de **Curtir música** ou **Playlists**. Confira o Client ID ou cole-o se estiver vazio e clique em **Conectar conta Spotify**. Autorize no navegador e volte ao inspector. A conexão é compartilhada. Se a conta já estiver conectada, não é preciso autorizar novamente. O plugin usa [PKCE S256](https://developer.spotify.com/documentation/web-api/tutorials/code-pkce-flow) e protege os tokens persistentes com DPAPI do usuário Windows.
3. Reproduza uma música comum na mesma conta no aplicativo Spotify deste PC. Confira o nome em **Conta Spotify** e clique em **Confirmar este computador** somente se o destino coincidir. Se ainda não aparecer, confira o dispositivo ativo, aguarde a atualização e reabra a seção. Uma mudança de ID pode exigir nova confirmação.
4. Se quiser usar Curtir, marque **Permitir curtir e descurtir músicas nesta conta**. Curtir por giro requer ainda consentimento na linha do movimento. Para Playlists, escolha uma lista da conta ou cole um link ou URI. O início pede o primeiro item e exige uma faixa local verificável.

**Sem login adicional** funcionam Play/Pause, Próxima, Anterior, Aleatório e Repetição conforme as capacidades GSMTC do player. A Wide Key pode seguir a reprodução ou um player escolhido. Capas, miniaturas, tempos e estados dependem da fonte. Selecionar outro player na Wide mantém os controles do Spotify separados.

A reprodução de playlists pode exigir Premium. O indicador de curtida depende de acesso à biblioteca e faixa identificada. **Desconectar conta** limpa a autorização local. Para revogar no serviço, remova o acesso em [Aplicativos da conta Spotify](https://www.spotify.com/account/apps/).

### Se a conexão falhar

- O Dashboard continua com `http://127.0.0.1:8765/callback`. O Windows escolhe outra porta em cada tentativa pelo [contrato PKCE de loopback](https://developer.spotify.com/documentation/web-api/concepts/redirect_uri). Não copie a porta temporária para o Dashboard. Não é preciso fechar o processo que ocupa a 8765.
- Se o navegador não concluir a autorização, clique em **Cancelar autorização** ou aguarde três minutos. Clique novamente em **Conectar conta Spotify** e use apenas a nova aba. Não compartilhe o endereço de retorno. Um endereço aberto manualmente sem os parâmetros de autorização será recusado.
- **10048** indica endereço em uso. **10013** indica acesso negado pelo Windows. Tente conectar novamente. Se persistir, anote só a mensagem do inspector. Não altere firewall ou reservas de portas. Se o Spotify rejeitar a URI, confira o endereço numérico e o caminho sem barra final. Em caso de limite de solicitações, aguarde.

## Atualizar ou recuperar

1. Feche o inspector. No gerenciador do Taurilanzi, abra apenas **Great Spotify → Remove → Remove the plugin?**. O gerenciador desta versão não oferece Parar. **Restart** relança o processo.
2. Aguarde a remoção da entrada e verifique se `GreatSpotify.exe` terminou no Gerenciador de Tarefas. Importe o novo ZIP pelo caminho acima. Atribuições e configurações foram preservadas no ensaio da Preview 1. A troca para a Preview 2 não foi ensaiada no host real. Confira os ajustes antes de usar.
3. **Não importe por cima do executável em uso.** O host pode apagar arquivos antes de encontrar o bloqueio do Windows. Se ocorrer erro 5, não tente sobrepor outra vez. Saia completamente do Taurilanzi, inclusive da bandeja. Aguarde o encerramento do processo, reabra o host, remova a entrada restante pelo gerenciador e importe o ZIP íntegro. Se a entrada sumiu, faça a instalação limpa. Se persistir, preserve os arquivos e registre o erro. Evite apagar perfis ou `%LOCALAPPDATA%\Great Spotify`.
4. Para voltar, remova a Preview pelo mesmo procedimento e importe o ZIP Windows anterior compatível, se tiver um. Não use o pacote Linux no Windows.

## Primeiro teste físico

- [ ] Confira capa, símbolo e pausa em uma tecla fora da origem.
- [ ] Confira a Wide Key no Spotify e em um navegador que forneça miniatura.
- [ ] Confira os movimentos do dial e o estado da barra no inspector. Verifique se seus passos e limites foram preservados.
- [ ] Confira a persistência ao reabrir o Taurilanzi. Teste Curtir e Playlists somente quando quiser alterar a biblioteca e a reprodução.
