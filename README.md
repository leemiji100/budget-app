# 콘솔 가계부 (budget_app)

수입과 지출을 파일에 저장하고 검색, 요약, 예산 관리까지 하는 터미널 프로그램입니다.
Python 3.10 이상이면 되고, 표준 라이브러리만 씁니다.

## 실행 방법

`README.md`가 있는 폴더에서 실행합니다.

```
python -m budget_app <command> [options]
python -m budget_app --help
python -m budget_app summary --help
```

윈도우에서 `python`이 실행되지 않으면 `py -m budget_app ...`으로 실행하세요.

테스트:

```
python -m unittest discover -s tests
```

## 주요 명령

| 명령 | 입력 방식 | 예시 |
| --- | --- | --- |
| add | 대화형 | `python -m budget_app add` |
| list | 옵션 | `python -m budget_app list --limit 3` |
| search | 옵션 | `python -m budget_app search --from 2024-01-01 --to 2024-01-31 --category food --type expense --q 점심 --tag meal` |
| summary | 옵션 | `python -m budget_app summary --month 2024-01 --top 3` |
| budget | 옵션 | `python -m budget_app budget set --month 2024-01 --amount 500000` / `budget list` |
| category | 대화형 또는 `--name` | `category add` / `category list` / `category remove --name food --replace-with etc` |
| update | **옵션 방식으로 고정** | `python -m budget_app update --id TX-000001 --amount 9000 --memo 저녁` |
| delete | 옵션 | `python -m budget_app delete --id TX-000001` |
| import | 옵션 | `python -m budget_app import --from sample/import.csv` |
| export | 옵션 | `python -m budget_app export --out export.csv --month 2024-01` |
| backup (보너스) | - | `python -m budget_app backup` |
| recurring (보너스) | add만 대화형 | `recurring add` / `recurring list` / `recurring run --month 2024-02` / `recurring remove --id RC-0001` |

- `update`는 쓴 옵션의 항목만 바꿉니다. `--tags`는 태그 전체를 교체합니다.
- `export`는 `--month` 또는 `--from`과 `--to`가 꼭 필요합니다.
- 같은 달에 `recurring run`을 여러 번 해도 내역은 한 번만 생깁니다. 31일 규칙은 짧은 달이면 마지막 날로 맞춥니다.

## 저장 파일

기본 위치는 `./data`이고, `--data-dir 폴더`로 바꿀 수 있습니다. 형식은 JSONL(한 줄에 JSON 하나, UTF-8)입니다.

| 파일 | 내용 | 한 줄 예시 |
| --- | --- | --- |
| transactions.jsonl | 거래 | `{"id": "TX-000001", "type": "expense", "date": "2024-01-15", "amount": 15000, "category": "food", "memo": "점심", "tags": ["meal"], "recurring_key": ""}` |
| categories.jsonl | 카테고리 | `{"name": "food"}` |
| budgets.jsonl | 월 예산 | `{"month": "2024-01", "amount": 500000}` |
| recurring.jsonl | 반복 규칙 | `{"id": "RC-0001", "type": "expense", "day": 25, "amount": 500000, "category": "rent", "memo": "월세", "tags": []}` |
| budget_app.log | 실행 로그 | 명령 이름, 성공/실패, 걸린 시간 |
| backups/ | 백업 zip | `backup_20240131_213000.zip` |

- 파일이 없으면 첫 실행 때 자동으로 만듭니다.
- 카테고리 파일이 비어 있으면 기본 카테고리(food, transport, rent, salary, etc)를 자동 등록합니다(안 A).
- 되돌리기: 백업 zip을 풀어 나온 `.jsonl` 파일들을 `data` 폴더에 덮어씁니다.

## import / export CSV 스키마

UTF-8, 첫 줄은 헤더입니다. 예시는 `sample/import.csv`에 있습니다.

