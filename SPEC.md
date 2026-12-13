# Semaphore Protocol

## Status of This Memo

This document is written in the style of an RFC for readability. It is
**not an IETF document**, has not been reviewed or approved by the IETF,
defines no Internet standard, and requests no IANA action. It specifies a
simulation / research toy: flag signalling modelled as an
ultra-low-bandwidth protocol, benchmarked honestly against radio and wired
packet links. Nothing here is validated for field, safety, navigation, or
emergency use.

The key words MUST, MUST NOT, SHOULD, and MAY are used in their ordinary
engineering sense to distinguish the modelled baseline from optional
extensions. They do not claim RFC 2119 conformance for any real deployment.

## Abstract

Two arms, each held at one of eight positions in 45-degree steps, encode a
symbol per pose. Distinct unordered arm pairs give C(8,2) = 28 symbols:
A-Z, space, and one priority/control symbol. Relay towers read a message
symbol by symbol and repeat it down a chain. Fog, dense fog, and night
degrade each read; a corrupted read lands on a neighbouring arm position.
Repetition coding (each symbol sent R times per hop, majority vote at the
receiver) trades throughput for reliability. A priority flag lets urgent
messages preempt routine ones in tower queues, at a measured cost to
routine traffic. The protocol is compared, on identical seeded message
streams, against a packet radio link and a wired packet link. Radio and
packet links crush flags on throughput and latency wherever they work.
Flags only win in a narrow window: radio jammed, wire cut, and visibility
still holding.

## 1. Introduction

Semaphore is one of the oldest visual signalling systems: a human holds two
flags in defined positions and a distant observer reads letters from the
poses. Chappe-style optical telegraphs added the second idea modelled here:
a chain of relay towers, each reading the previous tower and repeating the
signal onward, so a message can travel farther than one line of sight.

This specification treats that system as a communications protocol and asks
the questions a protocol designer would ask. What is the alphabet? How are
messages framed? What does a relay do? How are errors corrected, and what
does correction cost? How does priority work, and who pays for it? What
breaks the channel? How can it be abused? And measured against modern
links, when — if ever — is it the right tool?

The answers are mostly unflattering, and this document states them plainly
rather than hiding them. That honesty is the point of the exercise.

### 1.1 Scope

In scope, as modelled by the reference simulation (`semaphore/core.py`):

- the 28-symbol arm-position alphabet;
- message framing and the priority/control symbol;
- store-and-forward relaying over a chain of towers;
- repetition coding with majority vote;
- priority queueing at each tower;
- a visibility model (clear / fog / dense fog / night) driving read errors;
- radio and wired-packet baselines on identical message streams;
- measurement rules for comparing all of the above.

Out of scope: real optics, human factors, cryptography, authentication,
routing beyond a single chain, and any claim about real-world performance.
Where this document describes wire-level detail the simulation abstracts
away (for example exact framing overhead), it says so.

## 2. Terminology

- **Position**: one of eight arm angles, numbered 0-7 (Section 3.1).
- **Symbol**: one pose of both arms: an unordered pair of distinct
  positions, carrying one character of the alphabet.
- **Tower / relay**: a station that reads symbols from the previous station
  and re-transmits them to the next. The originating and final stations are
  the endpoints of the chain.
- **Hop**: one tower-to-tower transmission of a message.
- **Tick**: the simulation's discrete time unit. Operator speed is expressed
  as ticks per symbol per hop. A tick is not a second; no real-time claim
  is made.
- **Repetition factor R**: how many times each symbol is sent per hop
  (R = 1, 3, or 5 in the model).
- **Urgent / routine**: the two priority classes. Urgent messages carry the
  priority flag; routine messages do not.
- **Visibility**: the channel condition governing read-error probability:
  clear, fog, dense fog, or night.
- **Policy**: a complete link strategy under test (`semaphore`,
  `semaphore_bare`, `radio`, `packet`).
- **Scenario**: a channel/traffic condition under test (Section 8).

## 3. The Arm-Position Alphabet

### 3.1 Positions

Each arm MUST be held at one of eight positions, spaced 45 degrees apart
around the operator. Positions are numbered 0-7. For definiteness in this
specification, position 0 is arm-down (resting, pointing at the ground) and
numbers increase clockwise as seen by the receiving observer. A deployment
MAY choose a different numbering origin, but sender and receiver MUST share
the same convention, because a mirrored convention silently turns every
symbol into a different one.

### 3.2 Symbols

