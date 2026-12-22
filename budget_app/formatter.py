"""출력 모양 담당. 외부 라이브러리 없이 표를 맞춘다."""

from __future__ import annotations

import unicodedata
from collections.abc import Sequence

from .models import MonthlySummary, RecurringRule, Transaction


def display_width(text: str) -> int:
    """터미널에서 차지하는 칸 수. 한글은 2칸이라 len()으로는 줄이 맞지 않는다."""
    return sum(2 if unicodedata.east_asian_width(ch) in "WF" else 1 for ch in text)


def format_table(headers: Sequence[str], rows: Sequence[Sequence[str]], right: set[int]) -> str:
    """right에 든 번호의 열은 오른쪽 정렬한다."""
    cells = [[" ".join(cell.split()) for cell in row] for row in rows]
    widths = [max(display_width(row[i]) for row in [headers, *cells]) for i in range(len(headers))]

    def line(row: Sequence[str]) -> str:
        parts = []
        for i, cell in enumerate(row):
            space = " " * (widths[i] - display_width(cell))
            parts.append(space + cell if i in right else cell + space)
        return " | ".join(parts).rstrip()

    return "\n".join([line(headers), "-+-".join("-" * w for w in widths), *map(line, cells)])


def format_transactions(items: Sequence[Transaction]) -> str:
    rows = [
        [tx.id, tx.date, tx.type, tx.category, f"{tx.amount:,}", tx.memo, ", ".join(tx.tags)]
        for tx in items
    ]
    return format_table(["ID", "날짜", "타입", "카테고리", "금액", "메모", "태그"], rows, {4})


def format_rules(rules: Sequence[RecurringRule]) -> str:
    rows = [
        [r.id, f"매월 {r.day}일", r.type, r.category, f"{r.amount:,}", r.memo, ", ".join(r.tags)]
        for r in rules
    ]
    return format_table(["ID", "날짜", "타입", "카테고리", "금액", "메모", "태그"], rows, {1, 4})


def format_summary(summary: MonthlySummary, top: int) -> str:
    lines = [f"[{summary.month} 요약]"]
    if summary.count == 0:
        lines.append("데이터 없음")
    else:
        lines += [
            f"총 수입: {summary.income:,}원",
            f"총 지출: {summary.expense:,}원",
            f"잔액: {summary.balance:,}원",
        ]
    if summary.budget is not None:
        lines.append(f"예산: {summary.budget:,}원 (사용률 {summary.usage_rate:.1f}%)")
        if summary.expense > summary.budget:
            lines.append(f"[경고] 예산을 {summary.expense - summary.budget:,}원 초과했습니다!")
    if summary.top_expenses:
        lines += ["", f"지출 TOP {top}"]
        lines += [
            f"{rank}) {name} {amount:,}원"
            for rank, (name, amount) in enumerate(summary.top_expenses, start=1)
        ]
    return "\n".join(lines)
