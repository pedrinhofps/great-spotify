# Great Spotify 1.1.0 Windows Preview 5

Para uso pessoal no Taurilanzi Windows x64. A atualização mantém a conta no mesmo cofre do Windows. **Não desconecte a conta para atualizar.** Mantenha o Client ID e a URI do Dashboard. O retorno do login continua usando uma porta livre.

**O volume continua experimental.** O plugin usa apenas a barra do Spotify Desktop por acessibilidade. Dispensa login, mixer e Web API para volume. Com o cliente minimizado a barra pode desaparecer. Use apenas com a saída neste computador. A barra pode controlar outro dispositivo pelo Connect e o plugin não consegue distinguir esse caso.

## Conferir Curtir e Descurtir após instalar

1. No Spotify Desktop, selecione **este computador** como saída. Abra **Curtir música → Conta Spotify** e confira o vínculo e a permissão de escrita na biblioteca. Se já estiverem confirmados, mantenha-os.
2. Escolha uma faixa de um álbum ou da pesquisa, fora das suas playlists. Habilite o indicador de curtida da Wide Key. Compare a tecla e a Wide com a biblioteca. A Preview 5 também confere a faixa em pausa quando o Windows informa cerca de cinco segundos a menos de duração.
3. Se quiser salvar a música, pressione Curtir uma vez e aguarde a atualização no Spotify, na tecla e na Wide. Uma pressão durante a identificação pode aguardar até três segundos. Para desfazer, espere a confirmação antes de pressionar novamente.
4. Se falhar, confira a biblioteca antes de tentar de novo. Em **Conta Spotify**, consulte a identificação da faixa, a permissão de escrita, o estado da biblioteca e o último envio. A mensagem do computador explica divergências da reprodução. Anote apenas a origem e a mensagem de bloqueio ou HTTP. Não compartilhe capturas do painel, nomes, IDs, tokens ou URLs.

Pacote de desenvolvimento sem assinatura digital. Com uma conta real e toques simulados, o runtime corrigido salvou e removeu uma faixa pausada de álbum. A releitura confirmou a restauração. Os módulos do ZIP passaram por integração simulada. A validação física no D200X continua pendente. As orientações de importação vêm dos ensaios da Preview 1 no Taurilanzi 2026.1223.2019.

## Instalar

1. Guarde uma cópia do seu perfil e do instalador anterior. Se o Great Spotify já aparece em **Plugins**, siga primeiro o procedimento de atualização abaixo.
2. Em **Plugins → Install plugin → Install by hand → Install from a file…**, escolha `Great-Spotify-1.1.0-preview.5-Windows-x64.zip` diretamente. Confira a origem e confirme a importação. Não extraia o arquivo. O pacote inclui o executável e o runtime.
3. Aguarde **Great Spotify → Running**. Abra o Spotify no PC. Para começar, use **Reproduzir / pausar** em uma tecla quadrada diferente da primeira, pois a posição (0,0) fica sem imagem dinâmica por segurança. Escolha **Mídia na Wide Key** para a faixa horizontal.

SHA-256 do ZIP de 42.809.548 bytes

`3adc9fa7eaa0f999ae889e46aa12e9e0619a9b85cad285a4b2e330b49f295f52`

## Configurar o D200X

Selecione um dial. Em **Press → Add action → Great Spotify**, escolha uma ação quadrada. Abra **Girar à esquerda**, **Girar à direita**, **Apertar** ou **Soltar** e escolha um comando por movimento. Por exemplo, use Faixa anterior, Próxima faixa, Reproduzir/Pausar e Nenhuma ação, nessa ordem. Deixe os giros nativos vazios para evitar comandos simultâneos. O editor do host reúne pressão e soltura em um único teste. O D200 não tem dials.

O seletor de método de volume foi removido. Perfis antigos conservam passos, limites, restauração, aparência e atribuições. A chave de método é ignorada e descartada ao salvar. O botão **Completar volume e mudo** só preenche movimentos livres. O controle depende da disponibilidade da barra. Os números no editor são configurações ou exemplos visuais.

Qualquer uma das dez ações quadradas abre o editor de movimentos quando atribuída ao dial. Confira as quatro linhas antes de usar. O nome escolhido em Press identifica a entrada no catálogo. As linhas determinam os comandos. O host admite apenas um plugin por dial. Mapas da ação experimental **Encoder do Spotify** continuam editáveis nas atribuições antigas.

## Conferir a conta e o computador

Se a conta já aparece conectada, siga diretamente para o passo 3. Use **Atualizar autorização** apenas se faltarem permissões. A confirmação do computador e a permissão de escrita na biblioteca são independentes do login.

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
2. Aguarde a remoção da entrada e verifique se `GreatSpotify.exe` terminou no Gerenciador de Tarefas. Importe o novo ZIP pelo caminho acima. Atribuições e configurações foram preservadas no ensaio da Preview 1. A troca para a Preview 5 não foi ensaiada no host real. Confira os ajustes antes de usar.
3. **Não importe por cima do executável em uso.** O host pode apagar arquivos antes de encontrar o bloqueio do Windows. Se ocorrer erro 5, não tente sobrepor outra vez. Saia completamente do Taurilanzi, inclusive da bandeja. Aguarde o encerramento do processo, reabra o host, remova a entrada restante pelo gerenciador e importe o ZIP íntegro. Se a entrada sumiu, faça a instalação limpa. Se persistir, preserve os arquivos e registre o erro. Evite apagar perfis ou `%LOCALAPPDATA%\Great Spotify`.
4. Para voltar, remova a Preview pelo mesmo procedimento e importe o ZIP Windows anterior compatível, se tiver um. Não use o pacote Linux no Windows.

## Primeiro teste físico

- [ ] Confira capa, símbolo e pausa em uma tecla fora da origem.
- [ ] Confira a Wide Key no Spotify e em um navegador que forneça miniatura.
- [ ] Confira os movimentos do dial e o estado da barra no inspector. Verifique se seus passos e limites foram preservados.
- [ ] Confira a persistência ao reabrir o Taurilanzi. Teste Curtir e Playlists somente quando quiser alterar a biblioteca e a reprodução.
