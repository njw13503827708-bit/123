"""category_resolver 模块的离线单元测试。

全部使用假的 tree 与假的 transport，不联网、不读取真实凭证。
"""
from __future__ import annotations

import json
import os
import tempfile
import unittest
from unittest.mock import patch

from app import category_resolver as cr


# ---------------------------------------------------------------------------
# 假的 transport（与 test_ozon_client.py 同款模式）
# ---------------------------------------------------------------------------

class _FakeResponse:
    def __init__(self, payload):
        self._payload = payload

    def read(self):
        return json.dumps(self._payload).encode("utf-8")

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


def transport_recorder(response, captured: dict):
    def send(request, timeout):
        captured["url"] = request.full_url
        captured["headers"] = dict(request.header_items())
        captured["body"] = json.loads(request.data)
        return _FakeResponse(response)

    return send


# ---------------------------------------------------------------------------
# 假树
# ---------------------------------------------------------------------------

FAKE_TREE = [
    {
        "description_category_id": 100,
        "category_name": "Дом и сад",
        "disabled": False,
        "children": [
            {
                "description_category_id": 101,
                "category_name": "Хранение вещей",
                "disabled": False,
                "children": [
                    {
                        "type_name": "Контейнер для хранения вещей",
                        "type_id": 111,
                        "disabled": False,
                        "children": [],
                    },
                    # 故意逆序插入，验证“分数相同按名称排序”的复现性
                    {
                        "type_name": "Ящик для хранения",
                        "type_id": 112,
                        "disabled": False,
                        "children": [],
                    },
                    {
                        "type_name": "Ящик для вещей",
                        "type_id": 113,
                        "disabled": False,
                        "children": [],
                    },
                ],
            },
            {
                "description_category_id": 200,
                "category_name": "Текстиль",
                "disabled": False,
                "children": [
                    {
                        "type_name": "Подушка",
                        "type_id": 92619,
                        "disabled": False,
                        "children": [],
                    },
                ],
            },
        ],
    },
]


# ---------------------------------------------------------------------------
# 测试
# ---------------------------------------------------------------------------

class FlattenTests(unittest.TestCase):
    def test_flatten_multi_level_leaves(self):
        flat = cr.flatten_tree(FAKE_TREE)
        # 4 个叶子：Хранение вещей 下 3 个 + Текстиль 下 1 个
        self.assertEqual(len(flat), 4)

        by_type = {f["type_name"]: f for f in flat}

        # 容器叶子：正确的 description_category_id / type_id / path
        cont = by_type["Контейнер для хранения вещей"]
        self.assertEqual(cont["description_category_id"], 101)
        self.assertEqual(cont["type_id"], 111)
        self.assertEqual(cont["path"], "Дом и сад/Хранение вещей/Контейнер для хранения вещей")

        # 枕头叶子：description_category_id 从父链继承为 200
        pillow = by_type["Подушка"]
        self.assertEqual(pillow["description_category_id"], 200)
        self.assertEqual(pillow["type_id"], 92619)
        self.assertEqual(pillow["path"], "Дом и сад/Текстиль/Подушка")

        # score_keywords 是字符串列表，且包含 type_name 与父链词
        self.assertIsInstance(cont["score_keywords"], list)
        self.assertIn("контейнер", cont["score_keywords"])
        self.assertIn("дом", cont["score_keywords"])

    def test_flatten_empty_tree(self):
        self.assertEqual(cr.flatten_tree([]), [])
        self.assertEqual(cr.flatten_tree(None), [])