A symbol is an unordered pair of **distinct** positions, one per arm. Order
does not matter: the pair {1, 4} is the same symbol whichever arm is at
position 1. A pair with both arms at the same position (a == b) is not a
symbol; decoders MUST reject it (Section 4.3 gives it a framing role
instead).

The number of unordered distinct pairs from eight positions is
C(8,2) = 28. The alphabet is therefore exactly 28 symbols:

- 26 letters, A-Z;
- 1 space symbol, the word separator;
- 1 priority/control symbol, written ⟨PRI⟩ in this document.

A conforming deployment MUST fix one bijection between the 28 pairs and the
28 alphabet entries and share it between all stations. Within this project
the reference simulation's table is authoritative: it is exposed as
`SYMBOLS`, with `encode_symbol(ch) -> (int, int)` and
`decode_pair(a, b) -> ch`, where `decode_pair` is order-insensitive and
rejects a == b. This document deliberately does not print a competing
letter-to-pair table; two tables would be an interoperability bug waiting
to happen.

Consequences of a 28-symbol alphabet, stated plainly:

- There are no digits, no punctuation, and no lowercase. Numbers must be
  spelled out or encoded by an application-layer convention this
  specification does not define.
- Each symbol carries at most log2(28) ≈ 4.8 bits before coding overhead,
  and repetition coding (Section 6) divides that by R.
- Characters outside the alphabet cannot be sent. The simulation maps
  unknown input characters to space (counting them where practical); a real
  operator would have to reword the message.

## 4. Symbol Framing

### 4.1 Message structure

A message is a sequence of symbols over the alphabet, framed as:

```
[⟨PRI⟩]  payload symbols ...  end marker
```

- The optional leading ⟨PRI⟩ is the priority flag (Section 7). Its presence
  marks the whole message urgent; its absence marks it routine.
- Payload symbols are letters and spaces. Uppercase only; see Section 3.2.
- The end marker is both arms lowered to rest (position 0 on both arms).
  Because a == b is never a valid symbol, the rest pose is unambiguous: it
  cannot be confused with payload. The rest pose also serves as the idle
  state between messages.

### 4.2 Symbol timing

Each symbol pose is held long enough for the receiving tower to read it;
that hold time is the ticks-per-symbol operator speed in the model. A brief
return toward rest between symbols MAY be used to separate repeated
identical symbols (otherwise "LL" and "L" look alike), at a throughput cost
the simulation folds into its per-symbol tick cost rather than modelling
separately.

### 4.3 Invalid poses

A read that produces a == b (other than the deliberate rest/end pose), or a
pair that decodes to no alphabet entry, is an invalid read. Invalid reads
MUST be counted as symbol errors. They MUST NOT be silently repaired,
guessed, or dropped from the statistics; Section 6.2 defines how they
interact with majority voting, and Section 11 defines how they are
reported.

## 5. Relay Procedure

Messages travel over a chain of N towers by store-and-forward relaying:

1. A message arrives at the originating tower and joins its queue, in its
   priority class (Section 7).
2. The tower transmits the message symbol by symbol to the next tower,
   applying repetition coding (Section 6) if the policy uses it. Each
   symbol takes a fixed number of ticks per hop (operator speed).
3. The receiving tower reads each symbol (possibly corrupted, Section 8),
   applies the majority rule, and enqueues the resulting message — errors
   and all — for the next hop.
4. Steps 2-3 repeat until the final tower receives the message. Only then
   is the message delivered.

Properties of this procedure, all of which the measurement rules expose
rather than hide:

- **Latency scales with hops.** Every hop re-sends every symbol, so latency
  grows with chain length, message length, ticks per symbol, and R.
- **Errors compound.** A symbol corrupted at hop 2 is faithfully relayed by
  hops 3..N. There is no end-to-end checksum or acknowledgement in the
  baseline protocol, so the destination cannot detect, let alone repair, a
  corrupted symbol. Repetition coding reduces the per-hop error rate; it
  does not eliminate compounding, which is why the `long_chain` scenario
  exists.
- **Queues form at every tower.** A tower transmits one message at a time.
  Under load, queueing delay — especially for routine traffic behind urgent
  traffic — can dominate transmission time.
- **No routing.** The chain is fixed. A tower that cannot see its neighbour
  (dense fog, obstruction) stalls the whole chain; there is no alternate
  path in the baseline.

## 6. Repetition Coding and the Majority Rule

### 6.1 Sending

