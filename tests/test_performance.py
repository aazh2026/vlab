# -*- coding: utf-8 -*-
"""性能基准：1 万笔交易下，常用查询要**秒回**。

为什么要有这个
--------------
账本不是玩具 —— 有人会往里记十几年的流水。1 万笔不算大，但也不小。
如果"打开账本看一眼现金"要等好几秒，用户就会开始怀疑工具，然后不用了。

所以这里定一条**可执行的线**：1 万笔交易下，下面这些**日常查询**每一个
都必须在 1 秒内返回（见 ``docs/architecture/MIGRATION_PLAN.md`` §8）：

* 现金余额（从交易流水重算）
* 现金余额（从现金流水表重算）
* 两个口径的现金核对
* 持仓投影
* 交易流水列表

怎么量的
--------
用标准库 ``time.perf_counter`` —— 项目本身零第三方运行时依赖，基准也
不该引入依赖。**测的是墙钟时间**，包含 SQLite 读盘。

阈值怎么定的
------------
1 秒不是随手拍的：它比"人眼能察觉的卡顿"（约 100ms）宽 10 倍，留足了
CI 机器比本地慢的余量；同时又比"用户以为卡死了"（约 10 秒）严 10 倍。
真要调这个数字，先看 p7-migrate 测绘里记的那几条：

* ``transactions`` 表只有 ``asset_id`` 和 ``transaction_date`` 两个索引，
  **没有 household_id 索引** → 按家庭列交易是全表扫 + 排序；
* 仓储层没有批量查询 → ``list_by_household`` 是 N+1。

这两条是已知的慢点，也是这个基准存在的意义：哪天有人把 N+1 改成批量
查询，这里会**先变快**；哪天有人给表加了个坏索引，这里会**先变慢**。

**如何运行**::

    python3 -m unittest discover -s tests -p "test_performance.py" -v
"""
import os
import sys
import tempfile
import time
import unittest
from datetime import date, timedelta
from decimal import Decimal

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))), "src"))

from vlab.application.ledger import LedgerService  # noqa: E402
from vlab.domains.accounts.models import Account  # noqa: E402
from vlab.domains.assets.models import Asset, AssetCategory  # noqa: E402
from vlab.domains.transactions.models import (  # noqa: E402
    STATUS_POSTED,
    TX_BUY,
    TX_SELL,
    Transaction,
)
from vlab.domains.wealth.models import Household  # noqa: E402
from vlab.infrastructure.database.connection import Database  # noqa: E402
from vlab.infrastructure.database.repositories import (  # noqa: E402
    AccountRepository,
    AssetRepository,
    CategoryRepository,
    HouseholdRepository,
)

#: 交易笔数。10000 笔 ≈ 一个人十年的日常买卖流水。
TRANSACTION_COUNT = 10000

#: 每条查询的预算上限（秒）。
BUDGET_SECONDS = 1.0

NOW = date(2024, 1, 1)


