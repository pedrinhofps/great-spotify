# Laboratório Windows x64

Prova de desenvolvimento local. A distribuição 1.0.1 continua exclusiva do Linux. A prova compõe imagens com dados fictícios e termina. O executável não inicia o plugin, os hosts nem o Spotify.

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

- `services` e `spotify_models` mantêm capacidades, resultados, HTTP e validações portáveis. `MediaState` e `Track` continuam no módulo puro `mpris_state` para manter os consumidores. `Media` cobre observação e controle. `SessionVolume` distingue o mudo do nível de uma sessão. No Linux continua a restauração original por nível. Sem dispositivo de saída global como alternativa.
- `storage` escolhe LocalAppData ou XDG, trata locks e troca atômica de imagens. Credenciais usam o contrato `Vault` separado. O provedor Linux continua Secret Service. O Windows recusa mídia, volume, HTTP do produto e cofre enquanto não houver adaptadores disponíveis. PKCE permanece.
- `HostSession` aceita agendador, codec e serviços injetados. `transport` continua a entrada Linux com Soup e GLib. `async_transport.taurilanzi(argv, factory)` valida os quatro argumentos, aceita somente registro de plugin, conecta ao loopback com [websockets](https://websockets.readthedocs.io/en/stable/reference/asyncio/client.html) e cria uma sessão por conexão. A fábrica recebe send e pode construir HostSession com AsyncScheduler dentro do loop. O retorno verdadeiro de send indica entrada na fila local. Limites de 2 MiB por mensagem e 32 pendentes. Sem replay. Fechamento normal ou cancelamento encerra. Falha de conexão admite mais duas tentativas com espera de 250 e 500 ms. A pilha gráfica continua usando GI. Trabalhos de capa e autenticação que ainda dependem do laço GLib precisam de integração específica.
- `encoders.experimental_manifest` produz cópia em memória com Encoder nas dez ações compatíveis, sem mudar os UUIDs, o manifesto de entrega ou a Wide. O [protocolo](https://github.com/fstechlabs/taurilanzi/blob/0673cff7285e160e5425635ef5e1c360f8a6a040/src-tauri/src/plugins/elgato/protocol.rs) informa controller, coordinates, contexto, ação e dispositivo. O [despacho](https://github.com/fstechlabs/taurilanzi/blob/0673cff7285e160e5425635ef5e1c360f8a6a040/src-tauri/src/engine/dials.rs) entrega uma atribuição de plugin por dial. `Routes.bind` associa press, release, left e right a UUIDs existentes por contexto. Criar as rotas por sessão e atualizar na atribuição. Ainda sem persistência da seleção de gestos pelo inspector. Os eventos atuais usam ±1, a normalização admite lotes inteiros de 1 a 256 passos por pacote como limite defensivo. Não inferir pressão apenas de pressed=false durante o giro.
- Para outro host, adaptar registro, ciclo de vida, eventos, dados do inspector e codificação das imagens ao contrato de sessão. O Studio pode precisar de pacote .ulanziPlugin com inicialização JS e ponte nativa. A aceitação dos UUIDs e a geometria exigem ensaio isolado antes de decidir.

## Redistribuição

A prova usa Python 3.14.11, PyInstaller 6.22.3, PyGObject 3.58.2, Cairo 1.18.6, Pycairo 1.29.2, GLib 2.90.3, Pango/PangoCairo 1.59.0, GTK/GDK 3.24.52, GdkPixbuf 2.44.8, librsvg 2.63.5 e Fontconfig 2.18.4. Pillow 13 gera fixtures e websockets 17.4 atende aos testes. Soup participa da regressão histórica. Os três ficam fora do executável gráfico. Usar onedir como primeira opção preserva DLLs substituíveis e evita extração integral a cada partida. Não houve motivo para manter builds equivalentes com Nuitka ou CPython embarcado nesta prova.

Antes de distribuir, inventariar arquivos efetivamente enviados, associar cada DLL, PYD, typelib, módulo e fonte a pacote, versão, fonte correspondente e licença. A lista de desenvolvimento inclui componentes que não entram no pacote. A prova ainda não é um kit de redistribuição.

- Para Cairo e Pycairo há alternativa LGPL ou MPL nos metadados. Revisar textos exatos de Pango, GI, GLib, GTK, GdkPixbuf, loader WebP e librsvg. Para a rota [LGPL](https://opensource.org/license/lgpl-2-1), manter avisos, textos, acesso ao código-fonte correspondente e alterações, substituição ou religação de bibliotecas e depuração das modificações. Conferir os termos próprios das versões empacotadas.
- Preservar textos e atribuições PSF, Fontconfig, JPEG, libwebp e demais componentes permissivos. Verificar runtimes MinGW, exceções, hooks e [licença do PyInstaller](https://pyinstaller.org/en/stable/license.html) separadamente. A exceção do empacotador não cobre as bibliotecas de terceiros.
- As fontes seguem [OFL](https://openfontlicense.org/open-font-license-official-text/) e [DejaVu](https://dejavu-fonts.github.io/License.html). Anexar avisos e licenças, respeitar nomes reservados e restrições de venda isolada. Manter MIT e atribuições existentes. Validar assinatura, inicialização e comportamento em VM limpa antes de uma futura distribuição.