With repetition factor R, the sending tower transmits each symbol R times
per hop before moving to the next symbol. The model uses R = 1 (no coding),
R = 3 (the `semaphore` policy), and R = 5 where a policy or experiment
calls for stronger coding. R SHOULD be odd so that a majority can exist.

### 6.2 Receiving

The receiving tower collects the R reads of a symbol and takes a majority
vote over the decoded symbols:

- If one symbol holds a strict majority of the R reads, it is accepted.
- If there is no majority (a tie, or reads scattered across symbols), or
  the reads are invalid poses (Section 4.3), the symbol is resolved
  honestly as an error and counted in the symbol error rate. Ties MUST NOT
  be broken by guessing, by preferring the previous symbol, or by any other
  silent fix.

### 6.3 Cost

Repetition buys reliability at proportional cost: throughput falls by
roughly a factor of R and per-hop latency rises by roughly a factor of R.
Whether the trade is worth it depends on visibility. In clear air the
uncoded error rate is already low and R = 3 mostly wastes time; in fog it
can be the difference between a readable message and noise; in dense fog
even R = 5 may not save the message (Section 12). The `semaphore_bare`
policy (R = 1, FIFO) exists as an ablation so this trade is measured, not
asserted.

## 7. Priority Flags

### 7.1 Marking

An urgent message is framed with the leading ⟨PRI⟩ symbol (Section 4.1) and
carries the urgent class at every tower. A routine message has no ⟨PRI⟩
and carries the routine class. The class is a property of the message, set
by the originator; relay towers MUST NOT upgrade or downgrade it in the
baseline protocol.

### 7.2 Queueing

At each tower, urgent messages preempt routine messages in the queue: when
the tower becomes free, it transmits the longest-waiting urgent message
before any routine message. Preemption is at message granularity — a
message already being transmitted is not interrupted mid-symbol, because a
half-sent message helps no one and the receiving tower cannot use it.

### 7.3 Starvation is measured, not hidden

Strict priority has a known victim: under a sustained urgent flood, routine
messages wait arbitrarily long. The baseline protocol has no aging or
fairness mechanism. Instead, the measurement rules (Section 11) require
routine and urgent latency to be reported separately
(`routine_mean_latency`, `urgent_mean_latency`), and the `priority_burst`
scenario exists specifically to make routine starvation visible. A result
that reports only overall mean latency for a priority system is hiding its
main cost and MUST NOT be presented as the headline number.

## 8. Visibility Model

### 8.1 Conditions

Each symbol read can be corrupted with a probability driven by visibility:

| Condition   | Meaning in the model                                  |
|-------------|-------------------------------------------------------|
| `clear`     | Best case. Low but non-zero read-error probability.   |
| `night`     | Degraded: poses are harder to distinguish in the dark.|
| `fog`       | Degraded: contrast and range fall, errors rise.       |
| `dense_fog` | Worst case. Errors can overwhelm repetition coding.   |

Clear is the best condition and dense fog the worst; night and fog lie
between. Exact error probabilities are simulation parameters owned by the
reference implementation, not constants of this specification; any quoted
result MUST name the scenario it was measured under (Section 11).

### 8.2 Error shape

A corrupted read lands on a **neighbouring arm position**: one arm is read
one 45-degree step away from its true position (an adjacent-angle error).
The resulting pair may decode to a different valid symbol — the dangerous
case, because nothing looks wrong — or to an invalid pair, which at least
announces itself as an error. This error shape is why majority voting
helps: independent adjacent-angle slips rarely agree with each other, so
the true symbol usually holds the majority when R >= 3 and visibility is
not hopeless.

### 8.3 What visibility does not affect

Fog does not affect the radio or wired baselines, and radio jamming does
not affect flags. That independence is the entire reason the comparison is
interesting: each link has a different way to die.

## 9. Policies and Scenarios

### 9.1 Policies

All policies run on identical seeded message streams (Section 11):

| Policy           | Description                                                        |
|------------------|--------------------------------------------------------------------|
| `semaphore`      | Relay chain, repetition R = 3, priority queue.                     |
| `semaphore_bare` | Relay chain, R = 1, FIFO. Ablation: no coding, no priority.        |
| `radio`          | Packet radio: high symbol rate, per-packet loss from interference/ jamming, retransmission with backoff. Unaffected by fog. |
| `packet`         | Wired packet link: highest rate, near-zero loss, fixed infrastructure cost — and it simply does not exist where the wire is cut, counted honestly as undelivered. |

### 9.2 Scenarios

