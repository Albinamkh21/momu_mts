import logging
from typing import List, Dict, Any
from datetime import datetime, timedelta, timezone

from telethon import TelegramClient
from core.config import settings
from telethon.sessions import StringSession

logger = logging.getLogger(__name__)

class TelegramAPIClient:
    """Клиент для чтения сообщений из чата с ботом через MTProto (Telethon)"""

    def __init__(self):
        # Приоритет — StringSession. Если пусто — fallback на файл.
        if settings.TELEGRAM_STRING_SESSION:
            session = StringSession(settings.TELEGRAM_STRING_SESSION)
            logger.info("Telegram: используется StringSession")
        else:
            session = settings.TELEGRAM_SESSION_PATH
            logger.info(f"Telegram: используется файл {session}")

        self.client = TelegramClient(
            session,
            settings.TELEGRAM_API_ID,
            settings.TELEGRAM_API_HASH,
        )
        self.target_chat = settings.TELEGRAM_TARGET_CHAT
   

    async def get_updates(self, offset: int = None, days_limit: int = 2) -> List[Dict[str, Any]]:
        """
        Читает сообщения от target_chat (бота), начиная с message_id > offset,
        но не старше, чем days_limit дней назад.
        """
        last_seen_id = offset or 0
        result = []

        try:
            await self.client.start()

            await self.client.get_dialogs()

            # Умное определение: если строка состоит только из цифр — превращаем в int
            target = self.target_chat
            if isinstance(target, str) and target.strip().lstrip("-").isdigit():
                target = int(target)

            entity = await self.client.get_entity(target)

            # Вычисляем дату отсечки: сейчас минус days_limit дней
            # Используем timezone.utc, так как Telegram хранит время в UTC
            limit_date = datetime.now(timezone.utc) - timedelta(days=days_limit)

            # reverse=True и min_id=last_seen_id гарантируют, что мы получим
            # только новые сообщения (по ID), а offset_date ограничит их давность
            async for msg in self.client.iter_messages(
                entity, 
                min_id=last_seen_id, 
                reverse=True,
                offset_date=limit_date
            ):
                if not msg.text:
                    continue
                
                result.append({
                    "message_id": msg.id,
                    "date": msg.date.isoformat() if msg.date else None,
                    "text": msg.text,
                })
                
        except Exception as e:
            logger.error(f"❌ Ошибка чтения Telegram через Telethon: {e}")
        finally:
            await self.client.disconnect()

        return result