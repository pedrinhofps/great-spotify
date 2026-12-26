# Great Spotify 1.0.1 · Windows x64

[Instalação manual](INSTALACAO-WINDOWS.md) · [Atualização e recuperação](ATUALIZAR.md) · [Conta Spotify](SPOTIFY.md)

A edição Windows mantém onze ações visíveis e o UUID `.encoder` oculto. A Wide é um painel. Os dials e a origem (0,0) continuam sem imagens do plugin. O proprietário confirmou a Preview 5 em uma D200X física, inclusive Curtir. A evidência física não se estende automaticamente à 1.0.1.

## Execução e atualização

Na edição Windows 1.0.1, o Taurilanzi usa o Python integrado para iniciar `launch.py`. O iniciador confere o conteúdo do runtime e prepara uma cópia versionada em `%LOCALAPPDATA%\Great Spotify\runtime`. O executável e as DLLs permanecem fora da pasta de importação durante o uso. A migração de qualquer Preview continua exigindo remoção pelo gerenciador antes de importar. A substituição dos arquivos pelo host não é transacional.

No Taurilanzi Windows 2026.1223.2019 com D200X e D200 virtuais, a tentativa de substituir a Preview 5 em execução reproduziu o erro 5. A sequência 1.1.0 → 1.1.1-lab → 1.1.0 pelo importador dispensou a remoção. Permaneceram 16 atribuições, seus ajustes e o arquivo DPAPI com dados fictícios. A versão intermediária é apenas de laboratório. O resultado não comprova a restauração de uma conta pessoal nem o comportamento de outros hosts.

O ZIP inclui os avisos em `THIRD_PARTY_NOTICES.md`, as licenças e o inventário em `licenses/components.json`. Para testar uma biblioteca modificada em cópia própria, siga as instruções de regeneração do iniciador nesses avisos. O histórico de laboratório abaixo registra decisões e limitações de builds anteriores. Para instalação e recuperação, use os guias atuais.

### Empacotamento da 1.0.1

O código Windows corresponde a `windows-v1.0.1`. Para reproduzir o Linux já publicado, use a tag original `v1.0.1`. As duas edições usam o mesmo número e têm arquivos próprios.

