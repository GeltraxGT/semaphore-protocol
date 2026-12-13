"""Semaphore Protocol core simulation.

Flag signalling as an ultra-low-bandwidth protocol, simulated honestly:
two-arm positions encode symbols, relay towers repeat them down a chain,
visibility corrupts reads, repetition coding corrects some errors, and
priority flags jump tower queues.  Two packet baselines (radio, wired)
run on the identical seeded message stream for comparison.

This is a simulation only.  Python standard library only.

Model summary
-------------
Alphabet
    Each arm has 8 positions (45-degree steps, numbered 0..7) and the two
    arms must differ, giving C(8, 2) = 28 unordered position pairs.  They
    encode A-Z, space, and ``!`` -- the priority/control symbol, which the
    simulation also uses as the erasure marker a tower forwards when a
    majority vote fails (ties and invalid reads are counted as symbol
    errors, never silently fixed).

Semaphore chain
    A message is relayed store-and-forward through N towers (hops).  At
    each tower every symbol is transmitted R times (one tick per copy);
    the receiving tower majority-votes the R reads.  A corrupted read
    shifts one arm by one adjacent 45-degree step, which either decodes
    to a neighbouring symbol or collapses to an invalid pair (both arms
    equal).  Corruption probability per read depends only on visibility:
    clear 0.01, night 0.08, fog 0.15, dense fog 0.35.

    Towers are single servers processing one symbol-copy per tick.
    ``semaphore`` (R=3) queues urgent messages ahead of routine ones and
    preempts a routine message at the next symbol-copy boundary;
    ``semaphore_bare`` (R=1) is strict FIFO -- the ablation with no
    coding and no priority.  Routine delay under priority queueing is
    measured (``routine_mean_latency``), not hidden.

Radio / packet baselines
    ``radio`` sends one packet per message at 4 symbols/tick over a
    single FIFO channel, with per-packet loss (2% normally, 60% under
    jamming), retransmission with exponential backoff, and no fog
    sensitivity.  ``packet`` is a wired link at 16 symbols/tick with
    0.1% loss -- and in ``wire_cut`` it simply does not exist: nothing
    is transmitted and every message is counted undelivered.

Metrics (all JSON-serialisable)
    ``messages_delivered`` counts messages that reached the destination
    within the tick cap, right or wrong.  ``message_success_rate`` is
    stricter: the fraction of sent messages delivered *exactly* as sent
    (flags have no checksum or retransmission, so fog destroys exact
    delivery long before it stops delivery).  ``symbols_sent`` counts
    every symbol transmission including repeats, hops and
    retransmissions; ``repeats_used`` counts the transmissions beyond
    the first attempt at each symbol.  ``throughput_symbols_per_tick``
    is delivered message symbols per elapsed tick (unique symbols, so
    repetition shows up as the cost it is, not as throughput).
    ``symbol_error_rate`` is erroneous symbol votes per vote for the
    flag policies, and symbols in lost packets per symbol sent for the
    packet policies.  Latencies cover delivered messages only and are
    0.0 when nothing was delivered.

Determinism
    The message stream depends only on (scenario parameters, seed) and
    is generated before any policy runs, so every policy faces the
    identical stream for a given scenario+seed.  Channel randomness is
    seeded from the seed alone, pairing comparisons across policies and
    scenarios.  ``simulate`` is deterministic per (policy, scenario,
    seed) and always terminates at the tick cap, counting whatever is
    still in flight as undelivered.
"""

from __future__ import annotations

import math
import random
from collections import Counter, deque
from dataclasses import dataclass, field
from itertools import combinations

__all__ = [
    "SYMBOLS",
    "POLICIES",
    "SCENARIOS",
    "encode_symbol",
    "decode_pair",
    "normalize_message",
    "simulate",
]

# ---------------------------------------------------------------- alphabet

#: The 28 symbols: A-Z, space, and "!" (priority/control, also the
#: erasure marker forwarded when a majority vote fails).
SYMBOLS = "ABCDEFGHIJKLMNOPQRSTUVWXYZ !"