| column | required | 설명 |
| --- | --- | --- |
| date | Y | YYYY-MM-DD |
| type | Y | income / expense |
| category | Y | 등록된 카테고리 |
| amount | Y | 양수 정수 |
| memo | N | 문자열 |
| tags | N | 쉼표(,) 구분 문자열. 여러 개면 `"meal,lunch"`처럼 큰따옴표로 묶음 |

- 잘못된 행은 이유를 보여 주고 건너뜁니다(`skipped`). 파일 자체를 읽을 수 없으면 한 건도 등록하지 않습니다.
- 중복 검사는 하지 않으므로 같은 파일을 두 번 가져오면 거래도 두 번 등록됩니다.
- 엑셀에서 만든 파일은 `CSV UTF-8(쉼표로 분리)` 형식으로 저장하세요.

## 오류와 종료 코드

오류는 `[오류] 원인`과 `[힌트] 해결 방법`으로 출력합니다. 스택트레이스는 로그 파일에만 남습니다.

| 코드 | 의미 |
| --- | --- |
| 0 | 정상 |
| 1 | 입력값, 데이터, 파일 오류 |
| 2 | 명령어나 옵션 사용 오류 |
| 130 | Ctrl+C로 취소 |

## 구조

```
budget_app/
  cli.py         명령어 해석, 입력, 출력
  service.py     가계부 규칙(요약, 카테고리 삭제 조건, CSV, 반복 내역, 백업)
  storage.py     파일 읽기/쓰기
  models.py      데이터 구조(dataclass)
  validators.py  입력 검증
  formatter.py   표와 요약 출력 모양
  decorators.py  예외 처리, 로그, 시간 측정
  errors.py      오류 종류
```

호출 방향은 `cli → service → storage` 한쪽뿐입니다. 저장 방식을 바꾸면 storage만, 화면을 바꾸면 cli와 formatter만 고칩니다.

### 제너레이터 스트리밍

`JsonlFile.stream()`은 `yield`로 한 줄씩 읽어 거래를 하나씩 내보냅니다.
최신순 `list`는 `heapq.nlargest(N, ...)`를 써서 읽는 동안 가장 최신인 N건만 기억합니다.
거래 20만 건(25MB)에서 잰 최대 메모리 사용량은 다음과 같습니다.

| 방식 | 최대 메모리 |
| --- | --- |
| 스트리밍 + 최신 10건만 유지 (`list`) | 약 0.05MB |
| 전체를 리스트로 읽기 | 약 93MB |

`search`는 `--limit`이 없으면 조건에 맞는 거래를 모두 모아 정렬합니다. 결과가 아주 많으면 `--limit`을 쓰세요.

### 데코레이터

| 데코레이터 | 붙인 곳 | 하는 일 |
| --- | --- | --- |
| `@handle_errors` | `main` | 예외를 원인 + 힌트와 종료 코드로 바꿈 |
| `@log_command` | `run_command` | 시작, 완료, 실패 기록 |
| `@measure_time` | `run_command` | 걸린 시간 기록 |

### 타입 힌트

`TransactionRepository.update(tx_id: str, change: Callable[[Transaction], Transaction]) -> Transaction`은
"id와 거래를 바꾸는 함수를 주면, 바뀐 거래를 돌려준다"는 약속을 본문을 읽지 않아도 알려 줍니다.
`BudgetStore.get(month) -> int | None`은 예산이 없을 수 있다는 점까지 드러냅니다.

### 안전한 저장

수정, 삭제, 가져오기는 임시 파일에 전부 쓴 뒤 `os.replace`로 한 번에 교체합니다. 중간에 실패하면 임시 파일만 버리고 원본은 그대로입니다.
저장 파일에 깨진 줄이 있으면 건너뛰지 않고 줄 번호를 알리며 멈춥니다. 건너뛰면 다음 수정 때 그 줄이 사라지기 때문입니다.

### 알아 둘 점

- 새 id는 남아 있는 가장 큰 번호 + 1입니다. 마지막 거래를 지우면 그 번호가 다시 쓰일 수 있습니다.
- 한 사람이 한 번에 하나씩 실행하는 것을 전제로 하며, 동시 실행을 막는 잠금은 없습니다.
