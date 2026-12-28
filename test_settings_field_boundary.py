"""Field facade and product policy compatibility."""

import unittest

from settings_field import Field
import settings_store
from product_field_policy import PRODUCT_FIELD_PARSERS, PRODUCT_FIELD_RULES


class SettingsFieldBoundaryTests(unittest.TestCase):
    def test_existing_field_export_uses_shared_class(self):
        self.assertIs(settings_store.Field, Field)
        self.assertEqual(PRODUCT_FIELD_PARSERS.keys(), PRODUCT_FIELD_RULES.keys())
        field = Field(("test",), "Test", 0, "int", 0, 2)
        self.assertEqual(field.parse("2"), 2)
        for value in (True, -1, 3, "1.5", float("nan")):
            with self.assertRaises(ValueError):
                field.parse(value)

    def test_executable_rule_is_product_specific(self):
        field = Field(("test",), "Test", (), "executables")
        if "executables" in PRODUCT_FIELD_PARSERS:
            self.assertEqual(field.parse(" a.EXE\nA.exe\n b.exe "), ["A.exe", "b.exe"])
            for value in ("a.dll", "path/a.exe", "a.exe|", None, [12]):
                with self.assertRaises(ValueError):
                    field.parse(value)
        else:
            # Saver retains the historical unknown-kind numeric fallback.
            self.assertEqual(field.parse("2"), 2.0)
            with self.assertRaises(ValueError):
                field.parse("a.exe")

    def test_product_schema_is_appended_to_common_fields(self):
        from product_settings import PRODUCT_FIELDS

        fields = (
            *settings_store.GENERAL,
            *settings_store.TITLE,
            *settings_store.GROUP,
            *PRODUCT_FIELDS,
        )
        self.assertEqual(list(settings_store.FIELDS), [field.path for field in fields])
        for field in PRODUCT_FIELDS:
            self.assertIs(settings_store.FIELDS[field.path], field)
