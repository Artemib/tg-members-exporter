import asyncio, os, random
from datetime import timezone
from telethon import TelegramClient
from telethon.tl.functions.channels import GetParticipantsRequest
from telethon.tl.types import (
    ChannelParticipantsSearch, ChannelParticipantsAdmins,
    ChannelParticipantCreator, ChannelParticipantAdmin,
    UserStatusOnline, UserStatusOffline, UserStatusRecently,
    UserStatusLastWeek, UserStatusLastMonth,
)

APP_VERSION = "1.0.0"
BUILD = "20260429"

def fmt_last_seen(status) -> str:
    if status is None: return "неизвестно"
    if isinstance(status, UserStatusOnline): return "онлайн"
    if isinstance(status, UserStatusOffline):
        dt = status.was_online
        if not dt:
            return "—"
        import datetime
        local_dt = dt.replace(tzinfo=timezone.utc).astimezone(tz=None)
        return local_dt.strftime("%d.%m.%Y %H:%M")
    if isinstance(status, UserStatusRecently): return "недавно"
    if isinstance(status, UserStatusLastWeek): return "на этой неделе"
    if isinstance(status, UserStatusLastMonth): return "в этом месяце"
    return "давно"

async def get_me(client) -> str:
    me = await client.get_me()
    if me is None:
        raise RuntimeError("not_authorized")
    name = (me.first_name or "") + (" " + me.last_name if me.last_name else "")
    uname = f" (@{me.username})" if me.username else ""
    return name.strip() + uname

async def check_auth(session_path: str, api_id: int, api_hash: str) -> str:
    """Проверяет авторизацию. Возвращает имя или бросает исключение."""
    client = TelegramClient(session_path, api_id, api_hash)
    await client.connect()
    try:
        if not await client.is_user_authorized():
            raise RuntimeError("not_authorized")
        return await get_me(client)
    finally:
        await client.disconnect()

async def find_group(client, search: str) -> list:
    sl = search.lower()
    matches = []
    async for dialog in client.iter_dialogs():
        title = getattr(dialog.entity, "title", "") or ""
        if sl in title.lower():
            matches.append(dialog.entity)
    return matches

async def download_avatars(client, users: list, avatar_dir: str, log, progress_cb=None):
    os.makedirs(avatar_dir, exist_ok=True)
    for i, u in enumerate(users):
        path = os.path.join(avatar_dir, f"{u.id}.jpg")
        if not os.path.exists(path):
            try:
                await client.download_profile_photo(u, file=path, download_big=False)
            except Exception:
                pass
        if progress_cb:
            progress_cb(i + 1, len(users))
        await asyncio.sleep(0.05)

async def fetch_preview(client, entity, limit: int = 20) -> tuple:
    """Быстро берёт первые limit участников без фильтров и подсчёта сообщений."""
    group_title = getattr(entity, "title", "group")
    result = await client(GetParticipantsRequest(
        channel=entity, filter=ChannelParticipantsSearch(""),
        offset=0, limit=limit, hash=0))
    members = []
    parts_map = {p.user_id: p for p in result.participants if hasattr(p, "user_id")}
    for u in result.users:
        part = parts_map.get(u.id)
        role = "участник"
        date_joined = "—"
        if part:
            if isinstance(part, ChannelParticipantCreator):
                role = "создатель"
            elif isinstance(part, ChannelParticipantAdmin):
                role = "администратор"
            if hasattr(part, "date") and part.date:
                date_joined = part.date.strftime("%d.%m.%Y")
        members.append({
            "first_name":  u.first_name or "",
            "last_name":   u.last_name  or "",
            "username":    u.username   or "",
            "phone":       u.phone      or "",
            "user_id":     str(u.id),
            "is_bot":      "да" if u.bot             else "нет",
            "is_verified": "да" if u.verified        else "нет",
            "is_premium":  "да" if u.premium         else "нет",
            "is_scam":     "да" if (u.scam or u.fake) else "нет",
            "role":        role,
            "lang_code":   u.lang_code or "—",
            "last_seen":   fmt_last_seen(u.status),
            "date_joined": date_joined,
            "msg_count":   "—",
            "_user_obj":   u,
        })
    return group_title, members


async def fetch_members(client, entity, log, filters: dict,
                        stop_event, progress_cb=None) -> tuple:
    group_title = getattr(entity, "title", "group")

    if filters.get("only_admins"):
        log("Загружаю только администраторов…")
        result = await client(GetParticipantsRequest(
            channel=entity, filter=ChannelParticipantsAdmins(),
            offset=0, limit=200, hash=0))
        raw_users = result.users
        parts_map = {p.user_id: p for p in result.participants}
        total = len(raw_users)
    else:
        raw_users, parts_map = [], {}
        first = await client(GetParticipantsRequest(
            channel=entity, filter=ChannelParticipantsSearch(""),
            offset=0, limit=1, hash=0))
        total = first.count
        log(f"Всего участников: {total}")
        offset, limit = 0, 200
        while not stop_event.is_set():
            result = await client(GetParticipantsRequest(
                channel=entity, filter=ChannelParticipantsSearch(""),
                offset=offset, limit=limit, hash=0))
            batch = result.users
            if not batch:
                break
            raw_users.extend(batch)
            for p in result.participants:
                if hasattr(p, "user_id"):
                    parts_map[p.user_id] = p
            offset += len(batch)
            log(f"Загружено: {offset} / {total}")
            if progress_cb:
                progress_cb(offset, total)
            if len(batch) < limit:
                break
            await asyncio.sleep(random.uniform(1.0, 2.0))

    msg_counts = {}
    if filters.get("active_only") or filters.get("count_msgs"):
        log("Считаю сообщения по участникам…")
        count = 0
        async for msg in client.iter_messages(entity, limit=None):
            if stop_event.is_set():
                break
            if msg.sender_id:
                msg_counts[msg.sender_id] = msg_counts.get(msg.sender_id, 0) + 1
            count += 1
            if count % 1000 == 0:
                log(f"  Прочитано сообщений: {count}…")
        log(f"  Уникальных отправителей: {len(msg_counts)}")

    active_ids = set(msg_counts.keys()) if filters.get("active_only") else None

    members = []
    for u in raw_users:
        part = parts_map.get(u.id)
        if filters.get("no_bots")       and u.bot:                 continue
        if filters.get("only_username") and not u.username:         continue
        if filters.get("only_phone")    and not u.phone:            continue
        if filters.get("no_scam")       and (u.scam or u.fake):     continue
        if active_ids is not None       and u.id not in active_ids: continue

        role = "участник"
        date_joined = ""
        if part:
            if isinstance(part, ChannelParticipantCreator):
                role = "создатель"
            elif isinstance(part, ChannelParticipantAdmin):
                role = "администратор"
            if hasattr(part, "date") and part.date:
                date_joined = part.date.strftime("%d.%m.%Y")

        members.append({
            "first_name":  u.first_name or "",
            "last_name":   u.last_name  or "",
            "username":    u.username   or "",
            "phone":       u.phone      or "",
            "user_id":     str(u.id),
            "is_bot":      "да" if u.bot             else "нет",
            "is_verified": "да" if u.verified        else "нет",
            "is_premium":  "да" if u.premium         else "нет",
            "is_scam":     "да" if (u.scam or u.fake) else "нет",
            "role":        role,
            "lang_code":   u.lang_code or "—",
            "last_seen":   fmt_last_seen(u.status),
            "date_joined": date_joined or "—",
            "msg_count":   str(msg_counts.get(u.id, 0)),
            "_user_obj":   u,
        })

    return group_title, members
