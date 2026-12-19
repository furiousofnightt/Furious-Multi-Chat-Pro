# Troubleshooting - Resolução de Problemas

## Índice
1. [Problemas de Conexão](#problemas-de-conexão)
2. [Problemas de Interface](#problemas-de-interface)
3. [Problemas de Chat/Mensagens](#problemas-de-chatmensagens)
4. [Problemas de Performance](#problemas-de-performance)
5. [Erros Específicos](#erros-específicos)
6. [Problemas com Voz / TTS](#problemas-com-voz--tts)

---

## Problemas de Conexão

### Nenhuma plataforma conecta

**Sintomas**: Todas as bolinhas de status ficam vermelhas.

**Diagnóstico**:
```bash
ping google.com
nslookup tiktok.com
nslookup twitch.tv
```

**Soluções**:
1. Verificar conexão com internet
2. Desativar VPN/proxy temporariamente
3. Verificar firewall (permitir Python)
4. Testar um canal popular conhecido (ex: `xqc` na Twitch)

---

### Twitch: Conexão cai frequentemente

**Sintomas**: Bolinha alterna verde/vermelho, mensagens "Reconectando..."

**Causas comuns**: Canal IRC inativo, timeout de inatividade, instabilidade na rede

**Soluções**:
- Normal — reconexão automática a cada 30s está funcionando
- Verificar se canal existe e está digitado corretamente (sem `#`)
- Testar em canal mais ativo

**Logs esperados**:
```
⚠️ Conexão Twitch perdida (timeout). Reconectando em 30s...
✅ Conectado ao canal #xqc
```

---

### TikTok: "Rate Limit Ativado"

**Causa**: Muitas tentativas de conexão em curto período.

**Solução**: Aguarde **16-24 horas** sem tentar conectar.

**Prevenção**: Configure corretamente na primeira vez; evite reconectar repetidamente para testar.

---

### TikTok: Conecta mas não recebe mensagens

**Sintomas**: Bolinha verde, mas chat vazio mesmo com mensagens no app.

**Diagnóstico**:
1. Verificar se live está pública
2. Confirmar se há pessoas mandando mensagens
3. Verificar logs — deve aparecer `[TikTok] Usuário: mensagem`

**Soluções**:
1. Verificar se username está correto (sem `@`)
2. Aguardar 10-20 segundos (demora para iniciar)
3. Tentar desconectar e reconectar

---

### Kick: Mostra viewers/conectado mas mensagens não sobem

**Causa**: A Kick desativou globalmente os clusters do serviço legado **Pusher** (`ws-us2.pusher.com / 32cbd69e4b950bf97679`), migrando toda a sua plataforma para o motor **Centrifugo PRO**. Bibliotecas antigas como `kickpython` pararam de funcionar porque a chave do Pusher foi deletada.

**Solução Implementada**:
A aplicação agora se conecta diretamente à infraestrutura moderna da Kick:
1. Gera automaticamente o token guest oficial em `https://web.kick.com/api/v1/realtime/auth/connection` (sem precisar de login).
2. Conecta ao WebSocket Centrifugo oficial em `wss://realtime.us-west-2.platform.kick.com/connection/websocket`.
3. Mantém a conexão ativa continuamente via keep-alive (`{}` ping-pong) e renovação proativa do token antes da expiração de 45 min.
4. **Resolução de problemas comuns**:
   * Certifique-se de preencher apenas o nome de usuário do streamer (ex: `mandiocaa`), sem `https://` ou `@`.
   * A biblioteca `curl_cffi` deve estar instalada (`pip install curl_cffi`) para permitir contornar as proteções da Cloudflare.

---

### YouTube: Chat conecta, mas visualizações ficam presas em 0

**Causas comuns**:
O YouTube muda regularmente a maneira como exibe o número de visualizações na tela, o que faz a captura das visualizações via HTML ser frágil. 

**Solução (Interna)**:
A aplicação agora possui 3 métodos diferentes para tentar extrair e exibir os viewers: `runs`, `simpleText` ou `concurrentViewers`. Caso o app pare de contar os views permanentemente, significa que o YouTube alterou todo o HTML estrutural. Neste caso, o desenvolvedor precisa analisar o source da página e adaptar o `youtube_handler.py`.

---

---

### Janela não aparece / Invisível

**Causas**: Opacidade 0%, janela fora da tela, click-through ativado

**Soluções**:
1. Pressionar **Ctrl+Shift+H** (toggle visibilidade)
2. Deletar `settings.json` para resetar posição/opacidade
3. Verificar se não está minimizado no tray (ícone na barra do sistema)

---

### Viewers continuam na tela após desconectar a plataforma (Viewers Fantasmas)

**Causa (Resolvida)**:
Anteriormente, o reset granular dos chats na página de configurações não estava resetando a última contagem enviada pela plataforma. Se o YouTube ou Kick era desabilitado nas configurações, a contagem na tela não baixava para 0.

**Solução**: 
Esta questão foi consertada a nível de código no `chat_manager.py` durante o fechamento dinâmico (no método `restart_platform()`). Agora, remover o nome e clicar em salvar zera obrigatoriamente os viewers dessa plataforma para evitar vestígios.

---

### Glassmorphism / Fundo Translúcido no Windows 10 e 11

O aplicativo conta com suporte duplo para transparência moderna:
- **Windows 11**: Aplica Mica / Acrylic nativo acelerado por hardware via DWM.
- **Windows 10**: Suporta **Fundo Escuro Translúcido** de alta performance (sem bugs nem perda de contraste) e Acrylic Blur Behind calibrado via API de composição.
- **Controle Independente**: Você pode ajustar a **Opacidade do Fundo** (para ver o jogo atrás) sem afetar a **Opacidade do Texto** (mantendo as mensagens 100% nítidas).

**Dicas de configuração**:
1. Para Windows 10 ou 11: Abra as Configurações (ícone de engrenagem) e ajuste o slider **Opacidade do Fundo** para o nível desejado (ex: 60% a 80%).
2. Se estiver no Windows 10 e quiser o desfoque nativo adicional do sistema, certifique-se de que "Efeitos de transparência" estão ativados nas Configurações do Windows (*Personalização > Cores*).
3. Use o slider de **Opacidade do Texto** se preferir suavizar a leitura do chat.

---

### Fontes não carregam

**Diagnóstico** — Verificar logs ao iniciar:
```
✅ Fonte carregada: Inter.ttf (Inter, Inter Thin...)
❌ Falha ao carregar fonte: Nome.ttf
```

**Soluções**:
1. Verificar se pasta `assets/fonts/` existe com os arquivos `.ttf`
2. Verificar permissões de leitura da pasta

---

### Erro "PyQt6-WebEngine não está instalado"

**Causa**: Este erro aparece quando `QWebEngineWidgets` é importado **depois** que o `QApplication` já foi criado. Não é falta de instalação.

**Verificação**:
```bash
py -m pip show PyQt6-WebEngine
```

**Solução** (para desenvolvedores): Garantir que `main.py` importa `QWebEngineView` **antes** de criar `QApplication`:
```python
from PyQt6.QtWidgets import QApplication
try:
    from PyQt6.QtWebEngineWidgets import QWebEngineView  # ANTES do QApplication!
except ImportError:
    pass
app = QApplication(sys.argv)  # Agora pode criar
```

---

## Problemas de Chat/Mensagens

### Mensagens aparecem duplicadas

**Causas**: Handler duplicado, reconexão sem limpar fila

**Soluções**:
1. Reiniciar programa completamente
2. Verificar se não há múltiplas instâncias rodando

---

### Emotes aparecem como texto

**Soluções**:
1. Aguardar download (pode demorar alguns segundos na primeira vez)
2. Verificar pasta temporária: `%TEMP%\furious_chat_emotes_*`
3. Para emotes de terceiros (7TV/BTTV): verificar se nome está correto

---

### Mensagens do TikTok faltando

Ver detalhes em `docs/TIKTOK-LIMITACOES.md`

**Resumo**: ~10-15% de mensagens podem ser perdidas. Problema no servidor de proxy externo (EulerStream), não no código da aplicação.

---

### Filtro de blacklist não funciona

**Verificação**:
1. Confirmar que palavra está na lista (Configurações)
2. O filtro é case-insensitive mas respeita boundary de palavras (não censura substrings)

**Soluções**:
1. Recarregar configurações (reiniciar)
2. Verificar se não há espaços extras na palavra cadastrada

---

## Problemas de Performance

### Programa lento/travando

**Soluções**:
1. Aumentar delay entre mensagens (Configurações)
2. Limpar chat periodicamente (Ctrl+Shift+C)
3. Verificar se antivírus não está escaneando a pasta do app
4. Fechar outros programas pesados

---

### Consumo alto de RAM

**Causas**: Cache de emotes muito grande, mensagens acumulando na UI

**Soluções**:
1. Limpar chat periodicamente (Ctrl+Shift+C)
2. Reiniciar programa a cada algumas horas em sessões longas

---

## Erros Específicos

### `ImportError: No module named 'PyQt6'`
```bash
py -m pip install -r requirements.txt
```

---

### `win32crypt` não encontrado no executável

**Causa**: Compilado sem `--hidden-import=win32crypt`

**Solução**: Usar o `build.py` do projeto que já inclui essa flag. Não compilar manualmente sem verificar as flags.

---

### `tiktok_session_id` retorna vazio / erro ao descriptografar ou proteger (DPAPI)

**Causas possíveis**:
- O token foi gerado em outra máquina ou conta Windows diferente (`CryptUnprotectData` falha).
- Um arquivo antigo continha um valor sem o prefixo `DPAPI:` (ignorado por segurança).
- O serviço de criptografia do Windows (DPAPI) falhou ao tentar salvar a nova sessão (por segurança *fail-closed*, o app nunca grava a credencial em texto puro).

**Solução**: No aplicativo, ir em **Configurações → TikTok → Fazer Login no TikTok** para gerar e proteger um novo token nesta máquina.

---

### Muitas mensagens `js: ...` no console ao abrir o login do TikTok

**Sintomas**: Ao abrir a janela de login do TikTok, o terminal exibe várias linhas repetidas como `js: The Content Security Policy directive 'upgrade-insecure-requests' is ignored...` ou `js: AppContext will be overwritten`.

**Causa**: São logs normais do próprio site oficial do TikTok sendo executados dentro do motor Chromium do `PyQt6-WebEngine`.

**Solução**: Nenhuma ação necessária — é um comportamento esperado do navegador embutido e não afeta o aplicativo nem a segurança da sessão.

---

### Crash ao iniciar

**Soluções**:
1. Verificar `crash_log.txt` para stack trace
2. Deletar `settings.json` (pode estar corrompido)
3. Verificar se Python 3.12+ está instalado
4. Reinstalar dependências:
   ```bash
   py -m pip install --force-reinstall -r requirements.txt
   ```

---

---

### Alerta de Segurança do Windows Defender ("Cavalo de Tróia" ou "Comportamento Suspeito")

**Sintomas**: O Windows Defender bloqueia ou move para quarentena o arquivo `FuriousMultiChatPro.exe` acusando categoria *Cavalo de Tróia* ou *Comportamento Suspeito*.

**Causa**: Ocorre quando o executável foi compilado com versões antigas que incluíam a biblioteca `keyboard`. Essa biblioteca instala ganchos globais de teclado no Windows (`WH_KEYBOARD_LL`). Sem um certificado digital comercial, os antivírus ativam uma heurística genérica que confunde o app com um keylogger.

**Solução**:
1. **Atualize o código e recompile**:
   - A biblioteca `keyboard` foi removida em favor da API oficial `RegisterHotKey` (ctypes).
   - Execute o script oficial de build:
     ```bash
     python build.py
     ```
   - O novo executável gerado não possui ganchos globais e roda com zero falso positivo.
2. **Se o Defender mantiver o alerta no histórico antigo**:
   - Abra a *Segurança do Windows* → *Proteção contra vírus e ameaças* → *Histórico de proteção*.
   - No item bloqueado anteriormente, clique em *Ações* ➔ *Permitir no dispositivo* (ou limpe o histórico de proteção).

---

### Windows SmartScreen: "O Windows protegeu o seu computador" (Fornecedor Desconhecido)

**Sintomas**: Ao tentar abrir o `.exe`, surge a janela azul do SmartScreen informando que o aplicativo é desconhecido.

**Causa**: O executável é distribuído de forma gratuita e não possui um certificado comercial pago de *Code Signing* (que custa centenas de dólares anuais).

**Solução**:
1. Na janela azul do SmartScreen, clique no link **"Mais informações"**.
2. Clique no botão **"Executar assim mesmo"**.
3. Essa autorização é solicitada apenas uma vez por versão.

---

### Atalhos de Teclado (Hotkeys) não funcionam ou falham ao registrar

**Sintomas**: Pressionar a combinação de teclas (ex: `Ctrl+Shift+H`, `PgDown`, `Ctrl+Alt+T`) não produz efeito, ou aparece mensagem no terminal `⚠️ Não foi possível registrar hotkey: Código 1409`.

**Causa**:
- **Código 1409 (`ERROR_HOTKEY_ALREADY_REGISTERED`)**: Outro programa em execução (ex: OBS Studio, Discord, GeForce Experience) já registrou esse mesmo atalho global no Windows.
- Nome da tecla digitado incorretamente.

**Solução**:
1. Abra as **Configurações** (⚙️) ➔ aba **Geral / Comportamento** ➔ **Atalhos de Teclado**.
2. Clique no campo do atalho e pressione uma combinação diferente (ex: altere para `F9`, `F10` ou `Ctrl+Shift+K`).
3. Clique em **Salvar** — o `HotkeyManager` desregistra o atalho antigo e registra o novo em tempo real sem precisar reiniciar o app.

---

### `settings.json` corrompido

**Solução**:
```powershell
# Deletar arquivo de settings
del settings.json

# Ou renomear para backup
ren settings.json settings.json.bak
```

O programa recriará com defaults na próxima execução.

---

## Problemas com Voz / TTS

### Edge TTS parou de falar ou dá erro `403 WSServerHandshakeError`

**Sintomas**: As mensagens chegam no chat mas o bot não lê em voz alta, ou aparece erro 403 / handshake no console.

**Causa**: A Microsoft desativou o endpoint legado `speech.platform.bing.com` para síntese via WebSocket, exigindo a migração para `api.msedgeservices.com`.

**Solução implementada no app**:
- O Furious Multi Chat Pro já inclui uma correção interna no `tts_engine.py` que redireciona automaticamente as requisições para o novo endpoint seguro `api.msedgeservices.com`.
- **Caso prefira ou ocorra instabilidade na Microsoft**: Basta abrir **Configurações** → aba **Voz do Bot (TTS)** → selecionar **Google TTS (Alternativo)** e salvar.

---

### TTS ativado mas nenhum áudio é reproduzido

**Verificações**:
1. **Ativação global**: Confira se a opção *Ativar Leitura de Chat (TTS)* está marcada nas configurações.
2. **Mute temporário**: Verifique se o áudio não foi mutado via atalho `Ctrl+M`. Pressione `Ctrl+M` novamente ou reative nas configurações.
3. **Volume da Voz**: Verifique o slider de volume nas configurações de voz (garanta que não está em 0%).
4. **Dispositivo de saída**: Verifique se o dispositivo de som padrão do Windows está ativo e funcionando.
5. **Filtro de prefixo**: Verifique se as mensagens no chat não estão sendo filtradas por links, comandos com `!` ou spam.

---

### Executável compilado (.exe) não toca voz do Google TTS

**Causa**: O módulo `gtts` e seus pacotes de dados dependentes não foram incluídos no bundle do PyInstaller.

**Solução**:
- Compile utilizando sempre o script automatizado `build.py` (`py build.py`), que já contém todas as flags `--hidden-import` e `--collect-all=gtts` necessárias.

---

## Debug Avançado

### Habilitar logs detalhados

```python
# chat_handlers/tiktok_handler.py
print(f"[DEBUG] Evento recebido: {type(event).__name__}")
print(f"[DEBUG] Conteúdo: {getattr(event, 'content', 'N/A')}")
```

### Verificar arquivo de crash

```bash
type crash_log.txt
```

### Salvar todos os logs em arquivo

```bash
py run.py > app_log.txt 2>&1
```

---

## Recuperação

### Reset completo

Se tudo falhar:

1. Fechar programa
2. Deletar `settings.json`
3. Limpar pasta temporária: `%TEMP%\furious_chat_emotes_*`
4. Reiniciar computador
5. Executar novamente

---

## Reportar Problema

Se nenhuma solução funcionar:

1. **Coletar informações**:
   - Versão do Windows
   - Versão do Python: `py --version`
   - Logs do console
   - Conteúdo de `crash_log.txt` (se existir)

2. **Descrever**:
   - Passos exatos para reproduzir
   - Comportamento esperado vs atual
   - Se é consistente ou intermitente

---

## Checklist de Verificação

Antes de reportar bug:

- [ ] Programa na versão mais recente
- [ ] Dependências instaladas (`py -m pip install -r requirements.txt`)
- [ ] Reiniciado após instalação
- [ ] Testado em canal diferente
- [ ] Verificado logs para erros específicos
- [ ] Testado com `settings.json` padrão (deletar e recriar)
- [ ] Windows atualizado
- [ ] Sem outros programas interferindo (overlay, capture, etc.)