| Scenario         | Condition under test                                             |
|------------------|------------------------------------------------------------------|
| `clear`          | Clear visibility, ordinary traffic.                              |
| `fog`            | Fog-degraded reads.                                              |
| `dense_fog`      | Dense fog; flags may be useless.                                 |
| `night`          | Night-degraded reads.                                            |
| `jamming`        | Radio heavily interfered; flags unaffected.                      |
| `wire_cut`       | Wired packet link down.                                          |
| `priority_burst` | Urgent flood among routine traffic; starvation measured.         |
| `long_chain`     | Many hops; per-hop errors compound.                              |

## 10. Mapping to Ultra-Low-Bandwidth Links

Semaphore is a useful mental model for modern ultra-low-bandwidth links,
provided the analogy is not pushed past its limits:

- **Flags are an optical beacon / LoRa-class signalling channel.** Like a
  blinking beacon or a long-range, low-rate radio, the channel carries a
  tiny alphabet very slowly, and its value is reach and simplicity, not
  throughput. A LoRa-class link still moves orders of magnitude more data
  than flags; the analogy is about the regime (few symbols, long range,
  hostile channel), not the numbers.
- **Fog is channel degradation.** Anything that raises the raw symbol error
  rate — attenuation, interference, a dirty lens, a fading path — plays
  fog's role, and repetition coding is the crudest possible forward error
  correction against it.
- **Towers are relays.** Store-and-forward repeaters extend range at the
  price of latency and compounding errors, exactly as in mesh and
  delay-tolerant networks. The long-chain error compounding of Section 5 is
  the same reason real relay networks add per-hop checksums.
- **The priority flag is a QoS class.** ⟨PRI⟩ is a one-bit differentiated
  services marking, with strict-priority queueing and the same starvation
  hazard real QoS systems mitigate with aging, weighted fair queueing, or
  admission control — none of which the baseline has.
- **The rest pose is an idle/framing signal**, like a line idle state or a
  preamble: a distinguishable non-data state that frames messages.

Where the analogy breaks: real low-bandwidth radios have checksums,
acknowledgements, addressing, and usually encryption. The baseline flag
protocol has none of these, and Section 12 counts that against it.

## 11. Measurement Rules

Comparisons under this specification MUST follow these rules; results that
break them are not comparable and MUST NOT be quoted alongside conforming
results.

1. **Identical streams.** For a given scenario and seed, every policy runs
   on the same generated message stream (same messages, arrival times, and
   priority classes). The stream is generated first, then each policy runs
   on it. No policy gets easier traffic.
2. **Determinism.** A run is deterministic per (policy, scenario, seed).
   Re-running with the same seed MUST reproduce the same metrics.
3. **Multiple seeds.** Benchmarks average over at least five seeds and
   report the seeds used. A single-seed result is an anecdote.
4. **All cells reported.** A benchmark covers all policies × all scenarios.
   Cherry-picking the one cell where flags win (Section 12) without the
   cells where they lose is misrepresentation.
5. **Undelivered counts.** Runs have a tick cap and MUST terminate.
   Messages still undelivered at the cap are counted as undelivered, never
   dropped from the denominator. The wired policy in `wire_cut` therefore
   scores honestly as undelivered, not as "not applicable".
6. **Errors counted, never repaired.** Invalid reads, majority ties, and
   wrong-symbol decodes all count toward the symbol error rate.
7. **Priority reported separately.** Urgent and routine latency are
   reported separately (Section 7.3), alongside overall latency.
8. **Simulation labelled.** Every reported number is a simulation result
   under stated parameters, not a field measurement.

### 11.1 Metrics

Each run returns a JSON-serialisable dictionary including:

| Metric                        | Meaning                                             |
|-------------------------------|-----------------------------------------------------|
| `messages_sent`               | Messages offered to the link.                       |
| `messages_delivered`          | Messages received at the final tower / endpoint.    |
| `message_success_rate`        | Delivered / sent.                                   |
| `symbols_sent`                | Symbols transmitted, including repeats.             |
| `throughput_symbols_per_tick` | Delivered symbols per tick.                         |
| `mean_latency_ticks`          | Mean end-to-end latency of delivered messages.      |
| `p95_latency_ticks`           | 95th-percentile latency of delivered messages.      |
| `symbol_error_rate`           | Fraction of symbols decoded wrong or invalid.       |
| `repeats_used`                | Repetition transmissions spent.                     |
| `routine_mean_latency`        | Mean latency of routine messages (starvation check).|
| `urgent_mean_latency`         | Mean latency of urgent messages.                    |
| `undelivered`                 | Messages not delivered by the tick cap.             |

