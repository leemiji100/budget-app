"""공통 관심사(예외 처리, 실행 로그, 시간 측정)를 기능 코드에서 떼어 낸 데코레이터."""

from __future__ import annotations

import functools
import logging
import os
import sys
import time
from collections.abc import Callable
from typing import ParamSpec, TypeVar

from .errors import BudgetAppError

P = ParamSpec("P")
R = TypeVar("R")

logger = logging.getLogger("budget_app")


def print_error(message: str, hint: str = "") -> None:
    print(f"[오류] {message}", file=sys.stderr)
    if hint:
        print(f"[힌트] {hint}", file=sys.stderr)


def handle_errors(func: Callable[P, int]) -> Callable[P, int]:
    """예외를 '원인 + 힌트' 출력과 종료 코드로 바꾼다. 스택트레이스는 화면에 나오지 않는다."""

    @functools.wraps(func)
    def wrapper(*args: P.args, **kwargs: P.kwargs) -> int:
        try:
            return func(*args, **kwargs)
        except BudgetAppError as error:
            print_error(error.message, error.hint)
            return error.exit_code
        except KeyboardInterrupt:
            print()
            print_error("사용자가 취소했습니다.", "입력 중이던 내용은 저장되지 않았습니다.")
            return 130
        except EOFError:
            print()
            print_error("입력이 중간에 끝났습니다.", "모든 항목을 끝까지 입력하세요.")
            return 1
        except BrokenPipeError:  # 예: list | head
            os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
            return 1
        except OSError as error:
            print_error(
                f"파일을 읽거나 쓸 수 없습니다: {error.filename or ''} ({error.strerror})",
                "경로와 권한을 확인하고, 다른 프로그램에서 열어 둔 파일은 닫으세요.",
            )
            return 1
        except Exception:
            # 자세한 내용은 log_command가 로그 파일에만 남긴다.
            print_error("예상하지 못한 문제가 생겼습니다.", "데이터 폴더의 budget_app.log를 확인하세요.")
            return 1

    return wrapper


def log_command(func: Callable[P, R]) -> Callable[P, R]:
    """시작, 완료, 실패를 로그 파일에 남긴다."""

    @functools.wraps(func)
    def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
        # 거래 내용은 개인 정보라서 명령 이름만 남긴다.
        name = getattr(args[0], "command", func.__name__) if args else func.__name__
        logger.info("시작 %s", name)
        try:
            result = func(*args, **kwargs)
        except (BudgetAppError, OSError, EOFError, KeyboardInterrupt) as error:
            logger.warning("실패 %s (%s)", name, type(error).__name__)
            raise
        except Exception:
            logger.exception("예상하지 못한 오류 %s", name)  # 스택트레이스는 로그 파일에만
            raise
        logger.info("완료 %s", name)
        return result

    return wrapper


def measure_time(func: Callable[P, R]) -> Callable[P, R]:
    """걸린 시간을 로그 파일에 남긴다. 실패해도 finally 덕분에 기록된다."""

    @functools.wraps(func)
    def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
        started = time.perf_counter()
        try:
            return func(*args, **kwargs)
        finally:
            logger.info("실행 시간 %.1fms", (time.perf_counter() - started) * 1000)

    return wrapper
