import asyncio
import logging

import redis

from core.celery_app import celery_app
from core.config import settings
from core.database import SessionLocal
from telegram_integration.service import TelegramQueueService # Убедитесь, что путь импорта верный

logger = logging.getLogger(__name__)

POLL_LOCK_KEY = "telegram:poll-lock"

@celery_app.task(name="poll_telegram_orders")
def poll_telegram_orders() -> int:
    """Опрос Telegram и создание договоров из новых заявок."""
    
    # Убрали проверку на TELEGRAM_BOT_TOKEN. Проверяем настройки Telethon
    if not settings.TELEGRAM_API_ID or not settings.TELEGRAM_SESSION_PATH:
        logger.warning("Настройки Telethon (API_ID или SESSION_PATH) не заданы, опрос пропущен")
        return 0

    redis_client = redis.Redis.from_url(settings.REDIS_URL, decode_responses=True)
    
    # Защита от параллельных опросов
    lock = redis_client.lock(POLL_LOCK_KEY, timeout=300, blocking=False)
    if not lock.acquire():
        logger.info("Опрос Telegram уже выполняется, пропускаем")
        return 0

    db = SessionLocal()
    try:
        service = TelegramQueueService(db, redis_client=redis_client)
        # Запускаем асинхронный Telethon внутри синхронного Celery
        count = asyncio.run(service.fetch_and_process_pending_orders())
        if count > 0:
            logger.info(f"✅ Обработано заявок: {count}")
        return count
    except Exception as e:
        logger.error(f"🔥 Ошибка в таске poll_telegram_orders: {e}")
        return 0
    finally:
        db.close()
        if lock.owned():
            lock.release()