"""데이터 모델. 데이터가 어떤 모양인지만 알고, 파일이나 화면은 모른다."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any

from . import validators as v


@dataclass
class Transaction:
    """거래 한 건."""

    id: str
    type: str
    date: str
    amount: int
    category: str
    memo: str = ""
    tags: list[str] = field(default_factory=list)
    # 반복 내역이 만든 거래만 'RC-0001:2024-01' 값을 가진다(같은 달 중복 생성 방지용).
    recurring_key: str = ""

    @property
    def sort_key(self) -> tuple[str, int]:
        """최신순 정렬 기준: 날짜, 같은 날이면 나중에 등록한 것."""
        return self.date, id_number(self.id)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Transaction:
        id_number(data["id"])
        return cls(
            id=data["id"],
            type=v.parse_type(data["type"]),
            date=v.parse_date(data["date"]),
            amount=v.parse_positive_int(str(data["amount"])),
            category=v.parse_category_name(data["category"]),
            memo=str(data.get("memo", "")),
            tags=[str(tag) for tag in data.get("tags", [])],
            recurring_key=str(data.get("recurring_key", "")),
        )


@dataclass
class Category:
    name: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Category:
        return cls(name=v.parse_category_name(data["name"]))


@dataclass
class Budget:
    month: str
    amount: int

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Budget:
        return cls(
            month=v.parse_month(data["month"]),
            amount=v.parse_positive_int(str(data["amount"])),
        )


@dataclass
class RecurringRule:
    """매달 반복되는 내역의 규칙(월급, 월세 등)."""

    id: str
    type: str
    day: int
    amount: int
    category: str
    memo: str = ""
    tags: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> RecurringRule:
        id_number(data["id"])
        return cls(
            id=data["id"],
            type=v.parse_type(data["type"]),
            day=v.parse_day(str(data["day"])),
            amount=v.parse_positive_int(str(data["amount"])),
            category=v.parse_category_name(data["category"]),
            memo=str(data.get("memo", "")),
            tags=[str(tag) for tag in data.get("tags", [])],
        )


@dataclass
class TransactionFilter:
    """검색/내보내기 조건. None인 조건은 검사하지 않는다."""

    date_from: str | None = None
    date_to: str | None = None
    month: str | None = None
    category: str | None = None
    type: str | None = None
    keyword: str | None = None
    tag: str | None = None

    def matches(self, tx: Transaction) -> bool:
        # YYYY-MM-DD는 글자 순서와 날짜 순서가 같아서 문자열로 바로 비교할 수 있다.
        if self.date_from is not None and tx.date < self.date_from:
            return False
        if self.date_to is not None and tx.date > self.date_to:
            return False
        if self.month is not None and not tx.date.startswith(self.month):
            return False
        if self.category is not None and tx.category != self.category:
            return False
        if self.type is not None and tx.type != self.type:
            return False
        if self.keyword is not None and self.keyword.lower() not in tx.memo.lower():
            return False
        if self.tag is not None and self.tag.lower() not in [t.lower() for t in tx.tags]:
            return False
        return True


@dataclass
class MonthlySummary:
    month: str
    count: int
    income: int
    expense: int
    top_expenses: list[tuple[str, int]]
    budget: int | None

    @property
    def balance(self) -> int:
        return self.income - self.expense

    @property
    def usage_rate(self) -> float | None:
        """예산 사용률(%). 예산이 없으면 None."""
        return None if self.budget is None else self.expense / self.budget * 100


@dataclass
class ImportResult:
    imported: int = 0
    skipped: list[str] = field(default_factory=list)


def id_number(record_id: str) -> int:
    """'TX-000012' -> 12"""
    return int(record_id.split("-")[1])
