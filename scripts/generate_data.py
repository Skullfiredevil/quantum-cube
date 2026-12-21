#!/usr/bin/env python3
"""
quantum-cube — synthetic data generator.

Simulates ~18 months of quantum computing experiments (circuit runs across
real-world-style QPUs and simulators) with a physics-flavored noise model,
then writes three CSVs into data/:

  devices.csv       — the QPUs and simulators the lab has access to
  runs.csv          — one row per circuit execution job
  measurements.csv  — observed bitstring distributions (the collapse log)

Deterministic: same seed, same data. Standard library only — no numpy,
because the universe already has enough dependencies.

Physics sketch (deliberately simplified, but honest about it):
  ideal distribution  ->  readout bit-flips (per measured qubit, p = readout_error)
                      ->  depolarizing mix toward uniform (weight grows with
                          two-qubit error x transpiled depth)
                      ->  multinomial shot sampling
  fidelity           =  Hellinger fidelity between observed and ideal
  chsh_s             =  CHSH S-value for Bell runs, degraded by gate noise,
                       shot-noise jitter included (Tsirelson: 2.8284 -> don't
                       cross it, that would be a falsification of physics)

Also renders assets/fidelity_orbit.svg: every completed run as a star,
hardware vs simulator, plotted over time — the lab's night sky.
"""

import csv
import math
import os
import random
from datetime import date, datetime, timedelta

SEED = 20261221
rng = random.Random(SEED)

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.path.join(HERE, "data")
ASSET_DIR = os.path.join(HERE, "assets")

# --------------------------------------------------------------------------
# Devices — real-world-style backends, plausible-but-invented calibration
# --------------------------------------------------------------------------
DEVICES = [
    # device_id, provider, qubits, t1_us, t2_us, readout_error, two_qubit_error,
    # quantum_volume, online_date, is_simulator
    ("ibm_brisbane",    "IBM Quantum",   127, 230.0, 130.0, 0.0140, 0.0075, 128, "2023-08-01", False),
    ("ibm_sherbrooke",  "IBM Quantum",   127, 250.0, 150.0, 0.0115, 0.0052, 128, "2023-12-01", False),
    ("ibm_torino",      "IBM Quantum",   133, 210.0, 125.0, 0.0108, 0.0048, 256, "2024-06-01", False),
    ("ibm_quebec",      "IBM Quantum",   127, 240.0, 145.0, 0.0132, 0.0067, 128, "2024-02-01", False),
    ("ionq_harmony",    "IonQ",           11, 900000.0, 400000.0, 0.0041, 0.0058, 32,  "2022-04-01", False),
    ("ionq_aria",       "IonQ",           25, 1000000.0, 600000.0, 0.0033, 0.0041, 64,  "2023-05-01", False),
    ("quantinuum_h2",   "Quantinuum",     56, 6000000.0, 3000000.0, 0.0015, 0.0021, 512, "2024-06-01", False),
    ("quantinuum_h1_1", "Quantinuum",     20, 5000000.0, 2500000.0, 0.0018, 0.0025, 256, "2022-11-01", False),
    ("rigetti_ankaa_3", "Rigetti",        84, 22.0, 28.0, 0.0290, 0.0410, 16,  "2024-01-01", False),
    ("qiskit_aer",      "IBM Quantum",    40, None, None, 0.0, 0.0, None, "2025-07-01", True),
    ("braket_sv1",      "AWS Braket",     34, None, None, 0.0, 0.0, None, "2025-07-01", True),
    ("braket_tn1",      "AWS Braket",     50, None, None, 0.0, 0.0, None, "2025-07-01", True),
    ("cirq_simulator",  "Google Quantum", 30, None, None, 0.0, 0.0, None, "2025-07-01", True),
]

# Run volume weights (this lab trusts its own simulators first, IBM second)
DEVICE_WEIGHTS = {
    "ibm_brisbane": 9, "ibm_sherbrooke": 10, "ibm_torino": 11, "ibm_quebec": 8,
    "ionq_harmony": 4, "ionq_aria": 5, "quantinuum_h2": 6, "quantinuum_h1_1": 3,
    "rigetti_ankaa_3": 4,
    "qiskit_aer": 22, "braket_sv1": 12, "braket_tn1": 6, "cirq_simulator": 8,
}

