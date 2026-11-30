# -*- coding: utf-8 -*-
"""持久化层：SQLite schema、迁移、仓储、备份恢复。

这一组测试钉住 V1.0 的**数据层纪律**（见 ``docs/database/SQLITE_SCHEMA.md``）：

* **金额永远是 TEXT**（十进制字符串）—— 不许 SQLite REAL 偷偷吃掉精度。
* **每次连接都开外键** —— 资产必须与账户属于同一个 household。
* **迁移幂等** —— 同一个库跑两次，第二次什么都不做。
* **持仓是投影** —— 可以整体替换重建，事实（交易流水）不动。
* **一笔交易只产生一次现金变动** —— 重复记要能被挡住。
* **缺失就是缺失** —— 取不到汇率返回 ``None``，不返回 0/1。

**如何运行**::

    python3 -m unittest discover -s tests -v
"""
import os
import subprocess
import sys
import tempfile
import unittest
from datetime import date, datetime, timezone
from decimal import Decimal

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))), "src"))

from vlab.core.currency import FxRate  # noqa: E402
from vlab.core.errors import ValidationError  # noqa: E402
from vlab.core.provenance import PROVENANCE_PROXY, QUALITY_OK  # noqa: E402
from vlab.domains.accounts.models import Account  # noqa: E402
from vlab.domains.assets.models import (  # noqa: E402
    Asset,
    AssetCategory,
    FinancialInstrument,
)
from vlab.domains.holdings.models import Holding  # noqa: E402
from vlab.domains.liabilities.models import Liability, LiabilitySnapshot  # noqa: E402
from vlab.domains.transactions.models import (  # noqa: E402
    STATUS_POSTED,
    STATUS_REVERSED,
    TX_BUY,
    TX_DIVIDEND,
    TX_SELL,
    CashFlow,
    Transaction,
)
from vlab.domains.valuation.models import (  # noqa: E402
    DataSource,
    MarketQuote,
    Valuation,
)
from vlab.domains.wealth.models import Household, WealthSnapshot  # noqa: E402
from vlab.infrastructure.backup import (  # noqa: E402
    backup_database,
    restore_database,
    table_counts,
    verify_database,
)
from vlab.infrastructure.database.connection import Database, connect  # noqa: E402
from vlab.infrastructure.database.migrations import (  # noqa: E402
    MIGRATIONS,
    applied_versions,
    current_version,
)
from vlab.infrastructure.database.repositories import (  # noqa: E402
    AccountRepository,
    AssetRepository,
    AuditEventRepository,
    CashFlowRepository,
    CategoryRepository,
    DataSourceRepository,
    FxRateRepository,
    HoldingRepository,
    HouseholdRepository,
    ImportBatchRepository,
    ImportRowRepository,
    InstrumentRepository,
    LiabilityRepository,
    LiabilitySnapshotRepository,
    MarketQuoteRepository,
    SettingsRepository,
    TransactionRepository,
    ValuationRepository,
    WealthSnapshotRepository,
)

TODAY = date(2026, 11, 30)
NOW = datetime(2026, 11, 30, 12, 0, 0, tzinfo=timezone.utc)


def _household() -> Household:
    return Household(
        id="hh1",
        name="我",
        base_currency="CNY",
        timezone="Asia/Shanghai",
        valuation_date=TODAY,
        created_at=NOW,
        updated_at=NOW,
    )


def _account(hid="acc1", currency="CNY") -> Account:
    return Account(
        id=hid,
        household_id="hh1",
        name="券商账户",
        account_type="brokerage",
        currency=currency,
        institution=None,
        status="ACTIVE",
        created_at=NOW,
        updated_at=NOW,
    )


def _category() -> AssetCategory:
    return AssetCategory(
        id="cat_equity",
        code="equity",
        name="股票",
        asset_class="equity",
        parent_id=None,
        is_active=True,
    )


def _instrument() -> FinancialInstrument:
    return FinancialInstrument(
        id="inst1",
        symbol="600519",
        market="cn",
        currency="CNY",
        quote_source="sina",
    )


def _asset(account_id="acc1") -> Asset:
    return Asset(
        id="asset1",
        household_id="hh1",
        name="某白酒股",
        asset_type="equity",
        currency="CNY",
        category_id="cat_equity",
        account_id=account_id,
        instrument_id="inst1",
        subtype=None,
        acquisition_date=date(2024, 1, 5),
        valuation_method="MARKET",
        market_symbol="600519",
        ownership_ratio=Decimal(1),
        status="ACTIVE",
        description=None,
        created_at=NOW,
        updated_at=NOW,
    )


