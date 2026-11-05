"""云 LLM 文案链路：红线清洗、7 模块提示词、生图提示词、注入 listing_builder。"""

from __future__ import annotations

import http.client
import json
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from app import copy_guard, copy_prompt, listing_builder
from app.server import build_server

LLM_COPY = {
    "title_ru": "Комплект брызговиков для Geely Xingyuan, усиленный пластик, 2 шт",
    "tags": ["#брызговики", "#Geely Xingyuan", "#защита кузова", "#усиленный пластик", "#а"],
    "short_description": "Прочная защита кузова от грязи и камней.",
    "full_description": "Комплект из двух брызговиков. Материал — усиленный пластик. "
                        "Крепёж в комплекте. Доставка со склада продавца выполняется быстро. "
                        "Установка занимает несколько минут.",
    "infographic_titles": ["Защита кузова", "Усиленный пластик"],
    "key_benefits": ["Установка без сверления", "Комплект 2 шт", "Морозостойкий материал"],
    "specs": [
        {"parameter": "Материал", "value": "усиленный пластик"},
        {"parameter": "Вес", "value": ""},
        {"parameter": "Модель", "value": "Мультяшный принт Disney"},
    ],
}


class CopyGuardTests(unittest.TestCase):
    def test_sanitize_drops_logistics_and_promo_sentences(self):
        text = (
            "Комплект брызговиков. "
            "Доставка со склада продавца выполняется за 3 дня. "
            "Цена указана со скидкой. "
            "Материал — усиленный пластик."
        )
        cleaned = copy_guard.sanitize(text)
        self.assertIn("усиленный пластик", cleaned)
        for banned in ("Доставка", "Цена", "скидк"):
            self.assertNotIn(banned, cleaned)

    def test_sanitize_keeps_folding_products(self):
        """``складн`` 是「折叠」的正常属性，不能被当成「仓库」误删。"""
        cleaned = copy_guard.sanitize("Складная конструкция удобна в поездках.")
        self.assertIn("Складная", cleaned)

    def test_sanitize_drops_chinese_supply_chain_talk(self):
        cleaned = copy_guard.sanitize("工厂直供，1688货源，价格便宜。材质为牛津布。")
        self.assertIn("牛津布", cleaned)
        self.assertNotIn("1688", cleaned)
        self.assertNotIn("工厂", cleaned)

    def test_ip_names_become_generic_word(self):
        cleaned = copy_guard.sanitize("Принт с логотипом Disney для детей.")
        self.assertNotIn("Disney", cleaned)
        self.assertIn(copy_guard.IP_REPLACEMENT, cleaned)

    def test_enforce_title_truncates_over_limit_at_word_boundary(self):
        title = " ".join(["оченьдлинноеслово"] * 20)
        out, ok = copy_guard.enforce_title(title)
        self.assertFalse(ok)
        self.assertLessEqual(len(out), copy_guard.TITLE_LIMIT)

    def test_enforce_title_keeps_short_title_intact(self):
        title = "Брызговики Geely Xingyuan, 2 шт"
        out, ok = copy_guard.enforce_title(title)
        self.assertTrue(ok)
        self.assertEqual(out, title)

    def test_normalize_tags_forces_underscore_format(self):
        tags = copy_guard.normalize_tags(["#Geely Xingyuan", "защита/кузова", "это-очень-очень-длинный-тег-который-нельзя"])
        self.assertIn("#Geely_Xingyuan", tags)
        self.assertIn("#защита_кузова", tags)
        for tag in tags:
            self.assertTrue(tag.startswith("#"))
            self.assertLessEqual(len(tag), copy_guard.TAG_LIMIT)
            self.assertNotIn(" ", tag)

    def test_clean_specs_marks_unknown_values(self):
        rows = copy_guard.clean_specs([
            {"parameter": "Вес", "value": ""},
            {"parameter": "Длина", "value": "30 см"},
            {"parameter": "Толщина", "value": "Не указана"},
        ])
        self.assertEqual(rows[0]["value"], "Не указан")
        self.assertEqual(rows[1]["value"], "30 см")
        # 阴性写法也收敛到同一种，避免同一张表三种写法混排
        self.assertEqual(rows[2]["value"], "Не указан")


