import asyncio
import io
import logging
import os
from pathlib import Path

import qrcode
from telethon import TelegramClient\nfrom telethon.utils import get_peer_id
from telethon.errors import SessionPasswordNeededError
from aiogram.types import BufferedInputFile

logger = logging.getLogger(__name__)


class PersonalTelegram:
    """Owner-triggered MTProto connection. Never accepts login codes or passwords."""

    def __init__(self):
        self.client = None
        self._lock = asyncio.Lock()
        self._login_task = None

    def _credentials(self):
        api_id = os.getenv("TG_API_ID", "").strip()
        api_hash = os.getenv("TG_API_HASH", "").strip()
        if not api_id or not api_hash:
            raise RuntimeError("TG_API_ID/TG_API_HASH are not configured")
        try:
            return int(api_id), api_hash
        except ValueError as exc:
            raise RuntimeError("TG_API_ID must be numeric") from exc

    def _new_client(self):
        api_id, api_hash = self._credentials()
        session_dir = Path(os.getenv("DATABASE_PATH", "/data/agents.sqlite3")).parent
        session_dir.mkdir(parents=True, exist_ok=True)
        return TelegramClient(str(session_dir / "personal_telegram"), api_id, api_hash)

    async def status(self):
        async with self._lock:
            if self.client is None:
                self.client = self._new_client()
            await self.client.connect()
            if await self.client.is_user_authorized():
                me = await self.client.get_me()
                return True, (f"Подключён личный Telegram: ID {me.id}. "
                              "Сессия хранится в защищённом каталоге сервиса.")
            return False, "Личный Telegram пока не авторизован."

    async def connect_with_qr(self, bot, chat_id):
        async with self._lock:
            if self.client is None:
                self.client = self._new_client()
            await self.client.connect()
            if await self.client.is_user_authorized():
                me = await self.client.get_me()
                await bot.send_message(chat_id, f"Личный Telegram уже подключён (ID {me.id}).")
                return

            qr_login = await self.client.qr_login()
            image = qrcode.make(qr_login.url)
            stream = io.BytesIO()
            image.save(stream, format="PNG")
            stream.seek(0)
            await bot.send_photo(
                chat_id,
                BufferedInputFile(stream.getvalue(), filename='telegram-login-qr.png'),
                caption=("QR для входа в личный Telegram. Отсканируй его в официальном Telegram "
                         "на устройстве, где аккаунт уже открыт. Никому не пересылай этот QR. "
                         "Он временный.")
            )
            try:
                await qr_login.wait(timeout=120)
            except asyncio.TimeoutError:
                await bot.send_message(chat_id, "QR-код истёк. Запусти /personal_connect ещё раз.")
                return
            except SessionPasswordNeededError:
                await bot.send_message(
                    chat_id,
                    "Telegram запросил дополнительную проверку 2FA. Я не буду запрашивать или "
                    "принимать пароль в чате. Подключение не завершено."
                )
                return

            me = await self.client.get_me()
            await bot.send_message(
                chat_id,
                f"Личный Telegram успешно подключён (ID {me.id}). "
                "Сессию сохранил в постоянном каталоге сервиса."
            )

    async def create_channel(self, title: str, about: str = ""):
        if not title.strip() or len(title) > 100 or len(about) > 255:
            raise ValueError("Название: 1–100 символов; описание: до 255 символов.")
        if self.client is None:
            self.client = self._new_client()
        await self.client.connect()
        if not await self.client.is_user_authorized():
            raise RuntimeError("Личный Telegram не авторизован. Сначала выполни /personal_connect.")
        from telethon.tl.functions.channels import CreateChannelRequest
        result = await self.client(CreateChannelRequest(
            title=title.strip(), about=about.strip(), broadcast=True, megagroup=False
        ))
        channel = next((chat for chat in result.chats if getattr(chat, "broadcast", False)), None)
        if channel is None:
            raise RuntimeError("Telegram не вернул созданный канал.")
        return int(get_peer_id(channel)), channel.title

    async def create_group(self, title: str, about: str = ""):
        if not title.strip() or len(title) > 100 or len(about) > 255:
            raise ValueError("Название: 1–100 символов; описание: до 255 символов.")
        if self.client is None:
            self.client = self._new_client()
        await self.client.connect()
        if not await self.client.is_user_authorized():
            raise RuntimeError("Личный Telegram не авторизован. Сначала выполни /personal_connect.")
        from telethon.tl.functions.channels import CreateChannelRequest
        result = await self.client(CreateChannelRequest(
            title=title.strip(), about=about.strip(), megagroup=True, broadcast=False
        ))
        group = next((chat for chat in result.chats if getattr(chat, "megagroup", False)), None)
        if group is None:
            raise RuntimeError("Telegram не вернул созданную группу.")
        return int(get_peer_id(group)), group.title

    async def publish(self, chat_id: int, text: str):
        if not text.strip() or len(text) > 4000:
            raise ValueError("Текст публикации должен содержать 1–4000 символов.")
        if self.client is None:
            self.client = self._new_client()
        await self.client.connect()
        if not await self.client.is_user_authorized():
            raise RuntimeError("Личный Telegram не авторизован. Сначала выполни /personal_connect.")
        entity = await self.client.get_entity(chat_id)
        return await self.client.send_message(entity, text.strip())

    async def close(self):
        if self.client is not None and self.client.is_connected():
            await self.client.disconnect()


personal_telegram = PersonalTelegram()
