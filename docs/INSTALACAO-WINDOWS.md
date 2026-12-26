[← Great Spotify](../README.md) · [English](INSTALL-WINDOWS.md)

# Instalar no Windows x64

Use o [Taurilanzi para Ulanzi](https://github.com/fstechlabs/taurilanzi/releases/tag/v2026.1223.2019) com Python integrado e o Spotify Desktop. A referência de laboratório é o Taurilanzi 2026.1223.2019. O ZIP inclui o runtime do plugin. Você não precisa instalar Python, GTK, MSYS2 ou Node.js separadamente.

**Já usa uma Preview?** Antes de importar, siga a [migração no gerenciador](ATUALIZAR.md). Preserve a conta conectada e o perfil. Importar diretamente sobre uma Preview em uso pode apagar parte da instalação.

**Já usa a candidata 1.1.0 com `launch.py`?** Use a [atualização por sobreposição](ATUALIZAR.md), mesmo com o número de versão menor.

## 1 · Baixe e confira o ZIP

Abra a [versão Windows 1.0.1](https://github.com/pedrinhofps/great-spotify/releases/tag/windows-v1.0.1). Leia os [limites de acesso e privacidade](SPOTIFY.md) e as [notas da versão](RELEASE-Windows-1.0.1.md).

Salve [Great-Spotify-1.0.1-Windows-x64.zip](https://github.com/pedrinhofps/great-spotify/releases/download/windows-v1.0.1/Great-Spotify-1.0.1-Windows-x64.zip) e o [arquivo SHA-256](https://github.com/pedrinhofps/great-spotify/releases/download/windows-v1.0.1/Great-Spotify-1.0.1-Windows-x64.zip.sha256) na mesma pasta. Abra o PowerShell nessa pasta e execute

```powershell
$zip = 'Great-Spotify-1.0.1-Windows-x64.zip'
$expected = ((Get-Content -LiteralPath "$zip.sha256" -Raw).Trim() -split '\s+')[0]
if ((Get-FileHash -LiteralPath $zip -Algorithm SHA256).Hash -ne $expected) {
    throw 'SHA-256 divergente. Interrompa a instalação.'
}
```

Confirme a procedência antes de instalar. O executável Windows não tem assinatura digital. O checksum ajuda a detectar alterações quando obtido de origem confiável. Em caso de erro ou alerta de segurança, interrompa a instalação. Mantenha as proteções do Windows ativas.

## 2 · Importe sem extrair

1. Guarde o perfil e o instalador anterior. Selecione sua D200X ou D200.
2. Em **Plugins → Install plugin → Install by hand → Install from a file…**, escolha o ZIP inteiro. Confirme a instalação. Os arquivos automáticos de código-fonte não são instaladores.
3. Aguarde **Great Spotify 1.0.1 → Running**. A primeira execução prepara uma cópia local verificada do runtime. Reserve espaço para a instalação e até duas cópias locais do runtime durante uma atualização. Não abra o executável manualmente.
4. Abra o Spotify neste computador. Selecione a segunda tecla quadrada e escolha **Great Spotify → Reproduzir / pausar**. Em **Configurar**, confira a prévia e aguarde o salvamento. A posição (0,0) fica sem imagem dinâmica por segurança.
5. Para a faixa horizontal, escolha **Mídia na Wide Key**. A origem de mídia do painel é independente dos controles. Capas, miniaturas, tempos, aleatório e repetição dependem da sessão de mídia do player.

## 3 · Configure um encoder na D200X

Selecione o dial. Abra **Press → Add action → Great Spotify** e escolha uma das dez ações quadradas. Ela abre o editor **Movimentos do encoder**. Revise os quatro campos antes de usar. O nome em Press identifica a atribuição e cada campo define o comando.

| Movimento | Exemplo de volume | Exemplo de navegação |
| --- | --- | --- |
| Girar à esquerda | Diminuir 2 pontos até 10% | Faixa anterior ou reiniciar a partir de 4 s |
| Girar à direita | Aumentar 5 pontos até 80% | Próxima faixa |
| Apertar | Silenciar e restaurar o volume anterior | Reproduzir / pausar |
| Soltar | Nenhuma ação | Nenhuma ação |

<img src="assets/encoder-volume.png" width="48%" alt="Passos e limites de volume"> <img src="assets/encoder-transport.png" width="48%" alt="Configuração para navegar entre músicas">

Deixe os giros nativos vazios para evitar comandos simultâneos. O host aceita um plugin por dial e reúne pressão e soltura no teste do editor. **Completar volume e mudo** só preenche movimentos livres. Atribuições antigas de **Encoder do Spotify** continuam editáveis. Os dials não recebem imagens. A D200 não possui dials.

## 4 · Confira a saída de áudio

**O volume interno é experimental.** O plugin usa apenas a barra do Spotify Desktop, por acessibilidade local. Confirme no Spotify que a saída selecionada é este computador. A barra pode comandar um dispositivo remoto pelo Connect e o plugin não consegue distinguir esse caso. Mantenha a janela restaurada e a barra visível. Se a leitura ou a alteração falhar, confira o aviso no inspector. Os valores de exemplo no editor não comprovam o volume atual.

## 5 · Conecte a conta se quiser usar Curtir ou Playlists

Siga [Dashboard, Client ID e OAuth PKCE](SPOTIFY.md). Além de autorizar no navegador, confirme este computador e a faixa local. Para alterar a biblioteca, marque o consentimento de Curtir. O login é compartilhado entre ações e o Windows protege a autorização persistente com DPAPI do usuário.

## Se algo falhar

- **Erro 5 ou atualização incompleta** — siga a [recuperação](ATUALIZAR.md). Evite repetir a importação sobre uma Preview ativa.
- **Sem imagem** — use uma tecla fora da origem. Se o título aparecer duas vezes, desative **Mostrar texto** no host.
- **Sem resposta** — confira se há uma única sessão identificável do Spotify Desktop. O player precisa aceitar o comando. Para conexão, permissões, porta ou destino, consulte [problemas comuns](SPOTIFY.md#problemas-comuns).
- **Falha de inicialização** — confira espaço em disco, integridade do ZIP e versão do host. Registre o modelo, as versões e a mensagem sem dados pessoais. Não compartilhe o endereço de retorno do navegador, IDs ou tokens.