## 12. Honest Limits

This section is normative in spirit: any presentation of this protocol that
omits these limits is misrepresenting it.

- **Radio and packet links crush flags wherever they work.** On throughput
  and latency there is no contest. A packet link delivers in ticks what a
  flag chain delivers in a large multiple of ticks, with lower error rates
  and acknowledgements. If a wire exists and is intact, use the wire. If
  radio is usable, use radio.
- **Fog can make flags useless.** In dense fog the read-error rate can
  exceed what repetition coding can repair, and the chain delivers garbled
  or undelivered messages. The correct operational answer in dense fog is
  to wait, move, or use a different channel — not to add more repeats
  indefinitely, since each repeat also costs latency while the fog lasts.
- **The winning window is narrow.** Flags win only when radio is jammed
  **and** the wire is cut **and** visibility holds. Remove any one of those
  three conditions and a modern link wins or flags fail outright. That
  window is real — it is why visual signalling survives as a backup — but
  it is narrow, and results MUST be presented that way.
- **Throughput is tiny.** A 28-symbol alphabet, human-speed poses, R-fold
  repetition, and per-hop re-transmission multiply together into a channel
  suited to short, high-value messages ("HOLD POSITION"), not bulk data.
- **Latency and starvation are structural.** Long chains and priority
  floods make some messages very late. p95 latency and routine latency
  exist in the metric set precisely so this cannot be averaged away.
- **No confidentiality, integrity, or authentication.** Anyone who can see
  the flags can read them; anyone with flags can send them (Section 13).
- **Simulation only.** Visibility probabilities, operator speeds, and
  jamming strengths are model parameters. The model shows the shape of the
  trade-offs; it does not predict any real hilltop's performance.

## 13. Abuse and Security Considerations

The baseline protocol has no security mechanisms. The following abuses are
therefore not edge cases but expected behaviour of an unauthenticated
visual channel; a deployment that cares MUST address them outside this
specification, and the simulation does not claim to.

- **Spoofed flags.** Anyone within sight of a tower can pose symbols. A
  tower cannot distinguish the legitimate previous tower's operator from an
  impostor with two flags. Forged messages enter the chain and are relayed
  faithfully.
- **False towers.** A rogue relay inserted into (or impersonating a link
  of) the chain can read every message, alter symbols, delay urgent traffic,
  or inject its own. Store-and-forward relaying trusts every hop completely.
- **Jamming by smoke or light.** Smoke, dust, bright backlight, or a
  flashing light near a tower degrades reads exactly as fog does — but on
  demand and aimed. Visual channels are trivially jammed by anyone who can
  affect the line of sight, and the jamming is hard to attribute.
- **Priority inflation.** Because ⟨PRI⟩ is self-asserted, every sender is
  incentivised to mark everything urgent. If all traffic is urgent, the
  priority queue degenerates to FIFO with extra framing, and genuinely
  urgent messages lose their advantage. The baseline has no admission
  control, quota, or penalty; `priority_burst` measures the queueing cost,
  not a defence.
- **Replay.** A recorded sequence of poses can be re-posed later. With no
  timestamps, sequence numbers, or nonces in the alphabet budget, the
  baseline cannot detect it.
- **Eavesdropping.** The signal is broadcast to anyone with line of sight
  and knowledge of the alphabet table. A secret letter-to-pair table is at
  best a weak substitution cipher and MUST NOT be treated as encryption.

Possible mitigations — shared codebooks with challenge-response poses,
physical verification of neighbouring towers, priority quotas enforced at
the origin, application-layer checksums spelled in letters — are extensions
outside the baseline and outside the simulation. Listing them here does not
claim they are implemented.

## 14. Extensions Not in the Baseline

The following are explicitly **not** part of the modelled baseline and MUST
NOT be assumed when reading results: per-hop or end-to-end checksums,
acknowledgements and retransmission requests, alternate routing around a
fogged tower, priority aging or fair queueing, digits/punctuation via
escape symbols, and any authentication. Each would change the measured
trade-offs, which is why they are excluded rather than silently included.

## 15. IANA Considerations

None. This is not an IETF document (see Status of This Memo).

## 16. References

- `CONTRACT.md` in this repository — the binding build contract for the
  simulation, including policies, scenarios, and the metrics API.
- `semaphore/core.py` — the reference simulation; its `SYMBOLS` table and
  visibility parameters are authoritative for this project.
- `bench/bench.py` — the benchmark harness implementing Section 11
  (all policies × all scenarios, at least five seeds, averaged).