class ResolveTests(unittest.TestCase):
    def test_russian_query_matches_container_not_pillow(self):
        res = cr.resolve_category("контейнер для хранения", tree=FAKE_TREE)
        self.assertTrue(res["matched"])
        self.assertIsNotNone(res["best"])
        self.assertEqual(res["best"]["type_name"], "Контейнер для хранения вещей")
        self.assertEqual(res["best"]["type_id"], 111)
        self.assertEqual(res["best"]["description_category_id"], 101)
        # 枕头不应出现在候选里（完全不重叠，score=0）
        names = [c["type_name"] for c in res["candidates"]]
        self.assertNotIn("Подушка", names)

    def test_no_match_returns_false_and_empty_list(self):
        res = cr.resolve_category("абракадабра несуществующая", tree=FAKE_TREE)
        self.assertFalse(res["matched"])
        self.assertEqual(res["candidates"], [])

    def test_empty_query_does_not_raise(self):
        res = cr.resolve_category("", tree=FAKE_TREE)
        self.assertFalse(res["matched"])
        self.assertEqual(res["candidates"], [])
        self.assertIsNone(res["best"])

    def test_empty_tree_does_not_raise(self):
        res = cr.resolve_category("подушка", tree=[])
        self.assertFalse(res["matched"])
        self.assertEqual(res["candidates"], [])

    def test_sorting_is_stable_by_name_on_tie(self):
        # 两个叶子都只命中 “ящик”，分数相同（1.0），应按 type_name 升序
        res = cr.resolve_category("ящик", tree=FAKE_TREE)
        self.assertTrue(res["matched"])
        names = [c["type_name"] for c in res["candidates"]]
        # “Ящик для вещей” < “Ящик для хранения”（в < х）
        self.assertEqual(names[0], "Ящик для вещей")
        self.assertEqual(names[1], "Ящик для хранения")
        # 两个候选分数一致
        self.assertEqual(names[0] and res["candidates"][0]["score"],
                         res["candidates"][1]["score"])

    def test_generic_type_wins_over_specific_when_query_is_generic(self):
        # 仿 Ozon 枕头类目：裸 “Подушка” 与更具体的子类型并列
        pillow_tree = [
            {
                "description_category_id": 17028729,
                "category_name": "Подушки, одеяла",
                "disabled": False,
                "children": [
                    {"type_name": "Ортопедическая подушка", "type_id": 92618, "disabled": False, "children": []},
                    {"type_name": "Подушка", "type_id": 92619, "disabled": False, "children": []},
                    {"type_name": "Поддерживающая подушка", "type_id": 96803, "disabled": False, "children": []},
                ],
            },
        ]
        res = cr.resolve_category("подушка", tree=pillow_tree)
        self.assertTrue(res["matched"])
        # 裸 “Подушка” 的名称被查询词完整覆盖，应排在最前
        self.assertEqual(res["best"]["type_id"], 92619)

    def test_numbers_and_units_are_ignored(self):
        # 含尺寸/数量噪声，仍能命中容器而非枕头
        res = cr.resolve_category("контейнер для хранения 30 л шт", tree=FAKE_TREE)
        self.assertTrue(res["matched"])
        self.assertEqual(res["best"]["type_name"], "Контейнер для хранения вещей")

    def test_long_title_does_not_dilute_score_below_threshold(self):
        # 机翻俄文标题常带一长串修饰词。旧实现只按“命中数 / 查询词总数”算分，
        # 长标题会把正确类目压到 0.18，误报“匹配度偏低”。现在应稳定达标。
        long_query = (
            "Ящик для хранения утолщенной нержавеющей стали 30 л "
            "с крышкой ящик для сортировки домашней одежды большой емкости"
        )
        res = cr.resolve_category(long_query, tree=FAKE_TREE)
        self.assertTrue(res["matched"], f"score={res['best'] and res['best']['score']}")
        self.assertEqual(res["best"]["type_id"], 112)
        self.assertGreaterEqual(res["best"]["score"], 0.34)


class AttributesTests(unittest.TestCase):
    def test_required_attributes_only_required_by_default(self):
        attrs_payload = [
            {"id": 1, "name": "Бренд", "is_required": True},
            {"id": 2, "name": "Цвет", "is_required": False},
            {"id": 3, "name": "Модель", "is_required": True},
        ]
        captured = {}
        with patch.dict("os.environ",
                                       {"OZON_CLIENT_ID": "c", "OZON_API_KEY": "k"}, clear=True):
            result = cr.required_attributes(
                101, 111, transport=transport_recorder({"result": attrs_payload}, captured)
            )
        ids = [a["id"] for a in result]
        self.assertEqual(ids, [1, 3])  # 仅必填项

    def test_required_attributes_all_with_flag(self):
        attrs_payload = [
            {"id": 1, "name": "Бренд", "is_required": True},
            {"id": 2, "name": "Цвет", "is_required": False},
        ]
        captured = {}
        with patch.dict("os.environ",
                                       {"OZON_CLIENT_ID": "c", "OZON_API_KEY": "k"}, clear=True):
            result = cr.required_attributes(
                101, 111, only_required=False,
                transport=transport_recorder({"result": attrs_payload}, captured),
            )
        self.assertEqual([a["id"] for a in result], [1, 2])  # 全部

    def test_required_attributes_request_body(self):
        captured = {}
        with patch.dict("os.environ",
                                       {"OZON_CLIENT_ID": "c", "OZON_API_KEY": "k"}, clear=True):
            cr.required_attributes(
                17028729, 92619, language="RU",
                transport=transport_recorder({"result": []}, captured),
            )
        body = captured["body"]
        self.assertEqual(body["description_category_id"], 17028729)
        self.assertEqual(body["type_id"], 92619)
        self.assertEqual(body["language"], "RU")
        self.assertTrue(captured["url"].endswith("/v1/description-category/attribute"))

    def test_attribute_values_request_body(self):
        captured = {}
        with patch.dict("os.environ",
                                       {"OZON_CLIENT_ID": "c", "OZON_API_KEY": "k"}, clear=True):
            cr.attribute_values(
                17028729, 92619, 8229, language="RU",
                transport=transport_recorder({"result": [], "has_next": False}, captured),
            )
        body = captured["body"]
        self.assertEqual(body["description_category_id"], 17028729)
        self.assertEqual(body["type_id"], 92619)
        self.assertEqual(body["attribute_id"], 8229)
        self.assertEqual(body["language"], "RU")
        self.assertIn("limit", body)
        self.assertTrue(captured["url"].endswith("/v1/description-category/attribute/values"))


class CacheTests(unittest.TestCase):
    def test_save_load_roundtrip(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "tree_cache.json")
            returned = cr.save_cached_tree(FAKE_TREE, path=path)
            self.assertEqual(returned, path)
            self.assertTrue(os.path.exists(path))
            loaded = cr.load_cached_tree(path=path)
        self.assertEqual(loaded, FAKE_TREE)

    def test_load_missing_returns_empty(self):
        with tempfile.TemporaryDirectory() as tmp:
            loaded = cr.load_cached_tree(path=os.path.join(tmp, "nope.json"))
        self.assertEqual(loaded, [])


if __name__ == "__main__":
    unittest.main()
