# FAQ - Perguntas Frequentes

## Geral

### O que é o Furious Multi Chat Pro?

Uma aplicação desktop para streamers que permite visualizar e exibir chat de múltiplas plataformas (Twitch, TikTok, Kick) em uma única interface flutuante e personalizável, com estatísticas em tempo real, bot de voz neural e proteção de dados.

### Quais plataformas são suportadas?

- **Twitch**: Via conexão IRC direta (anônima, sem precisar de conta)
- **TikTok**: Via biblioteca TikTokLive (WebSocket)
- **Kick**: Via biblioteca kickpython (WebSocket)

### É gratuito?

Sim, projeto de código aberto.

---

## Instalação

### Como instalar?

1. Ter Python 3.12+ instalado no sistema
2. Clonar/baixar o projeto
3. `pip install -r requirements.txt`
4. `python run.py`

Ou baixar o executável pronto disponível no site.

### Posso usar sem Python?

Sim. Ao baixar o executável (`.exe`) no site oficial, não é necessário ter Python instalado.

---

## Configuração

### Como configurar minhas contas?

1. Execute o programa
2. Clique no botão de engrenagem (⚙️)
3. Preencha os campos:
   - Twitch: nome do canal (ex: `alanzoka`)
   - TikTok: nome do usuário (ex: `virginia`)
   - Kick: nome do canal (ex: `xqc`)
4. Salve

### O arquivo settings.json é seguro?

**Quase tudo** no arquivo é seguro de compartilhar — apenas nomes de canais e preferências visuais. **Porém**, o campo `tiktok_session_id` é um token sensível de acesso à conta TikTok.

Para protegê-lo, o aplicativo usa **criptografia DPAPI do Windows**. O valor aparece como `"DPAPI:AQAAANCMnd8..."` no arquivo — isso significa que ele está criptografado e **só pode ser lido pelo usuário Windows que o gerou**. Nunca compartilhe o arquivo `settings.json` contendo um `tiktok_session_id`.

### Por que o tiktok_session_id aparece como "DPAPI:..."?