# --------------------------------------------------------------------------
# Experiments — ideal distributions over measured bitstrings
# --------------------------------------------------------------------------
EXPERIMENTS = {
    # name: (measured_bits, ideal_probs, expected_bitstrings, logical_depth, two_qubit_gates)
    "bell_state": (
        2,
        {"00": 0.5, "11": 0.5},
        ["00", "11"],
        4, 1,
    ),
    "ghz_3": (
        3,
        {"000": 0.5, "111": 0.5},
        ["000", "111"],
        6, 2,
    ),
    "ghz_5": (
        5,
        {"00000": 0.5, "11111": 0.5},
        ["00000", "11111"],
        10, 4,
    ),
    "teleportation": (
        3,
        # Two classical Bell-measurement flags (random) + the teleported
        # qubit (always |0> after correction): the protocol works whenever
        # the last bit reads 0, whatever the flags say.
        {"000": 0.25, "010": 0.25, "100": 0.25, "110": 0.25},
        ["000", "010", "100", "110"],
        12, 4,
    ),
    "superdense_coding": (
        2,
        {"01": 1.0},
        ["01"],
        6, 2,
    ),
    "bernstein_vazirani": (
        3,
        {"101": 1.0},
        ["101"],
        8, 3,
    ),
    "grover_2bit": (
        2,
        {"11": 0.944, "01": 0.028, "10": 0.028},
        ["11"],
        9, 4,
    ),
    "qpe_theta_third": (
        3,
        {"011": 0.688, "010": 0.175, "100": 0.047, "001": 0.030,
         "000": 0.020, "101": 0.020, "110": 0.010, "111": 0.010},
        ["011"],
        14, 6,
    ),
}
EXPERIMENT_WEIGHTS = {
    "bell_state": 20, "ghz_3": 14, "ghz_5": 9, "teleportation": 12,
    "superdense_coding": 10, "bernstein_vazirani": 13, "grover_2bit": 12,
    "qpe_theta_third": 10,
}

ERROR_CODES = [
    "QPU_QUEUE_TIMEOUT", "CALIBRATION_DRIFT", "TRANSPILATION_ERROR",
    "BACKEND_OFFLINE", "PULSE_SHAPE_TIMEOUT",
]

START = date(2025, 7, 1)
END = date(2026, 12, 20)
DAYS = (END - START).days


def weighted(d):
    return rng.choices(list(d.keys()), weights=list(d.values()), k=1)[0]


def transpile(device, logical_depth, two_qubit_gates):
    """Rough transpilation model: simulators run the circuit as written,
    hardware pays a SWAP tax depending on connectivity (ions ~ none,
    heavy-hex superconducting ~ 2-3x, Rigetti even more)."""
    if device["is_simulator"]:
        return logical_depth, two_qubit_gates
    provider = device["provider"]
    if provider in ("IonQ", "Quantinuum"):
        factor = rng.uniform(1.1, 1.4)
    elif provider == "Rigetti":
        factor = rng.uniform(2.6, 3.8)
    else:  # IBM heavy-hex
        factor = rng.uniform(1.8, 3.0)
    depth = int(round(logical_depth * factor))
    t2q = int(round(two_qubit_gates * factor))
    return depth, t2q


def flip_bits(bitstring, p):
    """Apply per-qubit readout bit flips to one bitstring."""
    return "".join(
        b if rng.random() >= p else ("0" if b == "1" else "1")
        for b in bitstring
    )


def multinomial(n, probs):
    """Stdlib multinomial sampling: binomial splits down the line.
    The last bucket inherits whatever shots remain."""
    counts = []
    remaining_n = n
    mass = sum(probs)
    for i, p in enumerate(probs):
        if i == len(probs) - 1 or remaining_n == 0 or mass <= 0:
            counts.append(remaining_n)
            remaining_n = 0
        else:
            c = rng.binomialvariate(remaining_n, (p / mass) if mass > 0 else 0)
            counts.append(c)
            remaining_n -= c
            mass -= p
    return counts


def readout_convolve(ideal, bits, p):
    """Push the ideal distribution through the readout error channel.
    Bitstrings are read left-to-right everywhere; mask bit (bits-1-i)
    flips position i, and every flip pattern is enumerated exactly once."""
    out = {}
    for bitstring, prob in ideal.items():
        for mask in range(2 ** bits):
            observed = "".join(
                str(int(b) ^ ((mask >> (bits - 1 - i)) & 1))
                for i, b in enumerate(bitstring)
            )
            w = 1.0
            m = mask
            for _ in range(bits):
                w *= p if (m & 1) else (1 - p)
                m >>= 1
            out[observed] = out.get(observed, 0.0) + prob * w
    return out


