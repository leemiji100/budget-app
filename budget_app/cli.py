"""CLI 계층. 명령어를 해석하고, 입력을 받고, 결과를 출력한다. 계산과 저장은 서비스에 맡긴다."""

from __future__ import annotations

import argparse
import logging
import re
import sys
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any, NoReturn, TypeVar

from . import formatter
from . import validators as v
from .decorators import handle_errors, log_command, logger, measure_time, print_error
from .errors import UsageError, ValidationError
from .models import TransactionFilter
from .service import BudgetService

T = TypeVar("T")
MAX_SKIP_REASONS = 10


# ---------- 대화형 입력 ----------
def ask(label: str, parse: Callable[[str], T]) -> T:
    """올바른 값을 넣을 때까지 다시 묻는다."""
    while True:
        try:
            return parse(input(f"{label}: "))
        except ValidationError as error:
            print_error(error.message, error.hint)


def ask_category(service: BudgetService) -> str:
    """등록된 카테고리를 받는다. 없는 이름이면 바로 등록할지 묻는다."""
    while True:
        names = service.categories.names()
        name = ask(f"카테고리({', '.join(names)})", v.parse_category_name)
        if name in names:
            return name
        print_error(f"존재하지 않는 카테고리입니다: '{name}'")
        if input(f"'{name}'을(를) 새로 등록할까요? (y/n): ").strip().lower() == "y":
            service.add_category(name)
            return name


# ---------- 명령 ----------
def cmd_add(args: argparse.Namespace, service: BudgetService) -> int:
    tx = service.add_transaction(
        date=ask("날짜(YYYY-MM-DD)", v.parse_date),
        type=ask("타입(income/expense)", v.parse_type),
        category=ask_category(service),
        amount=ask("금액(양수)", v.parse_positive_int),
        memo=input("메모(선택): ").strip(),
        tags=v.parse_tags(input("태그(쉼표로 구분, 없으면 엔터): ")),
    )
    print(f"[저장 완료] id={tx.id}")
    return 0


def cmd_list(args: argparse.Namespace, service: BudgetService) -> int:
    limit = v.parse_positive_int(args.limit, "--limit")
    return _print_transactions(service, TransactionFilter(), limit)


def cmd_search(args: argparse.Namespace, service: BudgetService) -> int:
    condition = _period(args)
    condition.category = args.category
    condition.type = None if args.type is None else v.parse_type(args.type)
    condition.keyword = args.q
    condition.tag = args.tag
    limit = None if args.limit is None else v.parse_positive_int(args.limit, "--limit")
    return _print_transactions(service, condition, limit)


def _print_transactions(
    service: BudgetService, condition: TransactionFilter, limit: int | None
) -> int:
    items = service.latest(condition, limit)
    print(formatter.format_transactions(items) if items else "조건에 맞는 거래가 없습니다.")
    return 0


def _period(args: argparse.Namespace) -> TransactionFilter:
    start = None if args.date_from is None else v.parse_date(args.date_from)
    end = None if args.date_to is None else v.parse_date(args.date_to)
    if start and end and start > end:
        raise ValidationError(
            f"시작일({start})이 종료일({end})보다 늦습니다.", "--from과 --to를 바꿔 보세요."
        )
    return TransactionFilter(date_from=start, date_to=end)


def cmd_update(args: argparse.Namespace, service: BudgetService) -> int:
    parsers: dict[str, Callable[[str], Any]] = {
        "date": v.parse_date,
        "type": v.parse_type,
        "category": v.parse_category_name,
        "amount": v.parse_positive_int,
        "memo": str.strip,
        "tags": v.parse_tags,
    }
    # 사용자가 쓴 옵션만 골라 바꾼다. --memo ""처럼 빈 값을 주면 내용을 지운다.
    changes = {
        name: parse(getattr(args, name))
        for name, parse in parsers.items()
        if getattr(args, name) is not None
    }
    tx = service.update_transaction(args.id, changes)
    print(f"[수정 완료] id={tx.id}")
    print(formatter.format_transactions([tx]))
    return 0