class TestTheLedgerStaysFast(unittest.TestCase):
    """1 万笔交易下的日常查询预算。"""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="vlab-perf-")
        cls.path = os.path.join(cls.tmp, "perf.db")
        cls.db = Database(cls.path)
        cls.db.migrate()
        cls.ledger = LedgerService(cls.db)
        cls._seed()

    @classmethod
    def tearDownClass(cls):
        cls.db.close()
        for name in ("perf.db", "perf.db-wal", "perf.db-shm"):
            path = os.path.join(cls.tmp, name)
            if os.path.exists(path):
                os.unlink(path)
        os.rmdir(cls.tmp)

    @classmethod
    def _seed(cls):
        """铺 1 万笔交易。

        刻意用 ``rebuild=False`` 逐笔入账（批量导入路径也是这么干的），
        最后统一重建一次持仓投影 —— 否则 ``rebuild_holdings`` 的 O(n²)
        会把**造数据**的时间拖到几十分钟，测的就不是查询了。
        """
        conn = cls.db.connection
        HouseholdRepository(conn).save(Household(
            id="hh1", name="性能测试家庭", base_currency="CNY",
            timezone="Asia/Shanghai", created_at=None, updated_at=None,
        ))
        AccountRepository(conn).save(Account(
            id="acc1", household_id="hh1", name="券商账户",
            account_type="brokerage", currency="CNY",
            institution=None, status="ACTIVE",
            created_at=None, updated_at=None,
        ))
        CategoryRepository(conn).save(AssetCategory(
            id="cat_equity", code="equity", name="股票",
            asset_class="equity", parent_id=None, is_active=True,
        ))
        for index in range(20):
            AssetRepository(conn).save(Asset(
                id="asset%d" % index, household_id="hh1",
                name="标的%d" % index, asset_type="equity", currency="CNY",
                category_id="cat_equity", account_id="acc1",
                instrument_id=None, subtype=None,
                acquisition_date=NOW, valuation_method="MANUAL",
                market_symbol=None, ownership_ratio=Decimal(1),
                status="ACTIVE", description=None,
                created_at=None, updated_at=None,
            ))

        start = date(2015, 1, 5)
        for index in range(TRANSACTION_COUNT):
            # 每个标的 500 笔，按 2 买 1 卖走 —— 卖的数量不会超过买的。
            slot = index // 20
            asset_index = index % 20
            day = start + timedelta(days=slot)
            is_sell = slot % 3 == 2
            asset_id = "asset%d" % asset_index
            quantity = Decimal(100)
            price = Decimal("10.00") + Decimal(index % 97) / Decimal(10)
            amount = quantity * price
            cls.ledger.record_transaction(Transaction(
                id="tx%06d" % index,
                household_id="hh1",
                asset_id=asset_id,
                transaction_type=TX_SELL if is_sell else TX_BUY,
                transaction_date=day,
                valid_at=day,
                amount=amount,
                currency="CNY",
                account_id="acc1",
                quantity=quantity,
                unit_price=price,
                fee=Decimal("5"),
                status=STATUS_POSTED,
                created_at=None,
            ), rebuild=False)
        cls.ledger.rebuild_holdings("hh1")

    def _timed(self, label, func):
        start = time.perf_counter()
        result = func()
        elapsed = time.perf_counter() - start
        self.assertLess(
            elapsed, BUDGET_SECONDS,
            "%s 用了 %.3f 秒，超过了 %.1f 秒的预算" % (
                label, elapsed, BUDGET_SECONDS))
        return result, elapsed

    def test_the_fixtures_really_have_ten_thousand_transactions(self):
        """前置条件：数据量真的是 1 万笔 —— 少了这条，上面那些测的都是空跑。"""
        conn = self.db.connection
        count = conn.execute(
            "SELECT COUNT(*) FROM transactions WHERE household_id = 'hh1'"
        ).fetchone()[0]
        self.assertEqual(count, TRANSACTION_COUNT)

    def test_cash_balances_from_transactions(self):
        (balances, elapsed), = [
            self._timed("从交易流水算现金余额",
                        lambda: self.ledger.cash_balances("hh1"))]
        self.assertIn("CNY", balances)
        print("\n  [perf] 现金余额（交易流水）: %.3fs" % elapsed)

    def test_cash_balances_from_flows(self):
        (balances, elapsed), = [
            self._timed("从现金流水表算现金余额",
                        lambda: self.ledger.cash_balances_from_flows("hh1"))]
        self.assertIn("CNY", balances)
        print("\n  [perf] 现金余额（现金流水）: %.3fs" % elapsed)

    def test_cash_consistency_check(self):
        (report, elapsed), = [
            self._timed("两个口径的现金核对",
                        lambda: self.ledger.verify_cash_consistency("hh1"))]
        self.assertTrue(report["ok"], report.get("differences"))
        print("\n  [perf] 现金核对: %.3fs" % elapsed)

    def test_holdings_projection(self):
        (holdings, elapsed), = [
            self._timed("读持仓投影",
                        lambda: self.ledger.holdings("hh1"))]
        self.assertTrue(holdings)
        print("\n  [perf] 持仓投影: %.3fs" % elapsed)

    def test_the_transaction_list(self):
        (rows, elapsed), = [
            self._timed("列交易流水",
                        lambda: self.ledger.transactions.list_by_household("hh1"))]
        self.assertEqual(len(rows), TRANSACTION_COUNT)
        print("\n  [perf] 交易流水列表: %.3fs" % elapsed)

    def test_rebuilding_the_projection_stays_under_budget(self):
        """重建投影是重活，但它也是**日常操作**（补录一笔就要重算）。"""
        (holdings, elapsed), = [
            self._timed("重建持仓投影",
                        lambda: self.ledger.rebuild_holdings("hh1"))]
        self.assertTrue(holdings)
        print("\n  [perf] 重建持仓投影: %.3fs" % elapsed)


if __name__ == "__main__":
    unittest.main()