#: Unordered arm-position pairs in lexicographic order; index = symbol.
_PAIRS = tuple(combinations(range(8), 2))
_ENCODE = {ch: pair for ch, pair in zip(SYMBOLS, _PAIRS)}
_DECODE = {pair: ch for ch, pair in zip(SYMBOLS, _PAIRS)}

ERASURE = "!"


def encode_symbol(ch: str) -> tuple[int, int]:
    """Encode one symbol as an unordered pair of arm positions 0..7.

    Lowercase letters are accepted (messages are uppercase).  Anything
    outside :data:`SYMBOLS` raises ``ValueError``; message-level
    normalisation (unknown characters map to space) lives in
    :func:`normalize_message`.
    """
    if not isinstance(ch, str) or len(ch) != 1:
        raise ValueError(f"expected a single character, got {ch!r}")
    try:
        return _ENCODE[ch.upper()]
    except KeyError:
        raise ValueError(f"symbol not in alphabet: {ch!r}") from None


def decode_pair(a: int, b: int) -> str:
    """Decode an arm-position pair to its symbol, order-insensitively.

    Raises ``ValueError`` for equal arms (an invalid flag position --
    this is how adjacent-angle corruption can produce an unreadable
    symbol) and for positions outside 0..7.
    """
    if not (isinstance(a, int) and isinstance(b, int)):
        raise ValueError(f"arm positions must be ints, got {a!r}, {b!r}")
    if not (0 <= a <= 7 and 0 <= b <= 7):
        raise ValueError(f"arm positions must be in 0..7, got {a}, {b}")
    if a == b:
        raise ValueError(f"arms must differ, got both at {a}")
    return _DECODE[(a, b) if a < b else (b, a)]


def normalize_message(text: str) -> tuple[str, int]:
    """Uppercase ``text`` into the alphabet.

    Unknown characters map to space.  Returns ``(normalized, mapped)``
    where ``mapped`` counts how many characters were replaced, so the
    loss is counted rather than hidden.
    """
    out = []
    mapped = 0
    for ch in text.upper():
        if ch in _ENCODE:
            out.append(ch)
        else:
            out.append(" ")
            mapped += 1
    return "".join(out), mapped


# ------------------------------------------------------------------ config

POLICIES = ("semaphore", "semaphore_bare", "radio", "packet")

SCENARIOS = (
    "clear",
    "fog",
    "dense_fog",
    "night",
    "jamming",
    "wire_cut",
    "priority_burst",
    "long_chain",
)

#: Per-read corruption probability by visibility.
_VISIBILITY_ERROR = {
    "clear": 0.01,
    "night": 0.08,
    "fog": 0.15,
    "dense_fog": 0.35,
}


@dataclass(frozen=True)
class _Scenario:
    visibility: str = "clear"
    hops: int = 5
    messages: int = 60
    urgent_fraction: float = 0.15
    arrival_lo: int = 2
    arrival_hi: int = 10
    radio_loss: float = 0.02
    packet_down: bool = False


_SCENARIO_PARAMS = {
    "clear": _Scenario(),
    "fog": _Scenario(visibility="fog"),
    "dense_fog": _Scenario(visibility="dense_fog"),
    "night": _Scenario(visibility="night"),
    # Radio heavily interfered; flags unaffected (clear visibility).
    "jamming": _Scenario(radio_loss=0.60),
    # Wired link down; radio and flags unaffected.
    "wire_cut": _Scenario(packet_down=True),
    # Urgent flood among routine traffic, arriving densely.
    "priority_burst": _Scenario(
        messages=72, urgent_fraction=0.60, arrival_lo=1, arrival_hi=5
    ),
    # Many hops: per-hop errors and latency compound.
    "long_chain": _Scenario(hops=15),
}

_WORDS = (
    "HOLD", "ADVANCE", "SUPPLY", "WATER", "BRIDGE", "NORTH", "SOUTH",
    "EAST", "WEST", "CAMP", "RIVER", "SIGNAL", "TOWER", "HARBOR",
    "MARKET", "ROAD", "GATE", "WATCH", "PATROL", "CONVOY", "MEDIC",
    "FUEL", "MAP", "DAWN", "DUSK", "STORM", "CLEAR", "RETURN", "WAIT",
)


