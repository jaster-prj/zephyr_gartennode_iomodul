"""Standalone production I/O module tests using GartenNode QEMU."""

import os
from contextlib import contextmanager
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[2]
QEMU_REPO = ROOT.parent / "zephyr_gartennode_qemu"
sys.path.insert(0, str(QEMU_REPO / "tools"))
sys.path.insert(0, str(ROOT / "testbed/qemu_support"))
from qmp_client import QMPClient  # noqa: E402
from udp_can_protocol import CanFrame, decode, encode  # noqa: E402
from relay_environment import QemuRelayAdapter  # noqa: E402

QEMU = Path(os.environ.get("QEMU_SYSTEM_ARM", QEMU_REPO / "build/qemu-system-arm"))
FIRMWARE = os.environ.get("GARTENNODE_FIRMWARE")
NODE_ID = int(os.environ.get("GARTENNODE_NODE_ID", "13"), 0)
BOOT_VECTOR_OFFSET = os.environ.get("GARTENNODE_BOOT_VECTOR_OFFSET", "0x10400")
IO_COUNT = 8
PCF8575 = "/machine/peripheral/pcf8575"


class ProductionIOModuleTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not FIRMWARE or not Path(FIRMWARE).is_file():
            raise unittest.SkipTest("set GARTENNODE_FIRMWARE to an I/O module ELF")
        if not QEMU.is_file():
            raise unittest.SkipTest(f"QEMU binary not found: {QEMU}")

    @contextmanager
    def _running_firmware(self):
        with tempfile.TemporaryDirectory(prefix="iomodul-prod-", dir="/tmp") as temp:
            flash = Path(temp) / "w25q128.img"
            flash.write_bytes(b"\xff" * (16 * 1024 * 1024))
            qmp_path = Path(temp) / "qmp.sock"

            peer = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            peer.bind(("127.0.0.1", 0))
            peer.settimeout(0.1)
            probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            probe.bind(("127.0.0.1", 0))
            local_port = probe.getsockname()[1]
            probe.close()

            qemu = subprocess.Popen(
                [
                    str(QEMU), "-M",
                    f"gartennode,canbus=bus0,boot-vector-offset={BOOT_VECTOR_OFFSET}",
                    "-object", "can-bus,id=bus0",
                    "-object",
                    f"can-host-udp,id=udp0,canbus=bus0,host=127.0.0.1,"
                    f"port={peer.getsockname()[1]},local-port={local_port}",
                    "-drive", f"if=pflash,index=0,format=raw,file={flash}",
                    "-kernel", FIRMWARE, "-nographic", "-monitor", "none",
                    "-qmp", f"unix:{qmp_path},server=on,wait=off",
                    "-S", "-icount", "shift=0,sleep=off",
                ],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
            )
            qmp = None
            try:
                deadline = time.monotonic() + 5
                while not qmp_path.exists() and time.monotonic() < deadline:
                    if qemu.poll() is not None:
                        self.fail(f"QEMU exited: {qemu.stderr.read().decode(errors='replace')}")
                    time.sleep(0.01)
                self.assertTrue(qmp_path.exists(), "QMP socket did not appear")
                qmp = QMPClient(str(qmp_path))
                qmp.execute("cont")
                bootup = self._wait_bootup(peer)
                yield peer, local_port, qmp, bootup
            finally:
                if qmp is not None:
                    qmp.close()
                qemu.terminate()
                try:
                    qemu.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    qemu.kill()
                    qemu.wait()
                qemu.stderr.close()
                peer.close()

    def test_production_firmware_emits_bootup_for_node_13(self):
        """The production I/O ELF starts CANopen as node 13."""
        with self._running_firmware() as (_peer, _port, _qmp, bootup):
            self.assertEqual(bootup.can_id, 0x700 + NODE_ID)
            self.assertEqual(bootup.data, b"\0")

    def test_each_output_command_accepts_on_and_off(self):
        """All eight output commands change the matching PCF8575 pin."""
        with self._running_firmware() as (peer, port, qmp, _bootup):
            for channel in range(IO_COUNT):
                mask = 1 << channel
                for value in (1, 0, 1):
                    with self.subTest(channel=channel + 1, value=value):
                        self._download(peer, port, 0x2102, channel + 1, value)
                        expected = mask if value else 0
                        self._wait_output_latch(qmp, expected, mask)

    def test_relay_error_modes_affect_contacts_not_firmware_outputs(self):
        """Stuck contacts override modeled loads while PCF coil outputs stay real."""
        with self._running_firmware() as (peer, port, qmp, _bootup):
            relays = QemuRelayAdapter(qmp)
            relays.configure({
                "relay1": "Normal",
                "relay2": "Stay OPEN",
                "relay3": "Stay CLOSE",
            })
            # OD outputs are active-low; zero energizes the relay coil.
            for channel in (1, 2, 3):
                self._download(peer, port, 0x2102, channel, 0)
            self._wait_output_latch(qmp, 0x0000, 0x0007)

            self.assertEqual(relays.contact_state(1), "CLOSED")
            self.assertEqual(relays.contact_state(2), "OPEN")
            self.assertEqual(relays.contact_state(3), "CLOSED")
            self.assertEqual(qmp.get_property(PCF8575, "output-latch") & 0x0007, 0)

            # De-energizing does not release a modeled stuck-closed contact.
            self._download(peer, port, 0x2102, 3, 1)
            self._wait_output_latch(qmp, 0x0004, 0x0007)
            self.assertEqual(relays.contact_state(3), "CLOSED")

    def test_all_input_channels_report_external_pin_levels(self):
        """QMP-stimulated PCF8575 pins are exposed through 0x2103:1..8."""
        with self._running_firmware() as (peer, port, qmp, _bootup):
            for channel in range(IO_COUNT):
                with self.subTest(channel=channel + 1):
                    for value in (1, 0):
                        input_state = 0xFFFF
                        if not value:
                            input_state &= ~(1 << (channel + 8))
                        qmp.set_property(PCF8575, "input-state", input_state)
                        self._wait_input_value(peer, port, channel + 1, value)

    def _wait_output_latch(self, qmp, value, mask):
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline:
            latch = qmp.get_property(PCF8575, "output-latch")
            if latch & mask == value:
                return
            time.sleep(0.01)
        self.fail(
            f"PCF8575 output latch 0x{latch:04x} did not match "
            f"masked value 0x{value:04x}"
        )

    def _wait_input_value(self, peer, port, subindex, expected):
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline:
            if self._upload(peer, port, 0x2103, subindex) == expected:
                return
        self.fail(f"input {subindex} did not report {expected}")

    def _wait_bootup(self, peer):
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            try:
                frame = decode(peer.recvfrom(128)[0])
            except socket.timeout:
                continue
            if frame.can_id == 0x700 + NODE_ID and frame.data == b"\0":
                return frame
        self.fail(f"CANopen boot-up not observed for node {NODE_ID}")

    def _exchange(self, peer, port, index, subindex, request, upload=False):
        packet = encode(CanFrame(0x600 + NODE_ID, 8, 0, request.ljust(8, b"\0")))
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            peer.sendto(packet, ("127.0.0.1", port))
            try:
                frame = decode(peer.recvfrom(128)[0])
            except socket.timeout:
                continue
            if frame.can_id != 0x580 + NODE_ID or frame.dlc != 8:
                continue
            if frame.data[1:4] != index.to_bytes(2, "little") + bytes((subindex,)):
                continue
            if frame.data[0] == 0x80:
                abort = int.from_bytes(frame.data[4:8], "little")
                self.fail(f"SDO abort 0x{abort:08x} at {index:04x}:{subindex:02x}")
            if upload and frame.data[0] & 0xE0 == 0x40:
                return frame.data
            if not upload and frame.data[0] == 0x60:
                return frame.data
        self.fail(f"SDO timeout at {index:04x}:{subindex:02x}")

    def _download(self, peer, port, index, subindex, value):
        request = bytes((0x2F,)) + index.to_bytes(2, "little") + bytes((subindex,))
        self._exchange(peer, port, index, subindex, request + bytes((value,)))

    def _upload(self, peer, port, index, subindex):
        request = b"\x40" + index.to_bytes(2, "little") + bytes((subindex,))
        response = self._exchange(peer, port, index, subindex, request, upload=True)
        size = 4 - ((response[0] >> 2) & 3) if response[0] & 1 else 4
        return int.from_bytes(response[4:4 + size], "little")

if __name__ == "__main__":
    unittest.main()
