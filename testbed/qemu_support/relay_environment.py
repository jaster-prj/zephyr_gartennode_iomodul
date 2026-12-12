"""QMP adapter for abstract I/O-module relay contact faults."""

from __future__ import annotations

import json
from pathlib import Path
import sys
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from relay_behavior import RelayBehavior  # noqa: E402


class QemuRelayAdapter:
    """Apply relay fault modes to PCF8575 coil outputs without changing firmware IO."""

    OBJECT_PATH = "/objects/iomodul_relays"

    def __init__(self, qmp: Any, configuration: dict[str, Any] | None = None):
        self.qmp = qmp
        self.behavior = RelayBehavior()
        self.qmp.execute(
            "object-add",
            {
                "qom-type": "gartennode-iomodul-relay-bank",
                "id": "iomodul_relays",
            },
        )
        if configuration:
            self.configure(configuration)

    def configure(self, configuration: dict[str, Any]) -> None:
        """Configure QEMU's relay QOM with Normal/Stay OPEN/Stay CLOSE modes."""
        self.behavior.configure(configuration)
        self.qmp.set_property(
            self.OBJECT_PATH,
            "error-configuration",
            json.dumps(configuration),
        )

    def configure_json(self, configuration: str) -> None:
        parsed = json.loads(configuration)
        self.configure(parsed)

    def contact_states(self) -> list[bool]:
        """Read QEMU's modeled contact state for each relay."""
        return [
            bool(self.qmp.get_property(
                self.OBJECT_PATH, f"contact-state-{relay}"
            ))
            for relay in range(1, 9)
        ]

    def contact_state(self, relay: int) -> str:
        if not 1 <= relay <= 8:
            raise ValueError("relay number must be in 1..8")
        return "CLOSED" if self.contact_states()[relay - 1] else "OPEN"