def hellinger_fidelity(p, q):
    """F = (sum sqrt(p_i q_i))^2 over the union of keys."""
    bc = 0.0
    for k in set(p) | set(q):
        bc += math.sqrt(p.get(k, 0.0) * q.get(k, 0.0))
    return bc * bc


def generate():
    os.makedirs(DATA_DIR, exist_ok=True)
    os.makedirs(ASSET_DIR, exist_ok=True)

    devices = [
        dict(zip(
            ("device_id", "provider", "qubits", "t1_us", "t2_us",
             "readout_error", "two_qubit_error", "quantum_volume",
             "online_date", "is_simulator"),
            d,
        ))
        for d in DEVICES
    ]

    device_map = {d["device_id"]: d for d in devices}

    # ---------------- runs ----------------
    runs = []
    measurements = []
    n_runs = 2600
    run_id = 0

    for _ in range(n_runs):
        run_id += 1
        # Later months get more runs (the lab grows), plus a small monthly
        # calibration improvement (drift corrected over time).
        day_offset = int((DAYS + 1) * (rng.random() ** 0.82))
        ran_day = START + timedelta(days=day_offset)
        month_progress = day_offset / DAYS
        calibration_gain = 1.0 - 0.35 * month_progress  # errors shrink over time

        device_id = weighted(DEVICE_WEIGHTS)
        device = device_map[device_id]
        experiment = weighted(EXPERIMENT_WEIGHTS)
        bits, ideal, expected, logical_depth, t2q_logical = EXPERIMENTS[experiment]

        depth, t2q_count = transpile(device, logical_depth, t2q_logical)
        gate_count = depth * rng.randint(2, 5) + t2q_count

        shots = rng.choice([1024, 1024, 1024, 1024, 4096])
        mitigation = rng.random() < (0.25 + 0.45 * month_progress)
        ran_at = datetime(
            ran_day.year, ran_day.month, ran_day.day,
            rng.randint(0, 23), rng.randint(0, 59), rng.randint(0, 59),
        )

        # Job failures: queue timeouts, calibration drift, transpiler bugs
        failed = rng.random() < 0.025
        error_code = ""
        success_rate = ""
        fidelity = ""
        chsh_s = ""

        if not failed:
            p_ro = device["readout_error"] * calibration_gain
            if mitigation:
                p_ro *= 0.55  # readout mitigation: flip correction helps
            p_2q = device["two_qubit_error"] * calibration_gain
            if mitigation:
                p_2q *= 0.80  # zero-noise-extrapolation-ish gentle help

            observed = readout_convolve(ideal, bits, p_ro)

            # Depolarizing noise: uniform mix, weight grows with depth x 2Q error
            if not device["is_simulator"]:
                lam = min(0.45, depth * p_2q * 0.35 + rng.uniform(0, 0.01))
            else:
                lam = 1e-6  # simulators: essentially the ideal distribution
            uni = 1.0 / (2 ** bits)
            noisy = {
                k: (1 - lam) * v + lam * uni for k, v in observed.items()
            }

            # Multinomial shot sampling
            keys = list(noisy.keys())
            probs = [noisy[k] for k in keys]
            total_mass = sum(probs)
            counts = dict(zip(keys, multinomial(
                shots, [p / total_mass for p in probs])))

            n_success = sum(c for k, c in counts.items() if k in expected)
            success_rate = round(n_success / shots, 4)
            fidelity = round(hellinger_fidelity(
                {k: c / shots for k, c in counts.items()}, ideal), 4)

            # CHSH for Bell runs: degrade Tsirelson by gate noise, add shot jitter
            if experiment == "bell_state":
                s_ideal = 2.8284
                degradation = (1.0 - min(0.30, 6 * p_2q) - rng.uniform(0, 0.02))
                jitter = rng.gauss(0, 0.03) + rng.gauss(0, 0.6 / math.sqrt(shots))
                chsh_s = round(min(2.8284, s_ideal * degradation + jitter), 3)

            # Keep observed bitstrings with meaningful mass
            threshold = max(1, int(shots * 0.004))
            for bitstring, count in sorted(counts.items(), key=lambda kv: -kv[1]):
                if count >= threshold:
                    measurements.append((
                        f"run_{run_id:05d}", bitstring, count,
                        "true" if bitstring in expected else "false",
                    ))
        else:
            error_code = rng.choice(ERROR_CODES)

        runs.append((
            f"run_{run_id:05d}",
            ran_at.strftime("%Y-%m-%d %H:%M:%S"),
            device_id,
            experiment,
            bits,
            depth,
            gate_count,
            t2q_count,
            shots if not failed else "",
            "completed" if not failed else "failed",
            error_code,
            "true" if mitigation else "false",
            success_rate,
            fidelity,
            chsh_s,
        ))

    # ---------------- write CSVs ----------------
    with open(os.path.join(DATA_DIR, "devices.csv"), "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["device_id", "provider", "qubits", "t1_us", "t2_us",
                    "readout_error", "two_qubit_error", "quantum_volume",
                    "online_date", "is_simulator"])
        for d in devices:
            w.writerow([
                d["device_id"], d["provider"], d["qubits"],
                "" if d["t1_us"] is None else d["t1_us"],
                "" if d["t2_us"] is None else d["t2_us"],
                d["readout_error"], d["two_qubit_error"],
                "" if d["quantum_volume"] is None else d["quantum_volume"],
                d["online_date"], str(d["is_simulator"]).lower(),
            ])

    with open(os.path.join(DATA_DIR, "runs.csv"), "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["run_id", "ran_at", "device_id", "experiment", "measured_bits",
                    "depth", "gate_count", "two_qubit_gates", "shots", "status",
                    "error_code", "mitigation", "success_rate", "fidelity", "chsh_s"])
        w.writerows(runs)

    with open(os.path.join(DATA_DIR, "measurements.csv"), "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["run_id", "bitstring", "count", "is_expected"])
        w.writerows(measurements)

    render_orbit(runs, device_map)

    print(f"runs:          {len(runs)}")
    print(f"measurements:  {len(measurements)}")
    print(f"devices:       {len(devices)}")
    print("wrote data/devices.csv, data/runs.csv, data/measurements.csv")
    print("wrote assets/fidelity_orbit.svg")


# --------------------------------------------------------------------------
# fidelity_orbit.svg — every completed run as a star. Hardware vs simulators.
# --------------------------------------------------------------------------
def render_orbit(runs, device_map):
    width, height = 960, 420
    margin = 48
    plot_w = width - 2 * margin
    plot_h = height - 2 * margin
    x0 = START.toordinal()
    x1 = END.toordinal()

    completed = [r for r in runs if r[13] != ""]
    # x = time, y = fidelity (0.5..1.02 window)
    def px(r):
        rx = (datetime.strptime(r[1], "%Y-%m-%d %H:%M:%S").toordinal() - x0) / (x1 - x0)
        ry = (float(r[13]) - 0.5) / 0.52
        return (margin + rx * plot_w, margin + (1 - min(max(ry, 0), 1)) * plot_h)

    hw = [r for r in completed if not device_map[r[2]]["is_simulator"]]
    sim = [r for r in completed if device_map[r[2]]["is_simulator"]]

    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">']
    parts.append(
        f'<rect width="{width}" height="{height}" fill="#0b0d17"/>'
    )
    # faint Bloch-ish rings
    for i in range(1, 6):
        cy = margin + plot_h * i / 6
        parts.append(
            f'<line x1="{margin}" y1="{cy:.1f}" x2="{width - margin}" y2="{cy:.1f}" '
            f'stroke="#1e2235" stroke-width="1" stroke-dasharray="2 6"/>'
        )
    for r in hw:
        x, y = px(r)
        parts.append(
            f'<circle cx="{x:.1f}" cy="{y:.1f}" r="1.7" fill="#ff5d3a" fill-opacity="0.72"/>'
        )
    for r in sim:
        x, y = px(r)
        parts.append(
            f'<circle cx="{x:.1f}" cy="{y:.1f}" r="1.4" fill="#63e2c3" fill-opacity="0.6"/>'
        )
    parts.append(
        f'<text x="{margin}" y="{margin - 16}" fill="#9aa3b8" font-family="monospace" font-size="13">'
        f'fidelity orbit — every completed run, 2025-07 to 2026-12</text>'
    )
    parts.append(
        f'<text x="{margin}" y="{margin + 14}" fill="#ff5d3a" font-family="monospace" font-size="12">● QPU hardware</text>'
    )
    parts.append(
        f'<text x="{margin + 130}" y="{margin + 14}" fill="#63e2c3" font-family="monospace" font-size="12">● simulators</text>'
    )
    parts.append("</svg>")

    with open(os.path.join(ASSET_DIR, "fidelity_orbit.svg"), "w") as f:
        f.write("".join(parts))


if __name__ == "__main__":
    generate()
