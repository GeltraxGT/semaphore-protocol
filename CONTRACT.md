# Semaphore Protocol — binding contract

Flag signalling as an ultra-low-bandwidth protocol: two-arm positions
encode symbols, relay towers repeat them down a chain, fog eats
visibility, repetition coding corrects errors, priority flags jump the
queue. Simulation only; labelled everywhere. Python stdlib only.
No credentials, no backdating. GeltraxGT only.

## Model (Slice A owns `semaphore/core.py`, `semaphore/__init__.py`, `tests/test_core.py`)
- Alphabet: two arms, each 8 positions (45-degree steps), arms distinct.
  Unordered position pairs give C(8,2)=28 symbols: A-Z, space, and a
  priority/control symbol. Provide `SYMBOLS`, `encode_symbol(ch) -> (int,int)`
  and `decode_pair(a,b) -> ch` (order-insensitive, rejects a==b).
- A message is a string over the alphabet (uppercase; unknown chars map
  to space, counted if practical). Messages arrive over time with a
  priority flag (urgent or routine).
- Relay chain of N towers (hops). Each hop takes ticks per symbol
  (operator speed) and each symbol read can be corrupted with
  probability driven by visibility: clear / fog / dense fog / night.
  A corrupted read lands on a neighbouring arm position (adjacent-angle
  error), which may decode to a different symbol or an invalid pair.
- Repetition coding: each symbol sent R times per hop (R=1,3,5),
  majority vote at the receiving tower; ties/invalid resolve honestly
  (counted as symbol errors, never silently fixed).
- Priority flags: urgent messages preempt routine ones in tower queues;
  routine starvation/delay must be measured, not hidden.
- Baselines on identical seeded message streams:
  - `semaphore`: chain + repetition R=3 + priority queue.
  - `semaphore_bare`: chain, R=1, FIFO (ablation: no coding, no priority).
  - `radio`: packet radio link, high symbol rate, per-packet loss from
    interference/jamming, retransmission with backoff; unaffected by fog.
  - `packet`: wired packet link, highest rate, near-zero loss, but a
    fixed infrastructure cost and it simply does not exist in scenarios
    where the wire is cut (counted as undelivered, honestly).
- Scenarios (`SCENARIOS`): `clear`, `fog`, `dense_fog`, `night`,
  `jamming` (radio heavily interfered, flags unaffected),
  `wire_cut` (packet link down), `priority_burst` (urgent flood among
  routine), `long_chain` (many hops, errors compound).
- API: `simulate(policy, scenario, seed=42, ticks=...) -> dict` with
  metrics: messages_sent, messages_delivered, message_success_rate,
  symbols_sent, throughput_symbols_per_tick, mean_latency_ticks,
  p95_latency_ticks, symbol_error_rate, repeats_used, routine_mean_latency,
  urgent_mean_latency, undelivered. JSON-serialisable floats/ints.
  `POLICIES` tuple. Deterministic per (policy, scenario, seed).
  Identical message stream across policies for a scenario+seed
  (generate stream first, then run). Must terminate: tick cap,
  undelivered counted.
- Honest expectations to test, not assume: radio/packet crush flags on
  throughput and latency wherever they work; fog/dense fog can make
  semaphore useless; repetition buys reliability at proportional
  throughput cost; flags only win when radio is jammed AND wire is cut
  AND visibility holds — a narrow window, stated plainly.

## Slice B: `SPEC.md`, `bench/bench.py`, `bin/semaphore`, `tests/test_cli.py`
RFC-style SPEC (explicitly not IETF): arm-position alphabet, symbol
framing, relay procedure, repetition/majority rule, priority flags,
visibility model, mapping to ultra-low-bandwidth links (flags=optical
beacon/LoRa-class signalling, fog=channel degradation, towers=relays,
priority flag=QoS class), abuse (spoofed flags, false towers, jamming
by smoke/light, priority inflation), measurement rules, honest limits.
Bench: all policies x scenarios, >=5 seeds, writes `bench/results.json`;
refuses (exit 2, no fabricated file) if core absent. Do NOT commit
results.json in slice B; integration generates it against merged core.
CLI `bin/semaphore demo|bench|sim [--policy P] [--scenario S]`,
exit codes 0/2/1. Executable bit set.

## Slice C: `web/` demo + root `index.html` redirect
Semaphore towers on hills relaying a message arm-position by arm-position,
fog slider visibly eating the chain, repetition toggle, priority flag
message jumping the queue, radio comparison readout; counters in words
(delivered, errors, latency), status not colour alone, loading state,
keyboard + reduced-motion, zero external resources, honestly labelled
in-browser simulation mirroring core rules.

## Integration
Real benchmark vs merged core, screenshots/GIF (headless Chromium,
unique port; ffmpeg), full README with honest losses, exec-bit fix if
API push drops it, fresh-clone tests, CI green on final main, Pages 200
by curl.
