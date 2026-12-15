"""Synthetic-only tests for recording preflight checks."""

import numpy as np

from tools.preflight import assess_packets


def _packet(packet_id: int, timestamp: int) -> dict:
    return {
        "id": packet_id,
        "local_timestamp": timestamp,
        "lltf": np.ones(64, dtype=np.complex128),
        "rssi": -58,
    }


def test_preflight_passes_clean_100_hz_stream_and_handles_timestamp_wrap():
    start = (1 << 32) - 20_000
    packets = [_packet(index, (start + index * 10_000) % (1 << 32)) for index in range(201)]

    checks, metrics = assess_packets(packets, elapsed_seconds=2.0, free_bytes=2 << 30)

    assert all(checks.values())
    assert metrics["packets"] == 201
    assert metrics["packet_rate_per_second"] == 100.0
    assert metrics["packet_rate_basis"] == "CSI local timestamps"
    assert metrics["max_timestamp_gap_ms"] == 10.0
    assert metrics["rssi_range_dbm"] == [-58, -58]


def test_preflight_fails_low_rate_missing_ids_bad_rssi_and_low_disk():
    packets = [_packet(index * 2, index * 20_000) for index in range(20)]
    packets[0]["rssi"] = -120

    checks, _ = assess_packets(packets, elapsed_seconds=1.0, free_bytes=512 << 20)

    assert not checks["packet rate >= 80/s"]
    assert not checks["missing IDs < 5%"]
    assert not checks["RSSI values in -100..0 dBm"]
    assert not checks["free disk space >= 1 GiB"]
