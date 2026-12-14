import json
import logging
import redis
from sqlalchemy.orm import Session

from .client import TelegramAPIClient
from __schemas.incoming import incoming_payload_adapter
from __schemas.external_contract import ExternalContractCreateRequest
from __schemas.contract_annex import IncomingAnnexPayload
from __crud.contract_repository import ContractNumberConflictError
from core.config import settings
from services.contract_service import ContractService
from services.contract_annex_service import ContractAnnexService
from pydantic import ValidationError
from sqlalchemy.exc import IntegrityError

logger = logging.getLogger(__name__)

OFFSET_KEY = "telegram:last_message_id"

class TelegramQueueService:
    def __init__(self, db: Session, redis_client: redis.Redis = None):
        self.db = db
        self.client = TelegramAPIClient()
        self.contract_service = ContractService(db=db)
        self.annex_service = ContractAnnexService(db=db)
        self.redis = redis_client or redis.Redis.from_url(settings.REDIS_URL, decode_responses=True)

    def _load_offset(self) -> int:
        value = self.redis.get(OFFSET_KEY)
        return int(value) if value else 0

    def _save_offset(self, offset: int) -> None:
        self.redis.set(OFFSET_KEY, offset)

    async def fetch_and_process_pending_orders(self) -> int:
        offset = self._load_offset()
        messages = await self.client.get_updates(offset=offset)

        if not messages:
            return 0

        processed_count = 0
        max_message_id = offset

        for message in messages:
            message_id = message["message_id"]
            text = message["text"]
            
            # Пропускаем, если вдруг пришло что-то старое
            if message_id <= offset:
                continue

            try:
                raw = json.loads(text)
                payload = incoming_payload_adapter.validate_python(raw)

                if isinstance(payload, ExternalContractCreateRequest):
                    contract = self.contract_service.create_external_contract(payload)
                    logger.info(f"✅ Договор № {contract.contract_number} создан из Telegram")
                elif isinstance(payload, IncomingAnnexPayload):
                    annex = self.annex_service.create_external_annex(payload)
                    logger.info(f"✅ Приложение № {annex.annex_number} создано из Telegram")

                processed_count += 1

            except json.JSONDecodeError:
                logger.warning(f"⚠️ Сообщение (ID: {message_id}) проигнорировано: текст не JSON. Текст: {text[:50]}...")
            except ValidationError as e:
                logger.error(f"❌ Ошибка валидации (ID: {message_id}): {e}. JSON: {text[:100]}...")
            except ContractNumberConflictError as e:
                self.db.rollback()
                logger.warning(f"⚠️ Договор с таким номером уже существует (ID: {message_id}): {e}")
            except IntegrityError as e:
                self.db.rollback()
                logger.error(f"⚠️ Конфликт данных (дубликат) (ID: {message_id}): {e}")
            except Exception as e:
                self.db.rollback()
                logger.error(f"🔥 Ошибка при сохранении (ID: {message_id}): {e}")
            
            finally:
                # В любом случае запоминаем, что это сообщение мы просмотрели,
                # чтобы не застрять на битом сообщении.
                max_message_id = max(max_message_id, message_id)

        if max_message_id > offset:
            self._save_offset(max_message_id)

        return processed_count