import unittest

from scripts.validate_evidence import validate_document


class EvidenceValidationTests(unittest.TestCase):
    def valid_document(self):
        return {
            "candidate_id": "sample-001",
            "market": "RU",
            "collected_at": "2026-09-10T12:00:00+03:00",
            "evidence": [{
                "id": "price-1",
                "grade": "B",
                "kind": "observed",
                "field": "price_rub",
                "value": 1499,
                "source": "https://www.ozon.ru/product/example-1/",
                "collected_at": "2026-09-10T12:00:00+03:00"
            }],
            "conclusions": [{
                "text": "Observed price is 1499 RUB",
                "strength": "hard",
                "evidence_ids": ["price-1"]
            }]
        }

    def test_valid_document_has_no_errors(self):
        self.assertEqual(validate_document(self.valid_document()), [])

    def test_hard_conclusion_requires_evidence(self):
        document = self.valid_document()
        document["conclusions"][0]["evidence_ids"] = []
        self.assertIn("hard conclusion has no evidence", validate_document(document))

    def test_inferred_evidence_cannot_support_hard_conclusion(self):
        document = self.valid_document()
        document["evidence"][0]["kind"] = "inferred"
        errors = validate_document(document)
        self.assertIn("hard conclusion relies only on inferred evidence", errors)
        self.assertNotIn("hard conclusion has no resolvable evidence", errors)

    def test_observed_page_evidence_requires_source_and_timestamp(self):
        document = self.valid_document()
        document["evidence"][0]["source"] = ""
        self.assertIn("evidence price-1 is missing source", validate_document(document))

    def test_rejects_invalid_market_grade_kind_and_timestamps(self):
        document = self.valid_document()
        document.update({"market": "US", "collected_at": "not-a-date"})
        evidence = document["evidence"][0]
        evidence.update({"grade": "D", "kind": "guessed", "collected_at": "bad"})
        errors = validate_document(document)
        self.assertIn("invalid market", errors)
        self.assertIn("invalid document timestamp", errors)
        self.assertIn("evidence price-1 has invalid grade", errors)
        self.assertIn("evidence price-1 has invalid kind", errors)
        self.assertIn("evidence price-1 has invalid timestamp", errors)

    def test_rejects_duplicate_or_empty_evidence_ids_and_unresolved_references(self):
        document = self.valid_document()
        document["evidence"].append(dict(document["evidence"][0]))
        document["evidence"].append({"id": "", "grade": "A", "kind": "calculated"})
        document["conclusions"][0]["evidence_ids"] = ["missing"]
        errors = validate_document(document)
        self.assertIn("duplicate evidence id price-1", errors)
        self.assertIn("evidence has empty id", errors)
        self.assertIn("conclusion references unknown evidence missing", errors)

    def test_observed_page_requires_timestamp(self):
        document = self.valid_document()
        del document["evidence"][0]["collected_at"]
        self.assertIn("evidence price-1 is missing timestamp", validate_document(document))

    def test_hard_conclusion_with_inferred_and_unknown_refs_is_unsupported(self):
        document = self.valid_document()
        document["evidence"][0]["id"] = "inferred-id"
        document["evidence"][0]["kind"] = "inferred"
        document["conclusions"][0]["evidence_ids"] = ["inferred-id", "missing-id"]
        errors = validate_document(document)
        self.assertIn("hard conclusion relies only on inferred evidence", errors)
        self.assertNotIn("hard conclusion has no resolvable evidence", errors)

    def test_hard_conclusion_with_only_unknown_refs_has_no_resolvable_evidence(self):
        document = self.valid_document()
        document["conclusions"][0]["evidence_ids"] = ["missing-id"]
        errors = validate_document(document)
        self.assertIn("conclusion references unknown evidence missing-id", errors)
        self.assertIn("hard conclusion has no resolvable evidence", errors)

    def test_date_only_values_are_not_timestamps(self):
        document = self.valid_document()
        document["collected_at"] = "2026-09-10"
        document["evidence"][0]["collected_at"] = "2026-09-10"
        errors = validate_document(document)
        self.assertIn("invalid document timestamp", errors)
        self.assertIn("evidence price-1 has invalid timestamp", errors)

    def test_required_document_fields_cannot_be_omitted(self):
        errors = validate_document({
            "market": "RU",
            "collected_at": "2026-09-10T12:00:00+03:00",
        })
        self.assertIn("candidate_id is required", errors)
        self.assertIn("evidence field is required", errors)
        self.assertIn("conclusions field is required", errors)

    def test_grade_and_kind_must_be_compatible(self):
        document = self.valid_document()
        document["evidence"][0].update({"grade": "C", "kind": "calculated"})
        self.assertIn(
            "evidence price-1 has incompatible grade and kind",
            validate_document(document),
        )

    def test_calculation_requires_traceable_inputs(self):
        document = self.valid_document()
        document["evidence"][0]["kind"] = "calculated"
        errors = validate_document(document)
        self.assertIn("evidence price-1 has no derivation inputs", errors)

        document["evidence"].insert(0, {
            "id": "input-1", "grade": "A", "kind": "observed",
            "field": "input", "value": 100,
            "source": "seller report",
            "collected_at": "2026-09-10T11:00:00+03:00",
        })
        document["evidence"][1]["derived_from_evidence_ids"] = ["input-1"]
        self.assertNotIn("evidence price-1 has no derivation inputs", validate_document(document))

    def test_inference_cannot_be_promoted_into_hard_calculated_evidence(self):
        document = self.valid_document()
        document["evidence"] = [
            {
                "id": "reviews", "grade": "B", "kind": "observed",
                "field": "review_count", "value": 20,
                "source": "https://www.ozon.ru/product/example/",
                "collected_at": "2026-09-10T10:00:00+03:00",
            },
            {
                "id": "sales-guess", "grade": "C", "kind": "inferred",
                "field": "sales", "value": 100,
                "derived_from_evidence_ids": ["reviews"],
                "collected_at": "2026-09-10T11:00:00+03:00",
            },
            {
                "id": "sales-total", "grade": "A", "kind": "calculated",
                "field": "sales_total", "value": 100,
                "derived_from_evidence_ids": ["sales-guess"],
                "collected_at": "2026-09-10T12:00:00+03:00",
            },
        ]
        document["conclusions"][0]["evidence_ids"] = ["sales-total"]
        errors = validate_document(document)
        self.assertIn("evidence sales-total calculation depends on inferred evidence", errors)
        self.assertIn("evidence sales-total promotes its input grade", errors)


if __name__ == "__main__":
    unittest.main()
