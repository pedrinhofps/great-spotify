# Sondas de desenvolvimento para Windows 11 x64

Base de comparação **v1.0.1**. Estes scripts ficam fora do pacote Linux. Não instalam o plugin, não abrem os hosts e não enviam comandos de mídia. O usuário final não precisa executar as sondas.

A [8C](WINDOWS.md#serviço-de-mídia-8c) usa win32more no ambiente gráfico, com prova de leitura e produtor SMTC sintético separados. As instruções PyWinRT abaixo documentam a coleta original da 8A. Não misturar as extensões entre ambientes.

## Verificação offline

Na raiz desta árvore de distribuição, com Python 3.10 ou posterior, execute `python -B scripts/check_windows_8a.py -v`. Só usa a biblioteca padrão. Confere argumentos, registro, teclas, limitação dos dials na 1.0.1, identificação de superfícies, classificação de players e troca simulada de sessão com remoção de assinaturas. O teste de dial preserva a rejeição de mensagens incompletas. O [laboratório de desenvolvimento](WINDOWS.md) exercita os eventos válidos e a distribuição gráfica.

## Leituras opcionais e privadas

Somente em sessão autorizada. Não grave os metadados recebidos nem use depuradores que mostrem objetos de mídia. Erros de acesso, ausência de sessão e suporte dinâmico do cliente são resultados válidos.

- `scripts/probe_media_windows.py` enumera fontes GSMTC, consulta propriedades só nos identificadores conhecidos do Spotify, abre e fecha o fluxo da miniatura e observa eventos durante 12 segundos. Reenumera após mudança da lista. A saída contém categorias, contagens e disponibilidade. As capacidades podem sugerir o estado atual. Não divulgue a saída pessoal. O reconhecimento por nome é indicativo e insuficiente para autorizar escritas.
- `scripts/probe_audio_windows.cs` enumera saídas ativas e cruza PID com candidatos Spotify. Lê somente nível e mudo da sessão não expirada com PID individual e caminho candidato. Não divulga PID, caminho, dispositivo ou valores. A assinatura do executável e a identidade do pacote não são autenticadas pela sonda. O processo curto libera os objetos COM ao sair.

Ambiente de referência descartável com CPython 3.13.12 x64, `typing-extensions==4.16.0`, `winrt-runtime==4.2.1` e projeções `winrt-Windows.Media.Control`, `winrt-Windows.Media`, `winrt-Windows.Foundation`, `winrt-Windows.Foundation.Collections` e `winrt-Windows.Storage.Streams` na versão `4!10.0.28000.3231`. Inclua as tabelas `_table.pywinrt` e o módulo nativo nas cópias isoladas. Consulte [PyWinRT](https://pypi.org/project/winrt-Windows.Media.Control/). São dependências das medições, sem decisão de distribuição.

Exemplo PowerShell em um ambiente de desenvolvimento já preparado. Use o Python isolado. A sonda de áudio usa o compilador do .NET Framework 4.8.1 e grava apenas o executável de teste em diretório temporário exclusivo.

```powershell
python -B scripts/probe_media_windows.py
$lab = New-Item -ItemType Directory -Path (Join-Path $env:TEMP ([guid]::NewGuid().ToString()))
$exe = Join-Path $lab.FullName 'audio.exe'
$src = (Resolve-Path scripts/probe_audio_windows.cs).Path
& "$env:windir\Microsoft.NET\Framework64\v4.0.30319\csc.exe" /nologo /platform:x64 "/out:$exe" $src
if ($LASTEXITCODE -eq 0) { & $exe }
```

`GetMasterVolume` pertence aqui a [ISimpleAudioVolume](https://learn.microsoft.com/windows/win32/api/audioclient/nn-audioclient-isimpleaudiovolume) da sessão. Nenhuma interface de volume do endpoint é obtida. O retorno especial de [GetProcessId](https://learn.microsoft.com/windows/win32/api/audiopolicy/nf-audiopolicy-iaudiosessioncontrol2-getprocessid) pode indicar múltiplos processos. A sonda pula essa leitura. As [capacidades GSMTC](https://learn.microsoft.com/uwp/api/windows.media.control.globalsystemmediatransportcontrolssessionplaybackcontrols) representam o instante da consulta. Não atestam execução de nenhum comando.
