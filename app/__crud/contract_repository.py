"""ContractRepository — DB access for the `contract` table (Contract module)."""
from __future__ import annotations




from typing import Any, Optional
from sqlalchemy import and_, func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import joinedload, Session

from models import Contract

# Whitelisted sort columns to avoid arbitrary ORDER BY injection from client input.
SORTABLE_COLUMNS = {
    "id": Contract.id,
    "contract_number": Contract.contract_number,
    "status": Contract.status,
    "valid_from": Contract.valid_from,
    "valid_to": Contract.valid_to,
}


class ContractNumberConflictError(Exception):
    """Raised when a contract with the same contract_number already exists."""


class ContractRepository:
    def __init__(self, db: Session):
        self.db = db

    def get_by_id(self, contract_id: int) -> Optional[Contract]:
        return (
            self.db.query(Contract)
            .options(joinedload(Contract.right_holder))
            .filter(Contract.id == contract_id)
            .first()
        )

    def get_by_number(self, contract_number: str) -> Optional[Contract]:
        return (
            self.db.query(Contract)
            .options(joinedload(Contract.right_holder))
            .filter(Contract.contract_number == contract_number)
            .first()
        )

    def get_all(
        self,
        *,
        right_holder_id: Optional[int] = None,
        status: Optional[str] = None,
        direction_type: Optional[str] = None,
        search: Optional[str] = None,
        sort_by: Optional[str] = None,
        sort_dir: str = "desc",
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[Contract], int]:
        query = self.db.query(Contract).options(joinedload(Contract.right_holder))

        if right_holder_id is not None:
            query = query.filter(Contract.right_holder_id == right_holder_id)
        if status is not None:
            query = query.filter(Contract.status == status)
        if direction_type is not None:
            query = query.filter(Contract.direction_type == direction_type)
        if search:
            query = query.filter(Contract.contract_number.ilike(f"%{search}%"))

        total = query.count()
        order_column = SORTABLE_COLUMNS.get(sort_by, Contract.id)
        order_clause = order_column.asc() if sort_dir == "asc" else order_column.desc()
        items = query.order_by(order_clause).offset(offset).limit(limit).all()
        return items, total

    def create(self, data: dict[str, Any]) -> Contract:
        obj = Contract(**data)
        self.db.add(obj)
        try:
            self.db.commit()
        except IntegrityError as exc:
            self.db.rollback()
            raise ContractNumberConflictError(str(exc)) from exc
        self.db.refresh(obj)
        return obj

    def update(self, contract_id: int, data: dict[str, Any]) -> Optional[Contract]:
        obj = self.get_by_id(contract_id)
        if not obj:
            return None

        for key, value in data.items():
            setattr(obj, key, value)

        try:
            self.db.commit()
        except IntegrityError as exc:
            self.db.rollback()
            raise ContractNumberConflictError(str(exc)) from exc
        self.db.refresh(obj)
        return obj

    def delete(self, contract_id: int) -> bool:
        obj = self.get_by_id(contract_id)
        if not obj:
            return False
        self.db.delete(obj)
        try:
            self.db.commit()
        except IntegrityError:
            self.db.rollback()
            raise
        return True


    def get_active_contracts_with_holder(self) -> list[Contract]:
        stmt = (
            select(Contract)
            .options(joinedload(Contract.right_holder))
            .where(
                and_(
                    Contract.status == "ACTIVE",
                    Contract.right_holder_id.isnot(None),
                    Contract.contract_number.isnot(None),
                    func.btrim(Contract.contract_number) != "",
                )
            )
            .order_by(Contract.id)
        )
        return list(self.db.execute(stmt).scalars().unique().all())




    def get_active_contracts_with_holder(self) -> list[dict]:
        sql = text(
            """
            SELECT
                c.id AS contract_id,
                c.contract_number,
                c.status,
                c.right_holder_id,
                rh.name AS holder_name,
                rh.alias AS holder_alias
            FROM contract c
            INNER JOIN right_holder rh ON rh.id = c.right_holder_id
            WHERE c.status = 'ACTIVE'
            AND c.right_holder_id IS NOT NULL
            AND c.contract_number IS NOT NULL
            AND BTRIM(CAST(c.contract_number AS TEXT)) <> ''
            ORDER BY c.id
            """
        )
        rows = self.db.execute(sql).mappings().all()
        return [dict(r) for r in rows]