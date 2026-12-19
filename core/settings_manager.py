import base64
import json
import os
import shutil
import sys
import threading
import time

DPAPI_PREFIX = "DPAPI:"


def is_dpapi_protected(value) -> bool:
    """Retorna True somente se o valor for uma string não vazia com o prefixo DPAPI:."""
    return isinstance(value, str) and value.startswith(DPAPI_PREFIX) and len(value) > len(DPAPI_PREFIX)


def protect_session_id(session_id: str) -> str:
    """
    Protege o session_id usando a DPAPI do Windows (CryptProtectData).
    Retorna a string no formato 'DPAPI:<base64>' ou lança exceção em caso de falha.
    Nunca retorna o texto original em caso de erro.
    """
    if not isinstance(session_id, str) or not session_id:
        raise ValueError("session_id inválido para proteção DPAPI.")

    if is_dpapi_protected(session_id):
        return session_id

    import win32crypt
    encrypted = win32crypt.CryptProtectData(
        session_id.encode('utf-8'),
        "TikTokSession",
        None,
        None,
        None,
        0
    )
    if not encrypted or not isinstance(encrypted, (bytes, bytearray)):
        raise RuntimeError("CryptProtectData retornou um resultado inválido.")

    protected = DPAPI_PREFIX + base64.b64encode(bytes(encrypted)).decode('utf-8')
    if not is_dpapi_protected(protected):
        raise RuntimeError("Falha ao formatar credencial protegida.")
    return protected


def unprotect_session_id(protected_value: str) -> str:
    """
    Descriptografa um valor protegido com DPAPI ('DPAPI:<base64>').
    Lança exceção se o formato for inválido ou se CryptUnprotectData falhar.
    """
    if not is_dpapi_protected(protected_value):
        raise ValueError("Credencial sem prefixo DPAPI válido.")

    import win32crypt
    encrypted = base64.b64decode(protected_value[len(DPAPI_PREFIX):].encode('utf-8'), validate=True)
    if not encrypted:
        raise ValueError("Conteúdo criptografado vazio.")

    _, decrypted = win32crypt.CryptUnprotectData(encrypted, None, None, None, 0)
    if not isinstance(decrypted, (bytes, bytearray)):
        raise RuntimeError("CryptUnprotectData retornou um resultado inválido.")

    return bytes(decrypted).decode('utf-8')


