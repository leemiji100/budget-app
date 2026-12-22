"""서비스 계층. 가계부의 규칙을 담당한다. 화면 출력(print)과 입력(input)은 하지 않는다."""

from __future__ import annotations

import csv
import heapq
import os
import zipfile
from calendar import monthrange
from collections import defaultdict
from collections.abc import Iterator
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from typing import Any

from . import validators as v
from .errors import NotFoundError, StorageError, ValidationError
from .models import (
    ImportResult,
    MonthlySummary,
    RecurringRule,
    Transaction,
    TransactionFilter,
    id_number,
)
from .storage import (
    BudgetStore,
    CategoryStore,
    RecurringStore,
    TransactionRepository,
    atomic_writer,
)

DEFAULT_CATEGORIES = ("food", "transport", "rent", "salary", "etc")
CSV_COLUMNS = ("date", "type", "category", "amount", "memo", "tags")
CSV_REQUIRED = ("date", "type", "category", "amount")


class BudgetService:
    def __init__(self, data_dir: Path) -> None:
        self.data_dir = data_dir
        self.transactions = TransactionRepository(data_dir / "transactions.jsonl")
        self.categories = CategoryStore(data_dir / "categories.jsonl")
        self.budgets = BudgetStore(data_dir / "budgets.jsonl")
        self.recurring = RecurringStore(data_dir / "recurring.jsonl")
        self._files = (
            self.transactions.file,
            self.categories.file,
            self.budgets.file,
            self.recurring.file,
        )

    def initialize(self) -> list[str]:
        """없는 저장 파일과 기본 카테고리를 만들고, 한 일을 안내 문구로 돌려준다."""
        self.data_dir.mkdir(parents=True, exist_ok=True)
        notices: list[str] = []
        created = [file.path.name for file in self._files if file.ensure_exists()]
        if created:
            notices.append(f"저장 파일을 만들었습니다: {self.data_dir} ({', '.join(created)})")
        if not self.categories.names():
            self.categories.save(DEFAULT_CATEGORIES)
            notices.append(f"기본 카테고리를 등록했습니다: {', '.join(DEFAULT_CATEGORIES)}")
        return notices

    # ---------- 거래 ----------
    def add_transaction(
        self, *, date: str, type: str, category: str, amount: int, memo: str, tags: list[str]
    ) -> Transaction:
        self.require_category(category)
        tx = Transaction(
            id=_tx_id(self.transactions.next_number()),
            type=type, date=date, amount=amount, category=category, memo=memo, tags=tags,
        )
        self.transactions.add(tx)
        return tx

    def find(self, condition: TransactionFilter) -> Iterator[Transaction]:
        """조건에 맞는 거래를 저장된 순서로 하나씩 흘려보낸다."""
        return (tx for tx in self.transactions.stream() if condition.matches(tx))

    def latest(self, condition: TransactionFilter, limit: int | None) -> list[Transaction]:
        """최신순 결과.

        limit이 있으면 heapq.nlargest가 '지금까지 가장 최신인 N건'만 들고 있으므로
        파일이 아무리 커도 메모리에는 N건만 남는다. 없으면 조건에 맞는 거래만 모아 정렬한다.
        """
        found = self.find(condition)
        if limit is None:
            return sorted(found, key=lambda tx: tx.sort_key, reverse=True)
        return heapq.nlargest(limit, found, key=lambda tx: tx.sort_key)

    def update_transaction(self, tx_id: str, changes: dict[str, Any]) -> Transaction:
        if not changes:
            raise ValidationError(
                "수정할 항목이 없습니다.",
                "--date --type --category --amount --memo --tags 중 하나 이상을 쓰세요.",
            )
        if "category" in changes:
            self.require_category(changes["category"])
        return self.transactions.update(tx_id, lambda tx: replace(tx, **changes))

    def delete_transaction(self, tx_id: str) -> None:
        self.transactions.delete(tx_id)

    # ---------- 요약 / 예산 ----------
    def summarize(self, month: str, top: int) -> MonthlySummary:
        count = income = expense = 0
        by_category: defaultdict[str, int] = defaultdict(int)
        for tx in self.find(TransactionFilter(month=month)):
            count += 1
            if tx.type == "income":
                income += tx.amount
            else:
                expense += tx.amount
                by_category[tx.category] += tx.amount
        # 금액이 큰 순서, 같으면 이름 순서
        ranking = sorted(by_category.items(), key=lambda item: (-item[1], item[0]))
        return MonthlySummary(month, count, income, expense, ranking[:top], self.budgets.get(month))

    def set_budget(self, month: str, amount: int) -> None:
        self.budgets.set(month, amount)

    # ---------- 카테고리 ----------
    def require_category(self, name: str) -> None:
        names = self.categories.names()
        if name not in names:
            raise ValidationError(
                f"존재하지 않는 카테고리입니다: '{name}'",
                f"등록된 카테고리: {', '.join(names)} (추가하려면 category add)",
            )

    def add_category(self, name: str) -> None:
        names = self.categories.names()
        if name in names:
            raise ValidationError(f"이미 있는 카테고리입니다: '{name}'", "category list로 확인하세요.")
        self.categories.save([*names, name])

    def remove_category(self, name: str, replacement: str | None = None) -> int:
        """카테고리를 지운다. 쓰이고 있으면 대체 카테고리가 있어야 한다. 옮긴 건수를 돌려준다."""
        names = self.categories.names()
        if name not in names:
            raise NotFoundError(f"없는 카테고리입니다: '{name}'", "category list로 확인하세요.")
        if replacement is not None:
            self.require_category(replacement)
            if replacement == name:
                raise ValidationError(
                    "대체 카테고리가 삭제할 카테고리와 같습니다.", "다른 카테고리를 고르세요."
                )
        used = sum(1 for _ in self.find(TransactionFilter(category=name)))
        rules = self.recurring.all()
        used_rules = sum(1 for rule in rules if rule.category == name)
        if used or used_rules:
            if replacement is None:
                raise ValidationError(
                    f"사용 중인 카테고리라 삭제할 수 없습니다: '{name}' "
                    f"(거래 {used}건, 반복 규칙 {used_rules}건)",
                    "--replace-with <다른 카테고리>를 붙이면 내역을 옮기고 삭제합니다.",
                )
            # 내역을 먼저 옮기고 카테고리는 마지막에 지운다.
            # 중간에 멈춰도 '없는 카테고리를 쓰는 거래'는 생기지 않는다.
            self.transactions.replace_category(name, replacement)
            self.recurring.save(
                replace(rule, category=replacement) if rule.category == name else rule
                for rule in rules
            )
        self.categories.save(n for n in names if n != name)
        return used + used_rules

    # ---------- CSV ----------
    def export_csv(self, out: Path, condition: TransactionFilter) -> int:
        if out.resolve() in {file.path.resolve() for file in self._files}:
            raise ValidationError(
                f"가계부 저장 파일에는 내보낼 수 없습니다: {out}", "예: --out export.csv"
            )
        if out.is_dir() or not out.parent.is_dir():
            raise StorageError(f"파일을 만들 수 없는 경로입니다: {out}", "폴더가 있는지 확인하세요.")
        count = 0
        with atomic_writer(out, newline="") as file:
            writer = csv.writer(file)
            writer.writerow(CSV_COLUMNS)
            for tx in self.find(condition):
                writer.writerow(
                    [tx.date, tx.type, tx.category, tx.amount, tx.memo, ",".join(tx.tags)]
                )
                count += 1
        return count

    def import_csv(self, source: Path) -> ImportResult:
        """올바른 행만 등록하고, 잘못된 행은 이유와 함께 건너뛴다."""
        if not source.is_file():
            raise NotFoundError(f"파일을 찾을 수 없습니다: {source}", "파일 이름과 위치를 확인하세요.")
        result = ImportResult()
        try:
            self.transactions.add_many(self._read_csv(source, result))
        except UnicodeDecodeError:
            raise StorageError(
                f"UTF-8 파일이 아닙니다: {source}",
                "엑셀이라면 'CSV UTF-8(쉼표로 분리)' 형식으로 다시 저장하세요.",
            ) from None
        except csv.Error as error:
            raise StorageError(f"CSV를 읽을 수 없습니다: {error}", "CSV 형식을 확인하세요.") from None
        return result

    def _read_csv(self, source: Path, result: ImportResult) -> Iterator[Transaction]:
        categories = set(self.categories.names())
        number = self.transactions.next_number()
        with source.open(encoding="utf-8-sig", newline="") as file:
            reader = csv.DictReader(file)
            missing = [name for name in CSV_REQUIRED if name not in (reader.fieldnames or [])]
            if missing:
                raise ValidationError(
                    f"CSV 헤더에 필수 열이 없습니다: {', '.join(missing)}",
                    f"첫 줄은 이렇게 써야 합니다: {','.join(CSV_COLUMNS)}",
                )
            for row in reader:
                try:
                    category = (row["category"] or "").strip()
                    if category not in categories:
                        raise ValidationError(f"등록되지 않은 카테고리: '{category}'")
                    tx = Transaction(
                        id=_tx_id(number),
                        date=v.parse_date(row["date"] or ""),
                        type=v.parse_type(row["type"] or ""),
                        category=category,
                        amount=v.parse_positive_int(row["amount"] or ""),
                        memo=(row.get("memo") or "").strip(),
                        tags=v.parse_tags(row.get("tags") or ""),
                    )
                except ValidationError as error:
                    result.skipped.append(f"{reader.line_num}번째 줄: {error.message}")
                    continue
                number += 1
                result.imported += 1
                yield tx

    # ---------- 보너스: 반복 내역 ----------
    def add_recurring(
        self, *, type: str, category: str, amount: int, day: int, memo: str, tags: list[str]
    ) -> RecurringRule:
        self.require_category(category)
        # 지운 규칙의 번호를 다시 쓰면 '이미 생성됨'으로 착각하므로, 거래에 남은 번호도 함께 본다.
        used = [id_number(rule.id) for rule in self.recurring.all()]
        past = (
            id_number(tx.recurring_key.split(":")[0])
            for tx in self.transactions.stream()
            if tx.recurring_key
        )
        number = max(max(used, default=0), max(past, default=0)) + 1
        rule = RecurringRule(f"RC-{number:04d}", type, day, amount, category, memo, tags)
        self.recurring.add(rule)
        return rule

    def remove_recurring(self, rule_id: str) -> None:
        rules = self.recurring.all()
        if all(rule.id != rule_id for rule in rules):
            raise NotFoundError(
                f"없는 반복 규칙입니다: id={rule_id}", "recurring list로 id를 확인하세요."
            )
        self.recurring.save(rule for rule in rules if rule.id != rule_id)

    def run_recurring(self, month: str) -> tuple[list[Transaction], int]:
        """그 달의 반복 내역을 만든다. (새 거래, 이미 있어서 건너뛴 수)"""
        rules = self.recurring.all()
        done = {tx.recurring_key for tx in self.transactions.stream() if tx.recurring_key}
        year, month_number = map(int, month.split("-"))
        last_day = monthrange(year, month_number)[1]
        number = self.transactions.next_number()
        created: list[Transaction] = []
        for rule in rules:
            key = f"{rule.id}:{month}"
            if key in done:
                continue
            created.append(
                Transaction(
                    id=_tx_id(number + len(created)),
                    type=rule.type,
                    # 31일 규칙은 2월이면 28일(또는 29일)로 맞춘다.
                    date=f"{month}-{min(rule.day, last_day):02d}",
                    amount=rule.amount,
                    category=rule.category,
                    memo=rule.memo,
                    tags=rule.tags,
                    recurring_key=key,
                )
            )
        if created:
            self.transactions.add_many(created)
        return created, len(rules) - len(created)

    # ---------- 보너스: 백업 ----------
    def backup(self) -> Path:
        """저장 파일 전체를 날짜와 시간이 들어간 zip 하나로 묶는다."""
        folder = self.data_dir / "backups"
        folder.mkdir(exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        target = folder / f"backup_{stamp}.zip"
        extra = 2
        while target.exists():  # 같은 초에 두 번 실행해도 덮어쓰지 않는다.
            target = folder / f"backup_{stamp}_{extra}.zip"
            extra += 1
        temp = target.with_suffix(".tmp")
        try:
            with zipfile.ZipFile(temp, "w", zipfile.ZIP_DEFLATED) as archive:
                for file in self._files:
                    archive.write(file.path, file.path.name)
            os.replace(temp, target)
        finally:
            temp.unlink(missing_ok=True)
        return target


def _tx_id(number: int) -> str:
    return f"TX-{number:06d}"