def cmd_delete(args: argparse.Namespace, service: BudgetService) -> int:
    service.delete_transaction(args.id)
    print(f"[삭제 완료] id={args.id}")
    return 0


def cmd_summary(args: argparse.Namespace, service: BudgetService) -> int:
    top = v.parse_positive_int(args.top, "--top")
    print(formatter.format_summary(service.summarize(v.parse_month(args.month), top), top))
    return 0


def cmd_budget_set(args: argparse.Namespace, service: BudgetService) -> int:
    month, amount = v.parse_month(args.month), v.parse_positive_int(args.amount)
    service.set_budget(month, amount)
    print(f"[저장 완료] {month} 예산 {amount:,}원")
    return 0


def cmd_budget_list(args: argparse.Namespace, service: BudgetService) -> int:
    budgets = service.budgets.all()
    for month, amount in budgets.items():
        print(f"- {month}: {amount:,}원")
    if not budgets:
        print("설정된 예산이 없습니다.")
    return 0


def cmd_category_add(args: argparse.Namespace, service: BudgetService) -> int:
    name = _name_or_ask(args)
    service.add_category(name)
    print(f"[저장 완료] category={name}")
    return 0


def cmd_category_list(args: argparse.Namespace, service: BudgetService) -> int:
    for name in service.categories.names():
        print(f"- {name}")
    return 0


def cmd_category_remove(args: argparse.Namespace, service: BudgetService) -> int:
    name = _name_or_ask(args)
    moved = service.remove_category(name, args.replace_with)
    print(f"[삭제 완료] category={name}")
    if moved:
        print(f"[안내] 내역 {moved}건을 '{args.replace_with}'(으)로 옮겼습니다.")
    return 0


def _name_or_ask(args: argparse.Namespace) -> str:
    if args.name is not None:
        return v.parse_category_name(args.name)
    return ask("카테고리명", v.parse_category_name)


def cmd_export(args: argparse.Namespace, service: BudgetService) -> int:
    if args.month is None and args.date_from is None and args.date_to is None:
        raise UsageError(
            "내보낼 기간이 없습니다.",
            "--month YYYY-MM 또는 --from YYYY-MM-DD --to YYYY-MM-DD를 쓰세요.",
        )
    if args.month is None and (args.date_from is None or args.date_to is None):
        raise UsageError("--from과 --to는 함께 써야 합니다.", "예: --from 2024-01-01 --to 2024-01-31")
    condition = _period(args)
    condition.month = None if args.month is None else v.parse_month(args.month)
    count = service.export_csv(Path(args.out), condition)
    print(f"[완료] {args.out} ({count} records)")
    return 0


def cmd_import(args: argparse.Namespace, service: BudgetService) -> int:
    result = service.import_csv(Path(args.source))
    print(f"[완료] imported={result.imported}, skipped={len(result.skipped)}")
    for reason in result.skipped[:MAX_SKIP_REASONS]:
        print(f"  - {reason}")
    if len(result.skipped) > MAX_SKIP_REASONS:
        print(f"  - 그 외 {len(result.skipped) - MAX_SKIP_REASONS}건")
    return 0


def cmd_backup(args: argparse.Namespace, service: BudgetService) -> int:
    print(f"[백업 완료] {service.backup()}")
    return 0


def cmd_recurring_add(args: argparse.Namespace, service: BudgetService) -> int:
    rule = service.add_recurring(
        type=ask("타입(income/expense)", v.parse_type),
        category=ask_category(service),
        amount=ask("금액(양수)", v.parse_positive_int),
        day=ask("매월 며칠(1~31)", v.parse_day),
        memo=input("메모(선택): ").strip(),
        tags=v.parse_tags(input("태그(쉼표로 구분, 없으면 엔터): ")),
    )
    print(f"[저장 완료] id={rule.id}")
    return 0


def cmd_recurring_list(args: argparse.Namespace, service: BudgetService) -> int:
    rules = service.recurring.all()
    print(formatter.format_rules(rules) if rules else "등록된 반복 규칙이 없습니다.")
    return 0