Isso é esperado e correto! É a criptografia automática do aplicativo protegendo seu token de sessão do TikTok. Se você abrir o `settings.json` e ver essa sequência, significa que está funcionando corretamente. Ver: [Segurança dos Dados](#segurança-dos-dados).

### Posso usar só uma plataforma?

Sim. Deixe os outros campos vazios nas configurações.

---

## Funcionalidades

### O que são os números no topo da janela?

A barra de estatísticas mostra, da esquerda para direita:

- 👁️ **Viewers Online** (olho azul): Espectadores ativos na live agora. Ao passar o mouse, mostra por plataforma.
- 👤 **Total de Views** (bonequinho azul): Total de visualizações acumuladas desde o início da live (somente TikTok).
- 🕐 **Uptime** (relógio): Tempo de transmissão em andamento.
- ❤️ **Curtidas** (coração): Total de curtidas acumuladas (somente TikTok).

### O que significa o tooltip de viewers mostrar "0" colorido vs "Offline"?

- **Número colorido** (ex: "16"): Plataforma conectada com espectadores.
- **"0" colorido**: Plataforma **conectada**, mas sem espectadores no momento.
- **"Offline" cinza**: Plataforma **desconectada** ou não configurada.

Isso evita confusão de achar que o app não conectou quando na verdade a live acabou de começar sem viewers ainda.

### O que é Glassmorphism?

Efeito visual de vidro fosco (blur + transparência). Disponível no Windows 11. Deixa a janela com aparência moderna e translúcida. No Windows 10, funciona apenas transparência básica.

### Como funciona o sistema de hotkeys?

Atalhos de teclado globais que funcionam mesmo enquanto você joga em tela cheia ou o programa não está focado:
- **Ctrl+Shift+H**: Mostrar/Esconder janela
- **Ctrl+Shift+C**: Limpar chat
- **Ctrl+M**: Ativar/Desativar bot de voz (TTS)
- **Ctrl+Alt+T** (ou tecla única configurada, ex: **PgDown**): Ativar/Desativar Modo Fantasma (Click-Through)

O sistema foi reconstruído usando a API oficial do Windows (**`RegisterHotKey`**), garantindo 0% de uso de CPU, funcionamento sem lag e sem instalar ganchos invasivos no teclado.

### Posso mudar as hotkeys?

Sim! Vá em **Configurações → aba Geral / Comportamento → Atalhos de Teclado**.
Basta clicar no campo do atalho desejado e pressionar a tecla ou combinação que preferir (ex: `F9`, `PgDown`, `Del`, `Ctrl+F1`, etc.). Pressione `Esc` caso queira cancelar a captura. O parser dinâmico aceita qualquer tecla e layout de teclado internacional.

### O que é o Modo Fantasma (Click-Through)?

É a funcionalidade que torna o chat completamente "invisível" para o mouse do Windows. Quando ativo, você pode jogar qualquer jogo ou navegar e clicar na tela exatamente onde o chat está posicionado sem focar ou mover a janela por engano.
- Para ligar ou desligar: Pressione o atalho configurado (**Ctrl+Alt+T** ou sua tecla personalizada, como **PgDown**).

### O que é o "Atraso para Leitura"?

Adiciona delay entre mensagens (em segundos). Útil se você quer ler cada mensagem sem pressa em chats movimentados.

### O que é a Blacklist?

Lista de palavras que serão censuradas no chat (substituídas por `*****`). Configure em Configurações → Comportamento. O filtro usa boundary regex — a palavra "anal" na blacklist NÃO censura a palavra "canal".

### Como funciona o ajuste de velocidade, tom e teste de voz do TTS?

Na seção **Voz do Bot (TTS)** das Configurações:
- **Velocidade padrão (`-50%` a `+100%`)** e **Tom padrão (`-50Hz` a `+50Hz`)** permitem personalizar a fala do bot (com botão de reset rápido ao lado de cada barra).
- O botão **Testar Voz** reproduz uma frase de exemplo na hora com as configurações atuais, antes mesmo de salvar.
- **Observação sobre o Google TTS**: O motor alternativo do Google (`gTTS`) não suporta ajuste de tom em Hz (o controle fica desabilitado) e usa modo lento apenas quando a velocidade é ajustada para `-25%` ou menor.

### Como filtrar quem o Bot de Voz lê no TikTok?

Na seção **Voz do Bot (TTS)**, clique em **Usuários Permitidos (TikTok)**:
- Desligue **Todos os Usuários** para ativar os filtros individuais por grupo: **Seguidores**, **Super Fãs / Assinantes**, **Moderadores**, **Membros da equipe (Nível mín. 1 a 50)**, **Maiores doadores (Top 1 a 10)** e **Usuários especiais** (lista personalizada de `@usernames`).
- As alterações são salvas automaticamente e afetam apenas o TikTok (Twitch, Kick e YouTube continuam sendo lidos normalmente).

### É normal o Bot de Voz demorar cerca de 2 segundos para começar a falar?

Sim. Cada mensagem é enviada aos servidores do Microsoft Edge TTS, sintetizada em áudio `.mp3` (~1,5s a 2,2s) e verificada pela fila de reprodução (`300ms`). Se outra mensagem já estiver tocando, a próxima aguarda na fila para não encavalar vozes.

---

## Segurança dos Dados

### O que é o tiktok_session_id?

É um token de acesso à conta TikTok necessário para a live do TikTok ser capturada de forma confiável. Ele é obtido ao fazer login pelo próprio aplicativo (aba Configurações → TikTok).

### Alguém pode roubar minha sessão do TikTok se pegar meu settings.json?

**Não**, desde que esteja numa máquina diferente. O token é criptografado usando a **DPAPI (Data Protection API)** do Windows, vinculada ao usuário logado. Se o arquivo for copiado para outro computador (inclusive por vírus), o dado criptografado é inútil.

### O que acontece se eu mudar de computador?

O aplicativo não conseguirá descriptografar o token antigo (esse é o comportamento correto de segurança). Você precisará fazer o login novamente pelo aplicativo para gerar um novo token na nova máquina.

### Por que o Windows Defender marcou o app como "Cavalo de Tróia" ou "Comportamento Suspeito"?

**Causa**: Versões anteriores utilizavam a biblioteca de terceiros `keyboard`. Essa biblioteca instala ganchos globais de teclado no sistema operacional (`WH_KEYBOARD_LL`). Quando um executável compilado por PyInstaller não possui assinatura digital paga e tenta escutar o teclado globalmente por esse método, os motores heurísticos do Windows Defender o confundem com um keylogger/trojan.

**Solução definitiva adotada**: A biblioteca `keyboard` foi **completamente removida**. O aplicativo agora utiliza exclusivamente a API oficial nativa da Microsoft (**`RegisterHotKey`** via `ctypes`), que não espiona teclas digitadas e opera diretamente no kernel sem disparar alertas de segurança.

### Por que o Windows exibe "Fornecedor Desconhecido" e a tela azul do SmartScreen?

**Causa**: Para que o Windows exiba o nome da empresa ou desenvolvedor sem nenhum aviso, a Microsoft exige que o `.exe` seja assinado com um **Certificado de Assinatura de Código (Code Signing Certificate)** emitido por autoridades homologadas (como DigiCert, Sectigo). Esses certificados são comercializados em planos anuais de centenas de dólares (entre R$ 1.500 e R$ 4.000/ano). Como o Furious Multi Chat Pro é um projeto independente, o executável é distribuído de forma gratuita e sem certificado comercial.

**Como prosseguir**: O software é 100% seguro e de código aberto. Na primeira vez que for aberto em uma máquina, basta clicar em:
> **"Mais informações" ➔ "Executar assim mesmo"**
O Windows lembrará dessa autorização e não voltará a exibir o aviso.

---

## Problemas Conhecidos

### Mensagens do TikTok não aparecem (usuários específicos)

**Causa**: Limitação do servidor de proxy usado pela biblioteca TikTokLive. Cerca de 10-15% dos usuários podem ter mensagens que não chegam ao aplicativo, mesmo estando visíveis no TikTok Live Studio.

**Solução**: Não há solução no momento. É uma limitação técnica documentada.

**Ver detalhes**: `docs/TIKTOK-LIMITACOES.md`

### Emotes não aparecem

**Possíveis causas**:
1. Sem conexão com internet (emotes são baixados em tempo real)
2. Emote específico não existe no cache de terceiros
3. Erro no download temporário

**Solução**: Verifique conexão. Emotes são baixados e cacheados automaticamente.

### Janela não fica transparente

**Causa**: No Windows 11 o desfoque Glassmorphism (Mica/Acrylic) é nativo. No Windows 10, você pode ativar o **Fundo Escuro Translúcido** e regular a **Opacidade do Fundo** de forma independente.

**Solução**: Abra as Configurações (ícone da engrenagem) e ajuste o controle deslizante de **Opacidade do Fundo** para o valor desejado (ex: 70%). Se estiver no Windows 10 e quiser desfoque acrílico, certifique-se de que a opção de transparência do Windows está ligada em *Configurações do Windows > Personalização > Cores*.

### Hotkeys não funcionam

**Possíveis causas**:
1. Outro programa usa a mesma combinação de teclas
2. Falta de permissões de administrador
3. Teclado com layout diferente

**Solução**: Tente outra combinação de teclas nas configurações.

### TikTok desconecta com "Rate Limit"

**Causa**: Muitas tentativas de conexão em curto período.

**Solução**: Aguarde 16-24 horas antes de tentar novamente.

---

## Uso

### Como usar como overlay no OBS?

1. Configure a janela para "Always on Top" (botão 📌)
2. Ajuste opacidade para ~85%
3. Posicione sobre o jogo/aplicação
4. Use "Window Capture" no OBS se quiser capturar só o chat

### Posso clicar através da janela?

Sim. Ative "Click-through" nas configurações. A janela ficará transparente a cliques do mouse.

### Como limpar o chat?

- Hotkey: **Ctrl+Shift+C**
- Comando: `/clear` (digitando no campo de texto do chat)
- Botão 🗑️ na barra de botões

---

## 👥 Espectadores Online (TikTok)

### Como funciona a aba de Espectadores Online?
O aplicativo possui uma visualização dedicada acessível pelo botão de alternância no header. Ela consulta a API oficial de audiência do TikTok a cada 4 segundos e exibe todos os usuários conectados na sua live com foto de perfil, nome, @username, pontuação de contribuição e numeração sequencial (#1 a #N). **Todos os dados são 100% em tempo real** — a aba não mantém cache, então ela sempre reflete o estado atual da live.

### Para que serve o botão "↺ Sincronizar"?
O botão força uma consulta imediata à API do TikTok fora do ciclo automático de 4 segundos. É útil quando:
- A aba ficou vazia após horas de live (o loop interno parou por queda momentânea de conexão WebSocket).
- Você quer confirmar quem está online agora antes de se despedir.

Após clicar, o botão fica desabilitado por 2,5 segundos para evitar excesso de requisições. O label ao lado mostra a hora da última atualização recebida.

### A aba ficou vazia no meio da live — o que fazer?
Clique em **↺ Sincronizar**. Isso força uma requisição fresca diretamente na API sem precisar fechar e reabrir o aplicativo. Se o problema persistir, a conexão WebSocket com o TikTok pode ter sido encerrada — nesse caso, reinicie a conexão nas Configurações (alterando e salvando o canal TikTok).

### Por que é necessário login no TikTok para ver os espectadores online?
A rota de audiência em tempo real (`/webcast/ranklist/online_audience/`) do TikTok é um endpoint restrito que exige um cookie de sessão válido (`sessionid`). Sem login, o app desativa o loop automaticamente para evitar bloqueios por taxa de requisições (429/403) e exibe um card orientando a fazer login nas Configurações.

### Por que o número de "Online" no topo pode ser maior do que a lista de perfis exibidos?
O contador "X online" representa o total absoluto de pessoas conectadas na sala do TikTok. A lista detalhada exibe os espectadores que estão navegando logados em suas contas do TikTok. Usuários anônimos (sem conta aberta no navegador/app ou navegando em modo privado) são contabilizados no total geral, mas não possuem perfil individual para ser listado.

### Como aumentar ou diminuir a fonte na lista de espectadores?
No topo da aba de espectadores, clique nos botões **A-** (diminui a fonte) e **A+** (aumenta a fonte). O ajuste é aplicado instantaneamente em todos os cards sem recarregar a lista.

---

## Técnico

### Por que mensagens do TikTok às vezes não aparecem?

A biblioteca TikTokLive depende de um servidor de proxy externo (`eulerstream.com`). Ver documentação completa em `docs/TIKTOK-LIMITACOES.md`.

### O programa coleta meus dados?

Não. Todas as conexões são diretas com as plataformas. Nenhum dado é enviado para servidores terceiros além das conexões necessárias com TikTok/Twitch/Kick e o servidor de proxy EulerStream (necessário para TikTok).

### Como reportar bugs?

1. Verifique `crash_log.txt` na pasta do programa
2. Anote os passos para reproduzir
3. Verifique se é um problema conhecido nesta FAQ
4. Descreva o comportamento esperado vs atual com logs do console

---

## Outros

### Posso mudar as cores das plataformas?

Sim. Configurações → Aparência → Cores das plataformas.

### Posso mudar a fonte?

Sim. Configurações → Aparência → Fonte do Chat.

### O programa fecha sozinho!

Verifique `crash_log.txt` na pasta do programa. Pode ser erro não tratado (ex: `settings.json` corrompido).

### Perdi minhas configurações!

Se o `settings.json` estiver corrompido, delete-o e o aplicativo recriará com valores padrão. Você precisará refazer a configuração.

### Posso usar em Linux/Mac?

Teoricamente sim (Python é multiplataforma), mas:
- Glassmorphism só funciona no Windows 11
- DPAPI (`win32crypt`) é exclusivo do Windows — a criptografia do session_id não funcionará
- Hotkeys globais podem variar
- Não testado ativamente