class SettingsManager:
    def __init__(self, filename="settings.json"):
        self.last_credential_error = None
        self._save_lock = threading.Lock()
        self.filename = self._resolve_settings_path(filename)
        self.settings = self.load_settings()

    def _resolve_settings_path(self, filename):
        candidates = []

        # 1) Diretório do script atual (execução normal)
        candidates.append(os.path.abspath(os.path.join(os.getcwd(), filename)))

        # 2) Diretório do projeto, mesmo quando o EXE roda de outra pasta
        project_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
        candidates.append(os.path.join(project_dir, filename))

        # 3) Diretório do executável empacotado / _MEIPASS
        try:
            if getattr(sys, '_MEIPASS', None):
                candidates.append(os.path.join(sys._MEIPASS, filename))
        except Exception:
            pass

        # 4) Diretório do executável original / script lançado
        try:
            run_dir = os.path.dirname(os.path.abspath(sys.argv[0]))
            candidates.append(os.path.join(run_dir, filename))
        except Exception:
            pass

        # 5) Diretório do arquivo em execução, se for um .exe
        try:
            exe_dir = os.path.dirname(os.path.abspath(sys.executable))
            candidates.append(os.path.join(exe_dir, filename))
        except Exception:
            pass

        for path in candidates:
            if os.path.exists(path):
                return path

        return os.path.abspath(os.path.join(project_dir, filename))

    def _read_existing_protected_session(self) -> str:
        """Lê a credencial protegida já salva em disco, se houver e for válida (DPAPI:)."""
        if not os.path.exists(self.filename):
            return ""
        try:
            with open(self.filename, 'r', encoding='utf-8') as f:
                existing = json.load(f)
            if isinstance(existing, dict):
                val = existing.get("tiktok_session_id", "")
                if is_dpapi_protected(val):
                    return val
        except Exception:
            pass
        return ""

    def load_settings(self):
        self.last_credential_error = None
        defaults = {
            "twitch": "",
            "tiktok": "",
            "kick": "",
            "youtube": "",
            "language": "pt-br",
            "opacity": 0.85,
            "bg_opacity": 0.75,
            "text_opacity": 1.0,
            "theme": "dark",
            "click_through": False,
            "blacklist": [],
            "font_family": "Segoe UI Variable Display",
            "font_size": 11,
            "platform_colors": {
                "twitch": "#9146FF",
                "tiktok": "#FF0050",
                "kick": "#53FC18",
                "youtube": "#FF0000",
                "system": "#333333"
            }
        }
        # Tentar carregar do arquivo principal; se corrompido, tenta o backup (.bak)
        loaded = None
        for path_to_try in (self.filename, f"{self.filename}.bak"):
            if os.path.exists(path_to_try):
                try:
                    with open(path_to_try, 'r', encoding='utf-8') as f:
                        loaded = json.load(f)
                    if loaded:
                        break
                except Exception as e:
                    print(f"⚠️ Falha ao ler {path_to_try}: {e}")

        if loaded:
            # Descriptografa tiktok_session_id caso esteja criptografado com DPAPI
            session = loaded.get("tiktok_session_id", "")
            if not session:
                loaded["tiktok_session_id"] = ""
            elif is_dpapi_protected(session):
                try:
                    loaded["tiktok_session_id"] = unprotect_session_id(session)
                except Exception:
                    print("⚠️ Erro ao descriptografar sessão do TikTok via DPAPI. Faça login novamente.")
                    loaded["tiktok_session_id"] = ""
                    self.last_credential_error = "decrypt_failed"
            else:
                # Credencial sem prefixo DPAPI: não retransmitir, não registrar em logs e não tratar como protegida
                print("⚠️ Credencial do TikTok encontrada em formato não protegido. Por segurança, foi ignorada. Faça login novamente.")
                loaded["tiktok_session_id"] = ""
                self.last_credential_error = "unprotected_format"

            # Compatibilidade retroativa com bg_opacity e text_opacity
            if "bg_opacity" not in loaded and "opacity" in loaded:
                loaded["bg_opacity"] = loaded["opacity"]
            if "text_opacity" not in loaded:
                loaded["text_opacity"] = 1.0

            defaults.update(loaded)
        return defaults

    def save_settings(self) -> bool:
        self.last_credential_error = None
        to_save = self.settings.copy()
        credential_failed = False

        # Protege tiktok_session_id com DPAPI antes de qualquer gravação
        session = to_save.get("tiktok_session_id", "")
        if session:
            if is_dpapi_protected(session):
                to_save["tiktok_session_id"] = session
            else:
                try:
                    to_save["tiktok_session_id"] = protect_session_id(session)
                except Exception:
                    credential_failed = True
                    self.last_credential_error = "encrypt_failed"
                    print("⚠️ Falha ao proteger credencial do TikTok via DPAPI. A credencial não foi salva.")
                    # Preserva eventual credencial protegida já existente em disco; nunca grava texto puro
                    to_save["tiktok_session_id"] = self._read_existing_protected_session()
        else:
            to_save["tiktok_session_id"] = ""

        # Validação obrigatória antes de tocar em qualquer arquivo (.tmp, principal ou .bak)
        persisted_session = to_save.get("tiktok_session_id", "")
        if persisted_session and not is_dpapi_protected(persisted_session):
            self.last_credential_error = "invalid_protected_format"
            return False

        # 1. Escrita atômica (grava em .tmp no mesmo diretório e substitui o principal)
        with self._save_lock:
            tmp_file = f"{self.filename}.tmp"
            write_ok = False
            try:
                with open(tmp_file, 'w', encoding='utf-8') as f:
                    json.dump(to_save, f, indent=4)
                    f.flush()
                    os.fsync(f.fileno())

                last_replace_err = None
                for attempt in range(3):
                    try:
                        os.replace(tmp_file, self.filename)
                        write_ok = True
                        break
                    except PermissionError as err:
                        last_replace_err = err
                        time.sleep(0.03 * (attempt + 1))

                if not write_ok and last_replace_err is not None:
                    raise last_replace_err
            except Exception as e:
                try:
                    if os.path.exists(tmp_file):
                        os.remove(tmp_file)
                except Exception:
                    pass
                # Fallback direto usando apenas to_save já validado (nunca contém texto puro)
                try:
                    with open(self.filename, 'w', encoding='utf-8') as f:
                        json.dump(to_save, f, indent=4)
                        f.flush()
                        os.fsync(f.fileno())
                    write_ok = True
                except Exception as fallback_err:
                    print(f"⚠️ Erro ao salvar configurações ({e} / {fallback_err})")
                    write_ok = False

            # 2. Backup (.bak) criado/atualizado SOMENTE a partir da versão já validada e gravada
            if write_ok and os.path.exists(self.filename):
                bak_file = f"{self.filename}.bak"
                try:
                    shutil.copy2(self.filename, bak_file)
                except Exception:
                    pass

            return write_ok and not credential_failed
