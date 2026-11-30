# -*- coding: utf-8 -*-
"""导入中心：暂存 → 校验 → 提交 → 核账。

这一组测试钉住 CSV 进账本的**四条纪律**：

* **导入绝不直接写正式业务表** —— 先暂存（staging），校验通过才进正式数据。
* **重复导入同一份 CSV 不产生重复交易**（R9）—— 去重靠确定性 id。
* **坏行不拖累好行** —— 部分成功，坏行说清楚错在哪。
* **导入持仓 = 当天的基线**，不是回填一笔三年前的买入（用户 2026-11-30 拍板）。

**如何运行**::

    python3 -m unittest discover -s tests -v
"""
import os
import sys
import unittest
from datetime import date
from decimal import Decimal

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))), "src"))

from vlab.application.imports import ImportService, detect_columns  # noqa: E402
from vlab.application.ledger import LedgerService  # noqa: E402
from vlab.core.errors import ValidationError  # noqa: E402
from vlab.infrastructure.database import Database  # noqa: E402

D = Decimal


class ImportTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.db = Database(":memory:")
        self.db.migrate()
        self.ledger = LedgerService(self.db)
        self.importer = ImportService(self.db, self.ledger)
        self.hh = self.ledger.create_household("我的家")
        self.account = self.ledger.create_account(self.hh.id, "招行活期", "bank", "CNY")
        self.category = self.ledger.categories.get_by_code("fund")
        self.asset = self.ledger.create_asset(
            self.hh.id,
            "沪深300ETF",
            "fund",
            "CNY",
            category_id=self.category.id,
            account_id=self.account.id,
            market_symbol="510300",
        )

    def tearDown(self) -> None:
        self.db.close()

    def good_rows(self):
        """三行：一行好、一行缺金额、一行日期读不懂。"""
        return [
            {"交易日期": "2026-01-02", "证券代码": "510300", "方向": "买入",
             "数量": "1000", "成交价": "4.00", "流水号": "A-1"},
            {"交易日期": "2026-01-03", "证券代码": "510300", "方向": "买入",
             "数量": "500", "成交价": "4.00", "流水号": "A-2"},
            {"交易日期": "不是日期", "证券代码": "510300", "方向": "买入",
             "数量": "10", "成交价": "4.00", "流水号": "A-3"},
        ]


class TestTheTemplates(ImportTestCase):
    def test_the_columns_are_detected_from_a_chinese_header(self):
        mapping = detect_columns(["交易日期", "证券代码", "方向", "数量", "成交价"], "transaction")
        self.assertEqual(mapping["date"], "交易日期")
        self.assertEqual(mapping["symbol"], "证券代码")
        self.assertEqual(mapping["type"], "方向")
        self.assertEqual(mapping["quantity"], "数量")
        self.assertEqual(mapping["price"], "成交价")

    def test_a_column_that_is_not_in_the_file_is_simply_not_mapped(self):
        mapping = detect_columns(["date", "amount"], "transaction")
        self.assertNotIn("fee", mapping)
        self.assertEqual(mapping["amount"], "amount")

    def test_an_unknown_import_type_is_refused(self):
        with self.assertRaises(ValidationError):
            detect_columns(["date"], "nonsense")


class TestTheStaging(ImportTestCase):
    def test_staging_writes_no_business_rows(self):
        batch = self.importer.stage("券商流水.csv", "transaction", self.good_rows())
        self.assertEqual(len(self.ledger.transactions.list_by_household(self.hh.id)), 0)
        self.assertEqual(batch["total_rows"], 3)

    def test_the_rows_are_kept_for_review(self):
        batch = self.importer.stage("券商流水.csv", "transaction", self.good_rows())
        rows = self.importer.rows.list_for_batch(batch["batch_id"])
        self.assertEqual(len(rows), 3)
        self.assertEqual({str(r["status"]) for r in rows}, {"pending"})


