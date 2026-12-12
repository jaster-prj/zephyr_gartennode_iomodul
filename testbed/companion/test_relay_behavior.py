import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "companion"))
from relay_behavior import RelayBehavior  # noqa: E402
from companion import NativeSimAdapter  # noqa: E402


class RelayContactBehaviorTests(unittest.TestCase):
    def test_normal_and_stuck_contact_modes(self):
        behavior = RelayBehavior()
        behavior.configure({
            "relay2": "Stay OPEN",
            "relay3": "Stay CLOSE",
        })
        self.assertEqual(
            behavior.update([True, True, False] + [False] * 5),
            [True, False, True] + [False] * 5,
        )

    def test_mode_aliases_are_normalized_by_shared_model(self):
        behavior = RelayBehavior()
        behavior.configure({"relay1": "stay_closed", "relay2": "  stay   open "})
        self.assertEqual(
            behavior.update([False] * 8),
            [True, False] + [False] * 6,
        )

    def test_configuration_is_atomic_and_validates_relay_names_and_modes(self):
        behavior = RelayBehavior()
        behavior.configure({"relay1": "Stay CLOSE"})
        with self.assertRaises(ValueError):
            behavior.configure({"relay2": "Stay OPEN", "relay9": "Normal"})
        self.assertEqual(behavior.modes[0], "Stay CLOSE")
        self.assertEqual(behavior.modes[1], "Normal")
        with self.assertRaises(ValueError):
            behavior.configure({"relay1": "energized"})


class NativeSimAdapterTests(unittest.TestCase):
    def setUp(self):
        self.client = Mock()
        self.adapter = NativeSimAdapter(self.client, "garden-test", "io-test")
        self.output_topic = "garden/garden-test/modules/io-test/state/gpio/outputs"

    def test_subscribes_to_relay_error_configuration(self):
        self.adapter.on_connect(self.client, None, None, SimpleNamespace(value=0))
        self.client.subscribe.assert_called_once_with(
            "garden/garden-test/modules/io-test/input/relay_error_configuration",
            qos=1,
        )

    def test_snapshot_publishes_raw_coils_and_effective_contacts(self):
        self.adapter.on_message(
            None,
            None,
            SimpleNamespace(
                topic="garden/garden-test/modules/io-test/input/relay_error_configuration",
                payload=b'{"relay1":"Stay OPEN","relay2":"Stay CLOSE"}',
            ),
        )
        self.assertTrue(
            self.adapter.process_output_snapshot(
                self.output_topic, bytes((1, 0, 0, 1, 0, 1, 0, 1))
            )
        )
        self.client.publish.assert_any_call(
            self.output_topic, bytes((1, 0, 0, 1, 0, 1, 0, 1)),
            qos=1, retain=True,
        )
        self.client.publish.assert_any_call(
            "garden/garden-test/modules/io-test/state/relay/1/contact",
            "OPEN", qos=1, retain=True,
        )
        self.client.publish.assert_any_call(
            "garden/garden-test/modules/io-test/state/relay/2/contact",
            "CLOSED", qos=1, retain=True,
        )
        self.client.publish.assert_any_call(
            "garden/garden-test/modules/io-test/state/relay/3/contact",
            "OPEN", qos=1, retain=True,
        )

    def test_rejects_malformed_or_wrong_sized_output_snapshots(self):
        self.assertFalse(self.adapter.process_output_snapshot(self.output_topic, b"\x01"))
        self.assertFalse(
            self.adapter.process_output_snapshot(self.output_topic, bytes((2,)) * 8)
        )
        self.client.publish.assert_not_called()


if __name__ == "__main__":
    unittest.main()
