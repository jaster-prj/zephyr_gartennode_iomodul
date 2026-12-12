# Production I/O-module tests under GartenNode QEMU

The standalone tests in `testbed/qemu_tests` boot the production GartenNode
firmware (CANopen node ID 13) and verify that each of the eight output command
subindices drives the matching PCF8575 output pin, and that all eight input
channels report externally stimulated pin levels.

Build the production image in the Zephyr development container:

```sh
docker run --rm \
  -v "$PWD:/workspace/application" \
  -v /path/to/gartennode.pem:/workspace/bootloader/mcuboot/gartennode.pem:ro \
  -w /workspace ghcr.io/jaster-prj/devcontainer-zephyr:latest \
  /opt/venv/bin/west build -b gartennode application \
    --build-dir application/build/gartennode-qemu-prod
```

Run only the production tests:

```sh
QEMU_SYSTEM_ARM=../zephyr_gartennode_qemu/build/qemu-system-arm \
GARTENNODE_FIRMWARE="$PWD/build/gartennode-qemu-prod/zephyr/zephyr.elf" \
python3 -m unittest discover -s testbed/qemu_tests \
  -p 'test_production*.py' -v
```

The shared QEMU model connects a PCF8575 at I2C address `0x27`. The production
tests use its QMP `input-state` and `output-latch` properties to stimulate and
observe the expander pins.