@dataclass(frozen=True)
class _Message:
    ident: int
    text: str
    urgent: bool
    arrival: int


def _generate_stream(scenario: _Scenario, seed: int) -> list[_Message]:
    """The seeded message stream, identical across policies.

    Seeded from the seed alone: scenarios with equal stream parameters
    (clear/fog/dense_fog/night/jamming/wire_cut/long_chain) therefore
    share the exact same messages, pairing the comparison.
    """
    rng = random.Random(f"semaphore-stream:{seed}")
    messages = []
    tick = 0
    for ident in range(scenario.messages):
        tick += rng.randint(scenario.arrival_lo, scenario.arrival_hi)
        words = [rng.choice(_WORDS) for _ in range(rng.randint(2, 3))]
        text, _ = normalize_message(" ".join(words))
        urgent = rng.random() < scenario.urgent_fraction
        messages.append(_Message(ident, text, urgent, tick))
    return messages


# ------------------------------------------------------------------ helpers


def _majority_vote(votes: list[str | None]) -> str:
    """Resolve R reads of one symbol.

    A symbol needs a strict majority of the R reads (invalid reads,
    ``None``, count against every symbol).  Ties and pluralities are
    not silently fixed: the tower forwards the erasure marker ``!``
    and the caller counts a symbol error.
    """
    counts = Counter(v for v in votes if v is not None)
    if counts:
        best, n = counts.most_common(1)[0]
        if n * 2 > len(votes):
            return best
    return ERASURE


def _corrupt_read(pair: tuple[int, int], p_error: float,
                  rng: random.Random) -> str | None:
    """One tower reading another's flags.

    With probability ``p_error`` one arm is misread by one adjacent
    45-degree step, decoding to a neighbouring symbol or collapsing to
    an invalid pair (``None``).  All three random draws happen on every
    read so paired scenarios consume identical randomness.
    """
    u = rng.random()
    arm = rng.randrange(2)
    step = rng.choice((-1, 1))
    if u >= p_error:
        return decode_pair(*pair)
    positions = list(pair)
    positions[arm] = (positions[arm] + step) % 8
    if positions[0] == positions[1]:
        return None
    return decode_pair(*positions)


