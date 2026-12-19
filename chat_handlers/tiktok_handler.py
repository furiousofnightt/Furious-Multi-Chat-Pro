from urllib.parse import quote, urlencode

from TikTokLive import TikTokLiveClient
import TikTokLive.events as TikTokEvents
from TikTokLive.events import (
    CommentEvent, ConnectEvent, DisconnectEvent, GiftEvent, FollowEvent,
    ShareEvent, RoomUserSeqEvent, LikeEvent, JoinEvent, EmoteChatEvent,
    SocialEvent, UnknownEvent, BarrageEvent,
    WebsocketResponseEvent
)

# Novos eventos TikTok (fan club, super fan, conquistas) — carregados com getattr
# para manter compatibilidade com versões mais antigas da lib
SubNotifyEvent = getattr(TikTokEvents, "SubNotifyEvent", None)
SuperFanEvent = getattr(TikTokEvents, "SuperFanEvent", None)
SuperFanJoinEvent = getattr(TikTokEvents, "SuperFanJoinEvent", None)
SuperFanBoxEvent = getattr(TikTokEvents, "SuperFanBoxEvent", None)
RoomNotifyEvent = getattr(TikTokEvents, "RoomNotifyEvent", None)
HourlyRankRewardEvent = getattr(TikTokEvents, "HourlyRankRewardEvent", None)

CommentsEvent = getattr(TikTokEvents, "CommentsEvent", None)
EcBarrageEvent = getattr(TikTokEvents, "EcBarrageEvent", None)

try:
    from TikTokLive.client.errors import InitialCursorMissingError, WebsocketURLMissingError
    import TikTokLive.client.ws.ws_utils as _ws_utils
    import TikTokLive.client.ws.ws_connect as _ws_connect

    def _patched_build_webcast_uri(initial_webcast_response, base_uri_params, base_uri_append_str):
        if not initial_webcast_response.cursor:
            raise InitialCursorMissingError("Missing cursor in initial fetch response.")
        if not initial_webcast_response.push_server:
            raise WebsocketURLMissingError("No websocket URL received from TikTok.")
        if not initial_webcast_response.route_params:
            raise WebsocketURLMissingError("Websocket parameters missing.")

        uri_params = {
            **{k: v for k, v in initial_webcast_response.route_params.items() if v is not None},
            **{k: v for k, v in base_uri_params.items() if v is not None},
        }
        uri_params = {k: str(v) for k, v in uri_params.items()}
        return (
            initial_webcast_response.push_server
            + "?"
            + urlencode(uri_params, safe='', quote_via=quote)
            + base_uri_append_str
        )

    _ws_utils.build_webcast_uri = _patched_build_webcast_uri
    _ws_connect.build_webcast_uri = _patched_build_webcast_uri
except Exception as _patch_exc:
    print(f"⚠️ TikTokLive websocket URI patch not applied: {_patch_exc}")

from .base_handler import BaseChatHandler
from utils.emoticons import convert_emoticons, get_emote_url
from utils.translations import get_translation
from utils.resource_path import resource_path
from utils.avatar_utils import make_circular_base64_png
from TikTokLive.proto.custom_proto import ExtendedUser
import asyncio
import base64
import httpx
import time
import os
import re
import traceback
import logging
class _IgnoreWebcastLinkLayerFilter(logging.Filter):
    def filter(self, record):
        try:
            return "WebcastLinkLayerMessage" not in record.getMessage()
        except Exception:
            return True

logging.getLogger("TikTokLive").addFilter(_IgnoreWebcastLinkLayerFilter())
logging.getLogger("TikTokLive.client").addFilter(_IgnoreWebcastLinkLayerFilter())