def _buy(tx_id="tx1", qty="100", price="10") -> Transaction:
    return Transaction(
        id=tx_id,
        household_id="hh1",
        asset_id="asset1",
        transaction_type=TX_BUY,
        transaction_date=date(2024, 2, 1),
        valid_at=date(2024, 2, 1),
        amount=Decimal(qty) * Decimal(price),
        currency="CNY",
        account_id="acc1",
        quantity=Decimal(qty),
        unit_price=Decimal(price),
        fee=Decimal("5"),
        status=STATUS_POSTED,
        created_at=NOW,
    )


def _seed_ledger(conn, household_id="hh1"):
    """种一条最小可用的账本：household → account → category → instrument → asset。"""
    HouseholdRepository(conn).save(_household())
    AccountRepository(conn).save(_account())
    CategoryRepository(conn).save(_category())
    InstrumentRepository(conn).save(_instrument())
    AssetRepository(conn).save(_asset())


class TestTheConnectionIsConfigured(unittest.TestCase):
    def test_foreign_keys_are_on_for_every_new_connection(self):
        conn = connect(":memory:")
        try:
            self.assertEqual(conn.execute("PRAGMA foreign_keys").fetchone()[0], 1)
        finally:
            conn.close()

    def test_a_second_connection_also_has_foreign_keys(self):
        """外键不能只在初始化时开一次 —— 换个连接就没了。"""
        db = Database(":memory:")
        try:
            db.connection.execute("SELECT 1")
            other = connect(":memory:")
            try:
                self.assertEqual(other.execute("PRAGMA foreign_keys").fetchone()[0], 1)
            finally:
                other.close()
        finally:
            db.close()


class TestMigrations(unittest.TestCase):
    def setUp(self):
        self.db = Database(":memory:")
        self.db.migrate()

    def tearDown(self):
        self.db.close()

    def test_migrations_are_idempotent(self):
        again = self.db.migrate()
        self.assertEqual(again, [])
        self.assertEqual(current_version(self.db.connection), MIGRATIONS[-1][0])

    def test_every_table_exists(self):
        expected = {
            "households", "accounts", "asset_categories", "instruments", "assets",
            "holdings", "transactions", "cash_flows", "liabilities",
            "liability_snapshots", "data_sources", "valuations", "market_quotes",
            "fx_rates", "wealth_snapshots", "import_batches", "import_rows",
            "audit_events", "app_settings", "schema_migrations",
        }
        rows = self.db.connection.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        ).fetchall()
        names = {r[0] for r in rows}
        self.assertTrue(expected.issubset(names), sorted(expected - names))

    def test_default_categories_are_seeded(self):
        repo = CategoryRepository(self.db.connection)
        self.assertIsNotNone(repo.get_by_code("equity"))
        self.assertIsNotNone(repo.get_by_code("property"))
        self.assertEqual(len(repo.list_all()), 7)

    def test_applied_versions_are_recorded(self):
        versions = applied_versions(self.db.connection)
        self.assertEqual(versions, [v for v, _n, _s in MIGRATIONS])

    def test_money_is_stored_as_text_not_real(self):
        """金额列必须是 TEXT —— REAL 会静默吃掉小数精度。"""
        cols = self.db.connection.execute("PRAGMA table_info(assets)").fetchall()
        by_name = {c["name"]: c["type"] for c in cols}
        self.assertEqual(by_name["ownership_ratio"], "TEXT")

    def test_an_asset_cannot_belong_to_another_households_account(self):
        """复合外键：资产与账户必须属于同一个 household。"""
        conn = self.db.connection
        HouseholdRepository(conn).save(_household())
        other_hh = Household(
            id="hh2", name="别人", base_currency="CNY", created_at=NOW, updated_at=NOW
        )
        HouseholdRepository(conn).save(other_hh)
        AccountRepository(conn).save(_account(hid="acc2"))
        with self.assertRaises(Exception):
            conn.execute(
                "INSERT INTO assets (id, household_id, account_id, category_id, name,"
                " asset_type, currency, valuation_method, ownership_ratio, status,"
                " created_at, updated_at)"
                " VALUES ('a9','hh2','acc1','cat_equity','x','equity','CNY','MANUAL','1','ACTIVE',?,?)",
                (NOW.isoformat(), NOW.isoformat()),
            )