class CopyPromptTests(unittest.TestCase):
    def test_system_prompt_locks_seven_modules_and_limits(self):
        system = copy_prompt.SYSTEM_PROMPT
        for field in copy_prompt.MODULES:
            self.assertIn(field, system)
        self.assertIn(str(copy_guard.TITLE_LIMIT), system)
        self.assertIn(str(copy_guard.TAG_LIMIT), system)
        self.assertIn("мультяшный принт", system)

    def test_copy_prompt_carries_title_and_modules(self):
        spec = copy_prompt.build_copy_prompt("吉利星愿挡泥板 2件装", {"материал": "塑料"}, ["брызговики"])
        self.assertIn("吉利星愿挡泥板 2件装", spec["user"])
        self.assertEqual(spec["modules"], list(copy_prompt.MODULES))

    def test_image_prompts_first_is_textless_main_image(self):
        prompts = copy_prompt.build_image_prompts(LLM_COPY)
        self.assertGreaterEqual(len(prompts), 2)
        main = prompts[0]
        self.assertEqual(main["kind"], "main")
        self.assertIn("纯白背景", main["prompt"])
        self.assertIn("绝对禁止任何文字", main["prompt"])

    def test_image_prompts_detail_carries_russian_title_and_benefits(self):
        detail = copy_prompt.build_image_prompts(LLM_COPY)[1]
        self.assertEqual(detail["kind"], "detail")
        self.assertIn(LLM_COPY["title_ru"][:20], detail["prompt"])
        self.assertIn("Установка без сверления", detail["prompt"])
        self.assertIn("Материал: усиленный пластик", detail["prompt"])

    def test_image_prompts_strip_banned_content_from_specs(self):
        prompt = copy_prompt.build_image_prompts(LLM_COPY)[1]["prompt"]
        self.assertNotIn("Disney", prompt)


