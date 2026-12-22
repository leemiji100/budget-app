"""사용자에게 보여 줄 오류. 항상 '원인(message)'과 '해결 힌트(hint)'를 함께 가진다."""

from __future__ import annotations


class BudgetAppError(Exception):
    """이 프로그램에서 예상할 수 있는 모든 오류의 부모."""

    exit_code = 1

    def __init__(self, message: str, hint: str = "") -> None:
        super().__init__(message)
        self.message = message
        self.hint = hint


class ValidationError(BudgetAppError):
    """입력값이 규칙에 맞지 않음."""


class NotFoundError(BudgetAppError):
    """요청한 데이터가 없음."""


class StorageError(BudgetAppError):
    """저장 파일을 읽거나 쓸 수 없음."""


class UsageError(BudgetAppError):
    """명령어나 옵션을 잘못 씀."""

    exit_code = 2