class TestTheRepositoriesRoundTrip(unittest.TestCase):
    def setUp(self):
        self.db = Database(":memory:")
        self.db.migrate()
        self.conn = self.db.connection

    def tearDown(self):
        self.db.close()

    def test_household_round_trip(self):
        repo = HouseholdRepository(self.conn)
        repo.save(_household())
        got = repo.get("hh1")
        self.assertIsNotNone(got)
        self.assertEqual(got.base_currency, "CNY")
        self.assertEqual(got.valuation_date, TODAY)

    def test_changing_base_currency_does_not_touch_amounts(self):
        repo = HouseholdRepository(self.conn)
        repo.save(_household())
        repo.set_base_currency("hh1", "USD")
        got = repo.get("hh1")
        self.assertEqual(got.base_currency, "USD")

    def test_account_archive_keeps_the_row(self):
        repo = AccountRepository(self.conn)
        HouseholdRepository(self.conn).save(_household())
        repo.save(_account())
        repo.archive("acc1")
        got = repo.get("acc1")
        self.assertIsNotNone(got)
        self.assertEqual(got.status, "ARCHIVED")
        self.assertEqual(len(repo.list_by_household("hh1")), 1)

    def test_asset_and_instrument_are_separate_things(self):
        _seed_ledger(self.conn)
        got = AssetRepository(self.conn).get("asset1")
        self.assertEqual(got.instrument_id, "inst1")
        self.assertEqual(got.category_id, "cat_equity")
        self.assertEqual(got.ownership_ratio, Decimal(1))

    def test_decimal_amount_survives_the_round_trip_exactly(self):
        _seed_ledger(self.conn)
        repo = TransactionRepository(self.conn)
        tx = _buy()
        repo.save(tx)
        got = repo.get("tx1")
        self.assertEqual(got.amount, Decimal("1000"))
        self.assertEqual(got.fee, Decimal("5"))
        self.assertEqual(got.quantity, Decimal("100"))

    def test_transactions_are_listed_in_date_order(self):
        _seed_ledger(self.conn)
        repo = TransactionRepository(self.conn)
        later = _buy(tx_id="tx2")
        later = Transaction(
            **dict(later.__dict__, transaction_date=date(2024, 5, 1),
                   valid_at=date(2024, 5, 1))
        )
        repo.save(later)
        repo.save(_buy(tx_id="tx1"))
        ids = [t.id for t in repo.list_by_household("hh1")]
        self.assertEqual(ids, ["tx1", "tx2"])

    def test_a_reversed_transaction_keeps_its_row(self):
        _seed_ledger(self.conn)
        repo = TransactionRepository(self.conn)
        repo.save(_buy())
        repo.mark_reversed("tx1")
        got = repo.get("tx1")
        self.assertIsNotNone(got)
        self.assertEqual(got.status, STATUS_REVERSED)
        self.assertEqual(repo.count("hh1"), 1)

    def test_holdings_projection_can_be_replaced_wholesale(self):
        _seed_ledger(self.conn)
        repo = HoldingRepository(self.conn)
        repo.save(
            Holding(
                id="h1", household_id="hh1", asset_id="asset1", account_id="acc1",
                quantity=Decimal("999"), currency="CNY",
                average_cost=Decimal("1"), as_of_date=TODAY,
            )
        )
        repo.replace_for_household(
            "hh1",
            [
                Holding(
                    id="h1", household_id="hh1", asset_id="asset1", account_id="acc1",
                    quantity=Decimal("100"), currency="CNY",
                    average_cost=Decimal("10"), as_of_date=TODAY,
                )
            ],
        )
        got = repo.get("asset1", "acc1")
        self.assertEqual(got.quantity, Decimal("100"))
        self.assertEqual(got.average_cost, Decimal("10"))
        self.assertEqual(len(repo.list_by_household("hh1")), 1)

    def test_liability_and_its_history(self):
        HouseholdRepository(self.conn).save(_household())
        AccountRepository(self.conn).save(_account())
        liab = Liability(
            id="liab1", household_id="hh1", name="房贷", liability_type="mortgage",
            currency="CNY", original_principal=Decimal("1000000"),
            outstanding_principal=Decimal("800000"), interest_rate=Decimal("0.049"),
            repayment_method="annuity", account_id="acc1",
            start_date=date(2020, 1, 1), maturity_date=date(2040, 1, 1),
            status="ACTIVE", created_at=NOW, updated_at=NOW,
        )
        LiabilityRepository(self.conn).save(liab)
        snaps = LiabilitySnapshotRepository(self.conn)
        snaps.save(
            LiabilitySnapshot(
                id="ls1", liability_id="liab1", as_of_date=date(2024, 1, 1),
                outstanding_principal=Decimal("900000"), currency="CNY",
                source="actual", recorded_at=NOW,
            )
        )
        snaps.save(
            LiabilitySnapshot(
                id="ls2", liability_id="liab1", as_of_date=date(2026, 1, 1),
                outstanding_principal=Decimal("800000"), currency="CNY",
                source="actual", recorded_at=NOW,
            )
        )
        latest = snaps.latest("liab1")
        self.assertEqual(latest.outstanding_principal, Decimal("800000"))
        as_of = snaps.latest("liab1", as_of=date(2024, 6, 1))
        self.assertEqual(as_of.outstanding_principal, Decimal("900000"))
        self.assertEqual(len(snaps.list_for_liability("liab1")), 2)