def cmd_recurring_remove(args: argparse.Namespace, service: BudgetService) -> int:
    service.remove_recurring(args.id)
    print(f"[삭제 완료] id={args.id}")
    return 0


def cmd_recurring_run(args: argparse.Namespace, service: BudgetService) -> int:
    month = v.parse_month(args.month)
    created, skipped = service.run_recurring(month)
    print(f"[완료] {month} 생성={len(created)}, 이미 있음={skipped}")
    if created:
        print(formatter.format_transactions(created))
    return 0


# ---------- 명령어 해석 ----------
class KoreanParser(argparse.ArgumentParser):
    """argparse의 영어 오류를 '원인 + 힌트' 형식으로 바꾼다."""

    def error(self, message: str) -> NoReturn:
        patterns = (
            (r"the following arguments are required: (.+)", "필수 항목이 빠졌습니다: {}"),
            (r"unrecognized arguments: (.+)", "알 수 없는 옵션입니다: {}"),
            (r"argument (.+): expected one argument", "옵션에 값이 필요합니다: {}"),
            (r".*invalid choice: '?([^' ]*)'?.*", "없는 명령입니다: {}"),
        )
        for pattern, korean in patterns:
            if match := re.fullmatch(pattern, message, re.DOTALL):
                message = korean.format(match[1])
                break
        raise UsageError(message, f"사용법: {self.prog} --help")


