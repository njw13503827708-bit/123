import csv
import tempfile
import unittest
from pathlib import Path

from scripts.scan_market import ScanError, rows_from_csv, scan_market


def row(candidate_id="A", name="收纳箱", collected="2026-09-10T10:00:00+03:00", **extra):
    base = {
        "candidate_id": candidate_id,
        "candidate": name,
        "source": f"https://ozon.ru/product/{candidate_id}",
        "collected_at": collected,
        "market": "RU",
        "kind": "observed",
        "confidence": 0.6,
    }
    base.update(extra)
    return base


class ValidationTests(unittest.TestCase):
    def test_rows_must_be_an_array(self):
        with self.assertRaisesRegex(ScanError, "rows must be an array"):
            scan_market({"rows": {}})

    def test_empty_rows_are_rejected(self):
        with self.assertRaisesRegex(ScanError, "rows 不能为空"):
            scan_market({"rows": []})

    def test_each_row_must_be_an_object(self):
        with self.assertRaisesRegex(ScanError, "each row must be an object"):
            scan_market({"rows": ["nope"]})

    def test_unknown_market_is_rejected(self):
        with self.assertRaisesRegex(ScanError, "market must be"):
            scan_market({"rows": [row()], "market": "US"})

    def test_unknown_kind_is_rejected(self):
        with self.assertRaisesRegex(ScanError, "kind must be"):
            scan_market({"rows": [row(kind="guessed")]})

    def test_brand_list_must_be_an_array(self):
        with self.assertRaisesRegex(ScanError, "brands_to_avoid must be an array"):
            scan_market({"rows": [row()], "brands_to_avoid": "Tupperware"})


class DedupeTests(unittest.TestCase):
    def test_duplicate_ids_are_merged(self):
        result = scan_market({"rows": [row("A"), row("A")]})
        self.assertEqual(result["counts"]["unique"], 1)
        self.assertEqual(result["counts"]["duplicates_removed"], 1)

    def test_newest_observation_wins(self):
        result = scan_market({"rows": [
            row("A", collected="2026-09-01T10:00:00+03:00"),
            row("A", collected="2026-09-15T10:00:00+03:00"),
        ]})
        self.assertEqual(result["records"][0]["collected_at"], "2026-09-15T10:00:00+03:00")

    def test_rows_without_time_lose_to_dated_rows(self):
        result = scan_market({"rows": [row("A", collected=""), row("A", collected="2026-09-15")]})
        self.assertEqual(result["records"][0]["collected_at"], "2026-09-15")

    def test_dedupe_falls_back_to_source_link(self):
        first = {"candidate": "同名商品", "source": "https://ozon.ru/p/1", "collected_at": "2026-09-01"}
        second = {"candidate": "同名商品", "source": "https://ozon.ru/p/2", "collected_at": "2026-09-02"}
        result = scan_market({"rows": [first, second]})
        self.assertEqual(result["counts"]["unique"], 2)


class ComplianceTests(unittest.TestCase):
    def test_restricted_keyword_raises_manual_review(self):
        result = scan_market({"rows": [row(name="Складной нож")]})
        self.assertEqual(result["counts"]["needs_manual_review"], 1)
        self.assertTrue(result["records"][0]["compliance_flags"])

    def test_brand_blocklist_raises_manual_review(self):
        result = scan_market({"rows": [row(name="Аналог Tupperware")], "brands_to_avoid": ["Tupperware"]})
        self.assertTrue(any("Tupperware" in flag for flag in result["records"][0]["compliance_flags"]))

    def test_clean_row_is_not_flagged(self):
        result = scan_market({"rows": [row()]})
        self.assertEqual(result["counts"]["needs_manual_review"], 0)
        self.assertFalse(result["records"][0]["needs_manual_review"])

    def test_flags_do_not_claim_legal_judgement(self):
        result = scan_market({"rows": [row()]})
        self.assertTrue(any("不构成法律判定" in item for item in result["caveats"]))


class GapTests(unittest.TestCase):
    def test_missing_timestamp_is_reported(self):
        result = scan_market({"rows": [row(collected="")]})
        self.assertIn("collected_at", result["records"][0]["missing_fields"])
        self.assertEqual(result["counts"]["missing_collected_at"], 1)

    def test_date_only_is_accepted_as_timestamp(self):
        result = scan_market({"rows": [row(collected="2026-09-10")]})
        self.assertEqual(result["counts"]["unparseable_timestamp"], 0)

    def test_unparseable_timestamp_is_counted(self):
        result = scan_market({"rows": [row(collected="上周")]})
        self.assertEqual(result["counts"]["unparseable_timestamp"], 1)

    def test_truth_labels_follow_kind(self):
        result = scan_market({"rows": [row(kind="inferred"), row("B", kind="calculated"), row("C", kind="observed")]})
        labels = {item["kind"]: item["truth_label"] for item in result["records"]}
        self.assertEqual(labels, {"inferred": "推测", "calculated": "计算", "observed": "事实"})


class CsvTests(unittest.TestCase):
    def test_quoted_commas_are_preserved(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "s.csv"
            path.write_text(
                'candidate_id,candidate,source\nA,"收纳箱, 大号",https://ozon.ru/p/1\n',
                encoding="utf-8-sig",
            )
            rows = rows_from_csv(str(path))
            self.assertEqual(rows[0]["candidate"], "收纳箱, 大号")

    def test_csv_feed_matches_json_feed(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "s.csv"
            with open(path, "w", encoding="utf-8-sig", newline="") as handle:
                writer = csv.DictWriter(
                    handle,
                    fieldnames=["candidate_id", "candidate", "source", "collected_at"],
                    extrasaction="ignore",
                )
                writer.writeheader()
                writer.writerow(row())
            from_csv = scan_market({"rows": rows_from_csv(str(path))})
        from_json = scan_market({"rows": [row()]})
        self.assertEqual(from_csv["counts"], from_json["counts"])


if __name__ == "__main__":
    unittest.main()
