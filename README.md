# Semaphore Protocol

Flag signalling as an ultra-low-bandwidth protocol: two-arm positions
encode symbols, relay towers repeat them down a chain, fog eats
visibility, repetition coding corrects errors, priority flags jump the
queue. Benchmarked honestly against radio and wired packet links.

**Live demo:** https://geltraxgt.github.io/semaphore-protocol/
**Spec:** [`SPEC.md`](SPEC.md) (RFC-style, explicitly not IETF)

![Demo — towers relaying HELLO WORLD](docs/screenshots/demo.png)
![Relay, priority pre-emption, fog closing in](docs/screenshots/relay.gif)
![Dense fog eating the chain](docs/screenshots/fog.png)

Simulation / research toy, labelled everywhere. Python stdlib only.

## Design

- **Alphabet:** two arms, 8 positions each (45° steps), arms distinct —
  C(8,2) = 28 symbols: A–Z, space, and `!` (priority/control, also the
  erasure marker). `encode_symbol` / `decode_pair` (order-insensitive,
  rejects a==b).
- **Relay chain:** 5 towers (15 in `long_chain`), store-and-forward,
  1 tick per symbol-copy, single server per tower. Each read can be
  corrupted with probability driven by visibility (clear 0.01, night
  0.08, fog 0.15, dense fog 0.35); a corrupted read shifts one arm by
  ±45°, decoding to a neighbour symbol or an invalid pair.
- **Repetition coding:** each symbol sent R times per hop, strict
  majority vote at the receiving tower. Ties/pluralities/invalid reads
  forward the `!` erasure marker and count as symbol errors — never
  silently fixed, and exact delivery cannot be faked by a lucky guess.
- **Priority flags:** urgent messages preempt routine ones at
  symbol-copy boundaries at every tower; routine keeps its queue place
  and resumes. Routine delay is measured, not hidden.
- **Baselines, identical seeded message streams:** `semaphore`
  (R=3 + priority), `semaphore_bare` (R=1, FIFO — ablation), `radio`
  (4 sym/tick, packet loss from interference/jamming, retransmission
  with backoff, fog-immune), `packet` (wired, 16 sym/tick, near-zero
  loss — and simply absent when the wire is cut).
- **Metrics:** `message_success_rate` is exact-delivery rate (delivered
  *as sent* / sent); `messages_delivered` counts arrivals right or
  wrong. Both are reported, so fog cannot hide behind deliveries.

## Benchmark (real run, `bench/results.json`, 5 seeds averaged)

Exact-message success / throughput (sym/tick) / mean latency (ticks):

| scenario | semaphore R=3 | bare R=1 | radio | packet |
|---|---|---|---|---|
| clear | 0.970 / 0.300 / 1336 | 0.473 / 0.902 / 325 | **1.000 / 2.343 / 8** | **1.000 / 2.392 / 2** |
| fog | 0.010 / 0.300 / 1336 | 0.000 / 0.902 / 325 | **1.000** | **1.000** |
| dense fog | 0.000 | 0.000 | **1.000** | **1.000** |
| night | 0.263 | 0.007 | **1.000** | **1.000** |
| jamming | 0.970 / 0.300 / 1336 | 0.473 | **1.000 / 0.671 / 225** | **1.000** |
| wire cut | 0.970 / 0.300 / 1336 | 0.473 | **1.000 / 2.343 / 8** | 0.000 (60/60 undelivered) |
| priority burst | 0.978 (urgent 1018 vs routine 2518) | 0.472 | **1.000 / 75** | **1.000 / 3** |
| long chain (15 hops) | 0.950 / 0.244 / 1933 | 0.143 | **1.000** | **1.000** |

### Honest reading

- **Flags lose almost everywhere, and it is not close.** Wherever radio
  or wire works, they deliver 100% of messages exactly, ~8× the
  throughput and two to three orders of magnitude less latency.
- **Fog kills the chain.** At fog error rates the R=3 chain still
  *delivers* 60/60 messages — but only 1% arrive exactly as sent; in
  dense fog, 0%. Repetition buys reliability in clear air (0.970 vs
  bare 0.473) at exactly 3× throughput cost, and cannot buy it back
  once visibility goes.
- **The narrow window is narrower than advertised.** Flags beat the
  wired link only when the wire is cut — but radio still crushes them
  there. Even under heavy jamming, radio retransmission delivers 100%
  at 225 ticks mean latency vs the chain's 1336. Flags only win when
  radio is jammed **and** the wire is cut **and** visibility holds —
  a combination none of the single-failure scenarios grants them.
- **Priority works, at a price.** In a priority burst, urgent latency
  is 1018 ticks vs routine 2518 — preemption is real, and routine
  starvation is the bill.
- What flags buy is not performance: zero infrastructure, zero power,
  zero spectrum, and a channel that fails visibly (you can *see* the
  fog) instead of silently.

## Run it

```sh
./bin/semaphore demo                 # compare all policies, clear scenario
./bin/semaphore sim --policy semaphore --scenario fog
./bin/semaphore bench                # 4 policies x 8 scenarios x 5 seeds
python3 -m unittest discover -s tests
```

Exit codes: 0 ok, 2 usage/refusal (including core absent — bench
refuses rather than fabricating results), 1 runtime error.

## Honest limits

Toy tick simulation with chosen constants; no real optics, operators,
weather or radios measured. Visibility probabilities, radio loss and
packet rates are invented, so absolute numbers mean little — the
*shape* (repetition cost, fog cliff, priority bill) is the result.
Spoofed flags, false towers and priority inflation are discussed in
the SPEC, not solved. The demo mirrors the core rules in-browser; the
Python benchmark is authoritative.

## Layout

- `semaphore/core.py` — simulation core
- `SPEC.md` — RFC-style specification
- `bench/bench.py` — benchmark harness (`bench/results.json` committed)
- `bin/semaphore` — CLI
- `web/` — zero-dependency demo
- `CONTRACT.md` — the binding build contract

MIT licence. Crazy slate 8, GeltraxGT.