def build_parser() -> argparse.ArgumentParser:
    # 옵션 표기를 --로 통일하려고 argparse가 자동으로 넣는 -h를 끄고 --help만 등록한다.
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--help", action="help", help="사용 방법을 보여 줍니다")
    # SUPPRESS: 명령 뒤에 --data-dir를 안 썼을 때 명령 앞에 쓴 값을 덮어쓰지 않게 한다.
    common.add_argument(
        "--data-dir", default=argparse.SUPPRESS, metavar="폴더", help="저장 폴더 (기본: ./data)"
    )
    options: dict[str, Any] = {"parents": [common], "add_help": False, "allow_abbrev": False}

    root = KoreanParser(prog="python -m budget_app", description="콘솔 가계부", **options)
    commands = root.add_subparsers(dest="command", metavar="<command>", required=True)

    def command(
        group: Any, name: str, help_text: str, handler: Callable[..., int]
    ) -> argparse.ArgumentParser:
        parser = group.add_parser(name, help=help_text, description=help_text, **options)
        parser.set_defaults(handler=handler)
        return parser

    def group(name: str, help_text: str) -> Any:
        parser = commands.add_parser(name, help=help_text, description=help_text, **options)
        return parser.add_subparsers(dest="action", metavar="<action>", required=True)

    def period(parser: argparse.ArgumentParser) -> None:
        parser.add_argument("--from", dest="date_from", metavar="YYYY-MM-DD", help="시작일(포함)")
        parser.add_argument("--to", dest="date_to", metavar="YYYY-MM-DD", help="종료일(포함)")

    command(commands, "add", "거래 추가 (대화형)", cmd_add)

    p = command(commands, "list", "거래 목록 (최신순)", cmd_list)
    p.add_argument("--limit", default="10", metavar="N", help="보여 줄 개수 (기본: 10)")

    p = command(commands, "search", "거래 검색 (최신순)", cmd_search)
    period(p)
    p.add_argument("--category", metavar="이름", help="카테고리")
    p.add_argument("--type", metavar="income|expense", help="타입")
    p.add_argument("--q", metavar="단어", help="메모에 들어 있는 단어")
    p.add_argument("--tag", metavar="태그", help="태그")
    p.add_argument("--limit", metavar="N", help="보여 줄 개수 (기본: 전부)")

    p = command(commands, "summary", "월별 요약", cmd_summary)
    p.add_argument("--month", required=True, metavar="YYYY-MM", help="요약할 달")
    p.add_argument("--top", default="5", metavar="N", help="지출 상위 카테고리 수 (기본: 5)")

    p = command(commands, "update", "거래 수정 (옵션 방식)", cmd_update)
    p.add_argument("--id", required=True, metavar="ID", help="수정할 거래 id")
    p.add_argument("--date", metavar="YYYY-MM-DD", help="새 날짜")
    p.add_argument("--type", metavar="income|expense", help="새 타입")
    p.add_argument("--category", metavar="이름", help="새 카테고리")
    p.add_argument("--amount", metavar="금액", help="새 금액")
    p.add_argument("--memo", metavar="메모", help="새 메모")
    p.add_argument("--tags", metavar="a,b", help="새 태그 (전체 교체)")

    p = command(commands, "delete", "거래 삭제", cmd_delete)
    p.add_argument("--id", required=True, metavar="ID", help="삭제할 거래 id")

    budget = group("budget", "예산 설정/조회")
    p = command(budget, "set", "월 예산 저장", cmd_budget_set)
    p.add_argument("--month", required=True, metavar="YYYY-MM", help="예산을 정할 달")
    p.add_argument("--amount", required=True, metavar="금액", help="예산 금액")
    command(budget, "list", "예산 목록", cmd_budget_list)

    category = group("category", "카테고리 관리")
    p = command(category, "add", "카테고리 추가", cmd_category_add)
    p.add_argument("--name", metavar="이름", help="카테고리명 (없으면 물어봄)")
    command(category, "list", "카테고리 목록", cmd_category_list)
    p = command(category, "remove", "카테고리 삭제", cmd_category_remove)
    p.add_argument("--name", metavar="이름", help="카테고리명 (없으면 물어봄)")
    p.add_argument("--replace-with", metavar="이름", help="사용 중인 내역을 옮길 카테고리")

    p = command(commands, "import", "CSV 가져오기", cmd_import)
    p.add_argument("--from", dest="source", required=True, metavar="CSV", help="가져올 파일")

    p = command(commands, "export", "CSV 내보내기 (기간 필수)", cmd_export)
    p.add_argument("--out", required=True, metavar="CSV", help="만들 파일")
    p.add_argument("--month", metavar="YYYY-MM", help="내보낼 달")
    period(p)

    command(commands, "backup", "[보너스] 저장 파일 백업", cmd_backup)

    recurring = group("recurring", "[보너스] 반복 내역")
    command(recurring, "add", "반복 규칙 추가 (대화형)", cmd_recurring_add)
    command(recurring, "list", "반복 규칙 목록", cmd_recurring_list)
    p = command(recurring, "remove", "반복 규칙 삭제", cmd_recurring_remove)
    p.add_argument("--id", required=True, metavar="ID", help="삭제할 규칙 id")
    p = command(recurring, "run", "특정 달의 내역 자동 생성", cmd_recurring_run)
    p.add_argument("--month", required=True, metavar="YYYY-MM", help="내역을 만들 달")
    return root


def _setup_logging(data_dir: Path) -> logging.Handler:
    handler = logging.FileHandler(data_dir / "budget_app.log", encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    logger.setLevel(logging.INFO)
    logger.propagate = False
    logger.addHandler(handler)
    return handler


@log_command
@measure_time
def run_command(args: argparse.Namespace, service: BudgetService) -> int:
    """모든 명령이 지나가는 한 곳. 여기에만 붙이면 전체에 로그와 시간 측정이 적용된다."""
    return args.handler(args, service)


@handle_errors
def main(argv: Sequence[str] | None = None) -> int:
    # 콘솔이 표현하지 못하는 글자(이모지 등) 때문에 멈추지 않게 한다.
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")

    args = build_parser().parse_args(argv)
    data_dir = Path(getattr(args, "data_dir", "data"))
    service = BudgetService(data_dir)
    notices = service.initialize()
    for notice in notices:
        print(f"[안내] {notice}")

    handler = _setup_logging(data_dir)
    try:
        code = run_command(args, service)
        sys.stdout.flush()
        return code
    finally:
        logger.removeHandler(handler)
        handler.close()