class TestTheValidation(ImportTestCase):
    def test_a_good_row_is_valid_and_a_bad_row_is_not(self):
        batch = self.importer.stage("券商流水.csv", "transaction", self.good_rows())
        report = self.importer.validate(batch["batch_id"], self.hh.id)
        self.assertEqual(report["counts"]["valid"], 2)
        self.assertEqual(report["counts"]["invalid"], 1)

    def test_the_problem_says_which_row_and_why(self):
        batch = self.importer.stage("券商流水.csv", "transaction", self.good_rows())
        report = self.importer.validate(batch["batch_id"], self.hh.id)
        problem = report["problems"][0]
        self.assertEqual(problem["row_number"], 3)
        self.assertIn("日期", problem["message"])

    def test_the_rows_keep_their_error_message(self):
        batch = self.importer.stage("券商流水.csv", "transaction", self.good_rows())
        self.importer.validate(batch["batch_id"], self.hh.id)
        rows = self.importer.rows.list_for_batch(batch["batch_id"])
        bad = [r for r in rows if str(r["status"]) == "invalid"][0]
        self.assertIn("日期", str(bad["error_message"]))


class TestTheCommit(ImportTestCase):
    def test_commit_writes_the_good_rows(self):
        batch = self.importer.stage("券商流水.csv", "transaction", self.good_rows())
        self.importer.validate(batch["batch_id"], self.hh.id)
        result = self.importer.commit(batch["batch_id"], self.hh.id)
        self.assertEqual(result["imported"], 2)
        self.assertEqual(result["failed"], 1)
        self.assertEqual(len(self.ledger.transactions.list_by_household(self.hh.id)), 2)

    def test_a_bad_row_does_not_stop_the_good_rows(self):
        batch = self.importer.stage("券商流水.csv", "transaction", self.good_rows())
        self.importer.validate(batch["batch_id"], self.hh.id)
        self.importer.commit(batch["batch_id"], self.hh.id)
        rows = self.importer.rows.list_for_batch(batch["batch_id"])
        imported = [r for r in rows if str(r["status"]) == "imported"]
        invalid = [r for r in rows if str(r["status"]) == "invalid"]
        self.assertEqual(len(imported), 2)
        self.assertEqual(len(invalid), 1)

    def test_a_dry_run_writes_nothing(self):
        batch = self.importer.stage("券商流水.csv", "transaction", self.good_rows())
        self.importer.validate(batch["batch_id"], self.hh.id)
        result = self.importer.commit(batch["batch_id"], self.hh.id, dry_run=True)
        self.assertEqual(result["imported"], 2)
        self.assertEqual(len(self.ledger.transactions.list_by_household(self.hh.id)), 0)

    def test_the_holdings_are_rebuilt_after_a_transaction_import(self):
        batch = self.importer.stage("券商流水.csv", "transaction", self.good_rows())
        self.importer.validate(batch["batch_id"], self.hh.id)
        self.importer.commit(batch["batch_id"], self.hh.id)
        holdings = self.ledger.holdings(self.hh.id)
        self.assertEqual(len(holdings), 1)
        self.assertEqual(holdings[0].quantity, D("1500"))

    def test_the_commit_is_audited(self):
        batch = self.importer.stage("券商流水.csv", "transaction", self.good_rows())
        self.importer.validate(batch["batch_id"], self.hh.id)
        self.importer.commit(batch["batch_id"], self.hh.id)
        trail = self.ledger.audit_trail("import_batch", batch["batch_id"])
        actions = [t["action"] for t in trail]
        self.assertIn("stage", actions)
        self.assertIn("validate", actions)
        self.assertIn("commit", actions)


class TestTheDuplicateImport(ImportTestCase):
    """重复导入同一份 CSV **不产生重复交易**（R9）。"""

    def test_importing_the_same_file_twice_does_not_double_count(self):
        first = self.importer.stage("券商流水.csv", "transaction", self.good_rows())
        self.importer.validate(first["batch_id"], self.hh.id)
        self.importer.commit(first["batch_id"], self.hh.id)
        self.assertEqual(len(self.ledger.transactions.list_by_household(self.hh.id)), 2)

        second = self.importer.stage("券商流水.csv", "transaction", self.good_rows())
        report = self.importer.validate(second["batch_id"], self.hh.id)
        self.assertEqual(report["counts"]["duplicate"], 2)
        self.assertEqual(report["counts"]["valid"], 0)

        result = self.importer.commit(second["batch_id"], self.hh.id)
        self.assertEqual(result["imported"], 0)
        self.assertEqual(result["skipped"], 2)
        self.assertEqual(len(self.ledger.transactions.list_by_household(self.hh.id)), 2)

    def test_committing_the_same_batch_twice_does_not_double_count(self):
        batch = self.importer.stage("券商流水.csv", "transaction", self.good_rows())
        self.importer.validate(batch["batch_id"], self.hh.id)
        self.importer.commit(batch["batch_id"], self.hh.id)
        again = self.importer.commit(batch["batch_id"], self.hh.id)
        self.assertEqual(again["imported"], 0)
        self.assertEqual(again["skipped"], 2)  # 已经导过的两行
        self.assertEqual(again["failed"], 1)  # 当初就坏的那一行，还是坏的
        self.assertEqual(len(self.ledger.transactions.list_by_household(self.hh.id)), 2)


