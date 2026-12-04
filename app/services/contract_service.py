"""ContractService — business logic for the Contract module."""
from __future__ import annotations

import os
import platform
import subprocess
from asyncio.log import logger
from pathlib import Path
from typing import Optional
from types import SimpleNamespace

import re
import uuid
from sqlalchemy import text
from sqlalchemy.engine import Connection, Engine

from fastapi import HTTPException, status
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from __schemas.external_contract import ExternalContractCreateRequest
from .document_service import DocumentService   

from __crud.contract_repository import ContractNumberConflictError, ContractRepository
from __crud.right_holder_repository import RightHolderRepository
from __schemas.contracts import ContractCreate, ContractResponse, ContractUpdate
from core.constants import _TRANSLIT_MAP
from difflib import SequenceMatcher
from datetime import date, datetime
from services.csv_writer import TomeWriterFactory


class ContractService:
    def __init__(self, db: Session):
        self.db = db
        self.repo = ContractRepository(db)
        self.right_holder_repo = RightHolderRepository(db)
       

    @staticmethod
    def _to_response(obj) -> ContractResponse:
        return ContractResponse(
            id=obj.id,
            rights_holder_id=obj.right_holder_id,
            right_holder_name=obj.right_holder.name if obj.right_holder else None,
            contract_number=obj.contract_number,
            signed_date=obj.signed_date,
            valid_from=obj.valid_from,
            valid_to=obj.valid_to,
            status=obj.status,
            direction_type=obj.direction_type,
            file_path=obj.file_path,
            file_name=obj.file_name,
            comments=obj.comments,
            auto_renewal=obj.auto_renewal,
        )

    def list(
        self,
        *,
        right_holder_id: Optional[int] = None,
        status_: Optional[str] = None,
        direction_type: Optional[str] = None,
        search: Optional[str] = None,
        sort_by: Optional[str] = None,
        sort_dir: str = "desc",
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[ContractResponse], int]:
        items, total = self.repo.get_all(
            right_holder_id=right_holder_id,
            status=status_,
            direction_type=direction_type,
            search=search,
            sort_by=sort_by,
            sort_dir=sort_dir,
            limit=limit,
            offset=offset,
        )
        return [self._to_response(item) for item in items], total

    def get(self, contract_id: int) -> ContractResponse:
        obj = self.repo.get_by_id(contract_id)
        if obj is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Договор не найден")
        return self._to_response(obj)

    def create(self, payload: ContractCreate) -> ContractResponse:
        holder = self.right_holder_repo.get_by_id(payload.rights_holder_id)
        if holder is None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Правообладатель не найден",
            )

        data = payload.model_dump(exclude={"rights_holder_id"})
        data["right_holder_id"] = holder.id
        try:
            obj = self.repo.create(data)
        except ContractNumberConflictError as e:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Договор с таким номером уже существует",
            ) from e

        response_data = self._to_response(obj)

        # Генерация документа договора
        try:
            generated_path = DocumentService.generate_contract_doc(
                contract=obj,
                holder=holder,
                payload_extra=payload.model_dump(),
            )
            path_obj = Path(generated_path)
            obj = self.repo.update(
                obj.id,
                {"file_path": str(path_obj.parent), "file_name": path_obj.name},
            )
            response_data = self._to_response(obj)
        except Exception as exc:
            error_msg = f"Договор сохранен в БД (ID: {obj.id}), но не удалось сгенерировать файл документа: {exc}"
            print(f"⚠️ {error_msg}", flush=True)
            
            # Передаем предупреждение в ответ фронтенду/клиенту
            if hasattr(response_data, "warning"):
                response_data.warning = error_msg

        return response_data

    def update(self, contract_id: int, payload: ContractUpdate) -> ContractResponse:
        data = payload.model_dump(exclude_unset=True)

        existing = self.repo.get_by_id(contract_id)
        if existing is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Договор не найден")
        old_file_path, old_file_name = existing.file_path, existing.file_name

        try:
            obj = self.repo.update(contract_id, data)
        except ContractNumberConflictError as e:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Договор с таким номером уже существует",
            ) from e
        if obj is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Договор не найден")
        self.db.expire_all()
        # Перегенерация файла договора с учетом новых данных
        contract = self.repo.get_by_id(contract_id)
        for key, value in data.items():
            if hasattr(contract, key):
                setattr(contract, key, value)
        

      
        if contract is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Договор не найден")

        contract_dict = {
            "id": getattr(contract, "id", None),
            "contract_number": getattr(contract, "contract_number", None),
            "signed_date": getattr(contract, "signed_date", None),
            "file_path": getattr(contract, "file_path", None),
            "file_name": getattr(contract, "file_name", None),
            "valid_from": getattr(contract, "valid_from", None),
            "valid_to": getattr(contract, "valid_to", None),
        }
        print(f"📄 Перегенерация файла для договора. Данные: {contract_dict}", flush=True)

        holder = contract.right_holder
        if holder is not None:
            try:
                generated_path = DocumentService.generate_contract_doc(
                    contract=contract,
                    holder=holder,
                    payload_extra=data,
                )
                new_path_obj = Path(generated_path)
                contract = self.repo.update(
                    contract_id,
                    {"file_path": str(new_path_obj.parent), "file_name": new_path_obj.name},
                )

                # Если номер договора/правообладатель изменились и файл переехал
                # в другую папку — удаляем старый файл, чтобы не плодить копии.
                if old_file_path and old_file_name:
                    old_full_path = Path(old_file_path) / old_file_name
                    if old_full_path != new_path_obj and old_full_path.exists():
                        old_full_path.unlink(missing_ok=True)
            except Exception as exc:
                print(f"⚠️ Не удалось перегенерировать файл договора: {exc}", flush=True)

        return self._to_response(contract)

    def delete(self, contract_id: int) -> None:
        obj = self.repo.get_by_id(contract_id)
        if obj is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Договор не найден")

        holder = obj.right_holder

        # Собираем пути к файлам приложений ДО удаления записи из БД
        annex_file_paths = [annex.file_path for annex in obj.annexes if annex.file_path]

        try:
            # БД и SQLAlchemy сами каскадно удалят приложения и их строки
            deleted = self.repo.delete(contract_id)
        except IntegrityError as e:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Договор используется в других связанных данных и не может быть удалён",
            ) from e

        if not deleted:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Договор не найден")

 
        if holder:
            try:
                contract_dir = DocumentService._get_contract_dir(obj, holder)
                
                # 1. Удаляем файл договора (.docx)
                contract_file = contract_dir / f"Договор_{obj.contract_number}.docx"
                if contract_file.exists():
                    contract_file.unlink(missing_ok=True)
                    print(f"🗑️ Удален файл договора: {contract_file}", flush=True)

                # 2. Удаляем файлы приложений (.xlsx)
                for path_str in annex_file_paths:
                    if path_str:
                        annex_file = Path(path_str)
                        if annex_file.exists():
                            annex_file.unlink(missing_ok=True)
                            print(f"🗑️ Удален файл приложения: {annex_file}", flush=True)

            except Exception as exc:
                print(f"⚠️ Ошибка при удалении файлов с диска: {exc}", flush=True)

    def create_external_contract(self, payload):
        try:
            # 1. Ищем или создаем правообладателя
            holder = None
            if payload.iin_bin:
                holder = self.right_holder_repo.get_by_iin(payload.iin_bin)

            holder_data = {
                "name": payload.name,
                "type": payload.type,
                "alias": payload.alias,
                "email": payload.email,
                "phone": payload.phone,
                "address": payload.address,
                "iin_bin": payload.iin_bin,
                "full_name": payload.full_name,
                "id_document_type": payload.id_document_type,
                "id_document_number": payload.id_document_number,
                "id_document_issued_by": payload.id_document_issued_by,
                "id_document_issue_date": payload.id_document_issue_date,
                "company_name": payload.company_name,
                "director_name": payload.director_name,
                "acting_basis": payload.acting_basis,
                "iban": payload.iban,
                "bank_name": payload.bank_name,
                "bik": payload.bik,
            }

            if holder:
                holder = self.right_holder_repo.update(holder.id, holder_data)
            else:
                holder = self.right_holder_repo.create(holder_data)

            # 2. Создаем договор (direction_type приводим к верхнему регистру для CHECK constraint)
            contract_data = {
                "contract_number": payload.contract_number,
                "right_holder_id": holder.id,
                "direction_type": payload.direction_type.upper() if payload.direction_type else None,
                "signed_date": payload.signed_date,
                "valid_from": payload.valid_from,
                "valid_to": payload.valid_to,
                "status": "DRAFT",
            }

            contract = self.repo.create(contract_data)

            generated_path = DocumentService.generate_contract_doc(
                contract=contract, 
                holder=holder, 
                payload_extra=payload.model_dump()
            )
            path_obj = Path(generated_path)
            contract = self.repo.update(
                contract.id,
                {"file_path": str(path_obj.parent), "file_name": path_obj.name},
            )
            
            # Возвращаем сам объект контракта для валидации по response_model (ContractResponse)
            return contract

        except Exception as e:
            self.db.rollback()
            print(f"🔥 DB SAVE ERROR: {type(e).__name__}: {e}", flush=True)
            raise

    def get_contract_file_path(self, contract_id: int) -> tuple[str, str]:
        obj = self.repo.get_by_id(contract_id)
        if obj is None or not obj.file_path or not obj.file_name:
            raise HTTPException(status_code=404, detail="Договор или файл не найден")

        target_path = os.path.join(obj.file_path, obj.file_name)
        if not os.path.exists(target_path):
            raise HTTPException(status_code=404, detail="Файл физически отсутствует на сервере")

        return target_path, obj.file_name



    _LICENSE_AND_MMP_RE = re.compile(
        r"(?=.*лицензионн\w*\s+договор)(?=.*ммп)",
        re.IGNORECASE | re.DOTALL,
    )
    _PLAIN_NUMBER_RE = re.compile(r"(?<![A-Za-zА-Яа-яЁё0-9-])(\d+)(?![-/0-9])")

    from datetime import date, datetime
    import re
    from typing import Optional

    _MONTHS_RU = {
        "январь": 1, "января": 1,
        "февраль": 2, "февраля": 2,
        "март": 3, "марта": 3,
        "апрель": 4, "апреля": 4,
        "май": 5, "мая": 5, "мае": 5,
        "июнь": 6, "июня": 6,
        "июль": 7, "июля": 7,
        "август": 8, "августа": 8,
        "сентябрь": 9, "сентября": 9,
        "октябрь": 10, "октября": 10,
        "ноябрь": 11, "ноября": 11,
        "декабрь": 12, "декабря": 12,
    }

    _DATE_WORDS_RE = re.compile(
        r"(\d{1,2})\s+([а-яё]+)\s+(\d{4})(?:\s*г\.?)?",
        re.IGNORECASE,
    )
    _DATE_DMY_RE = re.compile(r"\b(\d{1,2})[./-](\d{1,2})[./-](\d{4})\b")
    _DATE_ISO_RE = re.compile(r"\b(\d{4})-(\d{1,2})-(\d{1,2})\b")
    _AUTO_RENEWAL_RE = re.compile(r"автопролонгац\w*", re.IGNORECASE)

    @classmethod
    def normalize_date_value(cls, raw_val: Optional[object]) -> Optional[date]:
        """Общая нормализация любых полей дат в datetime.date; для текста без даты возвращает None."""
        if raw_val is None:
            return None
        if isinstance(raw_val, datetime):
            return raw_val.date()
        if isinstance(raw_val, date):
            return raw_val

        s = str(raw_val).strip()
        if not s:
            return None

        cleaned = re.sub(r"[«»\"“”]", "", s)
        cleaned = re.sub(r"\s+", " ", cleaned).strip().lower()

        m_words = cls._DATE_WORDS_RE.search(cleaned)
        if m_words:
            day = int(m_words.group(1))
            month = cls._MONTHS_RU.get(m_words.group(2))
            year = int(m_words.group(3))
            if month:
                try:
                    return date(year, month, day)
                except ValueError:
                    return None

        m_dmy = cls._DATE_DMY_RE.search(cleaned)
        if m_dmy:
            day, month, year = int(m_dmy.group(1)), int(m_dmy.group(2)), int(m_dmy.group(3))
            try:
                return date(year, month, day)
            except ValueError:
                return None

        m_iso = cls._DATE_ISO_RE.search(cleaned)
        if m_iso:
            year, month, day = int(m_iso.group(1)), int(m_iso.group(2)), int(m_iso.group(3))
            try:
                return date(year, month, day)
            except ValueError:
                return None

        return None

    @classmethod
    def has_auto_renewal(cls, *values: Optional[object]) -> bool:
        """Возвращает True, если хотя бы в одном значении встречается слово 'автопролонгация', иначе False."""
        for val in values:
            if val is not None and cls._AUTO_RENEWAL_RE.search(str(val)):
                return True
        return False

    @classmethod
    def extract_license_contract_number(cls, raw_no: Optional[str]) -> Optional[int]:
        """Извлекает числовой номер только если в строке есть и 'Лицензионный договор', и 'ММП'."""
        if not raw_no:
            return None
        text_val = str(raw_no).strip()
        if not cls._LICENSE_AND_MMP_RE.search(text_val):
            return None

        match = cls._PLAIN_NUMBER_RE.search(text_val)
        if not match:
            return None
        try:
            return int(match.group(1))
        except (TypeError, ValueError):
            return None

    def _exec(self, statement, params: Optional[dict] = None):
        if isinstance(self.db, (Connection, Engine)):
            return self.db.execute(statement, params or {})
        return self.db.execute(statement, params or {})

    def enrich_staging_license_numbers_and_contract_type(
        self,
        upload_id: str,
        staging_table: str = "staging_contract",
    ) -> int:
        """Шаг 1: заполняет contract_number и contract_type = 'DIRECT_ARTIST' только для строк с 'Лицензионный договор', 'ММП' и номером."""
        uid = uuid.UUID(str(upload_id))

        rows = self._exec(
            text(
                f"""
                SELECT id, contract_raw_no
                FROM {staging_table}
                WHERE upload_id = :uid
                """
            ),
            {"uid": uid},
        ).fetchall()

        if not rows:
            return 0

        updates = []
        for row in rows:
            contract_number = self.extract_license_contract_number(row.contract_raw_no)
            if contract_number is not None:
                updates.append(
                    {
                        "id": row.id,
                        "contract_number": contract_number,
                        "contract_type": "DIRECT_ARTIST",
                    }
                )

        if not updates:
            return 0

        self._exec(
            text(
                f"""
                UPDATE {staging_table}
                SET
                    contract_number = :contract_number,
                    contract_type = :contract_type
                WHERE id = :id
                """
            ),
            updates,
        )
        return len(updates)

 

    _HOLDER_PREFIX_RE = re.compile(
            r"^\s*0*(\d+)\s*_?\s*л\s*д(?:[\s._:-]+|(?=[А-ЯЁA-Z]))",
            re.IGNORECASE,
        )

    _PARENS_RE = re.compile(r"\([^)]*\)")
    _NON_ALNUM_RE = re.compile(r"[^a-z0-9\s]+")
    _SPACES_RE = re.compile(r"\s+")

    _PHONE_SPLIT_RE = re.compile(r"[,;/()]+")
    _DIGITS_RE = re.compile(r"\D+")

    _EMAIL_EXTRACT_RE = re.compile(
        r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"
        )

    @classmethod
    def normalize_email(cls, raw_val: Optional[object]) -> Optional[str]:
        """Возвращает валидный email в нижнем регистре либо None, если валидного адреса нет."""
        if raw_val is None:
            return None
        text_val = str(raw_val).strip()
        if not text_val:
            return None
        match = cls._EMAIL_EXTRACT_RE.search(text_val)
        if not match:
            return None
        return match.group(0).lower()

    @classmethod
    def normalize_phone_number(cls, raw_val: Optional[object]) -> Optional[str]:
        if raw_val is None:
            return None
        digits = cls._DIGITS_RE.sub("", str(raw_val))
        if len(digits) == 11 and digits[0] in ("7", "8"):
            return f"+7{digits[1:]}"
        if len(digits) == 10 and digits[0] in ("7", "9"):
            return f"+7{digits}"
        return None

    @classmethod
    def extract_phone_numbers(cls, raw_contact: Optional[object]) -> list[str]:
        if not raw_contact:
            return []
        result: list[str] = []
        seen: set[str] = set()
        for part in cls._PHONE_SPLIT_RE.split(str(raw_contact)):
            phone = cls.normalize_phone_number(part)
            if phone and phone not in seen:
                seen.add(phone)
                result.append(phone)
        return result

    def _translit(text: str) -> str:
        """Транслитерация кириллицы → латиница, остальные символы без изменений."""
        result = []
        for ch in text:
            low = ch.lower()
            if low in _TRANSLIT_MAP:
                result.append(_TRANSLIT_MAP[low])
            else:
                result.append(low)
        return "".join(result)

    
    @classmethod
    def _extract_tokens(
        cls,
        val: Optional[str],
    ) -> tuple[list[str], list[str]]:
        """
        Возвращает отсортированные списки (anchor_tokens, initials) в латинице.
        Скобки и прочие спецсимволы заменяются на пробел, слова внутри скобок сохраняются.
        """
        if not val:
            return [], []

        transliterated = cls._translit(str(val))
        cleaned = cls._NON_ALNUM_RE.sub(" ", transliterated)
        tokens = [t for t in cls._SPACES_RE.sub(" ", cleaned).strip().split() if t]
        if not tokens:
            return [], []

        anchors = sorted(t for t in tokens if len(t) > 1)
        #initials = sorted(t for t in tokens if len(t) == 1)
        initials = sorted(
            {
                *(t for t in tokens if len(t) == 1),
                *(t[0] for t in anchors if t[0].isalpha()),
            }
        )
        return anchors, initials

    @classmethod   
    def _tokens_similarity(
        cls,
        left: tuple[list[str], list[str]],
        right: tuple[list[str], list[str]],
        fuzzy_threshold: float = 0.68,
    ) -> float:
        anchors_l, initials_l = left
        anchors_r, initials_r = right

        set_l = set(anchors_l) | set(initials_l)
        set_r = set(anchors_r) | set(initials_r)

        denom = max(len(set_l), len(set_r))
        if denom == 0:
            return 0.0

        exact = set_l & set_r
        if len(exact) >= 3:
            return 1.0

        score = float(len(exact))
        rem_l = sorted(set_l - exact)
        rem_r = sorted(set_r - exact)

        used_r: set[str] = set()
        for tok_l in rem_l:
            best_r = None
            best_ratio = 0.0
            for tok_r in rem_r:
                if tok_r in used_r:
                    continue
                ratio = SequenceMatcher(None, tok_l, tok_r).ratio()
                if ratio >= fuzzy_threshold and ratio > best_ratio:
                    best_ratio = ratio
                    best_r = tok_r
            if best_r is not None:
                used_r.add(best_r)
                score += best_ratio

        return score / denom

    @classmethod
    def _name_similarity(cls, left: Optional[str], right: Optional[str]) -> float:
        return cls._tokens_similarity(
            cls._extract_tokens(left),
            cls._extract_tokens(right),
        )

    def link_staging_right_holders(
        self,
        upload_id: str,
        staging_table: str = "staging_contract",
        right_holder_table: str = "right_holder",
        similarity_threshold: float = 0.65,
    ) -> int:
        """Шаг 2: сопоставляет contract_number и токены имени с right_holder и пишет right_holder_id."""
 
        holders = self._exec(
            text(f"SELECT id, name FROM {right_holder_table} WHERE name IS NOT NULL")
        ).fetchall()
        if not holders:
            return 0

        # Предварительно извлекаем токены один раз для каждого правообладателя
        holders_by_number: dict[int, list[tuple[int, tuple[list[str], list[str]]]]] = {}
        for h in holders:
            code_num, cleaned_name = self.parse_right_holder_name(h.name)
            tokens = self._extract_tokens(cleaned_name)
            if code_num is not None and (tokens[0] or tokens[1]):
                holders_by_number.setdefault(code_num, []).append((h.id, tokens))

        if not holders_by_number:
            return 0

        staging_rows = self._exec(
            text(
                f"""
                SELECT id, contract_number, agent_name
                FROM {staging_table}
                WHERE upload_id = :uid
                  AND contract_number IS NOT NULL
                  AND agent_name IS NOT NULL
                """
            ),
            {"uid": upload_id},
        ).fetchall()

        if not staging_rows:
            return 0

        updates = []
        for row in staging_rows:
            candidates = holders_by_number.get(int(row.contract_number))
            if not candidates:
                continue

            agent_tokens = self._extract_tokens(row.agent_name)
            if not agent_tokens[0] and not agent_tokens[1]:
                continue

            scored: list[tuple[float, int]] = []
            for holder_id, holder_tokens in candidates:
                score = self._tokens_similarity(agent_tokens, holder_tokens)
                if score >= similarity_threshold:
                    scored.append((score, holder_id))

            if not scored:
                continue

            scored.sort(key=lambda item: item[0], reverse=True)
            best_score, best_holder_id = scored[0]

            if len(scored) > 1 and abs(best_score - scored[1][0]) < 0.02:
                continue

            updates.append(
                {
                    "id": row.id,
                    "right_holder_id": best_holder_id,
                }
            )

        if not updates:
            return 0

        self._exec(
            text(
                f"""
                UPDATE {staging_table}
                SET right_holder_id = :right_holder_id
                WHERE id = :id
                """
            ),
            updates,
        )
        return len(updates)

    _LEADING_NUM_RE = re.compile(
    r"^\s*0*(\d+)[\s._:\-–—]*(?:л\s*д(?=[\s._:\-–—]+|$))?[\s._:\-–—]*",
    re.IGNORECASE,
)

    def normalize_staging_phones(
        self,
        upload_id: str,
        staging_table: str = "staging_contract",
    ) -> int:
        uid = uuid.UUID(str(upload_id))

        rows = self._exec(
            text(
                f"""
                SELECT id, contact
                FROM {staging_table}
                WHERE upload_id = :uid
                """
            ),
            {"uid": uid},
        ).fetchall()

        if not rows:
            return 0

        updates = []
        for row in rows:
            phones = self.extract_phone_numbers(getattr(row, "contact", None))
            phone_val = ", ".join(phones) if phones else None
            updates.append({"id": row.id, "phone": phone_val})

        self._exec(
            text(
                f"""
                UPDATE {staging_table}
                SET phone = :phone
                WHERE id = :id
                """
            ),
            updates,
        )
        return len(updates)

    @classmethod
    def parse_right_holder_name(cls, raw_name: Optional[str]) -> tuple[Optional[int], str]:
        """Берёт ведущее число в начале строки, при наличии убирает ЛД и возвращает (число, остаток имени)."""
        if not raw_name:
            return None, ""

        text_val = str(raw_name).strip()
        match = cls._LEADING_NUM_RE.match(text_val)
        if not match:
            return None, text_val

        try:
            code_num = int(match.group(1))
        except ValueError:
            code_num = None

        cleaned_name = text_val[match.end():].strip()
        return code_num, cleaned_name

    def normalize_staging_dates_and_renewal(
        self,
        upload_id: str,
        staging_table: str = "staging_contract",
    ) -> int:
        """Переносит нормализованные даты начала/окончания и флаг auto_renewal в staging_contract."""
        uid = uuid.UUID(str(upload_id))

        rows = self._exec(
            text(
                f"""
                SELECT id, signed_date, valid_until
                FROM {staging_table}
                WHERE upload_id = :uid
                """
            ),
            {"uid": uid},
        ).fetchall()

        if not rows:
            return 0

        updates = []
        for row in rows:
            raw_start = getattr(row, "signed_date", None)
            raw_end = getattr(row, "valid_until", None)
            updates.append(
                {
                    "id": row.id,
                    "valid_from_parsed": self.normalize_date_value(raw_start),
                    "valid_until_parsed": self.normalize_date_value(raw_end),
                    "auto_renewal": self.has_auto_renewal(raw_start, raw_end),
                }
            )

        self._exec(
            text(
                f"""
                UPDATE {staging_table}
                SET
                    valid_from_parsed = :valid_from_parsed,
                    valid_until_parsed = :valid_until_parsed,
                    auto_renewal = :auto_renewal
                WHERE id = :id
                """
            ),
            updates,
        )
        return len(updates)


    def _get_or_create_unknown_holder_id(
        self,
        right_holder_table: str = "right_holder",
        unknown_name: str = "Неизвестный правообладатель",
    ) -> int:
        row = self._exec(
            text(f"SELECT id FROM {right_holder_table} WHERE name = :name AND iin_bin IS NULL LIMIT 1"),
            {"name": unknown_name},
        ).fetchone()
        if row:
            return int(row[0])

        created = self._exec(
            text(
                f"""
                INSERT INTO {right_holder_table} (name, type)
                VALUES (:name, 'UNKNOWN')
                RETURNING id
                """
            ),
            {"name": unknown_name},
        ).fetchone()
        return int(created[0])

    def publish_staging_to_contracts(
        self,
        upload_id: str,
        staging_table: str = "staging_contract",
        right_holder_table: str = "right_holder",
        matched_status: str = "ACTIVE",
        missing_holder_status: str = "NEEDS_REVIEW",
    ) -> dict[str, int]:
        """Записывает строки из staging_contract в contract: с ПО — ACTIVE, без ПО — NEEDS_REVIEW."""
        uid = uuid.UUID(str(upload_id))

        rows = self._exec(
            text(
                f"""
                SELECT
                    id,
                    contract_number,
                    right_holder_id,
                    contract_type,
                    signed_date,
                    valid_until,
                    valid_from_parsed,
                    valid_until_parsed,
                    auto_renewal,
                    comments
                FROM {staging_table}
                WHERE upload_id = :uid
                  AND contract_number IS NOT NULL
                  AND TRIM(CAST(contract_number AS TEXT)) <> ''
                ORDER BY id
                """
            ),
            {"uid": uid},
        ).fetchall()

        if not rows:
            return {"inserted_count": 0, "skipped_existing_count": 0}

        existing_numbers = {
            str(r[0])
            for r in self._exec(
                text("SELECT contract_number FROM contract WHERE contract_number IS NOT NULL")
            ).fetchall()
        }

        unknown_holder_id: Optional[int] = None
        to_insert: list[dict] = []
        skipped_existing = 0

        for row in rows:
            contract_no = str(row.contract_number).strip()
            if not contract_no:
                continue
            if contract_no in existing_numbers:
                skipped_existing += 1
                continue

            has_holder = row.right_holder_id is not None
            if has_holder:
                holder_id = int(row.right_holder_id)
                row_status = matched_status
            else:
                if unknown_holder_id is None:
                    unknown_holder_id = self._get_or_create_unknown_holder_id(right_holder_table)
                holder_id = unknown_holder_id
                row_status = missing_holder_status

            raw_end = getattr(row, "valid_until", None)
            valid_from_val = getattr(row, "valid_from_parsed", None) or self.normalize_date_value(
                getattr(row, "signed_date", None)
            )
            valid_to_val = getattr(row, "valid_until_parsed", None) or self.normalize_date_value(raw_end)
            auto_renewal_val = bool(getattr(row, "auto_renewal", False)) or self.has_auto_renewal(
                getattr(row, "signed_date", None),
                raw_end,
            )

            raw_comments = getattr(row, "comments", None)
            comment_parts: list[str] = []
            if raw_comments is not None and str(raw_comments).strip():
                comment_parts.append(str(raw_comments).strip())
            if not has_holder:
                comment_parts.append("ПО не найден при импорте")
            if valid_to_val is None and raw_end and str(raw_end).strip():
                comment_parts.append(str(raw_end).strip())
            comment_val = "; ".join(comment_parts)[:255] if comment_parts else None

            to_insert.append(
                {
                    "contract_number": contract_no,
                    "right_holder_id": holder_id,
                    "valid_from": valid_from_val,
                    "valid_to": valid_to_val,
                    "signed_date": valid_from_val,
                    "status": row_status,
                    "direction_type": getattr(row, "contract_type", None),
                    "file_path": None,
                    "file_name": None,
                    "comments": comment_val,
                    "auto_renewal": auto_renewal_val,
                }
            )
            existing_numbers.add(contract_no)

        if not to_insert:
            return {"inserted_count": 0, "skipped_existing_count": skipped_existing}

        self._exec(
            text(
                """
                INSERT INTO contract (
                    contract_number,
                    right_holder_id,
                    valid_from,
                    valid_to,
                    signed_date,
                    status,
                    direction_type,
                    file_path,
                    file_name,
                    comments,
                    auto_renewal
                )
                VALUES (
                    :contract_number,
                    :right_holder_id,
                    :valid_from,
                    :valid_to,
                    :signed_date,
                    :status,
                    :direction_type,
                    :file_path,
                    :file_name,
                    :comments,
                    :auto_renewal
                )
                """
            ),
            to_insert,
        )

        return {
            "inserted_count": len(to_insert),
            "skipped_existing_count": skipped_existing,
        }   
    def sync_right_holders_contacts_from_staging(
        self,
        upload_id: str,
        staging_table: str = "staging_contract",
        right_holder_table: str = "right_holder",
    ) -> int:
        uid = uuid.UUID(str(upload_id))

        rows = self._exec(
            text(
                f"""
                SELECT id, right_holder_id, phone, contact, email
                FROM {staging_table}
                WHERE upload_id = :uid
                AND right_holder_id IS NOT NULL
                ORDER BY id
                """
            ),
            {"uid": uid},
        ).fetchall()

        if not rows:
            return 0

        holder_updates: dict[int, dict[str, Optional[str]]] = {}
        for row in rows:
            hid = int(row.right_holder_id)
            if hid in holder_updates:
                continue

            raw_phone = getattr(row, "phone", None)
            phones = self.extract_phone_numbers(raw_phone or getattr(row, "contact", None))
            primary_phone = ", ".join(phones)[:100] if phones else None

            raw_email = getattr(row, "email", None)
            clean_email = self.normalize_email(raw_email)

            if primary_phone is not None or clean_email is not None:
                holder_updates[hid] = {
                    "id": hid,
                    "phone": primary_phone,
                    "email": clean_email,
                }

        if not holder_updates:
            return 0

        for payload in holder_updates.values():
            self._exec(
                text(
                    f"""
                    UPDATE {right_holder_table}
                    SET
                        phone = COALESCE(:phone, phone),
                        email = COALESCE(:email, email)
                    WHERE id = :id
                    """
                ),
                payload,
            )

        return len(holder_updates) 

    from types import SimpleNamespace


    def create_folders_for_active_contracts(self) -> dict[str, int]:
        rows = self.repo.get_active_contracts_with_holder()
        base_dir = getattr(DocumentService, "BASE_STORAGE_DIR", None)
        print(
            f"📁 [folders] Найдено активных договоров с ПО: {len(rows)}, BASE_STORAGE_DIR={base_dir}",
            flush=True,
        )

        created_count = 0
        skipped_count = 0

        for row in rows:
            contract_id = row.get("contract_id")
            holder_name = row.get("holder_name")
            if not holder_name:
                skipped_count += 1
                print(f"⚠️ [folders] Пропуск contract_id={contract_id}: пустое имя ПО", flush=True)
                continue

            contract_obj = SimpleNamespace(
                id=contract_id,
                contract_number=row.get("contract_number"),
                status=row.get("status"),
                right_holder_id=row.get("right_holder_id"),
            )
            holder_obj = SimpleNamespace(
                id=row.get("right_holder_id"),
                name=holder_name,
                alias=row.get("holder_alias"),
            )

            try:
                dir_path = DocumentService.ensure_active_contract_dir(contract_obj, holder_obj)
                if dir_path is not None:
                    created_count += 1
                    self._exec(
                        text(
                            """
                            UPDATE contract
                            SET file_path = :file_path
                            WHERE id = :id
                            """
                        ),
                        {"file_path": str(dir_path), "id": int(contract_id)},
                    )
                if dir_path is not None:
                    created_count += 1
                else:
                    skipped_count += 1
                    print(
                        f"⚠️ [folders] ensure_active_contract_dir вернул None для contract_id={contract_id}",
                        flush=True,
                    )
            except Exception as exc:
                skipped_count += 1
                print(f"❌ [folders] Ошибка для contract_id={contract_id}: {type(exc).__name__}: {exc}", flush=True)

        return {
            "total_matched": len(rows),
            "created_count": created_count,
            "skipped_count": skipped_count,
        }
 
    def sync_from_staging(
            self,
            upload_id: str,
            staging_table: str = "staging_contract",
        ) -> dict[str, int]:
            """Поэтапный разбор данных из staging_contract для указанного upload_id."""
            enriched_count = self.enrich_staging_license_numbers_and_contract_type(
                upload_id=upload_id,
                staging_table=staging_table,
            )
            linked_holders_count = self.link_staging_right_holders(
                upload_id=upload_id,
                staging_table=staging_table,
            )
            self.normalize_staging_dates_and_renewal(
                upload_id=upload_id,
                staging_table=staging_table,
            )
          
            normalized_phones_count = self.normalize_staging_phones(upload_id=upload_id, staging_table=staging_table)

            self.sync_right_holders_contacts_from_staging(upload_id=upload_id, staging_table=staging_table)

            inserted_count = self.publish_staging_to_contracts(
                upload_id=upload_id,
                staging_table=staging_table,
            )
            folders_created_count = self.create_folders_for_active_contracts()

            
            return {
                "enriched_count": enriched_count,
                "linked_holders_count": linked_holders_count,
                "normalized_phones_count": normalized_phones_count,
                "published_count": inserted_count,
                "folders_created_count": folders_created_count["created_count"]
              
            }

    def export_to_excel(
            self,
            output_dir: str = "/app/storage",
            rights_holder_id: Optional[int] = None,
            status: Optional[str] = None,
            direction_type: Optional[str] = None,
            search: Optional[str] = None,
        ) -> dict:
            os.makedirs(output_dir, exist_ok=True)

            where_clauses = ["1=1"]
            params: dict = {}

            if rights_holder_id is not None:
                where_clauses.append("c.right_holder_id = :rights_holder_id")
                params["rights_holder_id"] = int(rights_holder_id)

            if status:
                status_val = status.value if hasattr(status, "value") else str(status)
                where_clauses.append("c.status = :status")
                params["status"] = status_val

            if direction_type:
                dir_val = direction_type.value if hasattr(direction_type, "value") else str(direction_type)
                where_clauses.append("c.direction_type = :direction_type")
                params["direction_type"] = dir_val

            if search and str(search).strip():
                where_clauses.append(
                    "(CAST(c.contract_number AS TEXT) ILIKE :search OR COALESCE(rh.name, '') ILIKE :search)"
                )
                params["search"] = f"%{str(search).strip()}%"

            where_sql = " AND ".join(where_clauses)

            query = text(
                f"""
                SELECT
                    ROW_NUMBER() OVER (ORDER BY c.contract_number NULLS LAST, c.id) AS "Порядковый номер",
                    COALESCE(CAST(c.contract_number AS TEXT), '-') AS "Номер договора",
                    COALESCE(rh.name, '-') AS "ПО",
                    CONCAT_WS(
                        ' | ',
                        CASE
                            WHEN c.signed_date IS NOT NULL
                            THEN CONCAT('Подписан: ', TO_CHAR(c.signed_date, 'DD.MM.YYYY'))
                            ELSE NULL
                        END,
                        CONCAT(
                            'Действует: ',
                            COALESCE(TO_CHAR(c.valid_from, 'DD.MM.YYYY'), '-'),
                            ' - ',
                            COALESCE(TO_CHAR(c.valid_to, 'DD.MM.YYYY'), 'бессрочно')
                        )
                    ) AS "Даты",
                    COALESCE(CAST(c.status AS TEXT), '-') AS "Статус",
                    COALESCE(
                        STRING_AGG(DISTINCT CAST(ca.annex_number AS TEXT), ', ' ORDER BY CAST(ca.annex_number AS TEXT)),
                        ''
                    ) AS "Приложения"
                FROM contract c
                LEFT JOIN right_holder rh ON rh.id = c.right_holder_id
                LEFT JOIN contract_annex ca ON ca.contract_id = c.id
                WHERE {where_sql}
                GROUP BY
                    c.id,
                    c.contract_number,
                    rh.name,
                    c.signed_date,
                    c.valid_from,
                    c.valid_to,
                    c.status
                ORDER BY c.contract_number NULLS LAST, c.id
                """
            )

            base_filename = f"contracts_export_{datetime.now().strftime('%Y%m%d_%H%M%S')}"
            chunk_size = 50000
            total_rows = 0

            result = self._exec(query.execution_options(stream_results=True), params)
            headers = list(result.keys())

            tome_writer = TomeWriterFactory.create(
                "xlsx",
                base_filename,
                output_dir,
                headers,
                max_rows=chunk_size * 5,
            )

            try:
                while True:
                    chunk = result.fetchmany(chunk_size)
                    if not chunk:
                        break
                    tome_writer.write_rows(chunk)
                    total_rows += len(chunk)
            finally:
                tome_writer.close()

            return {
                "status": "success",
                "rows_exported": total_rows,
                "filename": f"{base_filename}_tom_1.xlsx",
                "output_dir": output_dir,
            }
            