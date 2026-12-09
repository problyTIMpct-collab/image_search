import unittest

from server.keyword_extractor import OCRLine, build_search, clean_ocr_text


class CleanOCRTextTests(unittest.TestCase):
    def test_removes_markup_duplicate_lines_and_stray_symbols(self):
        cleaned = clean_ocr_text(
            "<div>Estée Lauder serum</div>\n"
            "<p>Estée Lauder serum</p>\n"
            "<script>tracking code</script>\n"
            "###"
        )

        self.assertEqual(cleaned, "Estée Lauder serum")

    def test_rejects_non_string_input(self):
        with self.assertRaises(TypeError):
            clean_ocr_text(None)  # type: ignore[arg-type]


class BuildSearchTests(unittest.TestCase):
    def test_prioritizes_known_brand_and_product_type_and_keeps_attributes(self):
        result = build_search(
            "AMBITIOUS AHA Gel Mask\n"
            "Shade: 02 Rose Nude\n"
            "SPF 50+\n"
            "50 ml\n"
            "Brightening exfoliating treatment for all skin types"
        )

        self.assertEqual(result.brand, "AMBITIOUS")
        self.assertEqual(result.product_type, "gel mask")
        self.assertTrue(result.query.startswith("AMBITIOUS gel mask"))
        self.assertIn("Shade 02 Rose Nude", result.query)
        self.assertIn("SPF 50", result.query)
        self.assertIn("50 ml", result.query)
        self.assertLessEqual(len(result.query.split()), 12)

    def test_filters_ingredients_warnings_addresses_and_batch_codes(self):
        result = build_search(
            "Cetaphil shower oil\n"
            "Ingredients: water, glycerin, fragrance\n"
            "WARNING: avoid contact with eyes\n"
            "12 Sample Road, District 3\n"
            "LOT: AB123456\n"
            "500 ml"
        )

        self.assertEqual(result.brand, "Cetaphil")
        self.assertEqual(result.product_type, "shower oil")
        self.assertNotIn("glycerin", result.query.casefold())
        self.assertNotIn("warning", result.query.casefold())
        self.assertNotIn("sample road", result.query.casefold())
        self.assertNotIn("ab123456", result.query.casefold())
        self.assertIn("500 ml", result.query)

    def test_fuzzy_match_handles_ocr_typo_for_a_listed_brand(self):
        listed = build_search("TORR1DEN DIVE-IN serum")

        self.assertEqual(listed.brand, "Torriden")

    def test_unknown_short_brand_is_not_forced_to_a_listed_match(self):
        unknown = build_search("Anuah botanicals brightening serum")

        self.assertIsNone(unknown.brand)
        self.assertIn("Anuah", unknown.query)

    def test_unknown_brand_uses_large_upper_text_context(self):
        text = "Lunavera\nhydrating serum with peptides and botanical extracts"
        lines = [
            OCRLine("Lunavera", bbox=(100, 30, 600, 110)),
            OCRLine(
                "hydrating serum with peptides and botanical extracts",
                bbox=(100, 700, 600, 725),
            ),
        ]

        result = build_search(
            text,
            ocr_lines=lines,
            image_size=(1000, 1000),
        )

        self.assertIsNone(result.brand)
        self.assertIn("Lunavera", result.query)
        self.assertLessEqual(len(result.query.split()), 12)
        unknown_keyword = next(
            keyword for keyword in result.keywords if keyword.text.casefold() == "lunavera"
        )
        self.assertLess(unknown_keyword.rank_score, unknown_keyword.score)

    def test_accent_aliases_and_alternatives(self):
        result = build_search(
            "Estee Lauder Perfectionist Pro Rapid Brightening Treatment Serum "
            "Ferment Vitamin C"
        )

        self.assertEqual(result.brand, "Estée Lauder")
        self.assertEqual(result.product_type, "serum")
        self.assertLessEqual(len(result.alternatives), 3)
        self.assertEqual(len(result.alternatives), len(set(result.alternatives)))
        self.assertTrue(all(len(query.split()) <= 12 for query in result.alternatives))
        self.assertTrue(all(
            result.keywords[index].score <= result.keywords[index + 1].score
            for index in range(len(result.keywords) - 1)
        ))

    def test_vietnamese_product_text_uses_yake_and_catalog_aliases(self):
        result = build_search(
            "Kem chống nắng dưỡng ẩm SPF 50+",
            language="vi",
        )

        self.assertEqual(result.product_type, "sunscreen")
        self.assertTrue(result.keywords)
        self.assertIn("SPF 50+", result.query)
        self.assertIn("chống nắng", result.cleaned_text)

    def test_korean_short_words_are_scored_by_yake_and_restored(self):
        result = build_search(
            "수분 진정 세럼",
            language="ko",
        )

        self.assertEqual(result.product_type, "serum")
        self.assertIn("세럼", result.cleaned_text)
        self.assertTrue(result.keywords)
        self.assertTrue(
            any("수분" in keyword.text or "진정" in keyword.text for keyword in result.keywords)
        )

    def test_prefers_specific_product_type_over_generic_cream(self):
        result = build_search("Shiseido Benefiance Brightening Gel Cream")

        self.assertEqual(result.product_type, "gel cream")
        self.assertTrue(result.query.startswith("Shiseido gel cream"))

    def test_query_is_capped_at_twelve_words_for_long_text(self):
        text = (
            "Cetaphil shower oil niacinamide retinol ceramide hyaluronic peptides "
            "squalane panthenol allantoin tocopherol bisabolol calendula vitamin "
            "antioxidant hydration brightening soothing fragrance daily sensitive skin"
        )

        result = build_search(text)

        self.assertTrue(result.query.startswith("Cetaphil shower oil"))
        self.assertEqual(len(result.query.split()), 12)

    def test_empty_and_noise_only_text_return_no_search_query(self):
        result = build_search(
            "Ingredients: water, glycerin\n"
            "WARNING: for external use only\n"
            "LOT AB123456"
        )

        self.assertEqual(result.query, "")
        self.assertEqual(result.keywords, [])
        self.assertEqual(result.alternatives, [])


if __name__ == "__main__":
    unittest.main()