class TestTheAssetImport(ImportTestCase):
    def test_importing_an_asset_creates_the_asset(self):
        rows = [{"资产名称": "国债逆回购", "类别": "债券", "数量": "10000", "成本": "100"}]
        batch = self.importer.stage("持仓.csv", "asset", rows)
        self.importer.validate(batch["batch_id"], self.hh.id)
        result = self.importer.commit(batch["batch_id"], self.hh.id)
        self.assertEqual(result["imported"], 1)
        names = [a.name for a in self.ledger.assets.list_by_household(self.hh.id)]
        self.assertIn("国债逆回购", names)

    def test_importing_a_holding_creates_an_opening_baseline_today(self):
        """持仓导入 = **今天的基线**，不是回填一笔三年前的买入。"""
        rows = [{"资产名称": "国债逆回购", "类别": "债券", "数量": "10000", "成本": "100"}]
        batch = self.importer.stage("持仓.csv", "asset", rows)
        self.importer.validate(batch["batch_id"], self.hh.id)
        self.importer.commit(batch["batch_id"], self.hh.id)
        txs = self.ledger.transactions.list_by_household(self.hh.id)
        self.assertEqual(len(txs), 1)
        opening = txs[0]
        self.assertEqual(opening.transaction_date, date.today())
        self.assertEqual(opening.external_reference, "opening:%s" % opening.asset_id)
        self.assertEqual(opening.quantity, D("10000"))

    def test_importing_the_same_asset_twice_does_not_duplicate_it(self):
        rows = [{"资产名称": "国债逆回购", "类别": "债券", "数量": "10000", "成本": "100"}]
        first = self.importer.stage("持仓.csv", "asset", rows)
        self.importer.validate(first["batch_id"], self.hh.id)
        self.importer.commit(first["batch_id"], self.hh.id)
        second = self.importer.stage("持仓.csv", "asset", rows)
        report = self.importer.validate(second["batch_id"], self.hh.id)
        self.assertEqual(report["counts"]["duplicate"], 1)
        result = self.importer.commit(second["batch_id"], self.hh.id)
        self.assertEqual(result["imported"], 0)
        self.assertEqual(len(self.ledger.assets.list_by_household(self.hh.id)), 2)  # 原有 1 + 新增 1


class TestTheValuationImport(ImportTestCase):
    def test_importing_a_valuation_records_it(self):
        rows = [{"证券代码": "510300", "日期": "2026-01-05", "金额": "12345.67", "估值方式": "MARKET"}]
        batch = self.importer.stage("估值.csv", "valuation", rows)
        self.importer.validate(batch["batch_id"], self.hh.id)
        result = self.importer.commit(batch["batch_id"], self.hh.id)
        self.assertEqual(result["imported"], 1)
        valuation = self.ledger.valuations.get(
            [v for v in self.ledger.valuations.list_for_asset(self.asset.id)][0].id
        )
        self.assertEqual(valuation.amount, D("12345.67"))
        self.assertEqual(valuation.method, "MARKET")

    def test_a_valuation_without_an_amount_is_refused(self):
        rows = [{"证券代码": "510300", "日期": "2026-01-05", "金额": ""}]
        batch = self.importer.stage("估值.csv", "valuation", rows)
        report = self.importer.validate(batch["batch_id"], self.hh.id)
        self.assertEqual(report["counts"]["invalid"], 1)


class TestTheReconciliation(ImportTestCase):
    def test_the_cash_still_agrees_after_an_import(self):
        batch = self.importer.stage("券商流水.csv", "transaction", self.good_rows())
        self.importer.validate(batch["batch_id"], self.hh.id)
        self.importer.commit(batch["batch_id"], self.hh.id)
        report = self.importer.reconcile(batch["batch_id"], self.hh.id)
        self.assertTrue(report["cash_consistent"], report)


if __name__ == "__main__":
    unittest.main()