class ListingBuilderWithCopyTests(unittest.TestCase):
    """LLM 文案注入后，标题/标签/注解/富内容都要跟着换，并且过红线。"""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.upload_dir = Path(self._tmp.name)
        (self.upload_dir / "photo.jpg").write_bytes(b"\xff\xd8\xff\xe0fake-jpeg")

    def tearDown(self):
        self._tmp.cleanup()

    def _build(self, copy=None):
        with patch.object(listing_builder.translator, "translate_zh_to_ru", return_value="МАШИННЫЙ ПЕРЕВОД") as tr, \
             patch.object(listing_builder.translator, "detect_language", return_value="ru"), \
             patch.object(listing_builder.category_resolver, "load_cached_tree", return_value=[{"x": 1}]), \
             patch.object(listing_builder.category_resolver, "resolve_category", return_value={
                 "matched": True,
                 "best": {"description_category_id": 17027937, "type_id": 97369,
                          "type_name": "Брызговики", "path": "Авто/Брызговики", "score": 0.8},
                 "candidates": [],
             }), \
             patch.object(listing_builder.category_resolver, "required_attributes", return_value=[
                 {"id": 85, "name": "Бренд", "type": "String", "is_required": True},
                 {"id": 9048, "name": "Название модели", "type": "String", "is_required": True},
                 {"id": 8229, "name": "Тип", "type": "String", "is_required": True},
                 {"id": 4191, "name": "Аннотация", "type": "String"},
                 {"id": 23171, "name": "Теги", "type": "String"},
                 {"id": 11254, "name": "Rich-контент JSON", "type": "String"},
             ]), \
             patch.object(listing_builder.category_resolver, "attribute_values", return_value=[{"value": "Брызговики"}]), \
             patch.object(listing_builder.image_pipeline, "is_pillow_available", return_value=False), \
             patch.object(listing_builder.image_pipeline, "optimize_image",
                          return_value=(b"optimised", {"optimized": False, "width": None, "height": None})), \
             patch.object(listing_builder.image_pipeline, "host_image", return_value="https://cdn.example/a.jpg"), \
             patch.object(listing_builder.ozon_client, "sample_category_from_account", return_value={}):
            self.translate_mock = tr
            return listing_builder.build_listing(
                title_zh="吉利星愿挡泥板 2件装",
                image_urls=["/uploads/photo.jpg"],
                upload_dir=self.upload_dir,
                price=1299,
                public_host="https://cdn.example",
                copy=copy,
            )

    def test_llm_title_wins_and_translation_not_called(self):
        result = self._build(copy=LLM_COPY)
        self.assertEqual(result["draft"]["title_ru"], LLM_COPY["title_ru"])
        self.assertFalse(self.translate_mock.called)
        self.assertEqual(result["draft"]["generation"]["provider"], "workbuddy-cloud-llm")

    def test_llm_tags_are_normalized_into_attribute(self):
        result = self._build(copy=LLM_COPY)
        hashtags = result["draft"]["hashtags"]
        self.assertTrue(hashtags.startswith("#"))
        self.assertNotIn(" ", hashtags.split()[0].lstrip("#"))
        item = result["import_item"]
        tag_attr = next(a for a in item["attributes"] if a["id"] == 23171)
        self.assertEqual(tag_attr["values"][0]["value"], hashtags)

    def test_annotation_drops_banned_sentence_and_keeps_detail(self):
        result = self._build(copy=LLM_COPY)
        annotation = result["draft"]["annotation"]
        self.assertIn("усиленный пластик", annotation)
        self.assertNotIn("склада продавца", annotation)

    def test_title_over_limit_gets_truncated_and_flagged(self):
        long_copy = dict(LLM_COPY, title_ru=" ".join(["брызговики"] * 30))
        result = self._build(copy=long_copy)
        self.assertLessEqual(len(result["draft"]["title_ru"]), copy_guard.TITLE_LIMIT)
        self.assertTrue(any("字符" in line for line in result["diagnostics"]))

    def test_without_copy_falls_back_to_translation(self):
        result = self._build(copy=None)
        self.assertEqual(result["draft"]["title_ru"], "МАШИННЫЙ ПЕРЕВОД")
        self.assertEqual(result["draft"]["generation"]["provider"], "translation+ozon-api")

    def test_rich_content_uses_llm_infographic_titles(self):
        result = self._build(copy=LLM_COPY)
        rich = next(a for a in result["import_item"]["attributes"] if a["id"] == 11254)
        lines = json.loads(rich["values"][0]["value"])["content"][0]["text"]["content"]
        self.assertIn("Защита кузова", lines)

    def test_specs_table_is_exposed_with_unknown_marker(self):
        result = self._build(copy=LLM_COPY)
        specs = result["draft"]["specs"]
        self.assertEqual(specs[1]["value"], "Не указан")


class CopyPromptHttpTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = build_server(port=0)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.port = cls.server.server_address[1]

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def _post(self, path: str, body):
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        connection.request("POST", path, body=json.dumps(body).encode("utf-8"),
                           headers={"Content-Type": "application/json"})
        response = connection.getresponse()
        data = json.loads(response.read().decode("utf-8"))
        connection.close()
        return response.status, data

    def test_copy_prompt_route_returns_system_and_user(self):
        status, data = self._post("/api/copy-prompt", {"title": "吉利星愿挡泥板"})
        self.assertEqual(status, 200)
        self.assertIn("system", data)
        self.assertIn("吉利星愿挡泥板", data["user"])

    def test_copy_prompt_route_requires_title(self):
        status, data = self._post("/api/copy-prompt", {"facts": {}})
        self.assertEqual(status, 400)
        self.assertIn("title", data.get("error", "").lower())

    def test_image_prompts_route_returns_main_plus_details(self):
        status, data = self._post("/api/image-prompts", {"copy": LLM_COPY})
        self.assertEqual(status, 200)
        self.assertEqual(data["count"], len(copy_prompt.DEFAULT_IMAGE_ROLES))
        self.assertEqual(data["prompts"][0]["kind"], "main")

    def test_image_prompts_route_requires_copy(self):
        status, data = self._post("/api/image-prompts", {"title": "x"})
        self.assertEqual(status, 400)
        self.assertIn("copy", data.get("error", "").lower())


if __name__ == "__main__":
    unittest.main()