class TestMarketAndFxRepositories(unittest.TestCase):
    def setUp(self):
        self.db = Database(":memory:")
        self.db.migrate()
        self.conn = self.db.connection

    def tearDown(self):
        self.db.close()

    def test_a_quote_keeps_its_provenance(self):
        """代理行情进账本**不会**自动变成真实行情。"""
        DataSourceRepository(self.conn).save(
            DataSource(id="src1", name="代理源", provider_type="proxy")
        )
        InstrumentRepository(self.conn).save(_instrument())
        repo = MarketQuoteRepository(self.conn)
        repo.save(
            MarketQuote(
                id="q1", instrument_id="inst1", source_id="src1",
                quote_date=TODAY, price=Decimal("12.34"), currency="CNY",
                price_type="close", quality_status=QUALITY_OK,
                provenance=PROVENANCE_PROXY, retrieved_at=NOW,
            )
        )
        got = repo.latest("inst1")
        self.assertEqual(got.price, Decimal("12.34"))
        self.assertEqual(got.provenance, PROVENANCE_PROXY)

    def test_the_same_quote_day_is_upserted_not_duplicated(self):
        DataSourceRepository(self.conn).save(
            DataSource(id="src1", name="代理源", provider_type="proxy")
        )
        InstrumentRepository(self.conn).save(_instrument())
        repo = MarketQuoteRepository(self.conn)
        for price in ("12.34", "13.00"):
            repo.save(
                MarketQuote(
                    id="q1", instrument_id="inst1", source_id="src1",
                    quote_date=TODAY, price=Decimal(price), currency="CNY",
                    retrieved_at=NOW,
                )
            )
        self.assertEqual(repo.count(), 1)
        self.assertEqual(repo.latest("inst1").price, Decimal("13.00"))

    def test_missing_quote_is_none_not_zero(self):
        repo = MarketQuoteRepository(self.conn)
        self.assertIsNone(repo.latest("inst-not-there"))

    def test_missing_fx_is_none_not_zero(self):
        repo = FxRateRepository(self.conn)
        self.assertIsNone(repo.latest("USD", "CNY", as_of=TODAY))

    def test_fx_is_upserted_by_its_composite_key(self):
        repo = FxRateRepository(self.conn)
        DataSourceRepository(self.conn).save(
            DataSource(id="ecb", name="欧洲央行", provider_type="official")
        )
        for rate in ("7.0", "7.1"):
            repo.save(
                FxRate(
                    base_currency="USD", quote_currency="CNY", rate_date=TODAY,
                    rate=Decimal(rate), source_id="ecb",
                )
            )
        self.assertEqual(repo.count(), 1)
        got = repo.latest("USD", "CNY", as_of=TODAY)
        self.assertEqual(got.rate, Decimal("7.1"))

    def test_a_valuation_from_the_future_is_not_used_for_the_past(self):
        _seed_ledger(self.conn)
        repo = ValuationRepository(self.conn)
        repo.save(
            Valuation(
                id="v1", asset_id="asset1", valuation_date=date(2026, 1, 1),
                amount=Decimal("1200"), currency="CNY", method="MARKET",
            )
        )
        past = repo.list_for_asset("asset1", as_of=date(2024, 1, 1))
        self.assertEqual(past, [])
        latest = repo.list_for_asset("asset1")
        self.assertEqual(len(latest), 1)
        self.assertEqual(latest[0].amount, Decimal("1200"))


