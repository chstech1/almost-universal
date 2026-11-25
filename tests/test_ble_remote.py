"""Check local menu export limits and revision identity."""

from copy import deepcopy
import unittest

from custom_components.ununiversal_remote.protocol import compile_menu

SAMPLE = {
    "home": "room",
    "screens": {
        "room": {"title": "Room", "buttons": {
            "soft_1": {"label": "Lights", "effect": {"kind": "switch", "target": "switch.test_lights"}},
        }},
    },
}


class TestMenuExport(unittest.TestCase):
    def test_ha_action_changes_fingerprint_but_not_handheld_blob(self):
        before = compile_menu(SAMPLE)
        changed = deepcopy(SAMPLE)
        changed["screens"]["room"]["buttons"]["soft_1"]["effect"]["target"] = "switch.test"
        after = compile_menu(changed)
        self.assertEqual(before.data, after.data)
        self.assertNotEqual(before.revision, after.revision)
        self.assertEqual(before.data[:8], b"URM1\x01\x00\x01\x00")

    def test_export_enforces_utf8_byte_limits(self):
        changed = deepcopy(SAMPLE)
        changed["screens"]["room"]["buttons"]["soft_1"]["label"] = "温" * 11
        with self.assertRaisesRegex(ValueError, "32-byte"):
            compile_menu(changed)
