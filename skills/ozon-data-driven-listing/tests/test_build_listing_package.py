import csv
import json
import struct
import tempfile
import unittest
import zipfile
from pathlib import Path

from scripts.build_listing_package import (
    OZON_COLUMNS,
    PackageError,
    build_package,
    check_images,
    image_size,
    qa_copy,
    write_csv,
    write_xlsx,
)


def make_png(path: Path, width: int, height: int) -> Path:
    import zlib

    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 0, 0, 0, 0)
    row = b"\x00" + b"\x00" * width
    raw = row * height
    path.write_bytes(
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", ihdr)
        + chunk(b"IDAT", zlib.compress(raw))
        + chunk(b"IEND", b"")
    )
    return path


CLEAN_TITLE = "Пластиковый контейнер для хранения вещей объёмом 30 литров с крышкой"


class ImageSizeTests(unittest.TestCase):
    def test_reads_png_dimensions(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = make_png(Path(tmp) / "a.png", 640, 480)
            self.assertEqual(image_size(path), (640, 480))

    def test_returns_none_for_unknown_format(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "a.txt"
            path.write_text("not an image", encoding="utf-8")
            self.assertIsNone(image_size(path))

    def test_returns_none_for_zero_dimensions(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = make_png(Path(tmp) / "zero.png", 0, 0)
            self.assertIsNone(image_size(path))

    def test_returns_none_when_file_missing(self):
        self.assertIsNone(image_size(Path("definitely/not/here.png")))


class CopyQATests(unittest.TestCase):
    def test_clean_copy_has_no_findings(self):
        draft = {"titles": [CLEAN_TITLE], "bullets": ["Прочный корпус"], "description": "Контейнер для дома."}
        self.assertEqual(qa_copy(draft), [])

    def test_chinese_leftover_is_blocking(self):
        draft = {"titles": ["收纳箱 " + CLEAN_TITLE]}
        levels = {item["level"] for item in qa_copy(draft)}
        self.assertIn("high", levels)

    def test_unsupported_claim_needs_evidence(self):
        draft = {"titles": [CLEAN_TITLE], "description": "Лучший выбор для дома."}
        self.assertTrue(any("лучший" in item["issue"].lower() or "绝对化" in item["issue"] for item in qa_copy(draft)))

    def test_competitor_brand_is_blocking(self):
        draft = {"titles": [CLEAN_TITLE], "description": "Аналог Tupperware."}
        findings = qa_copy(draft, brands_to_avoid=["Tupperware"])
        self.assertTrue(any(item["level"] == "high" for item in findings))

    def test_keyword_stuffing_is_flagged(self):
        draft = {"titles": ["контейнер контейнер контейнер для хранения"]}
        self.assertTrue(any("堆词" in item["issue"] for item in qa_copy(draft)))

    def test_short_title_is_flagged(self):
        draft = {"titles": ["Контейнер"]}
        self.assertTrue(any("过短" in item["issue"] for item in qa_copy(draft)))

    def test_missing_title_is_flagged(self):
        self.assertTrue(any(item["field"] == "titles" for item in qa_copy({})))


class ImageCheckTests(unittest.TestCase):
    def test_no_images_is_blocking(self):
        findings = check_images([])
        self.assertTrue(any(item["level"] == "high" for item in findings))

    def test_missing_main_image_is_blocking(self):
        findings = check_images([{"role": "detail", "path": "x.png"}])
        self.assertTrue(any(item["level"] == "high" for item in findings))

    def test_low_resolution_is_flagged(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = make_png(Path(tmp) / "small.png", 500, 500)
            findings = check_images([{"role": "main", "path": str(path)}])
            self.assertTrue(any("1024" in item["issue"] for item in findings))

    def test_adequate_image_passes_size_check(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = make_png(Path(tmp) / "ok.png", 1024, 1024)
            findings = check_images([{"role": "main", "path": str(path)}])
            self.assertFalse(any("低于 1024" in item["issue"] for item in findings))

    def test_unreadable_image_blocks_review(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "broken.png"
            path.write_bytes(b"not an image")
            findings = check_images([{"role": "main", "path": str(path)}])
            self.assertTrue(any(item["level"] == "high" and "无法识别" in item["issue"] for item in findings))

    def test_three_to_four_image_has_no_aspect_warning(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = make_png(Path(tmp) / "portrait.png", 1080, 1440)
            findings = check_images([{"role": "main", "path": str(path)}])
            self.assertFalse(any("3:4" in item["issue"] for item in findings))

    def test_watermark_is_blocking(self):
        findings = check_images([{"role": "main", "has_watermark": True}])
        self.assertTrue(any(item["level"] == "high" for item in findings))


class BuildPackageTests(unittest.TestCase):
    def _payload(self, **overrides):
        payload = {
            "product": {"article": "SKU-1", "name": "收纳箱", "price_rub": 899, "brand": "MyBrand"},
            "draft": {
                "titles": [CLEAN_TITLE],
                "description": "Контейнер для хранения вещей.",
                "rich_content": [{"type": "text", "content": "Описание"}],
                "keyword_map": [{"term": "контейнер"}, {"term": "хранение"}],
            },
            "images": [],
        }
        payload.update(overrides)
        return payload

    def test_missing_required_fields_are_reported(self):
        payload = self._payload()
        payload["product"]["brand"] = ""
        package = build_package(payload)
        self.assertIn("brand", package["missing_required"])
        self.assertFalse(package["ready_to_review"])

    def test_invalid_price_is_rejected(self):
        with self.assertRaisesRegex(PackageError, "price_rub"):
            build_package(self._payload(product={"article": "A", "name": "n", "price_rub": 0, "brand": "B"}))

    def test_non_numeric_price_is_rejected(self):
        with self.assertRaisesRegex(PackageError, "price_rub must be a number"):
            build_package(self._payload(product={"article": "A", "name": "n", "price_rub": "899", "brand": "B"}))

    def test_row_maps_draft_to_import_columns(self):
        package = build_package(self._payload())
        row = package["rows"][0]
        self.assertEqual(row["Артикул"], "SKU-1")
        self.assertEqual(row["Название товара"], CLEAN_TITLE)
        self.assertEqual(row["Цена, руб."], 899)
        self.assertEqual(row["Бренд"], "MyBrand")
        self.assertIn("контейнер", row["Ключевые слова"])
        self.assertEqual(package["columns"], OZON_COLUMNS)

    def test_rich_content_is_serialised_as_json(self):
        package = build_package(self._payload())
        self.assertEqual(json.loads(package["rows"][0]["Rich-контент JSON"]), [{"type": "text", "content": "Описание"}])

    def test_clean_package_is_ready_to_review(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = make_png(Path(tmp) / "main.png", 1024, 1024)
            package = build_package(self._payload(images=[{"role": "main", "path": str(path)}]))
            self.assertEqual(package["blocking_count"], 0)
            self.assertTrue(package["ready_to_review"])

    def test_package_never_implies_upload(self):
        package = build_package(self._payload())
        self.assertTrue(package["requires_approval"])
        self.assertIn("未上传", package["note"])

    def test_non_object_payload_is_rejected(self):
        with self.assertRaisesRegex(PackageError, "payload must be an object"):
            build_package([])


class ExportTests(unittest.TestCase):
    def test_xlsx_is_a_valid_zip_with_headers(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "p" / "out.xlsx"
            write_xlsx(path, OZON_COLUMNS, [{"Артикул": "SKU-1", "Бренд": "B"}])
            with zipfile.ZipFile(path) as archive:
                names = archive.namelist()
                sheet = archive.read("xl/worksheets/sheet1.xml").decode("utf-8")
            self.assertIn("xl/worksheets/sheet1.xml", names)
            self.assertIn("[Content_Types].xml", names)
            self.assertIn("Артикул", sheet)
            self.assertIn("SKU-1", sheet)

    def test_csv_round_trip(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "out.csv"
            write_csv(path, ["Артикул", "Бренд"], [{"Артикул": "SKU-1", "Бренд": "B"}])
            with open(path, encoding="utf-8-sig", newline="") as handle:
                rows = list(csv.DictReader(handle))
            self.assertEqual(rows[0]["Артикул"], "SKU-1")


if __name__ == "__main__":
    unittest.main()
