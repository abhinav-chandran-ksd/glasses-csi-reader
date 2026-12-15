"""Check ESP32 CSI capture quality and local disk capacity before a session."""

from __future__ import annotations

import argparse
import math
import queue
import shutil
import time
from pathlib import Path

import numpy as np

from esp32_stream.parser import is_supported_format
from esp32_stream.reader import CSIReader, CSIReplay

_U32_MODULUS = 1 << 32
_U32_HALF_RANGE = 1 << 31
_MIN_FREE_BYTES = 1 << 30


def _timestamp_gaps(packets: list[dict]) -> list[int | None]:
    """Return successive local-timestamp gaps, unwrapping 32-bit rollover.

    A non-wrap backwards timestamp is represented by None and fails the gap
    check instead of looking like a plausible small positive interval.
    """
    gaps: list[int | None] = []
    previous: int | None = None
    previous_unwrapped: int | None = None
    wraps = 0
    for packet in packets:
        timestamp = int(packet["local_timestamp"])
        if previous is not None:
            if timestamp < previous:
                if previous > 3 * (_U32_MODULUS // 4) and timestamp < _U32_MODULUS // 4:
                    wraps += 1
                else:
                    gaps.append(None)
                    previous = timestamp
                    previous_unwrapped = timestamp + wraps * _U32_MODULUS
                    continue
            current_unwrapped = timestamp + wraps * _U32_MODULUS
            assert previous_unwrapped is not None
            gaps.append(current_unwrapped - previous_unwrapped)
        previous = timestamp
        previous_unwrapped = timestamp + wraps * _U32_MODULUS
    return gaps


def _missing_id_fraction(packets: list[dict]) -> tuple[int, float]:
    ids = [int(packet["id"]) % _U32_MODULUS for packet in packets]
    missing = 0
    if len(ids) < 2:
        return missing, 1.0
    for previous, current in zip(ids, ids[1:]):
        delta = (current - previous) % _U32_MODULUS
        if 1 < delta < _U32_HALF_RANGE:
            missing += delta - 1
        elif delta == 0 or delta >= _U32_HALF_RANGE:
            # Duplicate or reset/backwards sequence: count as a discontinuity.
            missing += 1
    expected = max(1, len(ids) - 1 + missing)
    return missing, missing / expected


def assess_packets(
    packets: list[dict], *, elapsed_seconds: float, free_bytes: int
) -> tuple[dict[str, bool], dict[str, object]]:
    """Evaluate captured packet metrics; separated for quick synthetic tests."""
    elapsed = max(float(elapsed_seconds), 0.001)
    missing_ids, missing_fraction = _missing_id_fraction(packets)
    timestamp_gaps = _timestamp_gaps(packets)
    max_gap_us = max((gap for gap in timestamp_gaps if gap is not None), default=0)
    timestamps_monotonic = all(gap is not None and gap >= 0 for gap in timestamp_gaps)
    timestamp_span_us = sum(gap for gap in timestamp_gaps if gap is not None)
    if len(packets) > 1 and timestamps_monotonic and timestamp_span_us > 0:
        packet_rate = (len(packets) - 1) / (timestamp_span_us / 1_000_000)
        packet_rate_basis = "CSI local timestamps"
    else:
        packet_rate = len(packets) / elapsed
        packet_rate_basis = "capture wall time"
    tone_counts = [
        len(np.asarray(packet.get("lltf")))
        for packet in packets
        if packet.get("lltf") is not None
    ]
    all_have_64_tones = bool(packets) and len(tone_counts) == len(packets) and all(
        count == 64 for count in tone_counts
    )
    rssi_values = [int(packet["rssi"]) for packet in packets if packet.get("rssi") is not None]
    rssi_valid = bool(packets) and len(rssi_values) == len(packets) and all(
        -100 <= value <= 0 for value in rssi_values
    )

    checks = {
        "packet rate >= 80/s": packet_rate >= 80,
        "missing IDs < 5%": missing_fraction < 0.05,
        "no local timestamp gap > 100 ms": timestamps_monotonic and max_gap_us <= 100_000,
        "64 LLTF tones present": all_have_64_tones,
        "RSSI values in -100..0 dBm": rssi_valid,
        "free disk space >= 1 GiB": free_bytes >= _MIN_FREE_BYTES,
    }
    metrics: dict[str, object] = {
        "packets": len(packets),
        "elapsed_seconds": round(elapsed, 3),
        "packet_rate_per_second": round(packet_rate, 2),
        "packet_rate_basis": packet_rate_basis,
        "missing_ids": missing_ids,
        "missing_id_fraction": round(missing_fraction, 4),
        "max_timestamp_gap_ms": None if not timestamps_monotonic else round(max_gap_us / 1000, 3),
        "lltf_tone_counts": sorted(set(tone_counts)),
        "rssi_range_dbm": [min(rssi_values), max(rssi_values)] if rssi_values else None,
        "free_disk_gib": round(free_bytes / _MIN_FREE_BYTES, 2),
    }
    return checks, metrics


def capture(stream, seconds: float) -> tuple[list[dict], float]:
    """Read packets from a live or replay stream for up to ``seconds``."""
    packets: list[dict] = []
    started = time.monotonic()
    deadline = started + seconds
    stream.start()
    try:
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            try:
                packet = stream.get(timeout=min(0.25, remaining))
            except queue.Empty:
                # Queue timeouts are normal; only stop early when the source
                # producer has finished and there is nothing left to drain.
                if stream._queue.empty() and not stream.thread.is_alive():
                    break
                continue
            if is_supported_format(packet) and packet.get("lltf") is not None:
                packets.append(packet)
    finally:
        stream.stop()
    return packets, max(time.monotonic() - started, 0.001)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--port", help="ESP32 receiver serial port, e.g. COM5")
    source.add_argument("--replay", type=Path, help="Replay a saved CSI_DATA log")
    parser.add_argument("--baud", type=int, default=921600)
    parser.add_argument("--seconds", type=float, default=20.0, help="Capture duration (default: 20)")
    parser.add_argument("--path", type=Path, default=Path.cwd(), help="Filesystem to check for free space")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if not math.isfinite(args.seconds) or args.seconds <= 0:
        raise SystemExit("--seconds must be finite and positive")
    try:
        free_bytes = shutil.disk_usage(args.path).free
        stream = (
            CSIReplay(args.replay, queue_size=8192, realtime=True)
            if args.replay is not None
            else CSIReader(args.port, baud=args.baud, queue_size=8192)
        )
        packets, elapsed = capture(stream, args.seconds)
    except (OSError, ValueError, RuntimeError) as error:
        print(f"FAIL source: {error}")
        return 1

    checks, metrics = assess_packets(packets, elapsed_seconds=elapsed, free_bytes=free_bytes)
    for name, passed in checks.items():
        print(f"{'PASS' if passed else 'FAIL'} {name}")
    print("Metrics:")
    for name, value in metrics.items():
        print(f"  {name}: {value}")
    return 0 if all(checks.values()) else 1


if __name__ == "__main__":
    raise SystemExit(main())