Em um diretório novo, siga os requisitos de [reprodução](#reprodução) e execute na raiz do repositório

```powershell
$lab = Join-Path $env:TEMP ("gs-" + [guid]::NewGuid())
python scripts/windows_lab.py prepare $lab
python scripts/windows_lab.py plugin $lab
```

O campo `Version` do manifesto define o nome `Great-Spotify-1.0.1-Windows-x64.zip`, os dois manifestos Windows, a versão informada ao inspector e os campos de arquivo e produto do PE. O empacotador cria o ZIP e o checksum em `$lab/GreatSpotify`. A tarefa `plugin-smoke` confere esses dados e executa o plugin com host simulado e descoberta nativa. Para conferir só os arquivos, use `verify_package` de `scripts/windows_plugin_smoke.py` no ambiente UCRT64 com diretório de extração descartável.

O importador da versão de referência permite substituir diretamente a candidata 1.1.0 com `launch.py` pela 1.0.1. O serviço compara a pasta e a versão por igualdade. A troca de cache foi simulada com os dois ZIPs, sem reinstalar no host. Consulte [atualização e recuperação](ATUALIZAR.md) antes de migrar.

### Redistribuição do runtime

A licença MIT do projeto cobre o código próprio e as contribuições sob MIT. O ZIP registra 52 componentes e 131 arquivos de runtime em `licenses/components.json`. Os dados MSYS2 vêm dos índices dos pacotes conferidos no preparo. A licença do pacote pode abranger mais arquivos que os incluídos no ZIP.

- **JBIG-KIT 2.2-1** — os decodificadores raster selecionados são PNG, JPEG e WebP. Mesmo assim, `libgdk_pixbuf-2.0-0.dll` importa `libtiff-6.dll`, que importa `libjbig-0.dll` e `libLerc.dll`. Retirar a DLL isoladamente quebra a carga. O [pacote de fontes MSYS2](https://repo.msys2.org/mingw/sources/mingw-w64-jbigkit-2.2-1.src.tar.zst) contém a receita, o patch de biblioteca compartilhada e os [fontes originais](https://www.cl.cam.ac.uk/~mgk25/jbigkit/). Os cabeçalhos de `libjbig/jbig.c` e `libjbig/jbig_ar.c` permitem GPL-2.0-or-later. O inventário distingue essa permissão do rótulo GPL-2.0 do pacote.
- **Outras bibliotecas** — o ZIP inclui libintl sob LGPL e liblzma sob 0BSD. Inclui as exceções do GCC e do bootloader PyInstaller, as licenças do Python e das fontes tipográficas, além dos avisos das demais bibliotecas. A substituição das DLLs e a regeneração de `launch.py` estão descritas em `THIRD_PARTY_NOTICES.md`.
- **Antes de redistribuir** — os links de origem e os avisos não constituem por si só uma entrega completa dos fontes correspondentes. Disponibilize o código correspondente, as receitas e os patches das bibliotecas abrangidas junto aos binários, incluindo as partes LGPL empacotadas. Confira as condições de substituição e reconstrução da [LGPL 2.1, §§4 e 6](https://spdx.org/licenses/LGPL-2.1-only.html). Para o conjunto ligado a JBIG-KIT, defina condições de distribuição compatíveis com as demais bibliotecas, inclusive LERC e OpenSSL sob Apache-2.0. Considere a [compatibilidade com GPLv3](https://www.apache.org/licenses/GPL-compatibility.html) e as exigências de [código correspondente](https://spdx.org/licenses/GPL-3.0-only.html), ou use uma compilação da libtiff sem JBIG e revalide as importações. A licença MIT do plugin não resolve essa escolha.

## Histórico de desenvolvimento

### Curtir e Descurtir na Preview 5

Na faixa de álbum do ensaio real, o Windows informou 4.999 ms a menos que o Spotify. A Preview 4 exigia uma diferença exata de 5.000 ms e a reprodução em andamento. A faixa estava pausada. A identificação falhou antes de consultar a biblioteca, embora a mesma URI aceitasse inclusão e remoção pela API.

A tolerância normal continua em 1.000 ms. A exceção de cinco segundos admite arredondamento de 1 ms em cada direção e exige álbum e duas leituras independentes da mesma faixa no mesmo computador. A diferença com sinal precisa ser constante. Tocando, as duas posições devem avançar com o tempo. Em pausa, as posições devem coincidir com precisão de 1 ms e permanecer imóveis entre as leituras e na revalidação antes do envio. Mudança de URI, duração ou estado invalida a confirmação.

O [estado de reprodução](https://developer.spotify.com/personal/documentation/web-api/reference/get-information-about-the-users-current-playback) fornece a música em `item`. O vínculo exige URI e ID concordantes. A origem da reprodução, inclusive `context` ausente ou nulo, não limita a biblioteca. O GSMTC fornece a conferência local. Os créditos completos precisam manter a ordem e os nomes, mesmo quando o Windows usa outro separador entre artistas. As conferências de título, álbum, duração e posição continuam ativas.

Com a conta da biblioteca já confirmada, uma pressão pode aguardar até três segundos pela identificação da mesma faixa. Outra origem, atribuição ou geração invalida a espera. Se as duas leituras anteriores divergiram do Windows, após dois segundos um novo toque pode antecipar a consulta periódica. Uma falha HTTP não libera essa antecipação. A leitura pendente de novos metadados GSMTC bloqueia o envio. O giro continua exigindo o alvo já verificado.

Curtir e a Wide compartilham [a consulta por URI](https://developer.spotify.com/personal/documentation/web-api/reference/check-library-contains). Uma resposta `[false]` permite [salvar](https://developer.spotify.com/personal/documentation/web-api/reference/save-library-items) e `[true]` permite [remover](https://developer.spotify.com/personal/documentation/web-api/reference/remove-library-items). O serviço revalida o vínculo antes da escrita e consulta outra vez após a resposta. O inspector de Curtir verifica os escopos de reprodução e biblioteca. Uma recusa de escopo, uma divergência de identidade e uma alteração sem confirmação têm mensagens diferentes.

Em UCRT64 isolado, `test_windows_like` simula eventos GSMTC, host, conta e transporte HTTP, sem acesso ao Spotify. A prova compara as duas superfícies com cache de playlists vazio, inclui mudança externa e impede escrita se a música mudar até o envio. Uma solicitação já transmitida não pode ser recolhida.

## Conta compartilhada

No Windows, o Dashboard permanece com `http://127.0.0.1:8765/callback`. O [contrato do Spotify](https://developer.spotify.com/documentation/web-api/concepts/redirect_uri) aceita porta dinâmica para PKCE em loopback com o mesmo caminho. A autorização usa AF_INET, SO_EXCLUSIVEADDRUSE e bind em 127.0.0.1 com porta zero. O listener recebe o mesmo socket. A URI com a porta de getsockname é usada em /authorize e /api/token. A URI mostrada pelo inspector é a de cadastro.

Uma WindowsWeb por processo mantém a sessão, o Client ID e a renovação compartilhada. O inspector bloqueia o botão assim que a tentativa começa. A sessão serializa o início e a troca. S256, state, host, GET, caminho e prazo são verificados. Um callback malformado não consome a tentativa. O primeiro retorno válido, a recusa, o cancelamento, um erro ao abrir o navegador ou o prazo de 180 s encerram o listener. A troca também admite cancelamento. O cofre continua em DPAPI no perfil do usuário. Nunca registrar URLs de autorização, cabeçalhos ou códigos.

O inspector recebe o estado da conta ao aparecer, inclusive se o WebView pediu o estado cedo demais. Playlists aguarda a conclusão da atualização da sessão. Curtir e iniciar uma playlist exigem vínculo mesmo nas teclas sem imagem. A capa pode mudar sem invalidar a música. O vínculo continua exigindo um único PC ativo, nome local único, ID válido, faixa conferida e confirmação humana. Outro dispositivo explicitamente inativo e de nome distinto pode ter [ID nulo](https://developer.spotify.com/documentation/web-api/reference/get-a-users-available-devices). A identidade da conta vem de [account_id](https://developer.spotify.com/documentation/web-api/reference/get-current-users-profile).

Em **Conta Spotify**, a mensagem do computador indica divergências locais. O inspector de Curtir informa a identificação da faixa, a permissão de escrita no plugin, o estado da biblioteca e o último envio com código HTTP quando disponível. A consulta posterior conserva o resultado do envio. Permissões ausentes e falhas têm prioridade. As mensagens usam categorias fixas e a geração da conta delimita a validade do diagnóstico.

## Volume local

O pacote final inclui a prova experimental solicitada para as teclas e dials. WindowsRuntime usa LocalVolume com um trabalhador MTA e UI Automation. A janela deve ser única, com processo na localização tradicional ou família Store esperada e um único slider de volume habilitado com RangeValue gravável de 0 a 1. Revalida janela, PID, criação e leitura antes da escrita. Consolida giros, tenta um SetValue por lote e exige duas releituras consecutivas. O LCD usa apenas a leitura. Falha descarta giros antigos. O inspector avisa quando não há barra ou a alteração não foi confirmada. Sincronização externa a cada 1,25 s com demanda. Memória local separada. Sem HTTP, Core Audio, foco ou teclado. O usuário precisa confirmar o destino local no Spotify antes de testar. A UIA não comprova o destino Connect.

No cliente 1.3.14.3042 a leitura anterior em segundo plano indicava 20% e SmallChange de 0,1. O pedido de 19% não foi confirmado. Com o cliente minimizado, UI Automation e MSAA não forneceram uma barra de volume identificável com leitura numérica. O incremento anunciado não comprova precisão de escrita. A simulação de um provedor WPF e os dublês de slider não validam o Desktop.

O giro seleciona a ação e a fila usa a quantidade absoluta de passos. Se a diminuição for menor que o SmallChange informado, a janela inicial do lote passa de 35 para 120 ms. O alvo respeita passo e mínimo configurados. Níveis intermediários não encerram a releitura. Falhas informam valor inicial, alvo, leitura e incremento anunciado quando disponível.

## Regressão da Preview 3

Após [preparar o ambiente](#reprodução), as tarefas auth, plugin e plugin-smoke usam um diretório descartável. O laboratório de autenticação usa servidor HTTP em loopback, navegador simulado, dados fictícios e DPAPI real. A prova do ZIP verifica os manifestos, o PE x64, 11 PNGs, os estados de conta e volume no inspector e a reconexão com perfil temporário. Não instala o plugin nem envia comandos pessoais. O aplicativo real não tem modo de teste offline.

## Histórico de laboratório

**As seções 8G, 8F e 8E abaixo descrevem versões anteriores.** Prevalecem as orientações acima.

Naquela etapa, apenas o Linux tinha distribuição pública 1.0.1. A 8G.1 introduz um ZIP de desenvolvimento Windows x64, sem publicação ou homologação física. A prova GreatSpotifyProbe continua separada.

## Encoder do Spotify · 8G.2

O ZIP Windows 1.1.0-dev.8g2.5 adiciona o UUID io.github.pedrinhofps.greatspotify.encoder aos 11 existentes. No Taurilanzi 2026.1223.2019, o catálogo sinaliza compatibilidade apenas com os dials do D200X. O item pode aparecer desabilitado em outras superfícies. O pacote Linux mantém 11 ações.

1. Atribua Encoder do Spotify uma vez ao dial. No inspector, abra Girar à esquerda, Girar à direita, Apertar ou Soltar. As escolhas iniciais são diminuir 10 pontos, aumentar 10 pontos, reproduzir/pausar e nenhuma ação. A Wide é exclusiva de tela.
2. A configuração é salva por instância. Restaurar movimento só altera a seção aberta. Restaurar encoder aplica os quatro padrões. Nas ações antigas atribuídas a dials, o comportamento anterior prevalece até edição explícita. O mapa encoder versão 1 guarda left, right, press e release com action e opções próprias. O editor mantém as extensões da raiz e usa a revisão do host.
3. Para volume interno, abra Conta Spotify e confirme este computador. A escolha do mixer é individual por movimento. A memória do mudo pertence ao destino e ao método. A lista da conta e o link ou URI usam o seletor existente. A reprodução começa no item zero, com verificação do destino. Curtir por giro exige habilitação adicional. Os giros seguintes para a mesma faixa são ignorados enquanto ela for o último alvo de giro da sessão. A proteção é compartilhada pelos dials. As bordas continuam independentes.
4. O shim da versão testada informa Keypad no objeto inicial. O inspector Windows consulta também o parâmetro controller da página. O runtime exige contexto ativo, controlador Encoder, dispositivo e coluna correspondentes. Pressão duplicada e soltura avulsa são descartadas. A alteração das ações das bordas desarma a pressão. Não há gestos por tempo. Uma mensagem de giro representa até 256 passos. O host virtual testado decompõe as rajadas em ±1.
5. PlaybackControls compacta passos contíguos da mesma rota. A janela inicial de volume interno é 15 ms. A cadência mínima entre inícios na sequência continua em 200 ms. Passos recebidos durante as verificações podem entrar antes do cálculo do PUT. Passos posteriores aguardam a confirmação. Aplicar os limites em ordem e separar mudo, destino e método. Fila de até 256 intenções pendentes. Mudança externa detectada invalida a escrita antiga. Uma requisição já enviada não pode ser recolhida.

Para reproduzir os testes use as tarefas test, plugin, plugin-smoke e plugin-qa descritas abaixo em pastas novas. Execute também `node --test tests/inspector.test.cjs tests/encoder.test.cjs`. O teste do ZIP confere o PE, duas cópias do manifesto com 12 ações, 11 imagens e nenhuma para o dial. A prova real é restrita a laboratório com dados descartáveis e hardware desativado. Não atualizar por sobreposição em uso. Reservar à 8H a estratégia de atualização, restauração e preservação dos dados. Não há homologação pessoal ou física.

## Taurilanzi 2026.1223.2019 · 8G.1

Depois de [preparar o ambiente](#reprodução), executar na raiz do produto com um diretório novo para cada build.

~~~powershell
python scripts/windows_lab.py plugin $lab
python scripts/windows_lab.py plugin-smoke $lab
~~~

A pasta GreatSpotify no laboratório contém o ZIP e o SHA-256. Um diretório .sdPlugin no topo contém o manifesto SDK 2, os 11 UUIDs, catálogo e inspector. CodePathWin e CodePath selecionam GreatSpotify.exe, PE x64 sem console. Manter _internal inteiro. O runtime não depende de Python, Node, GTK ou MSYS2 instalados pelo usuário. Os auxiliares gspawn fazem parte do GLib. Fontconfig usa Noto e DejaVu locais, além de Segoe UI e Consolas quando presentes em Windows/Fonts. Caminhos Unicode das fontes privadas ainda exigem nome curto ASCII disponível no volume. O caminho relativo falhou no Cairo mesmo após registro válido no Fontconfig. Não alterar a política NTFS.

- windows_plugin.py valida o UUID, argumentos de registro e porta do [launcher](https://github.com/fstechlabs/taurilanzi/blob/0673cff7285e160e5425635ef5e1c360f8a6a040/src-tauri/src/plugins/launcher.rs). Usa serve_host e media_runtime autenticado, inicializa MTA antes de GI, mantém uma descoberta GSMTC, um cache e uma sessão de conta durante reconexões. Fechamento normal libera serviços. No reinício forçado pelo host o processo pode ser terminado pelo Windows sem executar finalizadores.
- plugin-smoke roda o ZIP real em caminho com espaços e Unicode, PATH de sistema, host WebSocket de teste e perfil novo. Usa simultaneamente TAURILANZI_NO_DOCK e GREAT_SPOTIFY_OFFLINE=1 para desativar descoberta, mixer e conta. Confere os 11 PNGs antes e depois de uma queda, o fechamento normal, o checksum e o subsistema gráfico. Nunca iniciar um teste pessoal por esse procedimento.
- plugin-qa monta GreatSpotifyQA.exe em outro ZIP. Exclusivo para integração sintética. Exige TAURILANZI_NO_DOCK, TAURILANZI_DATA_DIR apontando para uma pasta descartável com sentinela 8g1.lab, LOCALAPPDATA igual à subpasta local. Usa servidor local, janela OAuth simulada, perfil fictício e SMTC próprio restrito por identidade e marcador. Produz qa.jsonl local sem o conteúdo de settings, tokens ou imagens. Não distribuir nem carregar no host habitual.
- O [host](https://github.com/fstechlabs/taurilanzi/blob/0673cff7285e160e5425635ef5e1c360f8a6a040/src-tauri/src/setup.rs) exige também isolamento das pastas de usuário, WebView2 e inicialização automática. Usar apenas perfil descartável e modelos virtuais ulanzi.d200x e ulanzi.d200. O importador apaga a pasta antes de parar o executável. A sobreposição em uso falhou com erro 5 e pode remover parte dos arquivos. No laboratório a remoção pelo gerenciador seguida da importação preservou as atribuições. Não há garantia para perfis pessoais.
- O registro deviceDidConnect inclui UUID de cadastro, tipo e grade. No catálogo desta versão, nome personalizado e sufixo automático são compatíveis com Keypad 196 × 196 nos índices 1–12. A Wide requer 452 × 196 em (3,2). A primeira tecla e o índice inexistente 14 produziram willAppear indistinguíveis em (0,0) com contextos diferentes. Manter ambos bloqueados. O cadastro não funciona como ID universal de modelo. Reavaliar ao mudar de catálogo.
- As dez ações quadradas anunciam suporte a Encoder. A Wide permanece exclusiva de Keypad. No editor virtual, +3 e −2 passos geraram cinco dialRotate unitários e uma pressão gerou dialDown e dialUp. Nenhum PNG nos dials. O roteador preserva as quatro direções em memória. A seleção independente no editor continua pendente de outra fase.
- Em teste real de host, a interface WebView2 recebeu ajustes independentes, prévias e respostas de conta simulada. As 11 ações reapareceram após reinício. A comunicação com Spotify real, o hardware, o Studio e uma instalação limpa sem ferramentas de desenvolvimento ainda exigem validações próprias.

## Conta e dispositivo no laboratório 8F

A composição experimental `media_runtime(authenticated=True)` cria uma sessão WindowsWeb por processo. A troca de WebSocket reaproveita a sessão, a descoberta GSMTC e o cache de capas. Inicializar MTA antes de GI. As tarefas abaixo usam um servidor em 127.0.0.1, um navegador simulado, DPAPI nativo com dados fictícios e um produtor SMTC próprio. Nenhuma delas pede credenciais ou controla a reprodução pessoal.

Depois de preparar o diretório e compilar conforme [Reprodução](#reprodução), escolha o percurso desejado.

| Comando a partir da raiz do produto | O que verifica |
|---|---|
| `python scripts/windows_lab.py auth $lab` | Código-fonte, PKCE, restauração, uma renovação para dez consumidores, 11 LCDs, vínculo, volume e biblioteca, capa, listagem, play e desconexão |
| `python scripts/windows_lab.py auth-probe $lab` | Mesmo percurso no onedir copiado para um caminho Unicode. Compara 12 PNGs com a referência local |
| `python scripts/windows_lab.py auth-probe-long $lab` | Acrescenta 62 s de consumo ativo, curtida externa simulada e 62 s sem ações ou inspectors. Exige zero requisições em repouso e zero tarefas ao fechar |
| `python scripts/windows_lab.py auth-long $lab` | Versão longa pelo código fonte |

O executável só faz provas e encerra. O servidor da prova substitui a conexão TLS por um socket local. As medidas de tempo excluem a internet, o navegador pessoal e a latência do Spotify. As leituras de memória são bytes do processo. CPU em segundos soma o tempo de processador, incluindo servidor e host de teste.

### Conexão e guarda dos dados

- O inspector usa um botão de conexão para as ações. O [PKCE S256](https://developer.spotify.com/documentation/web-api/tutorials/code-pkce-flow) abre o navegador padrão, sem Client Secret. O retorno de uso único em `http://127.0.0.1:8765/callback` verifica estado, host e prazo de 180 s. O teste usa uma porta efêmera. O Client ID público é configurado localmente. Não incluir credenciais no pacote.
- A sessão verifica o [perfil da conta](https://developer.spotify.com/documentation/web-api/reference/get-current-users-profile). O WindowsStore grava o envelope em authorization.bin com [DPAPI do usuário](https://learn.microsoft.com/windows/win32/api/dpapi/nf-dpapi-cryptprotectdata), ACL restrita, troca atômica e lock por perfil. connection.json contém a configuração pública e os marcadores de recuperação. Desconectar limpa a autorização local. A proteção não isola programas que já executam como o mesmo usuário.
- No Windows, h11 0.16.0 cuida do HTTP/1.1 sem depender de Soup ou extensões compiladas. O executor confere o hash do wheel. O transporte usa TLS padrão, tempo e tamanho limitados, sem redirecionamento. O cliente compartilha leituras, renovação e limites de taxa. Não repete mutações após falha. Capas usam pedidos sem bearer. Inventariar também a licença de h11 antes de qualquer distribuição.

### Como o destino é escolhido

O serviço exige uma sessão local Spotify inequívoca, um único dispositivo Connect ativo do tipo Computer, nome local único, [estado de reprodução](https://developer.spotify.com/documentation/web-api/reference/get-information-about-the-users-current-playback) e faixa concordantes. O usuário confirma o candidato no inspector. O marcador associa conta e Client ID à assinatura do dispositivo. A redescoberta posterior é automática enquanto a assinatura continuar válida. Outro ID exige nova confirmação. O vínculo expira em 22 s e a verificação regular ocorre a cada 15 s com demanda. A Web API e GSMTC não dão uma prova conjunta de localidade. A confirmação humana é indispensável na primeira associação.

A URI de faixa vem de item da API. Título e artistas exatos, álbum quando presente, posição e duração podem impedir a operação. Para uma diferença de duração de exatos cinco segundos é preciso avançar nas duas fontes em duas amostras, com álbum igual e posição a até 500 ms. Pausa nesse caso impede o vínculo. Outro player na Wide continua independente. Antes de escrever, conferir novamente lista, estado, origem, conta e geração e aplicar a guarda também ao despachar. Uma troca de destino invalida guardas pendentes. Não há transferência, controle do volume geral nem garantia contra mudança externa após a saída do pedido.

- **Volume interno** continua padrão. Duas leituras prévias, um PUT com device_id e uma releitura de estado por lote normal. O mixer só é ativado por escolha. UI Automation continua sem backend de controle.
- **Curtir música e WK-C-12** compartilham a leitura da URI verificada e consultam mudanças externas a cada 60 s com demanda. Escrever exige também a confirmação da conta para a biblioteca. Verificar o resultado após salvar ou remover.
- **Playlists** usa o catálogo, pesquisa e URL ou URI do núcleo comum. O host conserva playlistUri. A capa usa o cache compartilhado. O [início da reprodução](https://developer.spotify.com/documentation/web-api/reference/start-a-users-playback) pede o contexto, posição de item zero e device_id. A confirmação observa contexto, dispositivo, reprodução e progresso inicial. Sem faixa local verificável não há partida a frio.

Os registros das fases 8C a 8E abaixo são históricos. Para a integração autenticada prevalece a 8F.

## Integração visual 8E

O transporte recebe `runtime.session` dentro de `async with media_runtime() as runtime`, com uma descoberta GSMTC por processo. O runtime injeta WindowsArtwork em HostSession. Controles, ajustes por instância, previews e motores de composição são os da 1.0.1. Play/Pause continua em 196 × 196 e Mídia na Wide Key em 452 × 196. As 11 ações conservam seus UUIDs.

- `Track.art_url` pode ser uma chave de demanda gsmtc mesmo sem bytes disponíveis. Ela combina dono local e geração de arte. A identidade de objeto da Thumbnail é comparada enquanto viva. Na troca dos textos uma referência anterior repetida fica suspensa. Uma miniatura nova pode atualizar a mesma faixa. Respostas são verificadas por revisão, demanda e chave. Se o player publicar uma nova referência com conteúdo incorreto ou não sinalizar uma troca, o sistema não oferece prova independente da correspondência. A chave nunca identifica uma música para a Web API.
- Uma imagem local sai de RandomAccessStreamReference.OpenReadAsync e passa pelo mesmo decodificador de capas PNG, JPEG e WebP do Linux. Até 4 MiB, 8 milhões de pixels, 8192 px por eixo e superfície final até 384 px por eixo. Uma leitura por chave concorrente, com timeout de 5 s. O fallback pode ser exibido enquanto a arte chega. Sem sucesso, novas consultas após 350 ms, 1,5 s e 5 s, apenas enquanto houver demanda. Falha em uma propriedade não descarta as demais.
- Até oito chaves ativas distintas. O cache comum marca validade de dez minutos para sucesso e vinte segundos para falha, reavaliada ao receber demanda. Não há varredura periódica de arte. Um codec por vez no executor. Referências fracas permitem reusar pixels após conferir os bytes da nova fonte. A saída da última demanda remove capas e limpa as composições associadas. O motor mantém até 32 quadros e até oito entradas por efeito de capa. Sem gravação de mídia pessoal ou URL remota no carregador GSMTC.
- **Automática por prioridade** usa a lista configurada. **Player preferencial** aguarda a família selecionada. **Acompanhar reprodução** usa atividade e recência. Seletores spotify, firefox, chrome, edge, vlc ou app seguido do identificador normalizado. Duas sessões da mesma família podem competir pelo mesmo seletor. O site e a aba não são descobertos. YouTube e YouTube Music dependem da sessão de mídia e da miniatura fornecidas pelo navegador. Um vídeo horizontal cabe inteiro com o recorte desligado. A escolha da Wide não muda os destinos dos controles.
- O relógio compartilhado combina os intervalos de progresso, tempos e movimento. A prévia Atual pode ter demanda mesmo sem LCD. O agendador de efeitos temporários mantém a cadência própria dos controles. O compositor reutiliza quadros idênticos. A fila assíncrona confere novamente se a instância e o quadro ainda valem antes de enviar setImage. Uma conexão nova exige as confirmações de dispositivo e contexto.
- No [protocolo avaliado](https://github.com/fstechlabs/taurilanzi/blob/0673cff7285e160e5425635ef5e1c360f8a6a040/src-tauri/src/plugins/elgato/protocol.rs#L156-L217), o nome é configurável, Encoder tem identificação e as coordenadas ausentes admitem zero. O [motor](https://github.com/fstechlabs/taurilanzi/blob/0673cff7285e160e5425635ef5e1c360f8a6a040/src-tauri/src/engine/plugins.rs#L159-L175) admite tamanho de fallback em posição sem tela. Permanecem bloqueados quadrados na origem e em dispositivos renomeados. A Wide aceita nome personalizado só na combinação de grade 5 × 3, tipo 0, Keypad, posição (3,2) e geometria própria. Conflito de posições do mesmo contexto revoga a autorização de imagem.

### Provas adicionais

Após preparar o ambiente abaixo, usar `python scripts/windows_lab.py TAREFA $lab`. O comando `probe` permanece offline. As tarefas de leitura exigem autorização local. As imagens gravadas pelo executável são os 12 exemplos offline. Nenhum frame pessoal é salvo.

| Tarefa | Alcance |
|---|---|
| visual-bench | Fontes e níveis fictícios em UCRT64. Composição, PNG, tempos, memória em bytes, threads, CPU de um núcleo e WebSocket em loopback. Inclui três lotes de cem trocas e um minuto final em repouso. |
| display | Ensaio integrado em Python. Abre GSMTC e Core Audio em leitura. Verifica a disponibilidade de miniaturas de navegadores reconhecidos e VLC sem listar títulos. Publica um produtor SMTC próprio sem áudio, com duas proporções e durações. |
| integrated | Mesmo percurso no onedir após build. Host em loopback, pedidos de prévia pelo protocolo do inspector e comparação com o setImage recebido e com o quadro composto diretamente. Não inclui WebView ou hardware. |

O argumento direto do onedir é `GreatSpotifyProbe.exe PASTA_NOVA --integrated`. Usar apenas em perfil descartável conforme o executor. Os tempos até a prévia incluem publicação, notificações, checagens de laboratório e ida e volta pelo WebSocket. O produtor carrega a projeção de reprodução adicional. Comparar a memória separadamente da leitura simples. O teste não comprova suporte da Store, do Studio ou do painel físico.

A prova visual 8E roda sem a sessão da 8F. O nível do mixer não preenche silenciosamente o indicador de volume de outro player. Sem identidade de conta, Curtir e Playlists mantêm o estado indisponível e exemplos offline. Não inferir curtida.

## Histórico da 8D

A Preview 2 removeu os dois métodos de volume, suas opções, o controle Connect de volume e as tarefas audio e bursts. Não reproduzir instruções históricas de versão anterior com a árvore atual. A prova WPF sem janela em scripts/windows_slider_lab.ps1 não usa o cliente pessoal.

## Reprodução

Use Windows 11 x64, CPython 3.10+ com biblioteca padrão, Node.js atual para os testes JS, curl e tar do Windows. Execute na raiz do repositório de produto. O diretório de desenvolvimento precisa ser novo, local e ASCII, com espaço para os arquivos compactados, o ambiente e o pacote. O script cria o ambiente em disco, sem modificar PATH permanente ou registrar fontes. Em PowerShell, interrompa se algum comando retornar erro.

```powershell
$lab = Join-Path $env:TEMP ("great-spotify-" + [guid]::NewGuid())
python scripts/windows_lab.py prepare $lab
python scripts/windows_lab.py test $lab
node --test --test-reporter=tap tests/inspector.test.cjs
python scripts/windows_lab.py build $lab
python scripts/windows_lab.py probe $lab
```

`prepare` baixa os binários UCRT64 do [MSYS2](https://packages.msys2.org/packages/mingw-w64-ucrt-x86_64-python-gobject) e fontes [Noto](https://github.com/notofonts/noto-fonts). A lista em `scripts/windows_packages.json` fixa 100 pacotes de desenvolvimento, seus hashes e campos de licença, mais hashes dos dois TTF Noto e sua licença. Use `--cache CAMINHO` na preparação para reutilizar arquivos pelo nome, ainda com verificação de SHA-256. O repositório é contínuo. Se uma versão desaparecer ou mudar, recuperar do cache verificado ou revisar a lista e repetir a validação. Não ignorar divergências. Os binários de desenvolvimento são extraídos localmente, sem executar scripts de instalação. O ambiente gera o cache de loaders e os schemas, isola perfis e usa GSettings em memória.

`build` gera referências com Python, codifica duas amostras com Pillow e monta `bin/GreatSpotifyProbe` com PyInstaller onedir, sem console nem UPX. Uma montagem por laboratório. `probe` copia a pasta completa para caminho novo com espaços e Unicode, restringe PATH a System32 e compara os 12 PNGs byte a byte com as referências. Para inspecionar, execute `GreatSpotifyProbe.exe` com um único argumento apontando para um diretório de saída inexistente. Consulte `results.json`, os PNGs e, em caso de falha de composição, `error.txt`. A configuração privada de Fontconfig usa nomes curtos NTFS quando o caminho das fontes contém caracteres não ASCII. Sem alias ASCII a prova falha explicitamente. Não alterar a política do volume. Validar uma solução sem esse requisito antes de instalar.

## Serviço de mídia 8C

No Windows x64, o pacote de desenvolvimento usa o mesmo Python UCRT64 do compositor. A extensão de winrt-runtime 4.2.1 para cp314-win_amd64 importa python314.dll. O UCRT64 usa libpython3.14.dll e extensões cp314-mingw_x86_64_ucrt_gnu. Não misturar esses binários nem reutilizar a extensão cp313. O laboratório extrai três wheels de [win32more](https://github.com/ynkdir/py-win32more) em Python puro, com versões e SHA-256 fixados em windows_lab.py. São core 0.8.7, Microsoft.Windows.SDK.Contracts 0.8.10.0.28000.2957 e Microsoft.Windows.SDK.Win32Metadata 0.8.71.0.45. A interface nativa usa ctypes e as DLLs do Windows. Sem Python de sistema, ponte externa ou SDK instalado pelo usuário. Conferir licenças e custo em memória antes de distribuir.

### Ciclo de vida

- Importar `windows_native.media_runtime` antes dos módulos gráficos e entrar em `async with media_runtime() as runtime` no laço asyncio do processo. O [MTA](https://learn.microsoft.com/windows/win32/api/roapi/nf-roapi-roinitialize) precede GDK/GI. A ordem inversa falhou com RPC_E_CHANGED_MODE. Os callbacks nativos apenas acordam o laço com call_soon_threadsafe. O compositor síncrono usa GI na mesma thread, sem GLib.MainLoop concorrente. Cancelar tarefas, remover tokens e aguardar o encerramento antes de RoUninitialize.
- A fábrica `runtime.session` é compatível com `async_transport.taurilanzi`. Cada conexão recebe HostSession e AsyncScheduler. Uma descoberta e uma PlaybackControls para o processo. O desligamento da conexão esvazia a fila, cancela o comando e fecha o agendador. A entrada Windows do pacote é scripts/windows_plugin.py. O launcher de Linux continua em __main__. O pacote Linux conserva MPRIS/D-Bus e não inclui os módulos windows_*.
- O [gerenciador](https://learn.microsoft.com/uwp/api/windows.media.control.globalsystemmediatransportcontrolssessionmanager) fornece a lista inicial e SessionsChanged. Cada sessão observada recebe PlaybackInfoChanged, TimelinePropertiesChanged e MediaPropertiesChanged. Sem timer de varredura. Redescoberta após falha em 5 s e revalidação ao comandar. Os comandos usam a [sessão específica](https://learn.microsoft.com/uwp/api/windows.media.control.globalsystemmediatransportcontrolssession) e nunca a sessão em foco. O registro compara IUnknown enquanto mantém a referência viva, mais SourceAppUserModelId. Para controles exige exatamente um entre Spotify.exe, Spotify e SpotifyAB.SpotifyMusic_zpdnekdrzrea0!Spotify, sem distinção de caixa. Identificador anunciado não autentica o binário. Só Spotify.exe foi observado no cliente real.
- O seletor da Wide conserva prioridade, preferência e acompanhamento por atividade. Outros players só têm metadados lidos com observadores ativos. Aliases de laboratório spotify, firefox, chrome, edge e vlc. Outros IDs recebem prefixo app. Os nomes org.mpris.MediaPlayer2 no modelo são chaves internas de compatibilidade. Um navegador pode não publicar a aba ou o site. Não inferir YouTube pelo título, abrir históricos ou enviar teclas globais.
- A [timeline](https://learn.microsoft.com/uwp/api/windows.media.control.globalsystemmediatransportcontrolssessiontimelineproperties) usa StartTime como origem. Converter tempos para microssegundos, somar StartTime e multiplicar por dez na escrita. Respeitar MinSeekTime, MaxSeekTime e duração quando conhecida. Corrigir idade até 30 s, interpolar com relógio monotônico e PlaybackRate, usar 1 se ausente. Congelar ao pausar. Nenhum timer por ação. Descartar carimbo anterior e invalidar posição antiga na troca de faixa, preservando o reinício próximo de zero se chegar primeiro.
- Aprovação do pedido pelo WinRT é insuficiente. Verificar capacidades, aguardar no máximo 4 s pela operação e confirmar por evento ou releitura, com janela adicional de 1 s e 150 ms para reconciliação. Para Seek, tolerância de 500 ms. Para saltos, exigir mudança observável de metadados. Repetições do mesmo conteúdo podem ficar sem confirmação. A fila mantém os modos de Anterior e Repetição da 1.0.1. Sem Smart Shuffle, repetição automática de escrita ou substituição pelo Connect.
- As [propriedades de mídia](https://learn.microsoft.com/uwp/api/windows.media.control.globalsystemmediatransportcontrolssessionmediaproperties) alimentam Track. `await media.read_cover(state.track.art_url)` resolve a referência gsmtc local. Limite de 4 MiB e 5 s, leitura única compartilhada por geração, sem rede ou gravação em disco. A troca cancela resultados antigos. Mesmos textos sem identificador confiável podem ser indistinguíveis. A ligação ao cache foi incorporada na 8E. Os LCDs físicos aguardam validação.

### Validação opt-in

`test` usa dublês. `probe` continua offline. As duas ações abaixo ficam fora da CI. Só executar em laboratório autorizado.

- `python scripts/windows_lab.py synthetic $lab` publica um [SMTC manual](https://learn.microsoft.com/windows/uwp/audio-video-camera/system-media-transport-controls) sem fonte de áudio. O script exige uma sessão python.exe nova com marcador aleatório e conserva a identidade COM. Confere o marcador de novo antes de cada envio. Só essa sessão é exposta ao backend pelo dublê. O ensaio requer uma confirmação e um evento do produtor por comando. A fixture usa uma assinatura fixa para setters booleanos finais, pois a chamada abreviada COM falhou no libffi do MinGW.
- `python scripts/windows_lab.py read-media $lab` executa o onedir com `--read-media` e compara os 12 quadros fictícios. Lê o estado Spotify e decodifica a miniatura apenas em memória. O relatório contém tempos cumulativos desde a inicialização da medição interna, quantidade de fontes e presença de imagem decodificada. Subtrair setup_ms de discovery_ms para isolar a descoberta e discovery_ms de properties_ms para a chegada inicial dos textos. cover_ms mede só a leitura. Ausência de mídia não comprova integração real. Não divulgar metadados nem registrar IDs pessoais.

### Identidade para a 8F

GSMTC não fornece uma URI Spotify contratual. Manter track_id e url vazios para esses snapshots. A geração visual, o título, o número no álbum, o artista e a duração não autorizam escritas. Usar a sessão PKCE já existente, se autorizada, para avaliar [Get Playback State](https://developer.spotify.com/documentation/web-api/reference/get-information-about-the-users-current-playback). Exigir conta e dispositivo Connect inequivocamente vinculados ao destino local, tipo track, ID e URI válidos e concordantes. Verificar geração, sessão, estado e posição antes e depois da consulta. A posição apenas ajuda a rejeitar divergências. Não aprovar correspondências por semelhança. Se não for possível provar a vinculação, bloquear Curtir/Descurtir, indicador de curtida e escolha automática de dispositivo. Na 8F, Playlists usa o computador confirmado e revalida o vínculo no clique. Sem chamadas de conta na 8C.

## Testes e limites

| Grupo | Execução |
|---|---|
| Núcleo | `test_portable` importa os modelos inclusive com Python -IS, testa capacidades, entrada incompleta, ajustes legados, agendamento, caminhos e locks. Independe de GI. |
| Lógica compartilhada | Controles, Web API, playlists e biblioteca usam simulações. Alguns módulos de serviço ainda precisam de GLib e Gio. |
| Linux | `bash scripts/test.sh` sob D-Bus descartável e ambiente Arch com os pacotes de `.github/workflows/tests.yml`, incluindo python-websockets >= 15. Executa launcher, cache Firefox com guardas POSIX, AT-SPI nos auxiliares e testes compartilhados. MPRIS e Soup simulados também rodam no ambiente UCRT64. |
| Windows | Teste de LocalAppData, lock, reparse point simulado e `test_windows_render`. Symlinks só quando o Windows permite. O ZIP Linux é validado sem executar shell. |
| Gráficos | `test_visual`, `test_now_playing`, `test_control_visual`, `test_personalization`, `test_wide` e a comparação onedir. |
| Hosts e integração | `test_transport` verifica Soup. `test_host_portable` usa WebSocket real em loopback e portas efêmeras, com servidor simulado. `test_integracao_faixas_host` verifica guardas com editor e player dublês. Não há teste físico em CI. |
| Inspector | `tests/inspector.test.cjs` em Node. [Sondas](SONDAS-WINDOWS.md) pessoais são separadas da suíte. |

Os workflows preparam Linux e Windows separadamente. O job Windows verifica o executável sem publicar artefatos, instalar hosts ou acessar hardware.

## Contratos

- `services` e `spotify_models` mantêm capacidades, resultados, HTTP e validações portáveis. `MediaState` e `Track` continuam no módulo puro `mpris_state` para manter os consumidores. `Media` cobre observação e controle. No Linux continua a restauração original por nível. Sem dispositivo de saída global como alternativa.
- `storage` escolhe LocalAppData ou XDG, trata locks e troca atômica de imagens. Credenciais usam o contrato `Vault` separado. O provedor Linux continua Secret Service. A 8F inclui HTTP autenticado e cofre DPAPI.
- `HostSession` aceita agendador, codec e serviços injetados. `transport` continua a entrada Linux com Soup e GLib. `async_transport.taurilanzi(argv, factory)` valida os quatro argumentos, aceita somente registro de plugin, conecta ao loopback com [websockets](https://websockets.readthedocs.io/en/stable/reference/asyncio/client.html) e cria uma sessão por conexão. A fábrica recebe send e pode construir HostSession com AsyncScheduler dentro do loop. O retorno verdadeiro de send indica entrada na fila local. Limites de 2 MiB por mensagem e 32 pendentes. Sem replay. Fechamento normal ou cancelamento encerra. Falha de conexão admite mais duas tentativas com espera de 250 e 500 ms. A pilha gráfica continua usando GI. O carregamento local Windows usa asyncio. A integração 8F é opcional no laboratório.
- `encoders.experimental_manifest` produz cópia em memória com Encoder nas dez ações compatíveis, sem mudar os UUIDs, o manifesto de entrega ou a Wide. O [protocolo](https://github.com/fstechlabs/taurilanzi/blob/0673cff7285e160e5425635ef5e1c360f8a6a040/src-tauri/src/plugins/elgato/protocol.rs) informa controller, coordinates, contexto, ação e dispositivo. O [despacho](https://github.com/fstechlabs/taurilanzi/blob/0673cff7285e160e5425635ef5e1c360f8a6a040/src-tauri/src/engine/dials.rs) entrega uma atribuição de plugin por dial. `Routes.bind` associa press, release, left e right a UUIDs existentes por contexto. Criar as rotas por sessão e atualizar na atribuição. Ainda sem persistência da seleção de gestos pelo inspector. Os eventos atuais usam ±1, a normalização admite lotes inteiros de 1 a 256 passos por pacote como limite defensivo. Não inferir pressão apenas de pressed=false durante o giro.
- Para outro host, adaptar registro, ciclo de vida, eventos, dados do inspector e codificação das imagens ao contrato de sessão. O Studio pode precisar de pacote .ulanziPlugin com inicialização JS e ponte nativa. A aceitação dos UUIDs e a geometria exigem ensaio isolado antes de decidir.

## Redistribuição

A prova usa Python 3.14.11, PyInstaller 6.22.3, PyGObject 3.58.2, Cairo 1.18.6, Pycairo 1.29.2, GLib 2.90.3, Pango/PangoCairo 1.59.0, GTK/GDK 3.24.52, GdkPixbuf 2.44.8, librsvg 2.63.5 e Fontconfig 2.18.4. Pillow 13 gera fixtures e websockets 17.4 atende aos testes. Soup participa da regressão histórica. Soup e Pillow ficam fora do executável. A 8E inclui websockets para o host de teste. Usar onedir como primeira opção preserva DLLs substituíveis e evita extração integral a cada partida. Não houve motivo para manter builds equivalentes com Nuitka ou CPython embarcado nesta prova.

Antes de distribuir, inventariar arquivos efetivamente enviados, associar cada DLL, PYD, typelib, módulo e fonte a pacote, versão, fonte correspondente e licença. A lista de desenvolvimento inclui componentes que não entram no pacote. A prova ainda não é um kit de redistribuição.

- Para Cairo e Pycairo há alternativa LGPL ou MPL nos metadados. Revisar textos exatos de Pango, GI, GLib, GTK, GdkPixbuf, loader WebP e librsvg. Para a rota [LGPL](https://opensource.org/license/lgpl-2-1), manter avisos, textos, acesso ao código-fonte correspondente e alterações, substituição ou religação de bibliotecas e depuração das modificações. Conferir os termos próprios das versões empacotadas.
- Preservar textos e atribuições PSF, Fontconfig, JPEG, libwebp e demais componentes permissivos. Verificar runtimes MinGW, exceções, hooks e [licença do PyInstaller](https://pyinstaller.org/en/stable/license.html) separadamente. A exceção do empacotador não cobre as bibliotecas de terceiros.
- As fontes seguem [OFL](https://openfontlicense.org/open-font-license-official-text/) e [DejaVu](https://dejavu-fonts.github.io/License.html). Anexar avisos e licenças, respeitar nomes reservados e restrições de venda isolada. Manter MIT e atribuições existentes. Validar assinatura, inicialização e comportamento em VM limpa antes de uma futura distribuição.
