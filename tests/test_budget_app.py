"""실행: python -m unittest discover -s tests"""

from __future__ import annotations

import contextlib
import io
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from budget_app.cli import main


class BudgetAppTest(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.data = self.root / "data"
        self.tx_file = self.data / "transactions.jsonl"
        self.run_app("category", "list")  # 첫 실행 안내를 미리 끝낸다.

    def run_app(self, *args: str, inputs: list[str] | None = None) -> tuple[int, str]:
        """명령을 실행하고 (종료 코드, 화면 출력)을 돌려준다."""
        screen = io.StringIO()
        with (
            contextlib.redirect_stdout(screen),
            contextlib.redirect_stderr(screen),
            patch("builtins.input", side_effect=[*(inputs or []), EOFError]),
        ):
            code = main(["--data-dir", str(self.data), *args])
        return code, screen.getvalue()

    def add(self, date: str, kind: str, category: str, amount: str, memo: str = "", tags: str = ""):
        code, out = self.run_app("add", inputs=[date, kind, category, amount, memo, tags])
        self.assertEqual(code, 0, out)

    def add_samples(self) -> None:
        self.add("2024-01-15", "expense", "food", "15000", "점심", "meal")
        self.add("2024-01-10", "income", "salary", "3000000")
        self.add("2024-01-20", "expense", "rent", "200000", "월세")

    def test_first_run_creates_files_and_categories(self) -> None:
        for name in ("transactions", "categories", "budgets"):
            self.assertTrue((self.data / f"{name}.jsonl").exists())
        self.assertIn("- food", self.run_app("category", "list")[1])

    def test_add_asks_again_on_wrong_input(self) -> None:
        inputs = ["2024-13-40", "2024-01-15", "spend", "expense", "food", "-5", "0", "100", "", ""]
        code, out = self.run_app("add", inputs=inputs)
        self.assertEqual(code, 0)
        self.assertIn("id=TX-000001", out)
        self.assertEqual(out.count("[오류]"), 4)

    def test_add_can_register_new_category(self) -> None:
        inputs = ["2024-01-15", "expense", "book", "y", "100", "", ""]
        self.assertEqual(self.run_app("add", inputs=inputs)[0], 0)
        self.assertIn("- book", self.run_app("category", "list")[1])

    def test_cancelled_add_saves_nothing(self) -> None:
        code, _ = self.run_app("add", inputs=["2024-01-15", "expense"])
        self.assertEqual(code, 1)
        self.assertEqual(self.tx_file.read_text(encoding="utf-8"), "")

    def test_list_is_latest_first_with_limit(self) -> None:
        self.add_samples()
        out = self.run_app("list", "--limit", "2")[1]
        self.assertLess(out.index("TX-000003"), out.index("TX-000001"))
        self.assertNotIn("TX-000002", out)

    def test_search_conditions(self) -> None:
        self.add_samples()
        cases = [
            (["--from", "2024-01-15", "--to", "2024-01-20"], {"1", "3"}),
            (["--category", "rent"], {"3"}),
            (["--type", "income"], {"2"}),
            (["--q", "점심"], {"1"}),
            (["--tag", "meal"], {"1"}),
            (["--type", "expense", "--q", "월세"], {"3"}),
        ]
        for options, expected in cases:
            with self.subTest(options=options):
                out = self.run_app("search", *options)[1]
                self.assertEqual({n for n in "123" if f"TX-00000{n}" in out}, expected)

    def test_summary_and_budget(self) -> None:
        self.add_samples()
        self.run_app("budget", "set", "--month", "2024-01", "--amount", "500000")
        out = self.run_app("summary", "--month", "2024-01", "--top", "1")[1]
        for text in ("3,000,000원", "215,000원", "2,785,000원", "43.0%", "1) rent 200,000원"):
            self.assertIn(text, out)
        self.assertNotIn("2) ", out)
        self.assertNotIn("[경고]", out)
        self.run_app("budget", "set", "--month", "2024-01", "--amount", "200000")
        self.assertIn("[경고]", self.run_app("summary", "--month", "2024-01")[1])
        self.assertIn("데이터 없음", self.run_app("summary", "--month", "2024-02")[1])

    def test_update_changes_only_given_fields(self) -> None:
        self.add_samples()
        code, out = self.run_app("update", "--id", "TX-000001", "--amount", "9000", "--memo", "")
        self.assertEqual(code, 0)
        self.assertIn("9,000", out)
        self.assertIn("meal", out)
        self.assertNotIn("점심", out)

    def test_missing_id_leaves_file_untouched(self) -> None:
        self.add_samples()
        before = self.tx_file.read_bytes()
        for args in (["delete", "--id", "TX-9"], ["update", "--id", "TX-9", "--amount", "1"]):
            code, out = self.run_app(*args)
            self.assertEqual(code, 1)
            self.assertIn("없는 데이터", out)
        self.assertEqual(self.tx_file.read_bytes(), before)
        self.assertEqual(list(self.data.glob(".*.tmp")), [])

    def test_delete(self) -> None:
        self.add_samples()
        self.assertEqual(self.run_app("delete", "--id", "TX-000001")[0], 0)
        self.assertNotIn("TX-000001", self.run_app("list")[1])

    def test_failed_replace_keeps_original(self) -> None:
        self.add_samples()
        before = self.tx_file.read_bytes()
        with patch("budget_app.storage.os.replace", side_effect=PermissionError(13, "거부")):
            code, out = self.run_app("delete", "--id", "TX-000001")
        self.assertEqual(code, 1)
        self.assertIn("[힌트]", out)
        self.assertEqual(self.tx_file.read_bytes(), before)

    def test_used_category_needs_replacement(self) -> None:
        self.add_samples()
        self.assertEqual(self.run_app("category", "remove", "--name", "food")[0], 1)
        code, _ = self.run_app("category", "remove", "--name", "food", "--replace-with", "etc")
        self.assertEqual(code, 0)
        self.assertNotIn("- food", self.run_app("category", "list")[1])
        self.assertIn("TX-000001", self.run_app("search", "--category", "etc")[1])

    def test_export_then_import_gives_same_data(self) -> None:
        self.add("2024-01-15", "expense", "food", "15000", '점심, "특식"', "meal,lunch")
        out_file = self.root / "out.csv"
        self.assertEqual(self.run_app("export", "--out", str(out_file), "--month", "2024-01")[0], 0)
        self.assertIn("imported=1, skipped=0", self.run_app("import", "--from", str(out_file))[1])
        out = self.run_app("search", "--tag", "lunch", "--q", '점심, "특식"')[1]
        self.assertIn("TX-000001", out)
        self.assertIn("TX-000002", out)

    def test_export_needs_period_and_protects_data(self) -> None:
        self.assertEqual(self.run_app("export", "--out", str(self.root / "a.csv"))[0], 2)
        code, _ = self.run_app("export", "--out", str(self.tx_file), "--month", "2024-01")
        self.assertEqual(code, 1)

    def test_import_skips_bad_rows(self) -> None:
        source = self.root / "in.csv"
        source.write_text(
            "date,type,category,amount\n2024-01-01,expense,food,100\n"
            "2024-02-30,expense,food,100\n2024-01-01,expense,nope,100\n2024-01-01\n",
            encoding="utf-8",
        )
        self.assertIn("imported=1, skipped=3", self.run_app("import", "--from", str(source))[1])

    def test_import_is_all_or_nothing_on_broken_file(self) -> None:
        source = self.root / "in.csv"
        source.write_bytes("date,type,category,amount,memo\n2024-01-01,expense,food,1,점심".encode("cp949"))
        code, out = self.run_app("import", "--from", str(source))
        self.assertEqual(code, 1)
        self.assertIn("UTF-8", out)
        self.assertEqual(self.tx_file.read_text(encoding="utf-8"), "")

    def test_broken_storage_line_is_reported(self) -> None:
        self.add_samples()
        with self.tx_file.open("a", encoding="utf-8") as file:
            file.write('{"id": "TX-0000')
        code, out = self.run_app("list")
        self.assertEqual(code, 1)
        self.assertIn("4번째 줄", out)
        self.assertNotIn("Traceback", out)

    def test_usage_errors_are_not_zero(self) -> None:
        for args in ([], ["nope"], ["summary"], ["list", "--nope"], ["list", "--limit"]):
            with self.subTest(args=args):
                code, out = self.run_app(*args)
                self.assertEqual(code, 2)
                self.assertIn("[힌트]", out)

    def test_unexpected_error_hides_traceback(self) -> None:
        with patch("budget_app.service.BudgetService.latest", side_effect=RuntimeError("bug")):
            code, out = self.run_app("list")
        self.assertEqual(code, 1)
        self.assertNotIn("Traceback", out)
        self.assertIn("Traceback", (self.data / "budget_app.log").read_text(encoding="utf-8"))

    def test_recurring_runs_once_per_month(self) -> None:
        self.run_app("recurring", "add", inputs=["expense", "rent", "500000", "31", "월세", ""])
        self.assertIn("2024-02-29", self.run_app("recurring", "run", "--month", "2024-02")[1])
        self.assertIn("생성=0, 이미 있음=1", self.run_app("recurring", "run", "--month", "2024-02")[1])

    def test_backup_contains_all_files(self) -> None:
        self.add_samples()
        self.run_app("backup")
        self.run_app("backup")
        backups = list((self.data / "backups").glob("*.zip"))
        self.assertEqual(len(backups), 2)
        with zipfile.ZipFile(backups[0]) as archive:
            self.assertEqual(archive.read("transactions.jsonl"), self.tx_file.read_bytes())


if __name__ == "__main__":
    unittest.main()