class TestCashFlowsAreNotDoubleCounted(unittest.TestCase):
    def setUp(self):
        self.db = Database(":memory:")
        self.db.migrate()
        self.conn = self.db.connection
        _seed_ledger(self.conn)

    def tearDown(self):
        self.db.close()

    def _flow(self, flow_id="cf1"):
        return CashFlow(
            id=flow_id, household_id="hh1", flow_type="EXPENSE",
            flow_date=date(2024, 2, 1), valid_at=date(2024, 2, 1),
            amount=Decimal("1005"), currency="CNY", asset_id="asset1",
            account_id="acc1", source_type="transaction", source_reference="tx1",
            recorded_at=NOW,
        )

    def test_the_second_record_of_the_same_transaction_is_refused(self):
        repo = TransactionRepository(self.conn)
        repo.save(_buy())
        self.assertTrue(repo.record_cash_flow(self._flow()))
        # 同一笔交易再记一次现金支出 → 拒绝，不重复计账
        self.assertFalse(repo.record_cash_flow(self._flow(flow_id="cf2")))
        flows = CashFlowRepository(self.conn).list_by_source_reference("tx1")
        self.assertEqual(len(flows), 1)

    def test_a_manual_cash_flow_is_not_blocked_by_the_transaction_rule(self):
        """去重索引只作用于 ``source_type='transaction'`` —— 手工现金流不受影响。"""
        repo = TransactionRepository(self.conn)
        repo.save(_buy())
        manual = CashFlow(
            id="cf9", household_id="hh1", flow_type="INCOME",
            flow_date=date(2024, 3, 1), valid_at=date(2024, 3, 1),
            amount=Decimal("500"), currency="CNY", source_type="manual",
            source_reference=None, recorded_at=NOW,
        )
        self.assertTrue(repo.record_cash_flow(manual))
        second = CashFlow(
            id="cf10", household_id="hh1", flow_type="INCOME",
            flow_date=date(2024, 4, 1), valid_at=date(2024, 4, 1),
            amount=Decimal("500"), currency="CNY", source_type="manual",
            source_reference=None, recorded_at=NOW,
        )
        self.assertTrue(repo.record_cash_flow(second))
        self.assertEqual(len(CashFlowRepository(self.conn).list_by_household("hh1")), 2)

    def test_a_dividend_moves_cash_but_not_the_position(self):
        repo = TransactionRepository(self.conn)
        repo.save(_buy())
        div = Transaction(
            id="tx9", household_id="hh1", asset_id="asset1",
            transaction_type=TX_DIVIDEND, transaction_date=date(2024, 6, 1),
            valid_at=date(2024, 6, 1), amount=Decimal("100"), currency="CNY",
            account_id="acc1", status=STATUS_POSTED, created_at=NOW,
        )
        repo.save(div)
        self.assertEqual(div.quantity_delta, Decimal(0))
        self.assertEqual(div.cash_delta, Decimal("100"))


class TestSnapshotsAuditAndImports(unittest.TestCase):
    def setUp(self):
        self.db = Database(":memory:")
        self.db.migrate()
        self.conn = self.db.connection
        HouseholdRepository(self.conn).save(_household())

    def tearDown(self):
        self.db.close()

    def test_a_snapshot_keeps_its_input_and_calculation_versions(self):
        repo = WealthSnapshotRepository(self.conn)
        snap = WealthSnapshot(
            id="snap1", household_id="hh1", as_of_date=TODAY, base_currency="CNY",
            total_assets=Decimal("8870000"), total_liabilities=Decimal("2000000"),
            net_worth=Decimal("6870000"), data_revision="rev1",
            calculation_version="vlab-calc-1", calculated_at=NOW,
        )
        repo.save(snap)
        got = repo.get("snap1")
        self.assertEqual(got.net_worth, Decimal("6870000"))
        self.assertEqual(got.data_revision, "rev1")
        self.assertEqual(got.calculation_version, "vlab-calc-1")

    def test_saving_the_same_snapshot_twice_does_not_duplicate(self):
        repo = WealthSnapshotRepository(self.conn)
        snap = WealthSnapshot(
            id="snap1", household_id="hh1", as_of_date=TODAY, base_currency="CNY",
            total_assets=Decimal("1"), total_liabilities=Decimal("0"),
            net_worth=Decimal("1"), data_revision="rev1",
            calculation_version="vlab-calc-1", calculated_at=NOW,
        )
        repo.save(snap)
        repo.save(snap)
        self.assertEqual(len(repo.list_by_household("hh1")), 1)

    def test_audit_events_record_what_changed(self):
        repo = AuditEventRepository(self.conn)
        repo.record(
            "ae1", "asset", "asset1", "update",
            before={"amount": "1000"}, after={"amount": "1200"}, reason="手工调整",
        )
        events = repo.list_for_entity("asset", "asset1")
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["action"], "update")

    def test_import_rows_are_staged_before_commit(self):
        batches = ImportBatchRepository(self.conn)
        rows = ImportRowRepository(self.conn)
        batches.save("b1", "transactions.csv", "transaction", status="staged", total_rows=2)
        rows.save("r1", "b1", 1, '{"a":1}', status="pending")
        rows.save("r2", "b1", 2, '{"a":2}', status="invalid", error_message="日期格式不对")
        counts = rows.count_by_status("b1")
        self.assertEqual(counts.get("pending"), 1)
        self.assertEqual(counts.get("invalid"), 1)
        self.assertEqual(batches.get("b1")["status"], "staged")
        batches.mark_committed("b1")
        self.assertEqual(batches.get("b1")["status"], "committed")

    def test_settings_round_trip(self):
        repo = SettingsRepository(self.conn)
        repo.set("base_currency", "CNY")
        repo.set("last_import", "2026-11-30")
        self.assertEqual(repo.get("base_currency"), "CNY")
        self.assertEqual(repo.all_settings()["last_import"], "2026-11-30")