def _percentile(values: list[int], q: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    index = max(0, math.ceil(q * len(ordered)) - 1)
    return float(ordered[index])


def _mean(values: list[int]) -> float:
    return sum(values) / len(values) if values else 0.0


@dataclass
class _Outcome:
    delivered: dict[int, tuple[int, str]] = field(default_factory=dict)
    symbols_sent: int = 0
    repeats_used: int = 0
    symbol_errors: int = 0
    symbol_votes: int = 0
    elapsed: int = 0


# ---------------------------------------------------------- semaphore chain


@dataclass
class _Stage:
    """One message being relayed by one tower (one hop)."""

    message: _Message
    hop: int
    symbols_in: list[str]
    ready_tick: int
    symbols_out: list[str] = field(default_factory=list)
    votes: list[str | None] = field(default_factory=list)
    symbol_index: int = 0
    copy_index: int = 0


def _run_semaphore(stream: list[_Message], scenario: _Scenario,
                   seed: int, ticks: int, repeats: int,
                   priority: bool) -> _Outcome:
    rng = random.Random(f"semaphore-channel:{seed}")
    p_error = _VISIBILITY_ERROR[scenario.visibility]
    outcome = _Outcome()
    # Per tower: [urgent queue, routine queue].  Stages are appended in
    # nondecreasing ready_tick order (arrivals at tower 0, previous-hop
    # completions elsewhere), so each queue is FIFO by ready_tick and
    # the stage being served is always its queue's head.  With priority
    # queueing an urgent head preempts a routine head at the next
    # symbol-copy boundary; the routine stage keeps its place and
    # resumes afterwards.  Bare FIFO puts everything in one queue.
    towers: list[list[deque]] = [
        [deque(), deque()] for _ in range(scenario.hops)]

    def enqueue(stage: _Stage) -> None:
        urgent = priority and stage.message.urgent
        towers[stage.hop][0 if urgent else 1].append(stage)

    pending = sorted(stream, key=lambda m: (m.arrival, m.ident))
    next_arrival = 0
    elapsed = ticks

    for tick in range(ticks):
        while next_arrival < len(pending) and \
                pending[next_arrival].arrival <= tick:
            msg = pending[next_arrival]
            enqueue(_Stage(msg, 0, list(msg.text), msg.arrival))
            next_arrival += 1

        for urgent_q, routine_q in towers:
            if urgent_q and urgent_q[0].ready_tick <= tick:
                queue = urgent_q
            elif routine_q and routine_q[0].ready_tick <= tick:
                queue = routine_q
            else:
                continue
            stage = queue[0]

            symbol = stage.symbols_in[stage.symbol_index]
            stage.votes.append(
                _corrupt_read(encode_symbol(symbol), p_error, rng))
            outcome.symbols_sent += 1
            if stage.copy_index > 0:
                outcome.repeats_used += 1
            stage.copy_index += 1

            if stage.copy_index < repeats:
                continue
            resolved = _majority_vote(stage.votes)
            outcome.symbol_votes += 1
            if resolved != symbol:
                outcome.symbol_errors += 1
            stage.symbols_out.append(resolved)
            stage.votes = []
            stage.copy_index = 0
            stage.symbol_index += 1

            if stage.symbol_index < len(stage.symbols_in):
                continue
            queue.popleft()
            done_tick = tick + 1
            if stage.hop + 1 >= scenario.hops:
                outcome.delivered[stage.message.ident] = (
                    done_tick, "".join(stage.symbols_out))
            else:
                enqueue(_Stage(
                    stage.message, stage.hop + 1, stage.symbols_out,
                    done_tick))

        if len(outcome.delivered) == len(stream):
            elapsed = max(t for t, _ in outcome.delivered.values())
            break
    else:
        elapsed = ticks

    outcome.elapsed = elapsed
    return outcome


# ------------------------------------------------------------- packet links


@dataclass
class _PacketJob:
    message: _Message
    ready_tick: int
    attempts: int = 0


def _run_packet_link(stream: list[_Message], seed: int, ticks: int,
                     symbols_per_tick: int, loss: float,
                     max_attempts: int, backoff_base: int) -> _Outcome:
    """Single FIFO channel, one packet per message, retransmit+backoff.

    A lost packet is detected (checksum) and never delivers corrupted
    text; its symbols count toward ``symbol_error_rate`` as erasures.
    Messages that exhaust ``max_attempts`` are undelivered, honestly.
    """
    rng = random.Random(f"semaphore-channel:{seed}")
    outcome = _Outcome()
    pending = sorted(stream, key=lambda m: (m.arrival, m.ident))
    next_arrival = 0
    queue: list[_PacketJob] = []
    in_flight: tuple[_PacketJob, int] | None = None  # (job, done tick)
    resolved = 0
    last_resolution = 0
    elapsed = ticks

    for tick in range(ticks):
        while next_arrival < len(pending) and \
                pending[next_arrival].arrival <= tick:
            msg = pending[next_arrival]
            queue.append(_PacketJob(msg, msg.arrival))
            next_arrival += 1

        if in_flight is not None and in_flight[1] <= tick:
            job, done_tick = in_flight
            in_flight = None
            length = len(job.message.text)
            if rng.random() < loss:
                outcome.symbol_errors += length
                if job.attempts >= max_attempts:
                    resolved += 1
                    last_resolution = done_tick
                else:
                    backoff = min(
                        backoff_base * 2 ** (job.attempts - 1), 128)
                    job.ready_tick = done_tick + backoff + \
                        rng.randint(0, backoff // 2)
                    queue.append(job)
            else:
                outcome.delivered[job.message.ident] = (
                    done_tick, job.message.text)
                resolved += 1
                last_resolution = done_tick

        if in_flight is None:
            ready = [j for j in queue if j.ready_tick <= tick]
            if ready:
                job = min(ready, key=lambda j: (j.ready_tick,
                                                j.message.ident))
                queue.remove(job)
                job.attempts += 1
                length = len(job.message.text)
                outcome.symbols_sent += length
                outcome.symbol_votes += length
                if job.attempts > 1:
                    outcome.repeats_used += length
                duration = math.ceil(length / symbols_per_tick) + 1
                in_flight = (job, tick + duration)

        if resolved == len(stream):
            elapsed = last_resolution
            break
    else:
        elapsed = ticks

    outcome.elapsed = elapsed
    return outcome


# --------------------------------------------------------------------- API


def simulate(policy: str, scenario: str, seed: int = 42,
             ticks: int = 10000) -> dict:
    """Run one policy against one scenario; return contract metrics.

    Deterministic per (policy, scenario, seed).  ``ticks`` is a hard
    cap: anything still in flight (or not yet arrived) at the cap is
    counted in ``undelivered``.  Raises ``ValueError`` for unknown
    policy/scenario or a non-positive tick cap.
    """
    if policy not in POLICIES:
        raise ValueError(f"unknown policy {policy!r}; expected {POLICIES}")
    if scenario not in SCENARIOS:
        raise ValueError(
            f"unknown scenario {scenario!r}; expected {SCENARIOS}")
    if not isinstance(ticks, int) or ticks <= 0:
        raise ValueError(f"ticks must be a positive int, got {ticks!r}")

    params = _SCENARIO_PARAMS[scenario]
    stream = _generate_stream(params, seed)

    if policy == "semaphore":
        outcome = _run_semaphore(stream, params, seed, ticks,
                                 repeats=3, priority=True)
    elif policy == "semaphore_bare":
        outcome = _run_semaphore(stream, params, seed, ticks,
                                 repeats=1, priority=False)
    elif policy == "radio":
        outcome = _run_packet_link(
            stream, seed, ticks, symbols_per_tick=4,
            loss=params.radio_loss, max_attempts=10, backoff_base=8)
    else:  # packet
        if params.packet_down:
            # The wire is cut: the link does not exist.  Nothing is
            # transmitted; everything is undelivered.
            outcome = _Outcome(elapsed=ticks)
        else:
            outcome = _run_packet_link(
                stream, seed, ticks, symbols_per_tick=16,
                loss=0.001, max_attempts=5, backoff_base=4)

    sent = len(stream)
    delivered = len(outcome.delivered)
    correct = sum(
        1 for msg in stream
        if msg.ident in outcome.delivered
        and outcome.delivered[msg.ident][1] == msg.text
    )
    latencies = [
        outcome.delivered[msg.ident][0] - msg.arrival
        for msg in stream if msg.ident in outcome.delivered
    ]
    routine_latencies = [
        outcome.delivered[msg.ident][0] - msg.arrival
        for msg in stream
        if msg.ident in outcome.delivered and not msg.urgent
    ]
    urgent_latencies = [
        outcome.delivered[msg.ident][0] - msg.arrival
        for msg in stream
        if msg.ident in outcome.delivered and msg.urgent
    ]
    delivered_symbols = sum(
        len(msg.text) for msg in stream
        if msg.ident in outcome.delivered
    )
    elapsed = max(outcome.elapsed, 1)

    return {
        "policy": policy,
        "scenario": scenario,
        "seed": seed,
        "ticks": ticks,
        "ticks_elapsed": outcome.elapsed,
        "hops": params.hops if policy.startswith("semaphore") else 1,
        "messages_sent": sent,
        "messages_delivered": delivered,
        "messages_correct": correct,
        "message_success_rate": correct / sent if sent else 0.0,
        "symbols_offered": sum(len(m.text) for m in stream),
        "urgent_messages": sum(1 for m in stream if m.urgent),
        "routine_messages": sum(1 for m in stream if not m.urgent),
        "symbols_sent": outcome.symbols_sent,
        "throughput_symbols_per_tick": delivered_symbols / elapsed,
        "mean_latency_ticks": _mean(latencies),
        "p95_latency_ticks": _percentile(latencies, 0.95),
        "symbol_error_rate": (
            outcome.symbol_errors / outcome.symbol_votes
            if outcome.symbol_votes else 0.0
        ),
        "repeats_used": outcome.repeats_used,
        "routine_mean_latency": _mean(routine_latencies),
        "urgent_mean_latency": _mean(urgent_latencies),
        "undelivered": sent - delivered,
    }
