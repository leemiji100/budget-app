"""입력 검증. 문자열을 받아 올바른 값으로 바꾸고, 틀리면 ValidationError를 낸다.

대화형 입력, 옵션 입력, CSV 가져오기, 저장 파일 읽기가 모두 같은 함수를 쓴다.
"""

from __future__ import annotations

import re
from datetime import date

from .errors import ValidationError

TRANSACTION_TYPES = ("income", "expense")


def parse_date(text: str) -> str:
    text = text.strip()
    try:
        # fromisoformat은 20240115 같은 표기도 받아 주므로 모양을 먼저 확인한다.
        if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", text):
            raise ValueError
        date.fromisoformat(text)
    except ValueError:
        raise ValidationError(
            f"날짜 형식이 올바르지 않습니다 (YYYY-MM-DD): '{text}'", "예: 2024-01-15"
        ) from None
    return text


def parse_month(text: str) -> str:
    text = text.strip()
    try:
        if not re.fullmatch(r"[0-9]{4}-[0-9]{2}", text):
            raise ValueError
        date.fromisoformat(f"{text}-01")
    except ValueError:
        raise ValidationError(
            f"월 형식이 올바르지 않습니다 (YYYY-MM): '{text}'", "예: 2024-01"
        ) from None
    return text


def parse_type(text: str) -> str:
    value = text.strip().lower()
    if value not in TRANSACTION_TYPES:
        raise ValidationError(
            f"허용되지 않은 타입입니다: '{text.strip()}'",
            "income(수입) 또는 expense(지출) 중 하나를 입력하세요.",
        )
    return value


def parse_positive_int(text: str, label: str = "금액") -> int:
    """'15000'과 '15,000'을 모두 받는다."""
    value = text.strip().replace(",", "")
    if not re.fullmatch(r"[0-9]{1,15}", value) or int(value) == 0:
        raise ValidationError(
            f"{label}은(는) 1 이상의 정수여야 합니다: '{text.strip()}'", "예: 15000"
        )
    return int(value)


def parse_day(text: str) -> int:
    day = parse_positive_int(text, "날짜(일)")
    if day > 31:
        raise ValidationError(f"날짜(일)는 1~31 사이여야 합니다: {day}", "예: 25")
    return day


def parse_category_name(text: str) -> str:
    name = text.strip()
    if not name:
        raise ValidationError("카테고리명이 비어 있습니다.", "예: food")
    return name


def parse_tags(text: str) -> list[str]:
    """'meal, lunch' -> ['meal', 'lunch'] (빈 값과 중복은 제거)"""
    tags = (tag.strip() for tag in text.split(","))
    return list(dict.fromkeys(tag for tag in tags if tag))
