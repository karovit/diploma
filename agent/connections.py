"""Local API profiles. Credentials never appear in the browser's settings response."""
import json
import os
from pathlib import Path
import re
from tempfile import NamedTemporaryFile
from threading import Lock
from urllib.parse import urlsplit
from uuid import uuid4

ENV_FILE = Path(__file__).resolve().parents[1] / ".env"
_LOCK = Lock()
_LEGACY = "OPENROUTER_API_KEY"
_PROFILES = "DIPLOMA_CONNECTIONS"
_LEGACY_TARGET = dict(url="https://openrouter.ai/api/v1", model="openrouter/free")
_KEY = re.compile(r"[!-~]{6,1024}")


def _read():
    if ENV_FILE.is_symlink():
        raise ValueError("Проверьте локальный файл настроек.")
    try:
        old = ENV_FILE.read_text(encoding="utf-8-sig") if ENV_FILE.exists() else ""
        env = {}
        for line in old.splitlines():
            name, sep, raw = line.partition("=")
            if sep:
                env[name.strip()] = raw.strip()
        config = json.loads(env.get(_PROFILES, '{"active":"default","items":[]}'))
        legacy = os.getenv(_LEGACY, env.get(_LEGACY, "").strip("\"'")).strip()
        if not isinstance(config["items"], list):
            raise ValueError
        items = {item["id"]: item for item in config["items"]}
        if "default" not in items and (legacy or not items):
            target = _LEGACY_TARGET if legacy else dict(url="", model="")
            items["default"] = dict(id="default", name="Основной", key=legacy, **target)
        active = config["active"]
        if active not in items:
            raise ValueError
        return old, items, active
    except (OSError, KeyError, TypeError, ValueError, RecursionError):
        raise ValueError("Не удаётся прочитать настройки API. Проверьте .env.") from None


def _endpoint(url):
    try:
        parts = urlsplit(url)
        local = parts.hostname in ("localhost", "127.0.0.1", "::1")
        if (not parts.hostname or not parts.netloc.isascii() or parts.username is not None
                or parts.query or parts.fragment or "\\" in url or parts.port == 0
                or not re.fullmatch(r"[!-~]+", url)
                or not (parts.scheme == "https" or (local and parts.scheme == "http"))):
            raise ValueError
    except ValueError:
        raise ValueError("Укажите HTTPS-адрес API без пароля, параметров и фрагментов. Для localhost доступен HTTP.") from None
    return url if url.endswith("/chat/completions") else url + "/chat/completions"


def connection(profile=None):
    with _LOCK:
        _, items, active = _read()
    if profile and profile not in items:
        raise ValueError("Выберите подключение в настройках.")
    item = items[profile or active]
    if not item["key"]:
        return "", "", ""
    return _endpoint(item["url"]), item["model"], item["key"]


def public_config():
    with _LOCK:
        _, items, active = _read()
    return {"active": active, "profiles": [
        {k: item[k] for k in ("id", "name", "url", "model")} | {"configured": bool(item["key"])}
        for item in items.values()]}


def save_profile(payload):
    try:
        data = json.loads(payload)
    except (ValueError, RecursionError):
        raise ValueError("Проверьте формат запроса.") from None
    if (not isinstance(data, dict) or set(data) != {"id", "name", "url", "model", "key"}
            or not all(isinstance(v, str) for v in data.values())):
        raise ValueError("Проверьте поля подключения.")
    data = {k: v.strip() for k, v in data.items()}
    data["url"] = data["url"].rstrip("/")
    _endpoint(data["url"])
    if not 1 <= len(data["name"]) <= 42 or not re.fullmatch(r"[A-Za-z0-9_./:@+-]{1,160}", data["model"]):
        raise ValueError("Укажите название подключения и идентификатор модели.")
    with _LOCK:
        old, items, _ = _read()
        pid = data["id"]
        if pid and pid not in items:
            raise ValueError("Подключение не найдено. Откройте настройки заново.")
        if not pid:
            pid = data["id"] = uuid4().hex
        previous = items.get(pid)
        if not data["key"] and previous and data["url"] == previous["url"]:
            data["key"] = previous["key"]
        if not _KEY.fullmatch(data["key"]):
            raise ValueError("Вставьте API-ключ для этого адреса. При смене адреса ключ нужно ввести заново.")
        if any(data["key"] in data[k] for k in ("url", "model", "name")):
            raise ValueError("Указывайте ключ только в скрытом поле.")
        if any(item["name"] == data["name"] and k != pid for k, item in items.items()):
            raise ValueError("Такое название уже занято.")
        if pid == "default" and _LEGACY in os.environ:
            raise ValueError("Этот ключ задан в окружении сервера. Создайте отдельное подключение.")
        items[pid] = data
        if not items.get("default", {}).get("key"):
            items.pop("default", None)
        lines = [line for line in old.splitlines() if line.partition("=")[0].strip() not in (_PROFILES, _LEGACY)]
        if _LEGACY in os.environ:
            items.pop("default", None)
            lines.extend(line for line in old.splitlines() if line.partition("=")[0].strip() == _LEGACY)
        lines.append(_PROFILES + "=" + json.dumps(dict(active=pid, items=list(items.values())), ensure_ascii=False))
        temp = None
        try:
            with NamedTemporaryFile("w", dir=ENV_FILE.parent, prefix=".env.", encoding="utf-8",
                                    delete=False) as file:
                temp = Path(file.name)
                file.write("\n".join(lines) + "\n")
            temp.replace(ENV_FILE)
        except OSError:
            raise ValueError("Не удалось сохранить настройки в .env.") from None
        finally:
            if temp is not None:
                temp.unlink(missing_ok=True)
