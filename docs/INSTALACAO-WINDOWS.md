# Great Spotify 1.1.0 Windows Preview 1

Para uso pessoal no Taurilanzi Windows x64. Testado na versão 2026.1223.2019 com D200X e D200 virtuais. Esta compilação de desenvolvimento não tem assinatura digital. A conta pessoal e o hardware ainda precisam de avaliação.

## Instalar

1. Guarde uma cópia do seu perfil e do instalador anterior. Se o Great Spotify já aparece em **Plugins**, siga primeiro o procedimento de atualização abaixo.
2. Em **Plugins → Install plugin → Install by hand → Install from a file…**, escolha `Great-Spotify-1.1.0-preview.1-Windows-x64.zip` diretamente. Confira a origem e confirme a importação. Não extraia o arquivo. O pacote inclui o executável e o runtime.
3. Aguarde **Great Spotify → Running**. Abra o Spotify no PC. Para começar, use **Reproduzir / pausar** em uma tecla quadrada diferente da primeira, pois a posição (0,0) fica sem imagem dinâmica por segurança. Escolha **Mídia na Wide Key** para a faixa horizontal.

SHA-256 do ZIP de 42.825.922 bytes

`89eb33a6055f3cbc9a51f58e13fa0466fb2d0577838bb9967921445a264491c9`

## Configurar o D200X

Selecione um dial. Em **Press → Add action → Great Spotify**, escolha **Silenciar**. No inspector, clique em **Completar volume e mudo**. O atalho só preenche movimentos livres. Deixe os giros nativos vazios para evitar ações simultâneas.

| Movimento | Exemplo de ajuste |
| --- | --- |
| Girar à esquerda | Diminuir volume, 2 pontos por passo, mínimo 10% |
| Girar à direita | Aumentar volume, 5 pontos por passo, máximo 80% |
| Apertar | Silenciar/Restaurar, usar o volume anterior |
| Soltar | Nenhuma ação |

Abra cada linha para mudar o comando ou os limites. O passo inicial é de 10 pontos. Os ajustes são salvos automaticamente. Para conferir, feche e reabra a ação. O editor do host reúne pressão e soltura em um único teste. Se atribuir as duas, espere dois comandos. O D200 não tem dials.

Qualquer uma das dez ações quadradas abre o editor de movimentos quando atribuída ao dial. Confira as quatro linhas antes de usar. O nome escolhido em Press identifica a entrada no catálogo. As linhas determinam os comandos. O host admite apenas um plugin por dial. Mapas da ação experimental **Encoder do Spotify** continuam editáveis nas atribuições antigas.

## Conectar o Spotify

1. No [Dashboard do Spotify](https://developer.spotify.com/dashboard), crie ou abra seu aplicativo com Web API. Salve a URI exata `http://127.0.0.1:8765/callback`. Copie apenas o **Client ID**.
2. Abra **Conta Spotify** no inspector de uma tecla de volume. Cole o Client ID e clique em **Conectar conta Spotify**. Autorize no navegador e volte ao inspector. A conexão é compartilhada. O plugin usa [PKCE S256](https://developer.spotify.com/documentation/web-api/tutorials/code-pkce-flow) e protege os tokens persistentes com DPAPI do usuário Windows.
3. Reproduza uma música comum na mesma conta no aplicativo Spotify deste PC. Confira o nome em **Conta Spotify** e clique em **Confirmar este computador** somente se o destino coincidir. Se ainda não aparecer, confira o dispositivo ativo, aguarde a atualização e reabra a seção. Uma mudança de ID pode exigir nova confirmação.
4. Se quiser usar Curtir, marque **Permitir curtir e descurtir músicas nesta conta**. Curtir por giro requer ainda consentimento na linha do movimento. Para Playlists, escolha uma lista da conta ou cole um link ou URI. O início pede o primeiro item e exige uma faixa local verificável.

**Sem login adicional** funcionam Play/Pause, Próxima, Anterior, Aleatório e Repetição conforme as capacidades GSMTC do player. A Wide Key pode seguir a reprodução ou um player escolhido. Capas, miniaturas, tempos e estados dependem da fonte. Selecionar outro player na Wide mantém os controles do Spotify separados.

**Volume interno** é o padrão e [requer Premium](https://developer.spotify.com/personal/documentation/web-api/reference/set-volume-for-users-playback), internet e vínculo válido. A reprodução de playlists também exige Premium. O indicador de curtida depende de acesso à biblioteca e faixa identificada. Em caso de indisponibilidade, confira o aviso no inspector. Para usar o mixer individual sem OAuth, escolha o método de mixer em cada tecla ou movimento desejado, inclusive em Silenciar. O plugin não muda de método por conta própria nem ajusta o volume geral.

**Desconectar conta** limpa a autorização local. Para revogar no serviço, remova o acesso em [Aplicativos da conta Spotify](https://www.spotify.com/account/apps/). Se a autorização expirar, conecte de novo. Se a porta 8765 estiver ocupada, libere-a antes de tentar. Em caso de limite de solicitações, aguarde e evite repetir comandos.

## Atualizar ou recuperar

1. Feche o inspector. No gerenciador do Taurilanzi, abra apenas **Great Spotify → Remove → Remove the plugin?**. O gerenciador desta versão não oferece Parar. **Restart** relança o processo.
2. Aguarde a remoção da entrada e verifique se `GreatSpotify.exe` terminou no Gerenciador de Tarefas. Importe o novo ZIP pelo caminho acima. Atribuições e configurações do perfil foram preservadas no ensaio. Confira os ajustes antes de usar.
3. **Não importe por cima do executável em uso.** O host pode apagar arquivos antes de encontrar o bloqueio do Windows. Se ocorrer erro 5, não tente sobrepor outra vez. Saia completamente do Taurilanzi, inclusive da bandeja. Aguarde o encerramento do processo, reabra o host, remova a entrada restante pelo gerenciador e importe o ZIP íntegro. Se a entrada sumiu, faça a instalação limpa. Se persistir, preserve os arquivos e registre o erro. Evite apagar perfis ou `%LOCALAPPDATA%\Great Spotify`.
4. Para voltar, remova a Preview pelo mesmo procedimento e importe o ZIP Windows anterior compatível, se tiver um. Não use o pacote Linux no Windows.

## Primeiro teste físico

- [ ] Confira capa, símbolo e pausa em uma tecla fora da origem.
- [ ] Confira a Wide Key no Spotify e em um navegador que forneça miniatura.
- [ ] Comece com volume baixo. Teste um passo de cada lado, rajada curta, mudo e restauração. Observe o controle interno do Spotify e o volume geral do Windows.
- [ ] Confira a persistência ao reabrir o Taurilanzi. Teste Curtir e Playlists somente quando quiser alterar a biblioteca e a reprodução.
