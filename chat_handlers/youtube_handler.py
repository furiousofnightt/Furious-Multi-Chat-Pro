import pytchat
from .base_handler import BaseChatHandler
import json
import threading
import time
import re
import httpx
import collections
import urllib.request
from types import SimpleNamespace
from utils.emoticons import get_emote_url


YT_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "pt-BR,pt;q=0.9,en-US;q=0.8,en;q=0.7",
}


class YoutubeHandler(BaseChatHandler):
    def __init__(self, username):
        super().__init__(username)
        self.platform = "youtube"
        self.chat = None
        # Camada 2: LRU Set para dedup de mensagens (máximo 500 IDs)
        self.seen_message_ids = collections.deque(maxlen=500)

    def start(self):
        if not self.username:
            return

        self.is_running = True
        self.thread = threading.Thread(target=self._run_listener, daemon=True)
        self.thread.start()

    def _resolve_video_id(self, input_value):
        """
        Tenta extrair o video_id de uma live ativa do YouTube a partir de:
        - URL direta      → extrai o v=... ou youtu.be/...
        - @username       → busca /@username/live
        - username        → busca /@username/live
        Retorna o video_id se encontrado, ou None se não encontrar live ativa.

        NOTA: Strings de 11 chars NÃO são tratadas diretamente como video_id,
        pois nomes de canal também podem ter 11 chars (ex: PUBGEsports).
        O fallback para video_id direto só ocorre se a busca de canal falhar.
        """
        raw = input_value.strip()

        # Caso 1: URL direta com v= ou youtu.be → extrai video_id sem busca
        if "youtube.com/watch?v=" in raw:
            return raw.split("v=")[1].split("&")[0]
        if "youtu.be/" in raw:
            return raw.split("youtu.be/")[1].split("?")[0]

        # Caso 2: username ou @username → busca a live ativa no canal
        if raw.startswith('@'):
            url = f"https://www.youtube.com/{raw}/live"
        else:
            url = f"https://www.youtube.com/@{raw}/live"

        try:
            print(f"[YouTube] Buscando live em: {url}")
            headers = {
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                              "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
            }
            with httpx.Client(follow_redirects=True, timeout=15, headers=headers) as client:
                r = client.get(url)
                # 1) Prioriza a URL canônica da live (evita pegar videoId de recomendados/trailers)
                canon = re.search(r'<link\s+rel=["\']canonical["\']\s+href=["\']https?://(?:www\.)?youtube\.com/watch\?v=([A-Za-z0-9_\-]{11})', r.text)
                if canon:
                    video_id = canon.group(1)
                    print(f"[YouTube] Live encontrada (canonical): video_id={video_id}")
                    return video_id

                # 2) Fallback: primeiro videoId no JSON embutido
                matches = re.findall(r'"videoId"\s*:\s*"([A-Za-z0-9_\-]{11})"', r.text)
                if matches:
                    video_id = matches[0]
                    print(f"[YouTube] Live encontrada: video_id={video_id}")
                    return video_id
                else:
                    print(f"[YouTube] Nenhuma live ativa encontrada para '{raw}'")
        except Exception as e:
            print(f"[YouTube] Erro ao buscar live: {e}")

        # Caso 3 (fallback): se o valor tem exatamente 11 chars alfanuméricos,
        # pode ser um video_id direto (ex: link copiado sem o domínio)
        if re.fullmatch(r'[A-Za-z0-9_\-]{11}', raw):
            print(f"[YouTube] Tentando usar '{raw}' diretamente como video_id (fallback)")
            return raw

        return None

    def _extract_yt_initial_data(self, html: str) -> dict:
        """Extrai o JSON ytInitialData do HTML do YouTube."""
        for marker in ("window[\"ytInitialData\"] = ", "var ytInitialData = ", "ytInitialData = "):
            idx = html.find(marker)
            if idx == -1:
                continue
            start = html.find("{", idx)
            if start == -1:
                continue
            try:
                decoder = json.JSONDecoder()
                obj, _ = decoder.raw_decode(html, start)
                if isinstance(obj, dict):
                    return obj
            except Exception:
                continue
        return {}

    def _find_live_chat_continuation(self, initial_data: dict) -> str:
        """
        Extrai o token de continuação real do chat ao vivo.
        Prioriza o modo 'Chat ao vivo' (Live chat, sem filtro de Principais mensagens)
        quando disponível no seletor de visualização.
        """
        try:
            lc = (
                initial_data.get("continuationContents", {}).get("liveChatContinuation")
                or initial_data.get("contents", {})
                .get("liveChatRenderer", {})
            )
            if not lc:
                # Busca recursiva leve por liveChatRenderer / liveChatContinuation
                stack = [initial_data]
                while stack:
                    cur = stack.pop()
                    if isinstance(cur, dict):
                        if "liveChatContinuation" in cur:
                            lc = cur["liveChatContinuation"]
                            break
                        if "liveChatRenderer" in cur:
                            lc = cur["liveChatRenderer"]
                            break
                        for v in cur.values():
                            if isinstance(v, (dict, list)):
                                stack.append(v)
                    elif isinstance(cur, list):
                        for v in cur:
                            if isinstance(v, (dict, list)):
                                stack.append(v)

            if not isinstance(lc, dict):
                return ""

            # 1) Tenta pegar a opção "Live chat" (geralmente índice 1 do sortFilterSubMenuRenderer)
            sub_items = (
                lc.get("header", {})
                .get("liveChatHeaderRenderer", {})
                .get("viewSelector", {})
                .get("sortFilterSubMenuRenderer", {})
                .get("subMenuItems", [])
            )
            if len(sub_items) >= 2:
                live_cont = sub_items[1].get("continuation", {}).get("reloadContinuationData", {}).get("continuation")
                if live_cont:
                    return live_cont

            # 2) Fallback: continuação padrão da página
            for cont in lc.get("continuations", []):
                for key in ("invalidationContinuationData", "timedContinuationData", "reloadContinuationData"):
                    c_val = cont.get(key, {}).get("continuation")
                    if c_val:
                        return c_val
        except Exception:
            pass
        return ""

    def _setup_innertube_chat(self, video_id: str):
        """Busca api_key, client_version e continuation token reais na página /live_chat."""
        url = f"https://www.youtube.com/live_chat?is_popout=1&v={video_id}"
        try:
            with httpx.Client(follow_redirects=True, timeout=15, headers=YT_HEADERS) as client:
                r = client.get(url)
                html = r.text
                api_key_m = re.search(r'"INNERTUBE_API_KEY"\s*:\s*"([^"]+)"', html)
                ver_m = re.search(r'"INNERTUBE_CLIENT_VERSION"\s*:\s*"([^"]+)"', html)
                api_key = api_key_m.group(1) if api_key_m else ""
                client_version = ver_m.group(1) if ver_m else "2.20250101.00.00"
                initial_data = self._extract_yt_initial_data(html)
                continuation = self._find_live_chat_continuation(initial_data)
                if not continuation:
                    m_cont = re.search(r'"continuation"\s*:\s*"([A-Za-z0-9_\-%=]{40,})"', html)
                    if m_cont:
                        continuation = m_cont.group(1)
                if api_key and continuation:
                    return api_key, client_version, continuation
        except Exception as e:
            print(f"[YouTube] Falha ao iniciar Innertube live_chat: {e}")
        return None, None, None

    def _parse_innertube_actions(self, data: dict) -> tuple[list[dict], str, float]:
        """Extrai mensagens, próximo continuation e timeoutMs do JSON de get_live_chat."""
        lc = data.get("continuationContents", {}).get("liveChatContinuation", {})
        actions = lc.get("actions", []) or []

        next_cont = ""
        timeout_sec = 2.0
        for cont in lc.get("continuations", []) or []:
            for key in ("invalidationContinuationData", "timedContinuationData", "reloadContinuationData"):
                block = cont.get(key)
                if isinstance(block, dict) and block.get("continuation"):
                    next_cont = block["continuation"]
                    ms = block.get("timeoutMs")
                    if ms:
                        timeout_sec = min(max(float(ms) / 1000.0, 1.0), 5.0)
                    break
            if next_cont:
                break

        parsed_msgs = []
        for act in actions:
            item = act.get("addChatItemAction", {}).get("item", {})
            if not isinstance(item, dict):
                continue
            renderer = (
                item.get("liveChatTextMessageRenderer")
                or item.get("liveChatPaidMessageRenderer")
                or item.get("liveChatMembershipItemRenderer")
            )
            if not isinstance(renderer, dict):
                continue

            msg_id = str(renderer.get("id", "") or "")
            if not msg_id:
                continue

            try:
                ts_ms = int(renderer.get("timestampUsec", 0) or 0) // 1000
            except Exception:
                ts_ms = 0

            author_name = str(
                renderer.get("authorName", {}).get("simpleText", "") or "Usuário"
            )
            if author_name.startswith("@"):
                author_name = author_name[1:]

            # Badges do autor compatíveis com badge_manager.get_youtube_badges_html
            badge_url = ""
            is_mod = False
            is_owner = False
            is_verified = False
            for b in renderer.get("authorBadges", []) or []:
                br = b.get("liveChatAuthorBadgeRenderer", {})
                icon_type = str(br.get("icon", {}).get("iconType", "") or "").upper()
                tooltip = str(br.get("tooltip", "") or "").lower()
                if icon_type == "MODERATOR" or "moderador" in tooltip or "moderator" in tooltip:
                    is_mod = True
                elif icon_type == "OWNER" or "owner" in tooltip or "propriet" in tooltip:
                    is_owner = True
                elif icon_type in ("VERIFIED", "CHECK_CIRCLE_THICK") or "verificad" in tooltip or "verified" in tooltip:
                    is_verified = True
                thumbs = br.get("customThumbnail", {}).get("thumbnails", []) or []
                if thumbs and not badge_url:
                    badge_url = str(thumbs[-1].get("url", "") or "")

            runs = (
                renderer.get("message", {}).get("runs")
                or renderer.get("headerSubtext", {}).get("runs")
                or []
            )
            msg_parts = []
            for seg in runs:
                if "text" in seg:
                    msg_parts.append(seg["text"])
                elif "emoji" in seg:
                    em = seg["emoji"]
                    thumbs = em.get("image", {}).get("thumbnails", []) or []
                    em_url = str(thumbs[-1].get("url", "") or "") if thumbs else ""
                    if em_url.startswith("//"):
                        em_url = "https:" + em_url
                    shortcut = ""
                    shortcuts = em.get("shortcuts", []) or []
                    if shortcuts:
                        shortcut = str(shortcuts[0])
                    if em_url:
                        em_id = re.sub(r'[^a-zA-Z0-9]', '', str(em.get("emojiId", "") or shortcut))[:16] or str(abs(hash(em_url)) % 100000)
                        local_url = get_emote_url(em_url, f"yt_{em_id}")
                        if local_url:
                            msg_parts.append(
                                f"<img src='{local_url}' width='22' height='22' "
                                f"style='vertical-align: middle; margin: 0 1px;'>"
                            )
                            continue
                    if shortcut:
                        msg_parts.append(shortcut)

            msg_text = "".join(msg_parts).strip()
            if not msg_text:
                continue

            parsed_msgs.append({
                "id": msg_id,
                "timestamp": ts_ms,
                "author": author_name,
                "message": msg_text,
                "author_obj": SimpleNamespace(
                    badgeUrl=badge_url,
                    isChatModerator=is_mod,
                    isChatOwner=is_owner,
                    isVerified=is_verified,
                ),
            })

        return parsed_msgs, next_cont, timeout_sec

    def _update_viewers_once(self, video_id: str):
        try:
            req = urllib.request.Request(
                f"https://www.youtube.com/watch?v={video_id}",
                headers={'User-Agent': YT_HEADERS['User-Agent']}
            )
            with urllib.request.urlopen(req, timeout=5) as response:
                html = response.read().decode('utf-8', errors='ignore')
                vc_str = None
                m1 = re.search(r'"viewCount":\{"runs":\[\{"text":"([\d,]+)', html)
                if m1:
                    vc_str = m1.group(1)
                else:
                    m2 = re.search(r'"videoViewCountRenderer":\{"viewCount":\{"simpleText":"([\d,]+)', html)
                    if m2:
                        vc_str = m2.group(1)
                    else:
                        m3 = re.search(r'"concurrentViewers":\{"simpleText":"([\d,]+)', html)
                        if m3:
                            vc_str = m3.group(1)
                if vc_str:
                    vc = vc_str.replace(',', '').replace('.', '')
                    if vc.isdigit():
                        self.stats_updated.emit(int(vc), 0, 0, 0)
        except Exception as e:
            print(f"[YouTube] Erro ao buscar viewers: {e}")

    def _run_innertube_loop(self, video_id: str, api_key: str, client_version: str, continuation: str) -> bool:
        """Executa o loop de leitura usando a API oficial Innertube (funciona em todos os canais)."""
        endpoint = f"https://www.youtube.com/youtubei/v1/live_chat/get_live_chat?key={api_key}"
        last_backlog_ts = 0
        last_viewers_update = 0
        first_fetch = True

        with httpx.Client(follow_redirects=True, timeout=15, headers=YT_HEADERS) as client:
            while continuation and self.is_running:
                payload = {
                    "context": {
                        "client": {
                            "clientName": "WEB",
                            "clientVersion": client_version,
                        }
                    },
                    "continuation": continuation,
                }
                resp = client.post(endpoint, json=payload)
                if resp.status_code != 200:
                    print(f"[YouTube] Innertube HTTP {resp.status_code}")
                    return not first_fetch

                data = resp.json()
                msgs, next_cont, timeout_sec = self._parse_innertube_actions(data)

                if first_fetch:
                    first_fetch = False
                    for m in msgs:
                        self.seen_message_ids.append(m["id"])
                        if m["timestamp"] > last_backlog_ts:
                            last_backlog_ts = m["timestamp"]
                    print(f"[YouTube] Innertube conectado! Backlog descartado: {len(msgs)} msgs")
                    self.status_changed.emit(True)
                    self.message_received.emit(
                        "Sistema (YouTube)",
                        f"✅ Conectado ao chat do YouTube: {self.username}",
                        "system"
                    )
                else:
                    for m in msgs:
                        if m["id"] in self.seen_message_ids:
                            continue
                        if last_backlog_ts > 0 and m["timestamp"] < last_backlog_ts:
                            self.seen_message_ids.append(m["id"])
                            continue
                        self.seen_message_ids.append(m["id"])

                        badge_str = ''
                        try:
                            from utils.badge_manager import badge_manager
                            badge_str = badge_manager.get_youtube_badges_html(m["author_obj"])
                        except Exception:
                            pass
                        author_display = f"{badge_str} {m['author']}".strip() if badge_str else m["author"]
                        self.message_received.emit(author_display, m["message"], "youtube")

                now = time.time()
                if now - last_viewers_update > 15:
                    last_viewers_update = now
                    self._update_viewers_once(video_id)

                if not next_cont:
                    break
                continuation = next_cont

                # Sleep interrompível
                steps = max(1, int(timeout_sec / 0.25))
                for _ in range(steps):
                    if not self.is_running:
                        break
                    time.sleep(0.25)

        return True

    def _run_listener(self):
        retry_count = 0

        while self.is_running:
            try:
                # Notifica o usuário que está tentando conectar
                self.message_received.emit(
                    "Sistema (YouTube)",
                    f"🔴 Tentando conectar ao YouTube: {self.username}...",
                    "system"
                )

                video_id = self._resolve_video_id(self.username)

                if not video_id:
                    self.status_changed.emit(False)
                    self.message_received.emit(
                        "Sistema (YouTube)",
                        f"⚠️ YouTube: Canal '{self.username}' não encontrado ou sem live ativa.",
                        "system"
                    )
                    # Espera antes de tentar de novo
                    for _ in range(30):
                        if not self.is_running:
                            break
                        time.sleep(1)
                    continue

                print(f"[YouTube] Conectando ao video_id: {video_id}")

                # Motor principal: Innertube get_live_chat com token real da página (funciona em 100% dos canais)
                api_key, client_ver, live_cont = self._setup_innertube_chat(video_id)
                if api_key and live_cont:
                    retry_count = 0
                    self._run_innertube_loop(video_id, api_key, client_ver, live_cont)
                    if not self.is_running:
                        break
                    # Se saiu do loop enquanto ainda está rodando, segue para reconexão
                    raise RuntimeError("Conexão com chat do YouTube encerrada")

                self.chat = pytchat.create(
                    video_id=video_id,
                    interruptable=False
                )

                if not self.chat.is_alive():
                    self.status_changed.emit(False)
                    self.message_received.emit(
                        "Sistema (YouTube)",
                        f"⚠️ YouTube: Live do canal '{self.username}' não está mais ativa.",
                        "system"
                    )
                    for _ in range(30):
                        if not self.is_running:
                            break
                        time.sleep(1)
                    continue

                # 🔥 FASE 1 — SYNC (Seed e descarte do backlog usando o próprio relógio do YouTube)
                last_backlog_ts = 0
                try:
                    initial_data = self.chat.get()
                    if not initial_data.items:
                        time.sleep(0.35)
                        initial_data = self.chat.get()
                    for c in initial_data.items:
                        self.seen_message_ids.append(c.id)
                        if getattr(c, 'timestamp', 0) > last_backlog_ts:
                            last_backlog_ts = c.timestamp
                    print(f"[YouTube] Backlog descartado: {len(initial_data.items)} msgs")
                except Exception:
                    pass

                # Conectado! Atualiza status
                retry_count = 0
                self.status_changed.emit(True)
                self.message_received.emit(
                    "Sistema (YouTube)",
                    f"✅ Conectado ao chat do YouTube: {self.username}",
                    "system"
                )
                
                last_viewers_update = 0

                # 🔥 FASE 2 — TEMPO REAL
                while self.chat.is_alive() and self.is_running:
                    data = self.chat.get()

                    for c in data.items:
                        # Dedup por ID
                        if c.id in self.seen_message_ids:
                            continue

                        # Ignora apenas mensagens estritamente mais antigas que o último item do backlog do servidor
                        if last_backlog_ts > 0 and getattr(c, 'timestamp', 0) < last_backlog_ts:
                            self.seen_message_ids.append(c.id)
                            continue

                        self.seen_message_ids.append(c.id)

                        # Constrói a mensagem com suporte total a emojis do YouTube
                        # messageEx é uma lista de segmentos: str (texto) ou dict (emoji)
                        try:
                            msg_parts = []
                            for seg in c.messageEx:
                                if isinstance(seg, str):
                                    msg_parts.append(seg)
                                elif isinstance(seg, dict):
                                    url = seg.get('url', '')
                                    if url:
                                        # Emojis com URL relativa (começa com //)
                                        if url.startswith('//'):
                                            url = 'https:' + url
                                        
                                        # Baixa o emote para o disco temporário e pega o caminho file:///
                                        # Usamos um ID gerado a partir do nome do emoji ou um hash da URL
                                        emote_id = seg.get('id', url.split('/')[-1].split('.')[0][:10])
                                        local_url = get_emote_url(url, f"yt_{emote_id}")
                                        
                                        if local_url:
                                            msg_parts.append(
                                                f"<img src='{local_url}' width='22' height='22' "
                                                f"style='vertical-align: middle; margin: 0 1px;'>"
                                            )
                                        else:
                                            msg_parts.append(seg.get('txt', ''))
                                    else:
                                        # Fallback: usa o texto curto do emoji (:shortcut:)
                                        msg_parts.append(seg.get('txt', ''))
                            msg = ''.join(msg_parts) if msg_parts else c.message
                        except Exception:
                            msg = c.message

                        # Remove o @ do handle do YouTube (ex: @Farax2 → Farax2)
                        author_name = c.author.name
                        if author_name and author_name[0] == '@':
                            author_name = author_name[1:]

                        # Processar badges do YouTube (Membro do Canal, Moderador, Dono)
                        badge_str = ''
                        try:
                            from utils.badge_manager import badge_manager
                            badge_str = badge_manager.get_youtube_badges_html(c.author)
                        except Exception:
                            pass

                        author_display = f"{badge_str} {author_name}".strip() if badge_str else author_name
                        self.message_received.emit(author_display, msg, "youtube")

                    # Atualiza os viewers a cada 15 segundos
                    current_time = time.time()
                    if current_time - last_viewers_update > 15:
                        last_viewers_update = current_time
                        try:
                            # Fazemos o scraping leve e rápido da própria página do vídeo
                            req = urllib.request.Request(
                                f"https://www.youtube.com/watch?v={video_id}", 
                                headers={'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36'}
                            )
                            with urllib.request.urlopen(req, timeout=5) as response:
                                html = response.read().decode('utf-8', errors='ignore')
                                
                                vc_str = None
                                # Formato 1: runs text
                                m1 = re.search(r'"viewCount":\{"runs":\[\{"text":"([\d,]+)', html)
                                if m1:
                                    vc_str = m1.group(1)
                                else:
                                    # Formato 2: videoViewCountRenderer simpleText
                                    m2 = re.search(r'"videoViewCountRenderer":\{"viewCount":\{"simpleText":"([\d,]+)', html)
                                    if m2:
                                        vc_str = m2.group(1)
                                    else:
                                        # Formato 3: concurrentViewers (raro mas possivel)
                                        m3 = re.search(r'"concurrentViewers":\{"simpleText":"([\d,]+)', html)
                                        if m3:
                                            vc_str = m3.group(1)
                                
                                if vc_str:
                                    vc = vc_str.replace(',', '').replace('.', '')
                                    if vc.isdigit():
                                        # Emite (viewers, uptime_seconds, likes, total_views)
                                        self.stats_updated.emit(int(vc), 0, 0, 0)
                        except Exception as e:
                            print(f"[YouTube] Erro ao buscar viewers: {e}")
                            pass

                    time.sleep(0.5)

            except Exception as e:
                if self.is_running:
                    self.status_changed.emit(False)
                    self.message_received.emit(
                        "Sistema (YouTube)",
                        f"❌ YouTube desconectado: {str(e)}. Reconectando em 15s...",
                        "system"
                    )
                    print(f"[YouTube] Exceção: {e}")

            finally:
                if self.chat:
                    try:
                        self.chat.terminate()
                    except Exception:
                        pass
                self.chat = None
                if self.is_running:
                    self.status_changed.emit(False)

            # 🔥 RECONEXÃO CONTROLADA com backoff leve
            if self.is_running:
                retry_count += 1
                delay = min(15 * retry_count, 60)  # máximo 60s entre tentativas
                print(f"[YouTube] Aguardando {delay}s antes de reconectar (tentativa {retry_count})")
                for _ in range(delay):
                    if not self.is_running:
                        break
                    time.sleep(1)

    def stop(self):
        super().stop()
        if self.chat:
            try:
                self.chat.terminate()
            except Exception:
                pass