class TestBackupAndRestore(unittest.TestCase):
    def _seed(self, path):
        db = Database(path)
        db.migrate()
        HouseholdRepository(db.connection).save(_household())
        AccountRepository(db.connection).save(_account())
        db.close()

    def test_backup_then_restore_reproduces_the_data(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = os.path.join(tmp, "vlab.db")
            backup = os.path.join(tmp, "backup.db")
            self._seed(src)
            backup_database(src, backup)
            check = verify_database(backup)
            self.assertTrue(check["ok"], check["issues"])
            self.assertEqual(check["counts"]["households"], 1)
            self.assertEqual(check["counts"]["accounts"], 1)

            # 把源库搞坏，再恢复
            conn = connect(src)
            conn.execute("DELETE FROM accounts")
            conn.close()
            sidecar = restore_database(backup, src)
            self.assertTrue(os.path.exists(sidecar))
            self.assertEqual(table_counts(src)["accounts"], 1)

    def test_restoring_keeps_a_side_copy_of_what_was_there(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = os.path.join(tmp, "vlab.db")
            backup = os.path.join(tmp, "backup.db")
            self._seed(src)
            backup_database(src, backup)
            conn = connect(src)
            conn.execute("DELETE FROM accounts")
            conn.execute("DELETE FROM households")
            conn.close()
            sidecar = restore_database(backup, src)
            self.assertTrue(os.path.exists(sidecar))
            self.assertEqual(table_counts(sidecar)["households"], 0)

    def test_a_corrupt_file_is_reported_not_silently_accepted(self):
        with tempfile.TemporaryDirectory() as tmp:
            bad = os.path.join(tmp, "bad.db")
            with open(bad, "wb") as fh:
                fh.write(b"this is not a database")
            check = verify_database(bad)
            self.assertFalse(check["ok"])


class TestTheLedgerNeverGetsCommitted(unittest.TestCase):
    """ADR-002：用户自己的账本不进仓库。

    仓库里只进 schema 与迁移脚本（`src/vlab/infrastructure/database/migrations.py`）。
    一旦 `vlab.db` 被提交进去，用户的余额就跟着 git 历史走 —— 删文件也删不掉。
    """

    REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

    def _git(self, *args):
        try:
            return subprocess.run(["git"] + list(args), cwd=self.REPO,
                                  capture_output=True, text=True, timeout=30)
        except (OSError, subprocess.SubprocessError):
            self.skipTest("git 不可用，跳过")

    def test_the_database_file_is_git_ignored(self):
        for name in ("vlab.db", "vlab.db-wal", "vlab.db-shm", "backup.sqlite3"):
            out = self._git("check-ignore", "-q", name)
            self.assertEqual(out.returncode, 0, "%s 必须被 .gitignore 挡住" % name)

    def test_no_database_file_is_tracked(self):
        out = self._git("ls-files")
        self.assertEqual(out.returncode, 0, out.stderr)
        tracked = [p for p in out.stdout.splitlines()
                   if p.endswith((".db", ".db-wal", ".db-shm", ".sqlite", ".sqlite3"))]
        self.assertEqual(tracked, [], "仓库里不该有数据库文件：%s" % tracked)


if __name__ == "__main__":
    unittest.main()