class TikTokHandler(BaseChatHandler):
    def __init__(self, username):
        super().__init__(username)
        self.platform = "tiktok"
        self.client = None
        self.loop = None
        self._msg_history = []
        self._rate_limited = False
        self._connected_event = None
        self._avatar_b64_cache = {}  # {user_id: "<img ...>"} — persiste entre reconexões
        self._gift_icon_cache = {}   # {gift_name: url} — persiste entre reconexões
        self._gift_b64_cache = {}    # {gift_name: "<img>"} — persiste entre reconexões
        self._online_viewers_map = {} # {user_id: viewer_dict}
        self._sync_task = None
        self._cached_room_id = None
        self._cached_username = None

    def _record_online_viewer(self, user, score=None, rank=None):
        """Registra/atualiza espectador online em tempo real."""
        if not user:
            return
        user_id = str(getattr(user, 'id', '') or '')
        nickname = str(getattr(user, 'nickname', '') or getattr(user, 'nick_name', '') or getattr(user, 'display_id', '') or 'Usuário')
        display_id = str(getattr(user, 'display_id', '') or getattr(user, 'unique_id', '') or '')

        if not hasattr(self, '_online_viewers_map'):
            self._online_viewers_map = {}

        # Coleta avatar URLs
        avatar_urls = []
        for av_field in ['avatar_thumb', 'avatar_medium', 'avatar_large', 'avatar_168x168', 'avatar_300x300', 'avatar_jpg']:
            av_obj = getattr(user, av_field, None)
            if av_obj:
                u_list = getattr(av_obj, 'url_list', None) or getattr(av_obj, 'urls_list', None) or []
                if isinstance(u_list, list):
                    for u in u_list:
                        if u and u not in avatar_urls:
                            avatar_urls.append(u)
                elif isinstance(av_obj, str) and av_obj.startswith('http'):
                    if av_obj not in avatar_urls:
                        avatar_urls.append(av_obj)

        avatar_url = avatar_urls[0] if avatar_urls else ''

        key = user_id if user_id else (display_id or nickname)
        existing = self._online_viewers_map.get(key, {})
        current_score = score if score is not None else existing.get('score', 0)
        current_rank = rank if rank is not None else existing.get('rank', 999)

        self._online_viewers_map[key] = {
            'user_id': user_id,
            'nickname': nickname,
            'display_id': display_id,
            'score': current_score,
            'rank': current_rank,
            'avatar_url': avatar_url or existing.get('avatar_url', ''),
            'avatar_urls': avatar_urls or existing.get('avatar_urls', []),
            'last_active': time.time()
        }

    def _emit_realtime_viewers(self, total_online=0):
        """Ordena e emite a lista de espectadores online atualizada na hora."""
        if not hasattr(self, '_online_viewers_map') or not self._online_viewers_map:
            return

        now = time.time()
        # Mantém quem tem pontuação ou interagiu nos últimos 15 minutos
        self._online_viewers_map = {
            k: v for k, v in self._online_viewers_map.items()
            if v.get('score', 0) > 0 or (now - v.get('last_active', 0) < 900)
        }

        sorted_viewers = sorted(
            self._online_viewers_map.values(),
            key=lambda v: (
                -v.get('score', 0),
                v.get('rank', 999) if v.get('rank', 999) > 0 else 999,
                -v.get('last_active', 0)
            )
        )

        final_list = []
        for i, v in enumerate(sorted_viewers[:50]):
            v_copy = dict(v)
            v_copy['rank'] = i + 1
            final_list.append(v_copy)

        self.viewers_list_updated.emit(final_list)

    def request_sync_now(self):
        """Força uma sincronização imediata dos espectadores online. Chamado pelo botão 'Sincronizar' da UI.
        
        Sem fallbacks de memória — sempre busca dados frescos diretamente da API do TikTok.
        """
        if not self.is_running or not getattr(self, '_already_connected', False):
            print("[Espectadores] ⚠️ TikTok offline: não conectado à live.", flush=True)
            return
        if not getattr(self, 'loop', None):
            return

        async def _one_shot_sync():
            try:
                from core.settings_manager import SettingsManager
                settings_manager = SettingsManager()
                session_id = settings_manager.settings.get('tiktok_session_id', '')
                if not session_id:
                    print("[Espectadores] ⚠️ Sincronização cancelada: sessionid TikTok ausente.", flush=True)
                    return

                rid = getattr(self.client, 'room_id', None) if self.client else None
                anchor_id = getattr(self, '_anchor_id', None)
                if rid and not anchor_id and self.client:
                    try:
                        r_dict = await self.client.web.fetch_room_info(room_id=rid)
                        if isinstance(r_dict, dict):
                            owner = r_dict.get('owner', {})
                            self._anchor_id = owner.get('id', '') or owner.get('id_str', '')
                            self._sec_anchor_id = owner.get('sec_uid', '')
                            anchor_id = self._anchor_id
                    except Exception:
                        pass

                if not rid or not anchor_id:
                    print("[Espectadores] ⚠️ Sincronização cancelada: dados da sala ausentes.", flush=True)
                    return

                url = (
                    f"https://webcast.tiktok.com/webcast/ranklist/online_audience/"
                    f"?aid=1988&device_platform=web_pc&room_id={rid}"
                    f"&anchor_id={anchor_id}&sec_anchor_id={getattr(self, '_sec_anchor_id', '')}"
                )
                headers = {
                    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
                    "Referer": f"https://www.tiktok.com/@{self.username}/live"
                }
                cookies = {'sessionid': session_id}
                import httpx as _httpx
                async with _httpx.AsyncClient(headers=headers, cookies=cookies, timeout=8.0) as hc:
                    resp = await hc.get(url)
                    if resp.status_code == 200:
                        try:
                            data = resp.json()
                        except Exception:
                            return
                        d = data.get('data', {})
                        ranks = d.get('ranks', [])
                        total_in_room = d.get('total', 0)
                        # Emite lista vazia se API retornou vazia — sem fallback de memória
                        if not ranks:
                            print(f"[Espectadores] ✅ Sincronizado: 0 online.", flush=True)
                            self.viewers_list_updated.emit([])
                            return
                        viewers_list = []
                        for idx, rk in enumerate(ranks):
                            user = rk.get('user', {})
                            if not user:
                                continue
                            user_id = str(user.get('id', '') or '')
                            nickname = str(user.get('nickname', '') or user.get('nick_name', '') or user.get('display_id', '') or 'Usuário')
                            display_id = str(user.get('display_id', '') or user.get('unique_id', '') or '')
                            score = rk.get('score', 0)
                            avatar_urls = []
                            for av_field in ['avatar_thumb', 'avatar_medium', 'avatar_large', 'avatar_168x168', 'avatar_300x300', 'avatar_jpg']:
                                av_obj = user.get(av_field)
                                if av_obj:
                                    if isinstance(av_obj, dict):
                                        u_list = av_obj.get('url_list') or av_obj.get('urls_list') or []
                                        for u in u_list:
                                            if u and u not in avatar_urls:
                                                avatar_urls.append(u)
                                    elif isinstance(av_obj, str) and av_obj.startswith('http'):
                                        if av_obj not in avatar_urls:
                                            avatar_urls.append(av_obj)
                            avatar_url = avatar_urls[0] if avatar_urls else ''
                            viewers_list.append({
                                'rank': idx + 1,
                                'user_id': user_id,
                                'nickname': nickname,
                                'display_id': display_id,
                                'score': score,
                                'avatar_url': avatar_url,
                                'avatar_urls': avatar_urls,
                                'total_online': total_in_room
                            })
                        if self.is_running:
                            print(f"[Espectadores] ✅ Sincronizado: {len(viewers_list)} online ({total_in_room} na live).", flush=True)
                            self.viewers_list_updated.emit(viewers_list)
                    else:
                        print(f"[Espectadores] ⚠️ TikTok API erro HTTP {resp.status_code}.", flush=True)
            except Exception as e:
                print(f"[Espectadores] ❌ Erro ao sincronizar: {e}", flush=True)
                # Sem fallback — não emite dados velhos

        import asyncio as _asyncio
        _asyncio.run_coroutine_threadsafe(_one_shot_sync(), self.loop)

        # Watchdog: assegura que o loop contínuo também seja reativado se estiver parado
        if getattr(self, 'loop', None) and self.loop.is_running():
            async def _revive_sync_task():
                task = getattr(self, '_sync_task', None)
                if task is None or task.done():
                    loop_func = getattr(self, '_sync_audience_loop_func', None)
                    if loop_func:
                        self._sync_task = asyncio.create_task(loop_func())
            _asyncio.run_coroutine_threadsafe(_revive_sync_task(), self.loop)

    def start_with_loop(self, loop):
        self.loop = loop
        self.is_running = True
        self._rate_limited = False
        self._reconnect_attempts = 0
        async def run_tiktok_once():
            try:
                # Lê o sessionid salvo nas configurações (via login do mini-navegador)
                from core.settings_manager import SettingsManager

                # Autoriza o envio do SessionID para o servidor de assinaturas padrão (Euler Stream)
                # Necessário na v6.6.6+ do TikTokLive para não bloquear a conexão por segurança
                os.environ["WHITELIST_AUTHENTICATED_SESSION_ID_HOST"] = "api.eulerstream.com"

                session_id = None
                try:
                    settings_manager = SettingsManager()
                    session_id = settings_manager.settings.get('tiktok_session_id', '')
                except Exception:
                    session_id = None

                kwargs = {
                    'unique_id': self.username,
                    'ws_kwargs': {
                        'open_timeout': 30.0,
                        'close_timeout': 10.0,
                    }
                }

                if session_id:
                    print(f"[TikTok] Usando sessionid salvo ({len(session_id)} chars) para autenticacao.")
                    kwargs['web_kwargs'] = {'httpx_kwargs': {'cookies': {'sessionid': session_id}}}
                else:
                    print("[TikTok] Conectando em modo visitante padrão (sem login).")

                self.client = TikTokLiveClient(**kwargs)

                self._already_connected = False
                self._create_time = None
                self._total_likes = 0
                self._total_views = 0
                self._room_info_fetched = False
                if not hasattr(self, '_gift_icon_cache'):
                    self._gift_icon_cache = {}
                if not hasattr(self, '_gift_b64_cache'):
                    self._gift_b64_cache = {}

                async def _build_gift_cache():
                    """Busca a lista de presentes do TikTok e monta o cache de URLs de ícones por ID e Nome."""
                    try:
                        data = await self.client.web.fetch_gift_list()
                        gifts = data.get('gifts', data) if isinstance(data, dict) else (data or [])
                        if isinstance(gifts, list):
                            for g in gifts:
                                name = (g.get('name') or '').lower().strip()
                                gid = str(g.get('id') or '').strip()
                                img = g.get('image') or {}
                                icon = g.get('icon') or {}
                                
                                img_urls = img.get('url_list') or img.get('url_urls') or img.get('m_urls') or []
                                icon_urls = icon.get('url_list') or icon.get('url_urls') or icon.get('m_urls') or []
                                
                                url = (
                                    (img_urls[0] if img_urls else None)
                                    or g.get('icon_url')
                                    or g.get('cover_url')
                                    or (icon_urls[0] if icon_urls else None)
                                )
                                if url:
                                    if gid:
                                        self._gift_icon_cache[gid] = url
                                    if name:
                                        self._gift_icon_cache[name] = url
                        print(f"✅ Gift icon cache: {len(self._gift_icon_cache)} presentes mapeados (por ID e Nome)", flush=True)
                    except Exception as e:
                        print(f"⚠️ Gift cache falhou: {e}", flush=True)

                async def _get_gift_icon_html(gift_name: str, gift_obj=None) -> str:
                    """Retorna a tag <img> Base64 para o ícone real do presente. Busca por ID numérico e por Nome."""
                    gid = str(getattr(gift_obj, 'id', '') or '').strip() if gift_obj else ''
                    key = (gift_name or "").lower().strip()

                    # 1. Verifica no cache Base64 em memória (por ID ou por Nome)
                    if gid and gid in self._gift_b64_cache and self._gift_b64_cache[gid]:
                        return self._gift_b64_cache[gid]
                    if key and key in self._gift_b64_cache and self._gift_b64_cache[key]:
                        return self._gift_b64_cache[key]

                    # 2. Busca a URL do presente no catálogo oficial (por ID ou por Nome)
                    icon_url = ''
                    if gid:
                        icon_url = self._gift_icon_cache.get(gid, '')
                    if not icon_url and key:
                        icon_url = self._gift_icon_cache.get(key, '')

                    # 3. Se não achou pelo catálogo, extrai direto do objeto do evento (TikTokLive proto)
                    if not icon_url and gift_obj:
                        icon_url = (
                            getattr(gift_obj, 'icon_url', None)
                            or getattr(gift_obj, 'image_url', None)
                            or getattr(gift_obj, 'cover', None)
                        )
                        if not icon_url:
                            for sub in [getattr(gift_obj, 'image', None), getattr(gift_obj, 'icon', None)]:
                                if sub:
                                    u_list = getattr(sub, 'url_list', getattr(sub, 'm_urls', getattr(sub, 'urls', None)))
                                    if u_list and len(u_list) > 0:
                                        icon_url = u_list[0]
                                        break

                    if icon_url:
                        if gid: self._gift_icon_cache[gid] = icon_url
                        if key: self._gift_icon_cache[key] = icon_url
                        try:
                            headers = {"User-Agent": "Mozilla/5.0", "Referer": "https://www.tiktok.com/"}
                            async with httpx.AsyncClient(timeout=3.0, headers=headers) as hc:
                                resp = await hc.get(icon_url)
                                if resp.status_code == 200 and resp.content:
                                    b64 = base64.b64encode(resp.content).decode()
                                    ct = resp.headers.get("content-type", "image/png").split(";")[0].strip()
                                    html = f"<img src='data:{ct};base64,{b64}'>"
                                    if gid: self._gift_b64_cache[gid] = html
                                    if key: self._gift_b64_cache[key] = html
                                    return html
                        except Exception as e:
                            print(f"⚠️ Erro ao baixar ícone de presente ({gift_name} / id={gid}): {e}", flush=True)

                    return ''

                async def _get_avatar_b64(user_obj) -> str:
                    """Retorna tag <img> com avatar Base64 do usuário. Cache por user_id."""
                    try:
                        user_id = str((getattr(user_obj, 'id', None) if not isinstance(user_obj, dict) else user_obj.get('id')) or '')
                        if not user_id:
                            return ''
                        # Sentinel: None = download em andamento, '' = falhou, '<img>' = ok
                        cached = self._avatar_b64_cache.get(user_id, 'NOT_FOUND')
                        if cached != 'NOT_FOUND' and cached is not None and cached != '':
                            return cached
                        if cached is None:
                            # Outra tarefa já está baixando
                            return ''
                        # Marca como em andamento antes de qualquer await
                        self._avatar_b64_cache[user_id] = None

                        avatar_url = None
                        for av_field in ['avatar_thumb', 'avatar_medium', 'avatar_large', 'avatar_168x168', 'avatar_300x300', 'avatar_jpg']:
                            av_obj = getattr(user_obj, av_field, None) if not isinstance(user_obj, dict) else user_obj.get(av_field)
                            if av_obj:
                                if isinstance(av_obj, dict):
                                    u_list = av_obj.get('url_list') or av_obj.get('urls_list') or []
                                    if u_list:
                                        avatar_url = u_list[0]
                                        break
                                elif isinstance(av_obj, list):
                                    for u in av_obj:
                                        if u and isinstance(u, str) and u.startswith('http'):
                                            avatar_url = u
                                            break
                                    if avatar_url:
                                        break
                                elif isinstance(av_obj, str) and av_obj.startswith('http'):
                                    avatar_url = av_obj
                                    break
                                else:
                                    u_list = getattr(av_obj, 'url_list', None) or getattr(av_obj, 'urls_list', None) or []
                                    if u_list and len(u_list) > 0:
                                        avatar_url = u_list[0]
                                        break

                        # Fallback: busca no mapa de espectadores sincronizados que já coletou a URL
                        if not avatar_url and hasattr(self, '_user_avatar_url_map'):
                            avatar_url = self._user_avatar_url_map.get(user_id)
                        if not avatar_url and hasattr(self, '_online_viewers_map'):
                            ov = self._online_viewers_map.get(user_id, {})
                            avatar_url = ov.get('avatar_url') or (ov.get('avatar_urls', [None])[0] if ov.get('avatar_urls') else None)

                        if not avatar_url:
                            self._avatar_b64_cache[user_id] = ''
                            return ''
                        headers = {"User-Agent": "Mozilla/5.0", "Referer": "https://www.tiktok.com/"}
                        async with httpx.AsyncClient(timeout=5.0, headers=headers) as hc:
                            resp = await hc.get(avatar_url)
                            if resp.status_code == 200 and resp.content:
                                b64_png = make_circular_base64_png(resp.content, size=22, border_color="rgba(255, 255, 255, 120)", border_width=1.0)
                                if b64_png:
                                    tag = f"<img src='data:image/png;base64,{b64_png}' width='22' height='22' style='vertical-align:middle;margin-right:4px;'>"
                                else:
                                    raw_b64 = base64.b64encode(resp.content).decode()
                                    ct = resp.headers.get("content-type", "image/jpeg")
                                    tag = f"<img src='data:{ct};base64,{raw_b64}' width='22' height='22' style='vertical-align:middle;margin-right:4px;'>"
                                
                                self._avatar_b64_cache[user_id] = tag
                                # Limpar cache se ficar grande demais (~1000 avatares)
                                if len(self._avatar_b64_cache) > 1000:
                                    keys = list(self._avatar_b64_cache.keys())
                                    for k in keys[:500]:
                                        del self._avatar_b64_cache[k]
                                return tag
                        # Download falhou
                        self._avatar_b64_cache[user_id] = ''
                    except Exception as e:
                        print(f"⚠️ Erro ao baixar avatar ({getattr(user_obj, 'id', user_obj)}): {e}", flush=True)
                        try:
                            uid = str((getattr(user_obj, 'id', None) if not isinstance(user_obj, dict) else user_obj.get('id')) or '')
                            if uid and self._avatar_b64_cache.get(uid) is None:
                                self._avatar_b64_cache[uid] = ''
                        except Exception:
                            pass
                    return ''

                def _get_badge_str(user_obj) -> str:
                    """Retorna HTML com badges oficiais do TikTok (CDN original) ou fallback SVG. Nunca levanta exceção."""
                    try:
                        from utils.badge_manager import badge_manager
                        return badge_manager.get_tiktok_badges_html(user_obj)
                    except Exception:
                        return ''

                def _get_badges_tuple(user_obj) -> tuple[str, str]:
                    """Retorna (prefix_html, suffix_html) com badges oficiais."""
                    try:
                        from utils.badge_manager import badge_manager
                        return badge_manager.get_tiktok_badges_tuple(user_obj)
                    except Exception:
                        return ('', '')

                async def _sync_uptime_background():
                    """Busca uptime em background sem bloquear o event loop de mensagens."""
                    try:
                        import re
                        url = f"https://www.tiktok.com/@{self.username}/live"
                        headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"}
                        async with httpx.AsyncClient(timeout=10.0, headers=headers) as hc:
                            resp = await hc.get(url)
                            if resp.status_code == 200:
                                # FIX #5: Regex aceita 10 a 13 dígitos (suporta timestamps em ms)
                                m = re.search(r'\"(?:startTime|createTime|create_time)\":(\d{10,13})', resp.text)
                                if m:
                                    ts = int(m.group(1))
                                    # Normalizar para segundos se vier em milissegundos
                                    if ts > 9_999_999_999:
                                        ts //= 1000
                                    self._create_time = ts
                                    self._room_info_fetched = True
                                    print(f"✅ Uptime sincronizado via HTML Scraping! (ts={ts})")
                                    
                                m_likes = re.search(r'\"like_count\":\s*(\d+)|\"likeCount\":\s*(\d+)', resp.text)
                                if m_likes and self._total_likes == 0:
                                    self._total_likes = int(m_likes.group(1) or m_likes.group(2))
                                    print(f"✅ Likes iniciais sincronizados via HTML! ({self._total_likes})")
                                    # Força atualização na UI
                                    viewers = getattr(self.client, 'viewer_count', 0)
                                    uptime_s = max(0, int(time.time()) - (self._create_time or int(time.time())))
                                    self.stats_updated.emit(viewers, uptime_s, self._total_likes, getattr(self, '_total_views', 0))
                                    
                                if m: return
                        # Fallback: Web API
                        rid = getattr(self.client, 'room_id', None)
                        r_dict = await self.client.web.fetch_room_info(room_id=rid)
                        if isinstance(r_dict, dict):
                            ct = r_dict.get('create_time') or r_dict.get('createTime') or r_dict.get('start_time')
                            if not ct:
                                room = r_dict.get('room', r_dict.get('data', {}).get('room', {}))
                                if isinstance(room, dict):
                                    ct = room.get('create_time') or room.get('createTime')
                            if ct:
                                v = int(ct)
                                if v > 9_999_999_999: v //= 1000
                                self._create_time = v
                                self._room_info_fetched = True
                                print(f"✅ Uptime sincronizado via Web API! (ts={v})")
                    except:
                        pass

                @self.client.on(LikeEvent)
                async def on_like(event: LikeEvent):
                    self._total_likes = getattr(event, 'total', getattr(event, 'total_likes', self._total_likes))
                    uptime_seconds = int(time.time()) - (self._create_time or int(time.time()))
                    viewers = getattr(self.client, 'viewer_count', 0)
                    self.stats_updated.emit(viewers, max(0, uptime_seconds), self._total_likes, getattr(self, '_total_views', 0))

                @self.client.on(RoomUserSeqEvent)
                async def on_user_seq(event: RoomUserSeqEvent):
                    viewers = getattr(event, 'total', getattr(event, 'viewer_count', getattr(event, 'm_total', 0)))
                    self._total_views = getattr(event, 'total_user', getattr(event, 'total_user_count', getattr(self, '_total_views', 0)))

                    # Watchdog: garante que a tarefa de sincronização de espectadores esteja sempre ativa mesmo em lives longas
                    if self.is_running and getattr(self, '_already_connected', False):
                        sync_t = getattr(self, '_sync_task', None)
                        if sync_t is None or sync_t.done():
                            loop_fn = getattr(self, '_sync_audience_loop_func', None)
                            if loop_fn:
                                self._sync_task = asyncio.create_task(loop_fn())

                    # FIX #2+#3: Sincronização de Uptime com debounce e sem bloquear o event loop
                    # Só dispara a busca se não temos o tempo E se passaram 30s desde a última tentativa
                    now = time.time()
                    if not self._create_time and (now - getattr(self, '_last_uptime_attempt', 0)) > 30:
                        self._last_uptime_attempt = now

                        # Primeiro tenta via objeto interno (instantâneo, sem I/O)
                        try:
                            internal_info = getattr(self.client, 'room_info', None)
                            if internal_info:
                                ct = getattr(internal_info, 'create_time',
                                     getattr(internal_info, 'createTime',
                                     getattr(internal_info, 'create_timestamp',
                                     getattr(internal_info, 'start_time', None))))
                                if ct:
                                    v = int(ct)
                                    if v > 2000000000: v //= 1000
                                    self._create_time = v
                                    self._room_info_fetched = True
                                    print(f"✅ Uptime sincronizado via Canal Binário!")
                        except:
                            pass

                        # Se não achou, dispara o scraping HTTP em tarefa separada (não bloqueia o loop)
                        if not self._create_time:
                            asyncio.create_task(_sync_uptime_background())

                    # Atualiza ranking dos maiores doadores (Top 1..10) para o filtro do TTS
                    try:
                        ranks = getattr(event, 'ranks', None) or getattr(event, 'ranks_list', None) or []
                        if ranks:
                            from utils.tts_engine import register_tiktok_user_roles
                            for idx_r, r_item in enumerate(ranks[:10], start=1):
                                r_user = getattr(r_item, 'user', None) or r_item
                                r_nick = (
                                    getattr(r_user, 'nick_name', None)
                                    or getattr(r_user, 'nickname', None)
                                    or getattr(r_user, 'username', None)
                                    or ""
                                )
                                r_uname = str(getattr(r_user, 'username', None) or getattr(r_user, 'unique_id', None) or "").strip()
                                r_rank = int(getattr(r_item, 'rank', 0) or idx_r)
                                if r_nick or r_uname:
                                    register_tiktok_user_roles(
                                        r_nick or r_uname,
                                        {"username": r_uname, "nickname": r_nick, "top_gifter_rank": r_rank},
                                        partial=True,
                                    )
                    except Exception:
                        pass

                    # Cálculo do uptime
                    current_start = self._create_time or getattr(self, '_start_ts', int(time.time()))
                    uptime_seconds = max(0, int(time.time()) - current_start)
                    self.stats_updated.emit(viewers, uptime_seconds, self._total_likes, getattr(self, '_total_views', 0))



                def _register_tiktok_roles(author_name: str, user_obj):
                    """Extrai e registra atributos do usuário TikTok para filtragem do TTS."""
                    if not author_name or not user_obj:
                        return
                    try:
                        from utils.tts_engine import register_tiktok_user_roles

                        username = str(
                            getattr(user_obj, 'username', None)
                            or getattr(user_obj, 'unique_id', None)
                            or getattr(user_obj, 'display_id', None)
                            or ""
                        ).strip()

                        # Seguidor: verifica tanto user_obj.follow_status quanto follow_info.follow_status (0 = não segue, 1 = segue, 2 = amigo)
                        follow_info = getattr(user_obj, 'follow_info', None)
                        try:
                            fs_root = int(getattr(user_obj, 'follow_status', 0) or 0)
                        except Exception:
                            fs_root = 0
                        try:
                            fs_info = int(getattr(follow_info, 'follow_status', 0) or 0) if follow_info is not None else 0
                        except Exception:
                            fs_info = 0

                        is_follower = bool(
                            getattr(user_obj, 'is_follower', False)
                            or getattr(user_obj, 'is_friend', False)
                            or fs_root in (1, 2)
                            or fs_info in (1, 2)
                        )

                        # Super Fã / Assinante
                        sub_info = getattr(user_obj, 'subscribe_info', None)
                        is_subscriber = bool(
                            getattr(user_obj, 'is_subscribe', False)
                            or (getattr(sub_info, 'is_subscribe', False) if sub_info else False)
                            or (getattr(sub_info, 'is_subscribed_to_anchor', False) if sub_info else False)
                            or (int(getattr(sub_info, 'status', 0) or 0) > 0 if sub_info else False)
                        )

                        # Moderador
                        user_attr = getattr(user_obj, 'user_attr', None)
                        is_moderator = bool(
                            getattr(user_obj, 'is_moderator', False)
                            or (getattr(user_attr, 'is_admin', False) if user_attr else False)
                        )

                        # Membro da equipe / Fã-Clube
                        fans_club = getattr(user_obj, 'fans_club', None)
                        fc_data = getattr(fans_club, 'data', None) if fans_club else None
                        team_level = int(getattr(fc_data, 'level', 0) or 0) if fc_data else 0
                        if not team_level:
                            fc_info = getattr(user_obj, 'fans_club_info', None)
                            if fc_info:
                                team_level = int(getattr(fc_info, 'fans_level', 0) or 0)
                        if not team_level:
                            for m_attr in ('member_level', 'member_rank'):
                                mlvl = getattr(user_obj, m_attr, None)
                                if mlvl is not None and str(mlvl).isdigit() and int(mlvl) > 0:
                                    team_level = int(mlvl)
                                    break
                        if not team_level and fc_data and (getattr(fc_data, 'club_name', '') or '').strip():
                            team_level = 1

                        # Badges nativas via ExtendedUser._get_all_badge_info()
                        try:
                            if hasattr(user_obj, '_get_all_badge_info'):
                                for b_name, b_lvl in user_obj._get_all_badge_info():
                                    b_up = str(b_name).upper()
                                    if b_up in ('ADMIN', 'MODERATOR'):
                                        is_moderator = True
                                    elif 'SUBSCRIBER' in b_up or 'SUPERFAN' in b_up:
                                        is_subscriber = True
                                    elif 'FAN' in b_up:
                                        if str(b_lvl).isdigit():
                                            team_level = max(team_level, int(b_lvl))
                                        else:
                                            team_level = max(team_level, 1)
                        except Exception:
                            pass

                        top_gifter_rank = int(getattr(user_obj, 'top_vip_no', 0) or 0)

                        def _badge_text(b_obj) -> str:
                            parts = []
                            for container in (getattr(b_obj, 'combine', None), b_obj):
                                if not container:
                                    continue
                                t_obj = getattr(container, 'text', None)
                                if t_obj:
                                    pieces = getattr(t_obj, 'pieces', None) or []
                                    parts.extend(str(p) for p in pieces if p is not None)
                                    pat = getattr(t_obj, 'default_pattern', '') or ''
                                    if pat:
                                        parts.append(str(pat))
                                s_val = getattr(container, 'str', '') or ''
                                if s_val:
                                    parts.append(str(s_val))
                            return " ".join(parts).strip()

                        raw_badges = (
                            getattr(user_obj, 'badge_list', None)
                            or getattr(user_obj, 'badges', None)
                            or []
                        )
                        for b in raw_badges:
                            scene_obj = getattr(b, 'scene_type', None) or getattr(b, 'badge_scene', None)
                            scene_name = str(getattr(scene_obj, 'name', '') or scene_obj or '').upper()
                            try:
                                scene_val = int(getattr(scene_obj, 'value', -1))
                            except Exception:
                                scene_val = -1
                            b_text = _badge_text(b)
                            priv_extra = getattr(b, 'privilege_log_extra', None)
                            log_extra = getattr(b, 'log_extra', None)
                            extra_lvl = (
                                (getattr(priv_extra, 'level', None) if priv_extra else None)
                                or (getattr(log_extra, 'level', None) if log_extra else None)
                            )
                            b_lower = f"{scene_name} {b_text} {b}".lower()

                            if scene_name in ('ADMIN', 'MODERATOR') or scene_val == 1 or any(k in b_lower for k in ('moderator', 'moderador', 'admin')):
                                is_moderator = True

                            if scene_name in ('SUBSCRIBER', 'NEW_SUBSCRIBER') or scene_val in (4, 7) or 'superfan' in b_lower or 'subscribe' in b_lower:
                                is_subscriber = True

                            if scene_val == 10 or 'fan' in scene_name.lower():
                                if extra_lvl is not None and str(extra_lvl).isdigit() and int(extra_lvl) > 0:
                                    team_level = max(team_level, int(extra_lvl))
                                else:
                                    m_lvl = re.search(r'(\d+)', b_text)
                                    if m_lvl:
                                        team_level = max(team_level, int(m_lvl.group(1)))
                                    else:
                                        team_level = max(team_level, 1)

                            if scene_val == 6 or 'RANK_LIST' in scene_name or 'rank' in scene_name.lower():
                                m_rk = re.search(r'(?:Nº|NO\.?|TOP|RANK)?\s*(\d+)', b_text, re.IGNORECASE)
                                if m_rk:
                                    rk_val = int(m_rk.group(1))
                                    if rk_val > 0 and (top_gifter_rank == 0 or rk_val < top_gifter_rank):
                                        top_gifter_rank = rk_val

                        register_tiktok_user_roles(author_name, {
                            "username": username,
                            "nickname": author_name,
                            "is_follower": is_follower,
                            "is_subscriber": is_subscriber,
                            "is_moderator": is_moderator,
                            "team_level": team_level,
                            "top_gifter_rank": top_gifter_rank,
                        }, merge=False)
                    except Exception:
                        pass

                def _emit_if_new(author, msg, author_display=None):
                    now = time.time()
                    msg_key = f"{author}::{msg}"  # chave de dedup usa sempre o nome puro
                    
                    if not hasattr(self, "_msg_history_dict"):
                        self._msg_history_dict = {}
                        
                    if msg_key in self._msg_history_dict:
                        # Se a mesma mensagem chegou em menos de 3 segundos, é o bug de evento duplicado da API do TikTok
                        # Se demorou mais que 3 segundos, foi o usuário que digitou novamente de propósito!
                        if now - self._msg_history_dict[msg_key] < 3.0:
                            return
                            
                    self._msg_history_dict[msg_key] = now
                    
                    # Limpa o dicionário de tempos em tempos para não gastar memória RAM
                    if len(self._msg_history_dict) > 100:
                        self._msg_history_dict = {k: v for k, v in self._msg_history_dict.items() if now - v < 10.0}
                    
                    # author_display pode conter <img> de avatar/badges; author é sempre o nome puro
                    emit_author = author_display if author_display is not None else author
                    self.message_received.emit(emit_author, msg, "tiktok")

                # FIX #1: on_comment blindado — nenhuma mensagem se perde silenciosamente
                @self.client.on(CommentEvent)
                async def on_comment(event: CommentEvent):
                    try:
                        raw = (getattr(event, 'comment', None)
                               or getattr(event, 'message', None)
                               or getattr(event, 'text', None)
                               or "")
                        
                        has_emotes = bool(getattr(event, 'emotes', None))
                        
                        # Só descarta se não tiver texto E não tiver emotes customizados
                        if not raw and not has_emotes:
                            return  # Mensagem genuinamente vazia
                        
                        raw = str(raw) if raw else ""
                        
                        # 1. Primeiro converte os emoticons de texto (ex: [laugh], KEKW) no texto puro
                        msg = convert_emoticons(raw)
                        
                        # 2. 🔥 Emojis / Conquistas Customizados do TikTok
                        if getattr(event, 'emotes', None):
                            try:
                                emotes_to_process = []
                                for e in event.emotes:
                                    emote_obj = getattr(e, 'emote', None)
                                    idx = getattr(e, 'index', -1)
                                    if emote_obj:
                                        emotes_to_process.append((idx, emote_obj))
                                
                                if emotes_to_process:
                                    tags_by_idx = {}
                                    append_tags = []
                                    
                                    for idx, emote_obj in emotes_to_process:
                                        img_obj = getattr(emote_obj, 'image', None)
                                        if not img_obj:
                                            continue
                                        urls = getattr(img_obj, 'url_list', [])
                                        if not urls:
                                            continue
                                        
                                        img_url = str(urls[0])
                                        emote_id = str(getattr(emote_obj, 'emote_id', 'unknown'))
                                        
                                        # Roda de forma async (via thread do executor) para não bloquear o loop do TikTok
                                        local_url = await asyncio.get_event_loop().run_in_executor(
                                            None, get_emote_url, img_url, f"ttk_{emote_id}"
                                        )
                                        
                                        if local_url:
                                            img_tag = f"<img src='{local_url}' width='22' height='22' style='vertical-align: middle; margin: 0 1px;'>"
                                            if idx is None or idx < 0 or idx >= len(msg):
                                                append_tags.append(img_tag)
                                            else:
                                                if idx not in tags_by_idx:
                                                    tags_by_idx[idx] = []
                                                tags_by_idx[idx].append(img_tag)
                                    
                                    # Inserir no texto do fim para o começo do texto original para manter posições válidas
                                    sorted_indices = sorted(tags_by_idx.keys(), reverse=True)
                                    for idx in sorted_indices:
                                        tags_str = " ".join(tags_by_idx[idx])
                                        # Se houver placeholder [nome] na posição indicada, substitui até o ']'
                                        if idx < len(msg) and msg[idx] == '[':
                                            end_bracket = msg.find(']', idx)
                                            if end_bracket != -1:
                                                msg = msg[:idx] + tags_str + msg[end_bracket + 1:]
                                                continue
                                        # Caso contrário, insere com espaçamento limpo
                                        p_space = " " if (idx > 0 and msg[idx-1] != ' ') else ""
                                        s_space = " " if (idx < len(msg) and msg[idx] != ' ') else ""
                                        msg = msg[:idx] + p_space + tags_str + s_space + msg[idx:]
                                    
                                    if append_tags:
                                        msg = msg.strip() + " " + " ".join(append_tags)
                                    
                                    # Limpa espaços extras
                                    msg = re.sub(r' +', ' ', msg).strip()
                            except Exception as em_e:
                                print(f"⚠️ Erro ao processar emotes customizados do TikTok: {em_e}")

                        # user / user_info contains the raw proto User
                        user_obj = getattr(event, 'user', None) or getattr(event, 'user_info', None)

                        author = "Usuário"
                        try:
                            if user_obj:
                                author = (getattr(user_obj, 'nick_name', None)
                                          or getattr(user_obj, 'nickname', None)
                                          or getattr(user_obj, 'username', None)
                                          or "Usuário")
                        except:
                            pass

                        # Avatar: instantâneo se já em cache; novo usuário baixa em background para a próxima mensagem
                        avatar_html = ''
                        user_id = ''
                        try:
                            if user_obj:
                                user_id = str(getattr(user_obj, 'id', '') or '')
                                if user_id:
                                    cached = self._avatar_b64_cache.get(user_id, 'NOT_FOUND')
                                    if cached and cached != 'NOT_FOUND':
                                        avatar_html = cached
                                    elif cached == 'NOT_FOUND':
                                        asyncio.create_task(_get_avatar_b64(user_obj))
                                        avatar_html = ''
                                    elif cached is None:
                                        avatar_html = ''
                        except Exception:
                            pass

                        # Badges usando parsing completo de níveis e ícones oficiais
                        prefix_badges = ''
                        suffix_badges = ''
                        try:
                            if user_obj:
                                prefix_badges, suffix_badges = _get_badges_tuple(user_obj)
                        except Exception:
                            pass

                        # author_display: avatar + badges antes (nível, fã-clube) + nome + badges depois (top gifter #1)
                        author_display = f"{avatar_html}{prefix_badges}{author}{suffix_badges}" if (avatar_html or prefix_badges or suffix_badges) else None

                        print(f"[TikTok] {author}: {msg[:50]}...", flush=True)
                        _register_tiktok_roles(author, user_obj)
                        _emit_if_new(author, msg, author_display=author_display)
                    except Exception as e:
                        print(f"⚠️ on_comment erro: {e}")

                # FIX #2: Capturar CommentsEvent — algumas mensagens vêm por este evento
                if CommentsEvent is not None:
                    @self.client.on(CommentsEvent)
                    async def on_comments(event: CommentsEvent):
                        """Captura mensagens que vêm pelo CommentsEvent em vez de CommentEvent."""
                        try:
                            raw = (getattr(event, 'comment', None)
                                   or getattr(event, 'message', None)
                                   or getattr(event, 'text', None)
                                   or getattr(event, 'content', None)
                                   or "")
                            if not raw:
                                return
                            msg = convert_emoticons(str(raw))

                            author = "Usuário"
                            ui = getattr(event, 'user', None) or getattr(event, 'user_info', None)
                            if ui:
                                author = (getattr(ui, 'nick_name', None)
                                          or getattr(ui, 'nickname', None)
                                          or getattr(ui, 'username', None)
                                          or "Usuário")

                            print(f"[TikTok-Comments] {author}: {msg[:50]}...", flush=True)
                            _register_tiktok_roles(author, ui)
                            _emit_if_new(author, msg)
                        except Exception as e:
                            print(f"⚠️ on_comments erro: {e}")

                # FIX #3: Capturar BarrageEvent — mensagens do tipo "barrage" (comuns em lives populares)
                @self.client.on(BarrageEvent)
                async def on_barrage(event: BarrageEvent):
                    """Captura mensagens do tipo barrage (ignora eventos do sistema como animações)."""
                    try:
                        raw = (getattr(event, 'content', None)
                               or getattr(event, 'comment', None)
                               or getattr(event, 'message', None)
                               or getattr(event, 'text', None)
                               or "")
                        if not raw:
                            return

                        msg_str = str(raw)

                        # IGNORAR eventos do sistema (animações, notificações, etc.)
                        system_patterns = [
                            'join_animation', 'pm_mt_alp', 'Text(key=', 'default_pattern',
                            'TextFormat', 'color=', 'font_size', 'weight=',
                            'SystemMessage', 'Notification', 'WelcomeEvent',
                            # Padrões de superfã e fã-clube — tratados por handlers dedicados
                            'ttlive_superfan', 'superfan', 'fan_club', 'fans_club',
                            'subscribe_notify', 'sub_notify',
                        ]
                        if any(p.lower() in msg_str.lower() for p in system_patterns):
                            return  # Ignorar mensagens do sistema

                        # Só processar se parecer uma mensagem de chat real
                        if len(msg_str) < 1 or msg_str.startswith('{') or msg_str.startswith('['):
                            return

                        msg = convert_emoticons(msg_str)

                        author = "Usuário"
                        ui = getattr(event, 'user', None) or getattr(event, 'user_info', None) or getattr(event, 'from_user', None)
                        if ui:
                            author = (getattr(ui, 'nick_name', None)
                                      or getattr(ui, 'nickname', None)
                                      or getattr(ui, 'username', None)
                                      or "Usuário")

                        print(f"[TikTok-Barrage] {author}: {msg[:50]}...", flush=True)
                        _register_tiktok_roles(author, ui)
                        _emit_if_new(author, msg)
                    except Exception as e:
                        print(f"⚠️ on_barrage erro: {e}")

                # FIX #4: Capturar EcBarrageEvent — outro tipo de mensagem barrage
                if EcBarrageEvent is not None:
                    @self.client.on(EcBarrageEvent)
                    async def on_ec_barrage(event: EcBarrageEvent):
                        """Captura mensagens do tipo EcBarrage (ignora eventos do sistema)."""
                        try:
                            raw = (getattr(event, 'content', None)
                                   or getattr(event, 'comment', None)
                                   or getattr(event, 'message', None)
                                   or getattr(event, 'text', None)
                                   or "")
                            if not raw:
                                return

                            msg_str = str(raw)

                            # IGNORAR eventos do sistema
                            system_patterns = [
                                'join_animation', 'pm_mt_alp', 'Text(key=', 'default_pattern',
                                'TextFormat', 'color=', 'font_size', 'weight=',
                                'SystemMessage', 'Notification', 'WelcomeEvent',
                                # Padrões de superfã e fã-clube — tratados por handlers dedicados
                                'ttlive_superfan', 'superfan', 'fan_club', 'fans_club',
                                'subscribe_notify', 'sub_notify',
                            ]
                            if any(p.lower() in msg_str.lower() for p in system_patterns):
                                return

                            # Só processar se parecer uma mensagem de chat real
                            if len(msg_str) < 1 or msg_str.startswith('{') or msg_str.startswith('['):
                                return

                            msg = convert_emoticons(msg_str)

                            author = "Usuário"
                            ui = getattr(event, 'user', None) or getattr(event, 'user_info', None)
                            if ui:
                                author = (getattr(ui, 'nick_name', None)
                                          or getattr(ui, 'nickname', None)
                                          or getattr(ui, 'username', None)
                                          or "Usuário")

                            print(f"[TikTok-EC] {author}: {msg[:50]}...", flush=True)
                            _register_tiktok_roles(author, ui)
                            _emit_if_new(author, msg)
                        except Exception as e:
                            print(f"⚠️ on_ec_barrage erro: {e}")



                # Handler para UnknownEvent - captura mensagens não reconhecidas pela lib
                @self.client.on(UnknownEvent)
                async def on_unknown(event: UnknownEvent):
                    """Captura eventos desconhecidos que podem ser mensagens perdidas."""
                    try:
                        # Verificar se tem conteúdo de texto potencial
                        has_text = False
                        text_content = ""

                        for attr in ['content', 'comment', 'message', 'text', 'body']:
                            try:
                                val = getattr(event, attr, None)
                                if val and isinstance(val, str) and len(val) > 0:
                                    has_text = True
                                    text_content = val
                                    break
                            except:
                                pass

                        if has_text:
                            print(f"[UNKNOWN] Mensagem em evento desconhecido: {text_content[:50]}...")
                    except Exception:
                        pass

                @self.client.on(EmoteChatEvent)
                async def on_emote_chat(event: EmoteChatEvent):
                    """Captura mensagens de usuários que usam emotes especiais (comum em inscritos)."""
                    try:
                        raw = getattr(event, 'comment', None) or getattr(event, 'message', None)
                        emote_obj = getattr(event, 'emote', None)
                        
                        if not raw and emote_obj:
                            img_obj = getattr(emote_obj, 'image', None)
                            urls = getattr(img_obj, 'url_list', []) if img_obj else []
                            if urls:
                                img_url = str(urls[0])
                                emote_id = str(getattr(emote_obj, 'emote_id', 'unknown'))
                                local_url = await asyncio.get_event_loop().run_in_executor(
                                    None, get_emote_url, img_url, f"ttk_{emote_id}"
                                )
                                if local_url:
                                    raw = f"<img src='{local_url}' width='22' height='22' style='vertical-align: middle; margin: 0 1px;'>"
                            if not raw:
                                raw = f"[{getattr(emote_obj, 'emote_id', 'emote')}]"
                        
                        if not raw: return
                        
                        msg = convert_emoticons(str(raw))
                        author = "Usuário"
                        ui = getattr(event, 'user', None) or getattr(event, 'user_info', None)
                        if ui:
                            author = (getattr(ui, 'nick_name', None) or getattr(ui, 'nickname', None) or getattr(ui, 'username', None) or "Usuário")
                        
                        _emit_if_new(author, msg)
                    except Exception as e:
                        print(f"⚠️ on_emote_chat erro: {e}")

                @self.client.on(SocialEvent)
                async def on_social(event: SocialEvent):
                    """Intercepta eventos sociais que aparecem como mensagens no chat nativo."""
                    try:
                        author = getattr(event.user, 'nickname', getattr(event.user, 'nick_name', "Usuário"))
                        display_type = getattr(event, 'display_type', "")
                        if "follow" in display_type.lower():
                            msg = get_translation("follow_started", self.language)
                            self.message_received.emit(author, msg, "tiktok_event")
                        elif "share" in display_type.lower():
                            msg = get_translation("share_transmitted", self.language)
                            self.message_received.emit(author, msg, "tiktok_event")
                    except:
                        pass

                @self.client.on(GiftEvent)
                async def on_gift(event: GiftEvent):
                    """Exibe presentes do TikTok com avatar + nome + badges + ícone do presente."""
                    try:
                        if event.streaking:
                            return

                        user_obj = getattr(event, 'user', None)
                        author = "Usuário"
                        if user_obj:
                            author = getattr(user_obj, 'nickname', getattr(user_obj, 'nick_name', "Usuário"))
                        gift_name  = getattr(event.gift, 'name', None) or "Presente"
                        gift_count = getattr(event, 'repeat_count', 1) or getattr(event.gift, 'repeat_count', 1) or 1

                        # Avatar do usuário
                        avatar_html = ''
                        user_id = ''
                        if user_obj:
                            user_id = str(getattr(user_obj, 'id', '') or '')
                            if user_id:
                                cached = self._avatar_b64_cache.get(user_id, 'NOT_FOUND')
                                if cached and cached != 'NOT_FOUND':
                                    avatar_html = cached
                                elif cached == 'NOT_FOUND':
                                    asyncio.create_task(_get_avatar_b64(user_obj))
                                    avatar_html = ''
                                elif cached is None:
                                    avatar_html = ''

                        # Badges
                        prefix_badges = ''
                        suffix_badges = ''
                        if user_obj:
                            try:
                                prefix_badges, suffix_badges = _get_badges_tuple(user_obj)
                            except:
                                pass

                        author_display = f"{avatar_html}{prefix_badges}{author}{suffix_badges}" if (avatar_html or prefix_badges or suffix_badges) else author

                        # Busca o ícone no cache ou baixa rápido (com fallback garantido para nunca falhar)
                        icon_html = await _get_gift_icon_html(gift_name, getattr(event, 'gift', None))

                        msg = get_translation("gift_sent_multiple", self.language, gift_name, icon_html, gift_count)
                        self.message_received.emit(author_display, msg, "tiktok_event")

                        # Emite evento estruturado para a aba dedicada de presentes
                        gift_event_data = {
                            "user": author,
                            "display_id": getattr(user_obj, 'unique_id', getattr(user_obj, 'display_id', '')),
                            "author_display": author_display,
                            "avatar_html": avatar_html,
                            "prefix_badges": prefix_badges,
                            "suffix_badges": suffix_badges,
                            "gift_name": gift_name,
                            "gift_count": gift_count,
                            "diamond_count": getattr(getattr(event, 'gift', None), 'diamond_count', 0) or 0,
                            "icon_html": icon_html,
                            "platform": "tiktok",
                            "timestamp": time.time(),
                        }
                        print(f"[Presentes] 🎁 Emitindo gift_received: {author} → {gift_name} x{gift_count}", flush=True)
                        self.gift_received.emit(gift_event_data)

                    except Exception as e:
                        print(f"⚠️ Erro ao processar presente: {e}")
                        import traceback; traceback.print_exc()


                @self.client.on(FollowEvent)
                async def on_follow(event: FollowEvent):
                    try:
                        user_obj = getattr(event, 'user', None)
                        author = getattr(event.user, 'nickname', getattr(event.user, 'nick_name', "Usuário"))
                        avatar_html = ''
                        if user_obj:
                            from utils.tts_engine import register_tiktok_user_roles
                            register_tiktok_user_roles(author, {"is_follower": True}, partial=True)
                            avatar_html = await _get_avatar_b64(user_obj)
                        author_display = f"{avatar_html}{author}" if avatar_html else author
                        msg = get_translation("follow_started", self.language)
                        self.message_received.emit(author_display, msg, "tiktok_event")
                    except:
                        pass

                @self.client.on(ShareEvent)
                async def on_share(event: ShareEvent):
                    try:
                        user_obj = getattr(event, 'user', None)
                        author = getattr(event.user, 'nickname', getattr(event.user, 'nick_name', "Usuário"))
                        avatar_html = ''
                        if user_obj:
                            from utils.tts_engine import register_tiktok_user_roles
                            register_tiktok_user_roles(author, {"is_follower": True}, partial=True)
                            avatar_html = await _get_avatar_b64(user_obj)
                        author_display = f"{avatar_html}{author}" if avatar_html else author
                        msg = get_translation("share_transmitted", self.language)
                        self.message_received.emit(author_display, msg, "tiktok_event")
                    except:
                        pass

                # ── Novos eventos: Fã-clube, Super Fã, Notificações de sala ─────────────

                if SubNotifyEvent is not None:
                    @self.client.on(SubNotifyEvent)
                    async def on_sub_notify(event: SubNotifyEvent):
                        """Fã-clube: entrada e milestones de meses (SubNotifyEvent)."""
                        try:
                            user_obj = getattr(event, 'user', None)
                            author = "Usuário"
                            if user_obj:
                                author = (getattr(user_obj, 'nickname', None)
                                          or getattr(user_obj, 'nick_name', None)
                                          or "Usuário")

                            # Número de meses no fã-clube
                            sub_month = getattr(event, 'sub_month', 0) or 0

                            # Avatar
                            avatar_html = ''
                            if user_obj:
                                avatar_html = await _get_avatar_b64(user_obj)
                            author_display = f"{avatar_html}{author}" if avatar_html else author

                            # Ícone de fã-clube local
                            fan_icon_path = resource_path('assets/tiktok_fan.svg').replace('\\', '/')
                            fan_icon = (f"<img src='file:///{fan_icon_path}' "
                                        f"width='18' height='18' "
                                        f"style='vertical-align:middle;margin-right:3px;'>")

                            if sub_month and int(sub_month) > 0:
                                n = int(sub_month)
                                # Singular/plural por idioma
                                if self.language == "en":
                                    unit = "month" if n == 1 else "months"
                                else:  # pt-br e outros
                                    unit = "mês" if n == 1 else "meses"
                                time_str = f"{n} {unit}"
                                msg = get_translation("fan_club_months", self.language, fan_icon, time_str)
                            else:
                                msg = get_translation("fan_club_joined", self.language, fan_icon)

                            self.message_received.emit(author_display, msg, "tiktok_event")
                        except Exception as e:
                            print(f"⚠️ on_sub_notify erro: {e}")

                if SuperFanEvent is not None:
                    @self.client.on(SuperFanEvent)
                    async def on_super_fan(event: SuperFanEvent):
                        """Usuário se torna super fã (SuperFanEvent)."""
                        try:
                            user_obj = getattr(event, 'user', None)
                            author = "Usuário"
                            if user_obj:
                                author = (getattr(user_obj, 'nickname', None)
                                          or getattr(user_obj, 'nick_name', None)
                                          or "Usuário")

                            avatar_html = ''
                            if user_obj:
                                avatar_html = await _get_avatar_b64(user_obj)
                            author_display = f"{avatar_html}{author}" if avatar_html else author

                            fan_icon_path = resource_path('assets/tiktok_fan.svg').replace('\\', '/')
                            fan_icon = (f"<img src='file:///{fan_icon_path}' "
                                        f"width='18' height='18' "
                                        f"style='vertical-align:middle;margin-right:3px;'>")
                            msg = get_translation("super_fan_became", self.language, fan_icon)
                            self.message_received.emit(author_display, msg, "tiktok_event")
                        except Exception as e:
                            print(f"⚠️ on_super_fan erro: {e}")

                if SuperFanJoinEvent is not None:
                    @self.client.on(SuperFanJoinEvent)
                    async def on_super_fan_join(event: SuperFanJoinEvent):
                        """Super fã entrou na live (SuperFanJoinEvent)."""
                        try:
                            user_obj = getattr(event, 'user', None)
                            author = "Usuário"
                            if user_obj:
                                author = (getattr(user_obj, 'nickname', None)
                                          or getattr(user_obj, 'nick_name', None)
                                          or "Usuário")

                            avatar_html = ''
                            if user_obj:
                                avatar_html = await _get_avatar_b64(user_obj)
                            author_display = f"{avatar_html}{author}" if avatar_html else author

                            fan_icon_path = resource_path('assets/tiktok_fan.svg').replace('\\', '/')
                            fan_icon = (f"<img src='file:///{fan_icon_path}' "
                                        f"width='18' height='18' "
                                        f"style='vertical-align:middle;margin-right:3px;'>")
                            msg = get_translation("super_fan_joined", self.language, fan_icon)
                            self.message_received.emit(author_display, msg, "tiktok_event")
                        except Exception as e:
                            print(f"⚠️ on_super_fan_join erro: {e}")

                if RoomNotifyEvent is not None:
                    @self.client.on(RoomNotifyEvent)
                    async def on_room_notify(event: RoomNotifyEvent):
                        """Notificações de sala: conquistas, minutos assistidos, etc. (RoomNotifyEvent)."""
                        try:
                            user_obj = getattr(event, 'user', None)
                            author = "Usuário"
                            if user_obj:
                                author = (getattr(user_obj, 'nickname', None)
                                          or getattr(user_obj, 'nick_name', None)
                                          or "Usuário")

                            # O conteúdo vem no campo 'content' como texto plano
                            content = str(getattr(event, 'content', '') or '').strip()
                            if not content:
                                return  # Sem conteúdo, ignora

                            # Filtra HTML cru e padrões proto que não são mensagens reais
                            skip_patterns = ['<img', 'Text(key=', 'TextFormat', 'display_type', 'schema=']
                            if any(p in content for p in skip_patterns):
                                return

                            avatar_html = ''
                            if user_obj:
                                avatar_html = await _get_avatar_b64(user_obj)
                            author_display = f"{avatar_html}{author}" if avatar_html else author

                            # Ícone genérico de notificação (estrela/conquista)
                            star_path = resource_path('assets/tiktok_fan.svg').replace('\\', '/')
                            star_icon = (f"<img src='file:///{star_path}' "
                                         f"width='16' height='16' "
                                         f"style='vertical-align:middle;margin-right:3px;'>")

                            msg = f"{star_icon} {content}"
                            self.message_received.emit(author_display, msg, "tiktok_event")
                        except Exception as e:
                            print(f"⚠️ on_room_notify erro: {e}")

                @self.client.on(LikeEvent)
                async def on_like(event: LikeEvent):
                    pass

                @self.client.on(JoinEvent)
                async def on_join(event: JoinEvent):
                    """Handler para entrada de usuários (JoinEvent)"""
                    try:
                        # Extrai o nickname do usuário que entrou
                        author = getattr(event.user, 'nickname', getattr(event.user, 'nick_name', "Usuário"))
                        # Emitimos o sinal que a UI usa para mostrar a notificação lateral
                        self.user_joined.emit(author, "tiktok")
                    except:
                        pass

                @self.client.on(ConnectEvent)
                async def on_connect(event: ConnectEvent):
                    self._connected_event.set()
                    self._reconnect_attempts = 0
                    self.status_changed.emit(True)
                    if hasattr(self.client, 'room_id') and self.client.room_id:
                        try:
                            self._cached_room_id = int(self.client.room_id)
                            self._cached_username = str(self.username).lower().strip('@')
                        except Exception:
                            pass
                    if not self._already_connected:
                        msg = get_translation("tiktok_connected", self.language, username=self.username)
                        self.message_received.emit(get_translation("tiktok_connect_attempt", self.language), msg, "system")
                        self._already_connected = True
                    
                    # Marca o timestamp de conexão para backup do uptime
                    self._start_ts = int(time.time())
                    
                    # Dispara busca de presentes e detalhes da sala em background sem travar o on_connect
                    asyncio.create_task(_build_gift_cache())
                    asyncio.create_task(_init_room_details())

                    # Inicia o loop contínuo de sincronização de espectadores imediatamente
                    sync_t = getattr(self, '_sync_task', None)
                    if sync_t is None or sync_t.done():
                        self._sync_task = asyncio.create_task(_sync_online_audience_loop())

                async def _init_room_details():
                    try:
                        rid = getattr(self.client, 'room_id', None)
                        if not rid and hasattr(self.client, 'room_info') and self.client.room_info:
                            rid = getattr(self.client.room_info, 'id', None)
                        r_dict = await self.client.web.fetch_room_info(room_id=rid)
                        if isinstance(r_dict, dict):
                            # --- Uptime ---
                            if not self._create_time:
                                ct = r_dict.get('create_time') or r_dict.get('createTime') or r_dict.get('start_time')
                                if not ct:
                                    room = r_dict.get('room', r_dict.get('data', {}).get('room', {}))
                                    if isinstance(room, dict):
                                        ct = room.get('create_time') or room.get('createTime')
                                if ct:
                                    ts = int(ct)
                                    if ts > 9_999_999_999:
                                        ts //= 1000
                                    self._create_time = ts
                                    self._room_info_fetched = True
                                    print(f"✅ Uptime sincronizado no ConnectEvent! (ts={ts})")

                            # --- Likes iniciais ---
                            if self._total_likes == 0:
                                likes_val = (
                                    r_dict.get('like_count')
                                    or r_dict.get('total_like_count')
                                    or r_dict.get('likeCount')
                                )
                                if not likes_val:
                                    room_obj = r_dict.get('room', r_dict.get('data', {}).get('room', {}))
                                    if isinstance(room_obj, dict):
                                        likes_val = (
                                            room_obj.get('like_count')
                                            or room_obj.get('total_like_count')
                                            or room_obj.get('likeCount')
                                        )
                                if not likes_val:
                                    stats_obj = r_dict.get('stats', r_dict.get('data', {}).get('stats', {}))
                                    if isinstance(stats_obj, dict):
                                        likes_val = stats_obj.get('likeCount') or stats_obj.get('like_count') or stats_obj.get('total_like_count')
                                if likes_val:
                                    self._total_likes = int(likes_val)
                                    print(f"✅ Likes iniciais carregados: {self._total_likes}")
                                    viewers = getattr(self.client, 'viewer_count', 0)
                                    uptime_s = max(0, int(time.time()) - (self._create_time or int(time.time())))
                                    self.stats_updated.emit(viewers, uptime_s, self._total_likes, getattr(self, '_total_views', 0))

                            # Extrai IDs do streamer para sincronização contínua de espectadores
                            owner = r_dict.get('owner', {}) if isinstance(r_dict, dict) else {}
                            self._anchor_id = owner.get('id', '') or owner.get('id_str', '')
                            self._sec_anchor_id = owner.get('sec_uid', '')
                            sync_t = getattr(self, '_sync_task', None)
                            if sync_t is None or sync_t.done():
                                self._sync_task = asyncio.create_task(_sync_online_audience_loop())
                    except Exception as e_room:
                        print(f"⚠️ Erro ao buscar room_info no connect: {e_room}")
                        # Mesmo com erro, garante que o loop de espectadores esteja rodando
                        sync_t = getattr(self, '_sync_task', None)
                        if sync_t is None or sync_t.done():
                            self._sync_task = asyncio.create_task(_sync_online_audience_loop())

                async def _sync_online_audience_loop():
                    """Busca a lista completa de todos os espectadores online via webcast API.

                    Requer autenticação TikTok (sessionid). Atualiza sessionid dinamicamente
                    caso o usuário faça login após o aplicativo já ter iniciado.
                    Blindado com auto-recuperação contínua.
                    """
                    _auth_warned = False
                    while self.is_running:
                        try:
                            if not getattr(self, '_already_connected', False):
                                await asyncio.sleep(2.0)
                                continue

                            # Atualiza session_id dinamicamente das configurações
                            curr_session_id = None
                            try:
                                from core.settings_manager import SettingsManager
                                curr_session_id = SettingsManager().settings.get('tiktok_session_id', '') or session_id
                            except Exception:
                                curr_session_id = session_id

                            if not curr_session_id:
                                if not _auth_warned:
                                    print(
                                        "ℹ️ [Espectadores] Sem login TikTok — faça login em Configurações → TikTok para ver os espectadores online.",
                                        flush=True
                                    )
                                    _auth_warned = True
                                await asyncio.sleep(6.0)
                                continue

                            rid = getattr(self.client, 'room_id', None)
                            if not rid and hasattr(self.client, 'room_info') and self.client.room_info:
                                rid = getattr(self.client.room_info, 'id', None)

                            if not getattr(self, '_anchor_id', None) and self.client:
                                try:
                                    if not rid:
                                        rid = await self.client.web.fetch_room_id_from_api(self.username)
                                    if rid:
                                        r_dict = await self.client.web.fetch_room_info(room_id=rid)
                                        if isinstance(r_dict, dict):
                                            owner = r_dict.get('owner', {})
                                            self._anchor_id = owner.get('id', '') or owner.get('id_str', '')
                                            self._sec_anchor_id = owner.get('sec_uid', '')
                                except Exception:
                                    pass

                            if not rid or not getattr(self, '_anchor_id', None):
                                await asyncio.sleep(3.0)
                                continue

                            url = f"https://webcast.tiktok.com/webcast/ranklist/online_audience/?aid=1988&device_platform=web_pc&room_id={rid}&anchor_id={self._anchor_id}&sec_anchor_id={getattr(self, '_sec_anchor_id', '')}"
                            headers = {
                                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
                                "Referer": f"https://www.tiktok.com/@{self.username}/live"
                            }
                            cookies = {'sessionid': curr_session_id}
                            try:
                                async with httpx.AsyncClient(headers=headers, cookies=cookies, timeout=8.0) as hc:
                                    resp = await hc.get(url)

                                    if resp.status_code in (401, 403):
                                        if not _auth_warned:
                                            print(
                                                "ℹ️ [Espectadores] A aba de usuários online requer login TikTok. "
                                                "Faça login em Configurações → TikTok para ver a lista completa.",
                                                flush=True
                                            )
                                            _auth_warned = True
                                        await asyncio.sleep(30.0)
                                        continue

                                    if resp.status_code == 200:
                                        try:
                                            data = resp.json()
                                        except Exception:
                                            await asyncio.sleep(4.0)
                                            continue

                                        d = data.get('data', {})
                                        ranks = d.get('ranks', [])

                                        if not ranks:
                                            await asyncio.sleep(4.0)
                                            continue

                                        _auth_warned = False
                                        viewers_list = []
                                        total_in_room = d.get('total', 0)

                                        for idx, rk in enumerate(ranks):
                                            user = rk.get('user', {})
                                            if not user:
                                                continue
                                            user_id = str(user.get('id', '') or '')
                                            nickname = str(user.get('nickname', '') or user.get('nick_name', '') or user.get('display_id', '') or 'Usuário')
                                            display_id = str(user.get('display_id', '') or user.get('unique_id', '') or '')
                                            score = rk.get('score', 0)
                                            rank_num = idx + 1

                                            avatar_urls = []
                                            for av_field in ['avatar_thumb', 'avatar_medium', 'avatar_large', 'avatar_168x168', 'avatar_300x300', 'avatar_jpg']:
                                                av_obj = user.get(av_field)
                                                if av_obj:
                                                    if isinstance(av_obj, dict):
                                                        u_list = av_obj.get('url_list') or av_obj.get('urls_list') or []
                                                        for u in u_list:
                                                            if u and u not in avatar_urls:
                                                                avatar_urls.append(u)
                                                    elif isinstance(av_obj, list):
                                                        for u in av_obj:
                                                            if u and isinstance(u, str) and u.startswith('http') and u not in avatar_urls:
                                                                avatar_urls.append(u)
                                                    elif isinstance(av_obj, str) and av_obj.startswith('http'):
                                                        if av_obj not in avatar_urls:
                                                            avatar_urls.append(av_obj)

                                            avatar_url = avatar_urls[0] if avatar_urls else ''

                                            viewers_list.append({
                                                'rank': rank_num,
                                                'user_id': user_id,
                                                'nickname': nickname,
                                                'display_id': display_id,
                                                'score': score,
                                                'avatar_url': avatar_url,
                                                'avatar_urls': avatar_urls,
                                                'total_online': total_in_room
                                            })

                                        if viewers_list and self.is_running and getattr(self, '_already_connected', False):
                                            self.viewers_list_updated.emit(viewers_list)

                            except httpx.TimeoutException:
                                pass
                            except httpx.RequestError:
                                pass
                        except asyncio.CancelledError:
                            break
                        except Exception:
                            pass
                        await asyncio.sleep(4.0)

                self._sync_audience_loop_func = _sync_online_audience_loop

                @self.client.on(DisconnectEvent)
                async def on_disconnect(event: DisconnectEvent):
                    if self.is_running:
                        self.status_changed.emit(False)
                        self._already_connected = False

                self._connected_event = asyncio.Event()
                if self._reconnect_attempts == 0:
                    self.message_received.emit(
                        get_translation("tiktok_connect_attempt", self.language),
                        get_translation("tiktok_attempting", self.language, username=self.username),
                        "system"
                    )

                # Retry rápido para absorver flutuações temporárias do WAF/JSON do TikTok sem poluir o chat
                for attempt in range(3):
                    try:
                        start_kwargs = {}
                        current_user_clean = str(self.username).lower().strip('@')
                        if getattr(self, '_cached_room_id', None) and getattr(self, '_cached_username', None) == current_user_clean:
                            start_kwargs['room_id'] = self._cached_room_id
                        self._loop_task = await self.client.start(**start_kwargs)
                        break
                    except Exception as e_start:
                        err_text = str(e_start).lower()
                        # Se a sessão for inválida/expirada ou canal inexistente/offline, não faz retentativa imediata para não queimar rate limit
                        if any(k in err_text for k in [
                            "sessionid invalid",
                            "no tiktok session is currently available",
                            "session is currently available",
                            "session invalid",
                            "session expired",
                            "sessionid expired",
                            "invalid session",
                            "sessionid_invalid"
                        ]):
                            raise e_start
                        if any(k in err_text for k in ["not capable", "never gone live", "not going live", "does not exist", "not found", "offline"]):
                            raise e_start
                        if attempt < 2 and self.is_running:
                            print(f"[TikTok] Tentativa {attempt + 1}/3 de conexão falhou ({e_start}). Tentando novamente em 2s...", flush=True)
                            self._cached_room_id = None
                            await asyncio.sleep(2.0)
                        else:
                            raise e_start
                try:
                    await asyncio.wait_for(self._connected_event.wait(), timeout=35.0)
                except asyncio.TimeoutError:
                    if self.is_running:
                        self.status_changed.emit(False)
                        self.message_received.emit(
                            get_translation("tiktok_connect_attempt", self.language),
                            get_translation("tiktok_error", self.language, error="Timeout connecting to TikTok."),
                            "system"
                        )
                    await self.client.disconnect()
                    return
                try:
                    await self._loop_task
                except asyncio.CancelledError:
                    pass

                if self.is_running:
                    self.status_changed.emit(False)
                    self.message_received.emit(
                        get_translation("tiktok_connect_attempt", self.language),
                        get_translation("tiktok_disconnected", self.language),
                        "system"
                    )

            except Exception as e:
                error_str = str(e).lower()
                if self.is_running:
                    with open('tiktok_exe_error.log', 'a', encoding='utf-8') as f:
                        f.write(f"--- {time.strftime('%Y-%m-%d %H:%M:%S')} ---\n")
                        f.write(traceback.format_exc())
                        f.write("\n")

                # 1. Tratamento automático e robusto para Session ID expirado, revogado ou inválido
                is_session_expired = any(k in error_str for k in [
                    "sessionid invalid",
                    "no tiktok session is currently available",
                    "session is currently available",
                    "session invalid",
                    "session expired",
                    "sessionid expired",
                    "invalid session",
                    "sessionid_invalid"
                ])
                if is_session_expired:
                    print("[TikTok] ⚠️ Detectada sessão do TikTok inválida/revogada. Excluindo Session ID e reconectando em modo visitante...", flush=True)
                    # 1.1 Exclui automaticamente o session ID revogado/expirado das configurações
                    try:
                        from core.settings_manager import SettingsManager
                        sm = SettingsManager()
                        sm.settings["tiktok_session_id"] = ""
                        sm.save_settings()
                        print("[TikTok] ✅ Session ID removido com sucesso de settings.json.", flush=True)
                    except Exception as ex_clean:
                        print(f"[TikTok] Erro ao remover session_id: {ex_clean}", flush=True)

                    # 1.2 Avisa o usuário de forma clara e visível no chat
                    if self.is_running:
                        msg_aviso = get_translation("tiktok_session_expired", self.language)
                        self.message_received.emit(
                            get_translation("tiktok_connect_attempt", self.language),
                            msg_aviso,
                            "system"
                        )

                    # 1.3 Limpa caches e retorna sinal para reconectar imediatamente sem sessão
                    self._cached_room_id = None
                    self._reconnect_attempts = 0
                    if self.is_running:
                        return "reconnect_without_session"

                elif "rate_limit_account_minute" in error_str:
                    self._rate_limited = True
                    if self.is_running:
                        self.status_changed.emit(False)
                        msg = get_translation("tiktok_rate_limited_minute", self.language, username=self.username)
                        self.message_received.emit(get_translation("tiktok_connect_attempt", self.language), msg, "system")
                    self.is_running = False

                elif "429" in error_str or "rate_limit" in error_str or "too many connections" in error_str:
                    self._rate_limited = True
                    if self.is_running:
                        self.status_changed.emit(False)
                        msg = get_translation("tiktok_rate_limited", self.language, username=self.username, error=str(e)[:100])
                        self.message_received.emit(get_translation("tiktok_connect_attempt", self.language), msg, "system")
                    self.is_running = False


                elif ("not capable" in error_str
                      or "never gone live" in error_str
                      or "not going live" in error_str
                      or "does not exist" in error_str
                      or "not found" in error_str
                      or "userunavailable" in error_str):
                    # Usuário não existe ou nunca foi ao vivo — não adianta reconectar
                    if self.is_running:
                        self.status_changed.emit(False)
                        msg = get_translation("tiktok_not_found", self.language, username=self.username)
                        self.message_received.emit(get_translation("tiktok_connect_attempt", self.language), msg, "system")
                    self.is_running = False
                elif ("offline" in error_str
                      or "room_id" in error_str
                      or "has ended" in error_str
                      or "is over" in error_str
                      or "live has ended" in error_str):
                    # Canal existe mas está offline no momento
                    self._cached_room_id = None
                    if self.is_running:
                        self.status_changed.emit(False)
                        msg = get_translation("tiktok_offline", self.language, username=self.username)
                        self.message_received.emit(get_translation("tiktok_connect_attempt", self.language), msg, "system")
                    self.is_running = False
                elif self.is_running:
                    self.status_changed.emit(False)
                    if "expecting value" in error_str or "sigi_state" in error_str:
                        if self._reconnect_attempts >= 5:
                            msg = "Dificuldade ao estabelecer conexão com o TikTok. Verifique se a live está pública e ativa."
                            self.message_received.emit(get_translation("tiktok_connect_attempt", self.language), msg, "system")
                        else:
                            print(f"[TikTok] Handshake temporário com TikTok falhou ({e}). Reconectando em 5s...", flush=True)
                    else:
                        msg = get_translation("tiktok_error", self.language, error=str(e))
                        self.message_received.emit(get_translation("tiktok_connect_attempt", self.language), msg, "system")
            finally:
                if self.client:
                    try:
                        await self.client.disconnect()
                    except Exception:
                        pass
                self.client = None

        async def run_tiktok():
            while self.is_running:
                res = await run_tiktok_once()
                if res == "reconnect_without_session":
                    if self.is_running:
                        print("[TikTok] Conectando imediatamente em modo visitante (sem autenticação)...", flush=True)
                        await asyncio.sleep(0.5)
                        continue
                if self.is_running and not self._rate_limited:
                    self._reconnect_attempts += 1
                    if self._reconnect_attempts > 5:
                        self.is_running = False
                        self.status_changed.emit(False)
                        msg = "Limite de 5 tentativas de reconexão atingido. Parando para evitar bloqueio."
                        self.message_received.emit(get_translation("tiktok_connect_attempt", self.language), msg, "system")
                        break
                    await asyncio.sleep(5)

        asyncio.run_coroutine_threadsafe(run_tiktok(), self.loop)

    def stop(self):
        self.is_running = False
        self._already_connected = False
        self._cached_room_id = None
        self._cached_username = None
        if hasattr(self, '_online_viewers_map'):
            self._online_viewers_map.clear()

        if getattr(self, '_sync_task', None) and not self._sync_task.done():
            if getattr(self, 'loop', None):
                self.loop.call_soon_threadsafe(self._sync_task.cancel)

        if getattr(self, 'loop', None):
            if getattr(self, '_loop_task', None) and not self._loop_task.done():
                self.loop.call_soon_threadsafe(self._loop_task.cancel)
        
        if getattr(self, 'client', None) and self.loop:
            try:
                if asyncio.iscoroutinefunction(self.client.disconnect):
                    asyncio.run_coroutine_threadsafe(self.client.disconnect(), self.loop)
                else:
                    self.client.disconnect()
            except Exception as e:
                print(f"⚠️ Erro ao parar TikTok: {e}")

    def is_rate_limited(self):
        return self._rate_limited

    def reset_rate_limit(self):
        self._rate_limited = False
