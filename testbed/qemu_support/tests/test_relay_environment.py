import sys
import unittest
from pathlib import Path
from unittest.mock import Mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "qemu_support"))
from relay_environment import QemuRelayAdapter  # noqa: E402


class QemuRelayAdapterTests(unittest.TestCase):
    def setUp(self):
        self.qmp = Mock()
        self.adapter = QemuRelayAdapter(self.qmp)

    def test_creates_qom_model_and_sets_fault_configuration_via_qmp(self):
        self.adapter.configure({"relay1": "Stay OPEN", "relay2": "Stay CLOSE"})
        self.qmp.execute.assert_called_once_with(
            "object-add",
            {"qom-type": "gartennode-iomodul-relay-bank", "id": "iomodul_relays"},
        )
        self.qmp.set_property.assert_called_once_with(
            "/objects/iomodul_relays",
            "error-configuration",
            '{"relay1": "Stay OPEN", "relay2": "Stay CLOSE"}',
        )

    def test_reads_qom_contact_states_for_all_eight_channels(self):
        self.qmp.get_property.side_effect = lambda _path, name: name in {
            "contact-state-2", "contact-state-3"
        }
        self.assertEqual(
            self.adapter.contact_states(),
            [False, True, True, False, False, False, False, False],
        )

    def test_invalid_relay_index_is_rejected(self):
        with self.assertRaises(ValueError):
            self.adapter.contact_state(0)


if __name__ == "__main__":
    unittest.main()
