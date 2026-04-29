import json, os

SETTINGS_FILE = os.path.join(os.path.expanduser("~"), ".tg_pdf_settings.json")

# Папка для сессий и данных приложения
SESSIONS_DIR = os.path.join(os.path.expanduser("~"), "Documents", "TelegramToPDF", "sessions")

def ensure_sessions_dir():
    os.makedirs(SESSIONS_DIR, exist_ok=True)

def session_path(account_key: str) -> str:
    """Путь к .session файлу для конкретного аккаунта."""
    ensure_sessions_dir()
    return os.path.join(SESSIONS_DIR, account_key)

def load_settings() -> dict:
    try:
        with open(SETTINGS_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}

def save_settings(data: dict):
    try:
        with open(SETTINGS_FILE, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
    except Exception:
        pass

# ── Аккаунты (API ID + Hash + session_key + display_name) ────────────────────

def get_accounts(s: dict) -> dict:
    """Возвращает dict: key → {api_id, api_hash, display_name, session_key}"""
    # Миграция старых профилей → аккаунты
    accounts = s.get("accounts", {})
    if not accounts and s.get("profiles"):
        for name, p in s["profiles"].items():
            key = _make_key(name)
            accounts[key] = {
                "api_id":       p.get("api_id", ""),
                "api_hash":     p.get("api_hash", ""),
                "display_name": name,
                "session_key":  key,
            }
    return accounts

def save_account(s: dict, key: str, api_id: str, api_hash: str,
                 display_name: str) -> dict:
    if "accounts" not in s:
        s["accounts"] = {}
    s["accounts"][key] = {
        "api_id":       api_id,
        "api_hash":     api_hash,
        "display_name": display_name,
        "session_key":  key,
    }
    save_settings(s)
    return s

def delete_account(s: dict, key: str) -> dict:
    s.get("accounts", {}).pop(key, None)
    # Удаляем файл сессии если есть
    spath = session_path(key) + ".session"
    if os.path.exists(spath):
        try:
            os.remove(spath)
        except Exception:
            pass
    save_settings(s)
    return s

def _make_key(name: str) -> str:
    """Безопасное имя файла из произвольной строки."""
    import re
    return re.sub(r"[^\w\-]", "_", name)[:40] or "account"

# ── Конфигурации групп (группа + поля + фильтры) ─────────────────────────────

def get_group_configs(s: dict) -> dict:
    return s.get("group_configs", {})

def save_group_config(s: dict, name: str, group: str, fields: dict, filters: dict) -> dict:
    if "group_configs" not in s:
        s["group_configs"] = {}
    s["group_configs"][name] = {"group": group, "fields": fields, "filters": filters}
    save_settings(s)
    return s

def delete_group_config(s: dict, name: str) -> dict:
    s.get("group_configs", {}).pop(name, None)
    save_settings(s)
    return s
