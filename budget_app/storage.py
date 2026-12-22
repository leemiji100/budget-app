"""저장소 계층. 파일을 읽고 쓰는 방법은 이 파일만 안다.

- 읽기: yield로 한 줄씩 흘려보낸다(파일 전체를 메모리에 올리지 않는다).
- 다시 쓰기: 임시 파일에 모두 쓴 뒤 한 번에 교체한다(중간에 꺼져도 원본은 그대로).
"""

from __future__ import annotations

import json
import os
import tempfile
from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import IO, Any, Generic, Protocol, TypeVar

from .errors import BudgetAppError, NotFoundError, StorageError
from .models import Budget, Category, RecurringRule, Transaction, id_number


class Record(Protocol):
    def to_dict(self) -> dict[str, Any]: ...


T = TypeVar("T", bound=Record)


@contextmanager
def atomic_writer(path: Path, newline: str = "\n") -> Iterator[IO[str]]:
    """임시 파일에 쓰고, 끝까지 성공했을 때만 원본과 바꾼다."""
    fd, temp_name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline=newline) as file:
            yield file
            file.flush()
            os.fsync(file.fileno())  # 디스크에 실제로 기록될 때까지 기다린다.
        os.replace(temp_name, path)
    except BaseException:
        Path(temp_name).unlink(missing_ok=True)
        raise


class JsonlFile(Generic[T]):
    """한 줄에 JSON 하나씩 저장하는 파일."""

    def __init__(self, path: Path, from_dict: Callable[[dict[str, Any]], T]) -> None:
        self.path = path
        self._from_dict = from_dict

    def ensure_exists(self) -> bool:
        """파일이 없으면 만든다. 새로 만들었으면 True."""
        if self.path.exists():
            return False
        self.path.touch()
        return True

    def stream(self) -> Iterator[T]:
        """제너레이터: 한 줄 읽고 -> 객체 하나를 내보내고 -> 다음 요청까지 멈춘다."""
        line_number = 0
        try:
            with self.path.open(encoding="utf-8-sig") as file:
                for line_number, line in enumerate(file, start=1):
                    if line.strip():
                        yield self._parse(line, line_number)
        except UnicodeDecodeError:
            raise self._broken(line_number + 1) from None

    def _parse(self, line: str, line_number: int) -> T:
        try:
            return self._from_dict(json.loads(line))
        except (BudgetAppError, ValueError, KeyError, TypeError, AttributeError, IndexError):
            # 조용히 건너뛰면 다음 다시 쓰기 때 그 줄이 사라진다. 그래서 멈추고 알린다.
            raise self._broken(line_number) from None

    def _broken(self, line_number: int) -> StorageError:
        return StorageError(
            f"저장 파일이 손상되었습니다: {self.path} ({line_number}번째 줄 근처)",
            "그 줄을 고치거나, backups 폴더의 백업 파일로 되돌리세요.",
        )

    def append(self, item: T) -> None:
        with self.path.open("ab+") as file:
            # 마지막 줄에 줄바꿈이 없으면 두 기록이 한 줄로 붙으므로 먼저 채운다.
            if file.seek(0, os.SEEK_END) > 0:
                file.seek(-1, os.SEEK_END)
                if file.read(1) != b"\n":
                    file.write(b"\n")
            file.write(_to_line(item).encode("utf-8"))
            file.flush()
            os.fsync(file.fileno())

    def rewrite(self, items: Iterable[T]) -> None:
        with atomic_writer(self.path) as file:
            for item in items:
                file.write(_to_line(item))


def _to_line(item: Record) -> str:
    return json.dumps(item.to_dict(), ensure_ascii=False) + "\n"


class TransactionRepository:
    def __init__(self, path: Path) -> None:
        self.file: JsonlFile[Transaction] = JsonlFile(path, Transaction.from_dict)

    def stream(self) -> Iterator[Transaction]:
        return self.file.stream()

    def next_number(self) -> int:
        return max((id_number(tx.id) for tx in self.stream()), default=0) + 1

    def add(self, tx: Transaction) -> None:
        self.file.append(tx)

    def add_many(self, new_items: Iterable[Transaction]) -> None:
        """여러 건을 한 번에 추가한다. 도중에 실패하면 한 건도 추가되지 않는다."""

        def merged() -> Iterator[Transaction]:
            yield from self.stream()
            yield from new_items

        self.file.rewrite(merged())

    def update(self, tx_id: str, change: Callable[[Transaction], Transaction]) -> Transaction:
        updated: list[Transaction] = []

        def changed() -> Iterator[Transaction]:
            for tx in self.stream():
                if tx.id == tx_id:
                    tx = change(tx)
                    updated.append(tx)
                yield tx
            if not updated:
                raise _no_transaction(tx_id)  # 임시 파일은 버려지고 원본은 그대로다.

        self.file.rewrite(changed())
        return updated[0]

    def delete(self, tx_id: str) -> None:
        def remaining() -> Iterator[Transaction]:
            found = False
            for tx in self.stream():
                if tx.id == tx_id:
                    found = True
                else:
                    yield tx
            if not found:
                raise _no_transaction(tx_id)

        self.file.rewrite(remaining())

    def replace_category(self, old: str, new: str) -> None:
        def changed() -> Iterator[Transaction]:
            for tx in self.stream():
                if tx.category == old:
                    tx.category = new
                yield tx

        self.file.rewrite(changed())


def _no_transaction(tx_id: str) -> NotFoundError:
    return NotFoundError(f"없는 데이터입니다: id={tx_id}", "list 명령으로 id를 확인하세요.")


class CategoryStore:
    def __init__(self, path: Path) -> None:
        self.file: JsonlFile[Category] = JsonlFile(path, Category.from_dict)

    def names(self) -> list[str]:
        return [category.name for category in self.file.stream()]

    def save(self, names: Iterable[str]) -> None:
        self.file.rewrite(Category(name) for name in names)


class BudgetStore:
    def __init__(self, path: Path) -> None:
        self.file: JsonlFile[Budget] = JsonlFile(path, Budget.from_dict)

    def get(self, month: str) -> int | None:
        return self.all().get(month)

    def all(self) -> dict[str, int]:
        return {budget.month: budget.amount for budget in self.file.stream()}

    def set(self, month: str, amount: int) -> None:
        budgets = self.all()
        budgets[month] = amount
        self.file.rewrite(Budget(m, a) for m, a in sorted(budgets.items()))


class RecurringStore:
    def __init__(self, path: Path) -> None:
        self.file: JsonlFile[RecurringRule] = JsonlFile(path, RecurringRule.from_dict)

    def all(self) -> list[RecurringRule]:
        return list(self.file.stream())

    def add(self, rule: RecurringRule) -> None:
        self.file.append(rule)

    def save(self, rules: Iterable[RecurringRule]) -> None:
        self.file.rewrite(rules)
