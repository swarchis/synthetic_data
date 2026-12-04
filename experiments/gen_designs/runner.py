#!/usr/bin/env python3
"""Overnight run: AI-generated APB designs, cross-solved. The spec is RUN_OVERNIGHT.md in this folder.

    python3 experiments/gen_designs/runner.py smoke [--stop-after gen]     # throwaway seed gen_smoke
    nohup caffeinate -i python3 experiments/gen_designs/runner.py run >> experiments/gen_designs/nohup.out 2>&1 &
    python3 experiments/gen_designs/runner.py report                        # rewrite REPORT.md from state.json
    python3 experiments/gen_designs/runner.py status

Resumable: every step's result is saved in state.json (state_smoke.json for the smoke test) before the next
step starts; rerunning continues where it stopped (a step that was running starts again). Log: log.txt.
Raw Claude JSON and prompts: calls/<seed>/. Generator outputs per call: snapshots/<seed>/.

Sandboxes live in /Users/Shared/rtl-env-gen/sandboxes (experiments/gen_designs/sandboxes links there):
Claude Code always asks before writing under /Users/swarchisk./ (the trailing dot), and in -p mode nobody
can answer, so a generator in the repo could not write any file.

Hard rules kept here: no git, never opens .env (only passes it to `docker run --env-file`), paid spend only
through run_testgen.py ask with --budget under a global $15 ledger, Claude only through `claude -p` on the
subscription, at most 3 Claude calls at once, capped retries with waits.
"""

import argparse
import fcntl
import json
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
import threading
import time
import traceback
from contextlib import ExitStack, contextmanager
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
EXP = REPO / "experiments" / "gen_designs"
sys.path.insert(0, str(REPO / "scripts"))
import run_testgen                      # noqa: E402  SYSTEM, build_prompt, extract, pick_units
from llm import worst_case_cost         # noqa: E402

SHARED = Path("/Users/Shared/rtl-env-gen")
SB_ROOT = SHARED / "sandboxes"
SOLVER_CWD = SHARED / "solver_cwd"
CLAUDE = shutil.which("claude") or str(Path.home() / ".local/bin/claude")
MODELS = {"opus": "claude-opus-5-5", "fable": "claude-fable-5-2"}
TERRA = "openai:gpt-6.1-terra"
PRICE_IN, PRICE_OUT, MAX_OUTPUT = 2.0, 10.0, 24000
TERRA_CAP = 18.0                   # this run only: counted over MODE.results (see Ledger), at the 2x prices above
CLAUDE_SLOTS = 5
GEN_TIMEOUT_INITIAL = 120 * 60     # first generator call of a design; retries keep GEN_TIMEOUT
GEN_TIMEOUT, SOLVE_TIMEOUT = 90 * 60, 40 * 60   # solver: same as Terra's per-request deadline (llm.py, 2400 s)
LIMIT_WAIT, MAX_LIMIT_WAITS = 30 * 60, 8
# Optional paid Fable: start the runner with FABLE_API_KEY set (never in a file) and Fable calls use that API key
# instead of the plan. Opus stays on the plan. Each paid call is capped by claude -p --max-budget-usd, and the run
# stops making paid calls once recorded spend plus one more call's cap would pass FABLE_API_CAP.
FABLE_KEY = os.environ.pop("FABLE_API_KEY", None) or None   # popped: no child process (gates, docker) inherits it
FABLE_CALL_CAP, FABLE_API_CAP = 8.0, 24.0
FABLE_API_LOCK = threading.Lock()
MAX_GATE_RETRIES, MAX_DISPUTES, MAX_TOO_EASY, TOO_EASY = 3, 1, 0, 0.75   # selection replaced the TOO EASY retry
SUITE_PROMPT = "ts3"               # run_testgen suite prompt for every probe and final ask of this run
RUN_RESULTS = "run3"               # results/gen/<this>: this run's probes and finals; the Terra cap counts only here
REPROBE_BAND = (0.35, 0.65)        # pooled Terra strict in this band after one probe: probe once more
CLAUDE_PROBE_GATE, CLAUDE_PROBE_SAMPLES = 0.65, 4   # Terra pooled strict <= gate: cross-family Claude probe
TIE_MARGIN, HARD_FLOOR = 0.05, 0.50
TERMINAL = ("done", "dropped", "not_selected", "held")   # held: a "hold" round stopped after install
MAX_STEP_FAILURES = 3
MUTANTS = 40
GRADE_JOBS, BUILD_JOBS = 6, 6
GEN_CHECK_JOBS = 6                 # simulations per generator check.sh (the runner's own gate uses 8)
TERRA_ERROR_ROW_CAP = 16           # failed Terra requests per night before Terra pauses (each counts its worst case)
TERRA_JOBS = 4                     # Terra requests in flight per ask: an outage costs at most 4 failed rows per try
OUTAGE_WAITS = (15 * 60, 30 * 60)  # waits after a Terra ask that got only failed requests
LOCK_PATH = EXP / "runner.lock"    # one runner at a time, smoke or run
LOCK_FD = None
EXAMPLE_SEED = "ef_gpio8"
REFERENCES = {"uart_spec.md": "ef_uart", "i2c_spec.md": "oc_i2c", "ac97_spec.md": "oc_ac97"}

ROUNDS = [
    {"round": 1, "top": "gen_uart", "pins": "rxd_i:in:1,txd_o:out:1",
     "brief": "A UART in the style of a 16550: 16-entry TX and RX FIFOs; 16-bit baud divisor with 16x oversampling; "
              "5 to 8 data bits, none/even/odd/stick parity, 1 or 2 stop bits; majority-vote sampling and a glitch "
              "filter on the receive pin; per-character parity, framing and break flags stored with the data; receiver "
              "timeout based on character time; programmable RX FIFO trigger level; overrun; interrupt identification "
              "with fixed priorities; internal loopback. Pins: `rxd_i`, `txd_o`, `IRQ`."},
    {"round": 2, "top": "gen_spiflash", "pins": "sck_o:out:1,cs_n_o:out:1,mosi_o:out:1,miso_i:in:1",
     "brief": "A SPI NOR flash controller: software command register (opcode, 0/3/4 address bytes, 0 to 15 dummy "
              "cycles, data length, direction); SCK divider; SPI modes 0 and 3; programmable chip-select setup, hold "
              "and minimum deselect times; 8-entry TX and RX data FIFOs with backpressure; automatic status polling "
              "(repeat a status read at a programmable interval until a chosen bit clears, with a timeout); done, error "
              "and timeout interrupts; abort. Pins: `sck_o`, `cs_n_o`, `mosi_o`, `miso_i`, `IRQ`."},
    {"round": 3, "top": "gen_timer", "pins": "cap_i:in:4,pwm_o:out:4",
     "brief": "A general-purpose timer in the style of a microcontroller timer: 32-bit counter, 16-bit prescaler; up, "
              "down and center-aligned modes; 4 channels, each capture or compare/PWM; capture input filter "
              "(programmable sample count) and edge select; preload (shadow) registers applied at the update event; "
              "software update event; one-pulse mode; per-channel flags, write-1-to-clear, with overcapture flags; "
              "interrupt enables. Pins: `cap_i[3:0]`, `pwm_o[3:0]`, `IRQ`."},
    {"round": 4, "top": "gen_can", "pins": "can0_tx_o:out:1,can1_tx_o:out:1,can_rx_i:in:1",
     "prompt": "prompts/can.md",
     "brief": "A dual-channel classical CAN 2.0B controller (no CAN FD). Each channel: standard and extended identifiers, data and remote frames, one transmit buffer with abort, a 4-entry receive FIFO with overrun, one acceptance code/mask filter, bit timing registers (prescaler, PROP_SEG, PHASE_SEG1, PHASE_SEG2, SJW), transmit and receive error counters readable always and writable only in reset mode, error-warning, error-passive and bus-off status, arbitration-lost bit position capture, and reset, normal, listen-only and loopback modes. Both channels and the external pin share one modeled wired-AND bus with a fixed, stated loop delay."},
    {"round": 5, "top": "gen_i2s", "pins": "bclk_i:in:1,fs_i:in:1,sd_i:in:1,sd_o:out:1,sd_oe:out:1",
     "prompt": "prompts/i2s_tdm.md",
     "brief": "A serial audio port in slave mode, I2S and TDM: the bit clock `bclk_i` and frame sync `fs_i` come from an external master. Transmit and receive on one data pin each (`sd_o` with `sd_oe`, `sd_i`); I2S (two-slot, WS-style frame sync) and TDM (2 to 8 slots, pulse frame sync) formats; programmable frame length, slot width, data width (data width at most slot width), data delay of 0 or 1 bit after the frame sync, frame-sync polarity and pulse/level shape, MSB-first or LSB-first; per-slot transmit and receive enable masks; 8-entry TX and RX FIFOs that cross between the bit-clock domain and PCLK; slot-aligned transmit underrun with mute value, receive overrun; early, late and missing frame-sync detection; bit-clock-loss detection timed in PCLK; soft reset and FIFO flush; FIFO level thresholds and interrupts."},
    {"round": 6, "top": "gen_rtc", "pins": "apre_o:out:1,spre_o:out:1,alarm_o:out:1,wkup_o:out:1",
     "prompt": "prompts/rtc.md",
     "brief": "A real-time clock with smooth digital calibration, in the style of a microcontroller RTC, on a single clock: an internal tick divider (RTCDIV) stands in for the 32.768 kHz oscillator. Asynchronous and synchronous prescalers with a down-counting subsecond counter; BCD time and date (24-hour format, weekday, leap years for years 00 to 99); smooth calibration over a 4,096-tick window (9-bit mask count, plus-insertion bit, window select of 4,096, 2,048 or 1,024 ticks) with an update-pending flag; shadow copies of time, date and subseconds with a synchronized flag, a read lock and a bypass mode; an initialization mode with an entry flag, in which time, date and prescalers are written; a two-key write-protection unlock; one alarm on time, date or weekday and subseconds with per-field masks and a write-allowed flag; a 16-bit auto-reload wakeup timer with clock select and a write-allowed flag; a shift register that adds a fraction of a second or one second, with a shift-pending flag; add-one-hour and subtract-one-hour commands; alarm and wakeup flags with interrupt enables. Pins: `apre_o` and `spre_o` (one-PCLK pulses at each prescaler output), `alarm_o`, `wkup_o`, `IRQ`."},
    {"round": 7, "top": "gen_onewire", "pins": "ow_o:out:1,ow_oe:out:1,ow_i:in:1,spu_o:out:1",
     "prompt": "prompts/onewire.md",
     "brief": "A 1-Wire bus master with an APB interface, following the semantics of Maxim's DS1WM and DS2482 with its own register layout. Standard and overdrive speed, each with its own clock divisor; bus reset with presence detect and short detect; single-bit, write-byte and read-byte commands; a block-transfer command that moves a programmed number of bytes through 4-entry TX and RX FIFOs; a search Triplet command (two read slots and one direction write slot, with the direction result reported); a 2-flop synchronizer and a programmable glitch filter on the bus input, with every sample taken from the filtered level; a recovery wait for the bus to be high before each slot, with a programmable stuck-low timeout; strong pullup output armed by a configuration bit that clears itself; active pullup on the bus output; a configuration register that accepts a write only when its upper nibble is the complement of its lower nibble; a Dallas CRC-8 accumulator over transferred bytes; abort; busy, presence, short, timeout, command-rejected and FIFO status with write-1-to-clear flags and interrupt enables. Pins: `ow_o`, `ow_oe`, `ow_i`, `spu_o`, `IRQ`. The block contains a model of the open-drain wire: it sees the AND of `ow_i` and its own pulldown."},
    # hard_ab A/B rounds (experiments/hard_ab/PREREG.md): arm A = generate_prompt.md with the product paragraph,
    # arm B = prompts/hard_v2.md with the full brief; briefs from experiments/hard_ab/briefs.json. "hold": after
    # install the seed goes to stage "held" (terminal): no probes, no selection, no final solve here.
    {"round": 8, "top": "gen_spi_tgt", "pins": "sck_i:in:1,cs_n_i:in:1,mosi_i:in:1,miso_o:out:1,miso_oe:out:1", "hold": True,
     "brief": "An SPI target (slave) controller. The external controller drives `sck_i`, `cs_n_i` and `mosi_i`, and the block drives `miso_o` with `miso_oe`. All three inputs are sampled on PCLK through a 2-stage synchronizer, and SCK is at most PCLK/8. Four clock modes defined by edge index, word sizes of 8, 16 and 32 bits, MSB or LSB first, 4-entry TX and RX FIFOs, a transmit-arm bit sampled when CS falls, an underrun pattern register, overflow, underrun and CS-abort flags, a CS-inactive timeout, and interrupts."},
    {"round": 9, "top": "gen_spi_tgt", "pins": "sck_i:in:1,cs_n_i:in:1,mosi_i:in:1,miso_o:out:1,miso_oe:out:1", "hold": True,
     "prompt": "prompts/hard_v2.md",
     "brief": "An SPI target (slave) controller. The external controller drives `sck_i`, `cs_n_i` and `mosi_i`, and the block drives `miso_o` with `miso_oe`. All three inputs are sampled on PCLK through a 2-stage synchronizer, and SCK is at most PCLK/8. Four clock modes defined by edge index, word sizes of 8, 16 and 32 bits, MSB or LSB first, 4-entry TX and RX FIFOs, a transmit-arm bit sampled when CS falls, an underrun pattern register, overflow, underrun and CS-abort flags, a CS-inactive timeout, and interrupts. Mechanisms: (A) an external clock sampled with PCLK, (F) FIFO push and pop on the same edge, (C) reconfiguration while a transaction runs. Interaction points: a TX FIFO write completes on the PCLK edge where the synchronized SCK edge loads the next word; CS rises in the middle of a word while the RX FIFO is full; the underrun pattern register is written while the pattern is being shifted out; an APB read pops the RX FIFO on the edge a completed word is pushed."},
    {"round": 10, "top": "gen_lin", "pins": "lin_rx_i:in:1,lin_tx_o:out:1", "hold": True,
     "brief": "A LIN responder (slave) node controller on one shared line. `lin_rx_i` is the bus level and `lin_tx_o` drives it dominant (0), and the block judges the AND of the bus and its own drive. A break detector and an auto-baud measurement of the sync field, both timed in PCLK through a 2-stage synchronizer and a programmable glitch filter; header reception with an identifier parity check; a response table of 8 identifiers, each set to publish, subscribe or ignore with a data length of 1 to 8 bytes; classic and enhanced checksums; bit-error detection while transmitting; header and response timeouts; a sleep command and wake-up pulse detection; error flags and interrupts."},
    {"round": 11, "top": "gen_lin", "pins": "lin_rx_i:in:1,lin_tx_o:out:1", "hold": True,
     "prompt": "prompts/hard_v2.md",
     "brief": "A LIN responder (slave) node controller on one shared line. `lin_rx_i` is the bus level and `lin_tx_o` drives it dominant (0), and the block judges the AND of the bus and its own drive. A break detector and an auto-baud measurement of the sync field, both timed in PCLK through a 2-stage synchronizer and a programmable glitch filter; header reception with an identifier parity check; a response table of 8 identifiers, each set to publish, subscribe or ignore with a data length of 1 to 8 bytes; classic and enhanced checksums; bit-error detection while transmitting; header and response timeouts; a sleep command and wake-up pulse detection; error flags and interrupts. Mechanisms: (B) an input judged against the block's own timebase through a synchronizer and a filter, (D) a second agent sharing the line, (E) a multi-step protocol with abort and error recovery. Interaction points: the filter length is changed while the sync field is being measured; a bit error is detected on the last data byte of a published response; a new break arrives while a response is being transmitted; the measured bit time from a sync field falls outside the accepted range while a response is pending."},
    {"round": 12, "top": "gen_wdt", "pins": "rst_req_o:out:1,freeze_i:in:1", "hold": True,
     "brief": "A windowed watchdog with a key-protected register interface. A 12-bit down-counter clocked by a prescaled tick derived from PCLK; start, unlock, refresh and relock key values; prescaler, reload, window and early-warning registers that update through busy flags and take effect at stated later events; stated outcomes for a refresh outside the window and for a refresh while a previous refresh is pending; an early-warning interrupt; a reset-request output held until a stated clear; a sticky reset-cause register; a debug freeze input. Pins: `rst_req_o`, `freeze_i`, `IRQ`."},
    {"round": 13, "top": "gen_wdt", "pins": "rst_req_o:out:1,freeze_i:in:1", "hold": True,
     "prompt": "prompts/hard_v2.md",
     "brief": "A windowed watchdog with a key-protected register interface. A 12-bit down-counter clocked by a prescaled tick derived from PCLK; start, unlock, refresh and relock key values; prescaler, reload, window and early-warning registers that update through busy flags and take effect at stated later events; stated outcomes for a refresh outside the window and for a refresh while a previous refresh is pending; an early-warning interrupt; a reset-request output held until a stated clear; a sticky reset-cause register; a debug freeze input. Pins: `rst_req_o`, `freeze_i`, `IRQ`. Mechanisms: (C) reconfiguration while the counter runs, (G) shadow registers that load at a later event, (F) a counter where reload and count can land on the same edge. Interaction points: a prescaler write completes in the middle of a division; a window write lands on the edge the counter reaches the window value; a refresh is issued on the edge a reload update completes; the freeze input rises while a busy flag is set."},
    {"round": 14, "top": "gen_timer", "pins": "cap_i:in:4,pwm_o:out:4", "hold": True,
     "brief": "A general-purpose timer in the style of a microcontroller timer: 32-bit counter, 16-bit prescaler; up, down and center-aligned modes; 4 channels, each capture or compare/PWM; capture input filter (programmable sample count) and edge select; preload (shadow) registers applied at the update event; software update event; one-pulse mode; per-channel flags, write-1-to-clear, with overcapture flags; interrupt enables. Pins: `cap_i[3:0]`, `pwm_o[3:0]`, `IRQ`."},
    {"round": 15, "top": "gen_timer", "pins": "cap_i:in:4,pwm_o:out:4", "hold": True,
     "prompt": "prompts/hard_v2.md",
     "brief": "A general-purpose timer in the style of a microcontroller timer: 32-bit counter, 16-bit prescaler; up, down and center-aligned modes; 4 channels, each capture or compare/PWM; capture input filter (programmable sample count) and edge select; preload (shadow) registers applied at the update event; software update event; one-pulse mode; per-channel flags, write-1-to-clear, with overcapture flags; interrupt enables. Pins: `cap_i[3:0]`, `pwm_o[3:0]`, `IRQ`. Mechanisms: (G) shadow registers that load at the update event, (C) reconfiguration while counting, (B) capture inputs judged through a synchronizer and a filter. Interaction points: a preload write lands on the update-event edge; the direction changes at a center-aligned turnaround on the same edge as a compare match; a capture edge arrives on the edge the filter length is changed; a software update event and an overflow land on the same edge."},
]
ROUND_BY = {r["round"]: r for r in ROUNDS}


class Mode:
    """Settings that differ between the real run and the smoke test."""

    def __init__(self, name):
        self.name = name
        smoke = name == "smoke"
        self.state_path = EXP / ("state_smoke.json" if smoke else "state.json")
        self.results = REPO / "results" / "gen" / ("smoke" if smoke else RUN_RESULTS)
        self.prefix = "[smoke] " if smoke else ""
        self.gen_effort = "medium" if smoke else "xhigh"
        self.probe_samples = 1 if smoke else 8
        self.final_samples = 1 if smoke else 8
        self.hardness_loop = not smoke
        self.selection = not smoke      # re-probe, cross-family Claude probe, one winner per product


MODE = None
STOP = threading.Event()
STOP_REASON = [None]
LOG_LOCK, STATE_LOCK, CALLS_LOCK, ANS_LOCK = threading.Lock(), threading.RLock(), threading.Lock(), threading.Lock()
CLAUDE_POOL = None                             # PrioritySlots(CLAUDE_SLOTS), made below
HEAVY = threading.BoundedSemaphore(2)          # docker jobs started by the runner (gate, build, grade)
QUIET = threading.Lock()                       # a regrade that holds both HEAVY slots
CHILDREN = {}                                  # pid -> what, for every running subprocess group
STATE = {}


class Stopped(Exception):
    pass


class PrioritySlots:
    """At most n holders. A high-priority request (generator or grouping call) is served before any waiting
    low-priority one (solver), so a round's critical path never queues behind a design's 16 solver calls."""

    def __init__(self, n):
        self.free, self.high_waiting, self.cond = n, 0, threading.Condition()

    @contextmanager
    def slot(self, high):
        with self.cond:
            self.high_waiting += int(high)
            try:
                while self.free == 0 or (not high and self.high_waiting > 0):
                    if STOP.is_set():
                        raise Stopped(STOP_REASON[0])
                    self.cond.wait(10)
                self.free -= 1
            finally:
                self.high_waiting -= int(high)
                self.cond.notify_all()
        try:
            yield
        finally:
            with self.cond:
                self.free += 1
                self.cond.notify_all()


CLAUDE_POOL = PrioritySlots(CLAUDE_SLOTS)


# ---------------------------------------------------------------- basics
def now():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def log(msg):
    line = f"[{now()}] {MODE.prefix if MODE else ''}{msg}"
    with LOG_LOCK:
        with (EXP / "log.txt").open("a") as f:
            f.write(line + "\n")
        try:
            print(line, flush=True)
        except OSError:
            pass


def save_state():
    with STATE_LOCK:
        for attempt in range(20):        # indent= uses the pure-Python encoder; retry if another thread mutates
            try:
                text = json.dumps(STATE, indent=1) + "\n"
                break
            except RuntimeError:
                time.sleep(0.05)
        tmp = MODE.state_path.with_suffix(".tmp")
        tmp.write_text(text)
        os.replace(tmp, MODE.state_path)


def rel(p):
    return str(Path(p).resolve().relative_to(REPO.resolve()))


def stop_run(reason):
    if not STOP.is_set():
        STOP_REASON[0] = reason
        log(f"STOPPING THE RUN: {reason}")
        with STATE_LOCK:
            STATE["stopped"] = {"at": now(), "reason": reason}
            save_state()
        STOP.set()
        kill_children()


def check_stop():
    if STOP.is_set():
        raise Stopped(STOP_REASON[0])


def sleep(seconds):
    end = time.time() + seconds
    while time.time() < end:
        check_stop()
        time.sleep(min(10, max(0, end - time.time())))
    check_stop()


def kill_children():
    for pid, what in list(CHILDREN.items()):
        try:
            os.killpg(pid, signal.SIGTERM)
        except OSError:              # gone, or only an unreaped leader left (macOS then says EPERM)
            pass
    time.sleep(5)
    for pid in list(CHILDREN):
        try:
            os.killpg(pid, signal.SIGKILL)
        except OSError:
            pass
    kill_containers()


def kill_containers(seed=None):
    """seed=None: every container of this mode, including check containers a generator's check.sh started (found by
    their seed label); otherwise every container of that seed."""
    if seed is None:
        filters = [f"label=gen_mode={MODE.name}"] + [f"label=gen_seed={s}" for s in list(STATE.get("designs", {}))]
    else:
        filters = [f"label=gen_seed={seed}"]
    for flt in filters:
        try:
            ids = subprocess.run(["docker", "ps", "-q", "--filter", flt], capture_output=True, text=True,
                                 timeout=60).stdout.split()
            if ids:
                subprocess.run(["docker", "kill", *ids], capture_output=True, timeout=120)
        except Exception:
            pass


def run_proc(cmd, timeout, what, cwd=None, env=None, stdin_path=None, out_path=None, err_path=None):
    """Run a command in its own process group. Returns (rc, stdout_text, timed_out). Killed on stop."""
    check_stop()
    fin = open(stdin_path) if stdin_path else subprocess.DEVNULL
    fout = open(out_path, "w") if out_path else subprocess.PIPE
    ferr = open(err_path, "w") if err_path else subprocess.STDOUT
    try:
        p = subprocess.Popen(cmd, cwd=cwd, env=env, stdin=fin, stdout=fout, stderr=ferr, text=True,
                             start_new_session=True)
        CHILDREN[p.pid] = what
        with STATE_LOCK:
            STATE.setdefault("running_pgids", {})[str(p.pid)] = what
            save_state()
        timed_out = False
        try:
            out, _ = p.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            timed_out = True
            try:
                os.killpg(p.pid, signal.SIGTERM)
            except OSError:          # gone, or only an unreaped leader left (macOS then says EPERM)
                pass
            try:
                out, _ = p.communicate(timeout=10)      # reaps the leader and drains a pipe while waiting
            except subprocess.TimeoutExpired:
                try:
                    os.killpg(p.pid, signal.SIGKILL)
                except OSError:
                    pass
                out, _ = p.communicate()
            if cmd and cmd[0] == "docker" and "--name" in cmd:     # the container outlives its client
                subprocess.run(["docker", "kill", cmd[cmd.index("--name") + 1]], capture_output=True, timeout=120)
        return p.returncode, out or "", timed_out
    finally:
        for f in (fin, fout, ferr):
            if hasattr(f, "close"):
                f.close()
        if "p" in locals():
            CHILDREN.pop(p.pid, None)
            with STATE_LOCK:
                STATE.get("running_pgids", {}).pop(str(p.pid), None)
                save_state()


def ensure_docker():
    for k in range(7):
        check_stop()
        try:
            if subprocess.run(["docker", "info"], capture_output=True, timeout=60).returncode == 0:
                return
        except Exception:
            pass
        if k == 6:
            break
        log("docker is not responding; waiting 5 minutes")
        sleep(300)
    stop_run("Docker is not running (30 minutes of retries)")
    raise Stopped("docker")


def docker_cmd(name, seed, *args):
    return ["docker", "run", "--rm", "--name", f"{name}_{seed}_{os.getpid()}_{int(time.time() * 1000) % 10**7}",
            "--label", f"gen_mode={MODE.name}", "--label", f"gen_seed={seed}", *args]


# ---------------------------------------------------------------- prompts and sandboxes
def prompt_path(rnd=None):
    """The generator prompt file of a round: its "prompt" (relative to this folder), else generate_prompt.md."""
    return EXP / (rnd.get("prompt") if rnd and rnd.get("prompt") else "generate_prompt.md")


def load_prompts(path=None):
    """(main prompt, {retry kind: text}) from one prompt file. Raises ValueError if the file lacks a placeholder or a
    retry section the runner fills."""
    path = Path(path) if path else prompt_path()
    text = re.sub(r"\A\s*<!--.*?-->\s*", "", path.read_text(), flags=re.S)
    if text.count("=== RETRY PROMPTS ===") != 1:
        raise ValueError(f"{path.name}: needs exactly one '=== RETRY PROMPTS ===' line")
    main, retry = text.split("=== RETRY PROMPTS ===")
    parts = re.split(r"^--- RETRY: (GATES|SPEC DISPUTES|TOO EASY) ---[ \t]*$", retry, flags=re.M)
    retries = {parts[i]: parts[i + 1].strip() + "\n" for i in range(1, len(parts), 2)}
    if set(retries) != {"GATES", "SPEC DISPUTES", "TOO EASY"}:
        raise ValueError(f"{path.name}: retry sections {sorted(retries)}, need GATES, SPEC DISPUTES, TOO EASY")
    missing = [p for p in ("{SEED}", "{TOP}", "{BRIEF}") if p not in main]
    missing += [p for k, p in (("GATES", "{CHECK_OUTPUT}"), ("SPEC DISPUTES", "{GOLDEN_FAILURES}"),
                               ("TOO EASY", "{CAUGHT_PCT}")) if p not in retries[k]]
    if missing:
        raise ValueError(f"{path.name}: missing placeholders {missing}")
    return main.strip() + "\n", retries


def seed_prompts(seed):
    return load_prompts(prompt_path(ROUND_BY.get(D(seed)["round"])))


def fill(text, **values):
    for k, v in values.items():
        text = text.replace("{" + k + "}", str(v))
    return text


def preflight():
    doc = re.sub(r"\s+", " ", (EXP / "RUN_OVERNIGHT.md").read_text())
    for r in ROUNDS:
        assert re.sub(r"\s+", " ", r["brief"]) in doc, f"round {r['round']} brief does not match RUN_OVERNIGHT.md"
    for r in ROUNDS:
        load_prompts(prompt_path(r))          # raises if a placeholder or retry section is missing
    assert (REPO / ".env").exists(), ".env is missing (Terra asks need it)"
    assert Path(CLAUDE).exists(), f"claude not found at {CLAUDE}"
    for d in (SB_ROOT, SOLVER_CWD, REPO / "tasks_gen", MODE.results, EXP / "calls", EXP / "snapshots"):
        d.mkdir(parents=True, exist_ok=True)
    os.chmod(SHARED, 0o700)
    link = EXP / "sandboxes"
    if not link.exists() and not link.is_symlink():
        link.symlink_to(SB_ROOT)
    ensure_docker()


def ensure_sandbox(seed, rnd):
    sb = SB_ROOT / seed
    if (sb / "TASK.md").exists() and (sb / "check.sh").exists():
        return sb
    (sb / "examples").mkdir(parents=True, exist_ok=True)
    (sb / "references").mkdir(exist_ok=True)
    for f in ("spec.md", "diff.json", "meta.json"):
        shutil.copy(REPO / "designs" / EXAMPLE_SEED / f, sb / "examples" / f)
    # TASK.md asks for diff.json phases, rules and timeouts, which the example file does not show.
    shutil.copy(EXP / "diff_format.md", sb / "examples" / "diff_format.md")
    for name, src in REFERENCES.items():
        shutil.copy(REPO / "designs" / src / "spec.md", sb / "references" / name)
    main, _ = load_prompts(prompt_path(rnd))
    (sb / "TASK.md").write_text(fill(main, SEED=seed, TOP=rnd["top"], BRIEF=rnd["brief"]))
    (sb / "check.sh").write_text(
        "#!/bin/bash\n# Checks the design in this folder as TASK.md describes. Takes about 5 to 20 minutes.\n"
        f'exec env GEN_MODE={MODE.name} GEN_CHECK_JOBS={GEN_CHECK_JOBS} "{EXP}/check_design.sh" "{sb}" {seed} '
        f'{rnd["top"]} "{rnd["pins"]}"\n')
    os.chmod(sb / "check.sh", 0o755)
    # Neither file can be changed by the generator: deny rules in the call, and the user-immutable flag here.
    subprocess.run(["chflags", "uchg", str(sb / "check.sh"), str(sb / "TASK.md")], check=True)
    return sb


# ---------------------------------------------------------------- Claude calls
LIMIT = {"until": 0.0}
LIMIT_LOCK = threading.Lock()
AUTH_RE = re.compile(r"not logged in|please run /login|/login|invalid api key|oauth token|authentication_error|"
                     r"\b401\b|credentials? (?:are |is )?(?:missing|invalid|expired)|failed to authenticate|"
                     r"oauth session expired", re.I)
LIMIT_KINDS = {"usage_limit_reached", "model_requires_usage_credits", "model_substitution_disabled",
               "no_allowed_fallback", "consent_unanswered"}
LIMIT_RE = re.compile(r"usage limit|limit reached|hit your [\w' ]{0,40}?(?:limit|budget)|reached your \w+ limit|"
                      r"requires usage credits|out of (?:extra )?usage|resets? (?:at |in )?\d|limit will reset", re.I)


def paid(model_key):
    return model_key == "fable" and FABLE_KEY is not None


def fable_api_spent():
    """Paid Fable dollars recorded in calls.jsonl for this run (the API's own total_cost_usd per call)."""
    total = 0.0
    for r in read_rows(EXP / "calls.jsonl"):
        if r.get("paid") and r.get("run") == RUN_RESULTS and r.get("mode") == "run":
            total += r.get("cost_usd") or 0.0
    return total


def clean_env(generator, model_key=None):
    env = {k: os.environ[k] for k in ("HOME", "USER", "LOGNAME", "TMPDIR") if k in os.environ}
    if paid(model_key):
        env["ANTHROPIC_API_KEY"] = FABLE_KEY
    env.update(SHELL="/bin/zsh", LANG=os.environ.get("LANG", "en_US.UTF-8"),
               PATH=f"{Path(CLAUDE).parent}:/usr/local/bin:/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin",
               CLAUDE_CODE_DISABLE_AUTO_MEMORY="1", CLAUDE_CODE_NO_MODEL_FALLBACK="1",
               CLAUDE_CODE_DISABLE_REFUSAL_FALLBACK="1")
    if generator:   # check.sh takes up to 20 minutes; keep it a plain foreground command
        env.update(BASH_DEFAULT_TIMEOUT_MS="1500000", BASH_MAX_TIMEOUT_MS="1500000",
                   CLAUDE_CODE_DISABLE_BACKGROUND_TASKS="1")
    return env


def generator_cmd(model_key, effort, sb):
    deny = ",".join(f"{t}(/{sb}/{f})" for f in ("check.sh", "TASK.md") for t in ("Write", "Edit"))
    return ["caffeinate", "-i", CLAUDE, "-p", "--model", MODELS[model_key], "--effort", effort,
            "--restricted", "--tools", "Read,Write,Edit,Bash", "--allowedTools", "Bash(./check.sh),Read,Write,Edit",
            "--disallowedTools", deny, "--settings", '{"autoMemoryEnabled": false}',
            "--permission-mode", "dontAsk", "--strict-mcp-config", "--disable-slash-commands",
            "--no-session-persistence", "--output-format", "json"]


def solver_cmd(model_key, system=None):
    return ["caffeinate", "-i", CLAUDE, "-p", "--model", MODELS[model_key], "--effort", "medium",
            "--restricted", "--tools", "", "--system-prompt", system or run_testgen.SYSTEM,
            "--settings", '{"autoMemoryEnabled": false}', "--permission-mode", "dontAsk", "--strict-mcp-config",
            "--disable-slash-commands", "--no-session-persistence", "--output-format", "json"]


def next_call_name(seed, tag):
    with STATE_LOCK:
        n = STATE.setdefault("call_counter", {}).get(seed, 0) + 1
        STATE["call_counter"][seed] = n
        save_state()
    return f"{n:03d}_{re.sub(r'[^A-Za-z0-9_.-]+', '-', tag)}"


def claude_once(seed, model_key, prompt, *, cmd, cwd, timeout, tag, generator):
    d = EXP / "calls" / seed
    d.mkdir(parents=True, exist_ok=True)
    name = next_call_name(seed, tag)
    (d / f"{name}.prompt.txt").write_text(prompt)
    is_paid = paid(model_key)
    if is_paid:
        with FABLE_API_LOCK:
            spent = fable_api_spent()
            if spent + FABLE_CALL_CAP > FABLE_API_CAP + 1e-9:
                log(f"{seed}: paid Fable cap ${FABLE_API_CAP} reached (spent ${spent:.2f}); not calling ({tag})")
                return {"seed": seed, "tag": tag, "name": name, "ok": False, "limited": False, "auth": False,
                        "timed_out": False, "budget_hit": True, "error": "paid Fable cap reached", "minutes": 0,
                        "output_tokens": 0, "num_turns": 0, "result": ""}
        cmd = cmd + ["--max-budget-usd", str(FABLE_CALL_CAP)]
    t0 = time.time()
    rc, _, timed_out = run_proc(cmd, timeout, f"claude {seed} {tag}", cwd=cwd, env=clean_env(generator, model_key),
                                stdin_path=d / f"{name}.prompt.txt", out_path=d / f"{name}.json",
                                err_path=d / f"{name}.err.txt")
    if generator and timed_out:
        kill_containers(seed)
    raw = (d / f"{name}.json").read_text(errors="replace")
    err = (d / f"{name}.err.txt").read_text(errors="replace")
    try:
        data = json.loads(raw)
    except Exception:
        data = {}
    mu = data.get("modelUsage") or {}
    rec = {"seed": seed, "tag": tag, "name": name, "model": MODELS[model_key], "start": datetime.fromtimestamp(t0)
           .isoformat(timespec="seconds"), "minutes": round((time.time() - t0) / 60, 2), "rc": rc,
           "timed_out": timed_out, "is_error": data.get("is_error"), "subtype": data.get("subtype"),
           "stop_reason": data.get("stop_reason"), "num_turns": data.get("num_turns"),
           "models": sorted(mu), "duration_ms": data.get("duration_ms"),
           "input_tokens": sum(v.get("inputTokens", 0) + v.get("cacheReadInputTokens", 0)
                               + v.get("cacheCreationInputTokens", 0) for v in mu.values()),
           "output_tokens": sum(v.get("outputTokens", 0) for v in mu.values()),
           "thinking_tokens": sum(v.get("thinkingTokens", 0) for v in mu.values()),
           "denials": len(data.get("permission_denials") or []),
           "result_chars": len(data.get("result") or "")}
    rec["ok"] = rc == 0 and bool(data) and not data.get("is_error") and data.get("subtype") == "success"
    if is_paid:
        # total_cost_usd is the API's own figure; a call with no figure (killed, no JSON) counts its full cap
        cost = data.get("total_cost_usd")
        rec.update(paid=True, run=RUN_RESULTS, cost_usd=float(cost) if cost is not None else FABLE_CALL_CAP,
                   budget_hit="budget" in str(data.get("subtype", "")).lower())
    rec["api_error"], rec["api_error_status"] = data.get("api_error"), data.get("api_error_status")
    rec["safety_stops"] = data.get("safety_stops")
    # Only error text is searched: the result of a failed call, stderr, and the raw output when it is not JSON.
    msg = (data.get("result") or "") if not rec["ok"] else ""
    text = f"{msg}\n{data.get('subtype', '')}\n{err[-3000:]}\n{raw[-2000:] if not data else ''}"
    rec["limited"] = (not rec["ok"]) and not timed_out and (
        rec["api_error"] in LIMIT_KINDS or rec["api_error_status"] == 429 or bool(LIMIT_RE.search(text)))
    rec["auth"] = (not rec["ok"]) and not timed_out and not rec["limited"] and bool(AUTH_RE.search(text))
    rec["error"] = "" if rec["ok"] else (("timed out; " if timed_out else "") + text.strip()[:400])
    # The requested model must have done the work. Another model may appear only as a tiny helper; more than that
    # means a fallback model answered, and the answer would be credited to the wrong model.
    want = MODELS[model_key]
    outs = {re.sub(r"\[[^\]]*\]$", "", k): v.get("outputTokens", 0) for k, v in mu.items()}
    wrong = bool(outs) and outs.get(want, 0) == 0
    mixed = {k: o for k, o in outs.items() if k != want and o > max(500, 0.02 * outs.get(want, 0))}
    if wrong:
        rec.update(ok=False, error=f"model check failed: asked for {want}, the call used {sorted(mu)}")
    elif mixed:
        rec.update(ok=False, error=f"mixed models: {want} plus {mixed} (a fallback answered part of the call)")
    with CALLS_LOCK:
        with (EXP / "calls.jsonl").open("a") as f:
            f.write(json.dumps({**rec, "mode": MODE.name}) + "\n")
    if wrong:
        stop_run(f"model check failed: asked for {want}, the call used {sorted(mu)} ({name})")
        raise Stopped("model")
    rec["result"] = data.get("result") or ""
    return rec


def limit_hit(rec):
    with LIMIT_LOCK:
        if time.time() < LIMIT["until"]:
            return                                    # another call already started this wait
        with STATE_LOCK:
            used = STATE.get("limit_waits", 0)
            if used >= MAX_LIMIT_WAITS:
                stop_run(f"plan usage limit hit again after {MAX_LIMIT_WAITS} waits ({rec['name']})")
                raise Stopped("limit")
            STATE["limit_waits"] = used + 1
            save_state()
        LIMIT["until"] = time.time() + LIMIT_WAIT
        log(f"plan usage limit ({rec['name']}: {rec['error'][:160]!r}); wait {used + 1}/{MAX_LIMIT_WAITS}, 30 minutes")


def wait_limit():
    while time.time() < LIMIT["until"]:
        sleep(min(30, LIMIT["until"] - time.time() + 1))


def claude_call(seed, model_key, prompt, *, kind, cwd, timeout, tag, generator, effort="medium", system=None):
    """claude -p with retries: usage limits wait 30 minutes (global cap 8), other failures retry after a wait,
    at most MAX_STEP_FAILURES tries. A generator call that times out is returned (its files may pass the gates)."""
    failures = timeouts = 0
    cmd = generator_cmd(model_key, effort, cwd) if generator else solver_cmd(model_key, system)
    while True:
        check_stop()
        wait_limit()
        with CLAUDE_POOL.slot(high=generator or kind.startswith("group")):
            wait_limit()
            log(f"{seed}: claude {kind} {MODELS[model_key]} ({tag}) started")
            rec = claude_once(seed, model_key, prompt, cmd=cmd, cwd=cwd, timeout=timeout, tag=tag, generator=generator)
        check_stop()
        log(f"{seed}: claude {kind} ({rec['name']}) {'ok' if rec['ok'] else 'TIMED OUT' if rec['timed_out'] else 'FAILED'}"
            f" in {rec['minutes']} min, {rec['output_tokens']} out tokens, {rec['num_turns']} turns"
            + ("" if rec["ok"] else f": {rec['error'][:200]!r}"))
        if rec["limited"]:
            limit_hit(rec)
            continue
        if rec["auth"]:     # every later call would fail the same way: stop instead of dropping designs
            stop_run(f"Claude authentication failed ({rec['name']}): {rec['error'][:200]}")
            raise Stopped("auth")
        if rec.get("budget_hit"):       # paid Fable: a call over its cap, or the run cap, is not retried
            return rec
        if rec["ok"] or (generator and rec["timed_out"]):
            return rec
        if rec["timed_out"]:            # a solver that ran out of time once gets one more try, not two
            timeouts += 1
            if timeouts >= 2:
                return rec
        failures += 1
        if failures >= MAX_STEP_FAILURES:
            return rec
        sleep(120 * failures)


# ---------------------------------------------------------------- Terra spend ledger
class Ledger:
    """Cap across every Terra ask of this run: money granted to running asks is reserved, so concurrent asks can
    never add up past the cap. Spent = sum of costs in every answers.jsonl of a Terra run under MODE.results (this
    run's folder, so earlier runs under results/gen do not count; the costs run_testgen.py counts at --price-in 2
    --price-out 10), plus granted-but-unrecorded money of asks this run lost."""

    def __init__(self, cap):
        self.cap, self.reserved, self.lock = cap, 0.0, threading.Lock()

    def spent(self):
        total = 0.0
        for cfg in MODE.results.rglob("config.json"):
            try:
                if json.loads(cfg.read_text()).get("model") != TERRA:
                    continue
            except (FileNotFoundError, ValueError):
                continue
            total += sum(r.get("cost", 0) for r in read_rows(cfg.parent / "answers.jsonl"))
        return total + STATE.get("terra_unrecorded", 0.0)

    def reserve(self, want, at_least):
        with self.lock:
            avail = self.cap - self.spent() - self.reserved
            grant = min(want, avail)
            if grant < at_least:
                return 0.0
            self.reserved += grant
            return grant

    def release(self, grant):
        with self.lock:
            self.reserved -= grant

    def available(self):
        with self.lock:
            return self.cap - self.spent() - self.reserved

    def in_flight(self):
        with self.lock:
            return self.reserved


LEDGER = Ledger(TERRA_CAP)


def host_config(seed, samples):
    return {"mode": "suite", "tasks": str(REPO / "tasks_gen" / seed), "seeds": seed, "samples": samples,
            "prompt_version": SUITE_PROMPT}


def read_rows(path):
    """Rows of a .jsonl file; a line still being written (or broken) is skipped."""
    rows = []
    if Path(path).exists():
        for l in Path(path).read_text().splitlines():
            try:
                rows.append(json.loads(l))
            except ValueError:
                pass
    return rows


def run_cost(out_dir):
    """Recorded cost of the latest Terra run in out_dir."""
    runs = sorted(Path(out_dir).glob("testgen_*"))
    return sum(r.get("cost", 0) for r in read_rows(runs[-1] / "answers.jsonl")) if runs else 0.0


def settle_ask(name, clean):
    """Close an ask's reservation. An ask that did not end cleanly (killed, timed out, crashed) may have had requests
    in flight that OpenAI still bills but no row records: what was granted and not recorded is counted as spent."""
    with STATE_LOCK:
        e = dict(STATE.get("terra_inflight", {}).get(name) or {})
    if not e:
        return
    unrec = 0.0
    if not clean:
        subprocess.run(["docker", "kill", name], capture_output=True, timeout=120)
        unrec = max(0.0, e["grant"] - (run_cost(REPO / e["out_dir"]) - e["cost_at_start"]))
        log(f"Terra ask {name} did not end cleanly: ${unrec:.2f} of its grant counted as spent but unrecorded")
    with STATE_LOCK:
        STATE.get("terra_inflight", {}).pop(name, None)
        STATE["terra_unrecorded"] = round(STATE.get("terra_unrecorded", 0.0) + unrec, 4)
        save_state()
    if e.get("pid") == os.getpid():
        LEDGER.release(e["grant"])


def terra_ask(seed, samples, out_dir):
    """Ask Terra for `samples` suites into out_dir (resumes the run there). Returns the run dir or None.
    An attempt that gets only failed requests is an outage, not a failure: long waits, and after
    TERRA_ERROR_ROW_CAP failed requests in the night Terra pauses. When another ask holds the remaining money,
    wait for it to settle instead of skipping."""
    out_dir.mkdir(parents=True, exist_ok=True)
    cfg = host_config(seed, samples)
    units = run_testgen.pick_units(cfg)
    worst = max(worst_case_cost(run_testgen.SYSTEM, run_testgen.build_prompt(u, cfg)[1], PRICE_IN, PRICE_OUT,
                                MAX_OUTPUT) for u in units)
    latest = lambda: (sorted(out_dir.glob("testgen_*")) or [None])[-1]
    attempts = outages = waited = 0
    while attempts < MAX_STEP_FAILURES:
        check_stop()
        run_dir = latest()
        if STATE.get("terra_paused"):
            log(f"{seed}: Terra is paused for the night ({STATE['terra_paused']}); not asking")
            return run_dir
        rows = read_rows(run_dir / "answers.jsonl") if run_dir else []
        answered = {r["task_id"] for r in rows if r["status"] != "error"}
        left = [u for u in units if u[0] not in answered]
        if not left:
            return run_dir
        spent_here = sum(r.get("cost", 0) for r in rows)
        ensure_docker()
        grant = LEDGER.reserve(len(left) * worst * 1.02 + 0.01, worst * 1.02)
        if grant <= 0:
            if LEDGER.in_flight() > 0 and waited < 3600:      # another ask holds the money: wait for it to settle
                sleep(60)
                waited += 60
                continue
            log(f"{seed}: Terra cap ${TERRA_CAP} reached (spent ${LEDGER.spent():.2f}); skipping {len(left)} Terra suites")
            with STATE_LOCK:
                STATE.setdefault("notes", []).append(f"{now()} {seed}: Terra cap reached, {len(left)} suites not asked")
                save_state()
            return run_dir
        budget = round(spent_here + grant, 4)
        common = ["--budget", str(budget), "--jobs", str(TERRA_JOBS), "--yes"]
        if run_dir:
            args = ["--resume", f"/work/{rel(run_dir)}"] + common
        else:
            args = ["--model", TERRA, "--effort", "medium", "--mode", "suite", "--samples", str(samples),
                    "--seeds", seed, "--tasks", f"/work/tasks_gen/{seed}", "--results-dir", f"/work/{rel(out_dir)}",
                    "--price-in", str(PRICE_IN), "--price-out", str(PRICE_OUT), "--max-output", str(MAX_OUTPUT),
                    "--prompt-version", SUITE_PROMPT] + common
        cmd = docker_cmd("genask", seed, "--env-file", str(REPO / ".env"), "-v", f"{REPO}:/work", "-w", "/work",
                         "rtl-env", "python3", "scripts/run_testgen.py", "ask", *args)
        name = cmd[cmd.index("--name") + 1]
        check_stop()
        with STATE_LOCK:
            STATE.setdefault("terra_inflight", {})[name] = {"out_dir": rel(out_dir), "grant": grant,
                                                            "cost_at_start": spent_here, "pid": os.getpid(),
                                                            "started": now()}
            save_state()
        log(f"{seed}: Terra ask {len(left)} suites -> {rel(out_dir)} (budget for this call ${grant:.2f}, "
            f"night total spent ${LEDGER.spent():.2f} of ${TERRA_CAP})")
        rc, out, timed_out = -1, "", False
        try:
            rc, out, timed_out = run_proc(cmd, 3600, f"terra ask {seed}")
        finally:
            settle_ask(name, clean=rc in (0, 2) and not timed_out)
        (out_dir / f"ask_{attempts}_{outages}.log").write_text(out)
        tail = " | ".join(l.strip() for l in out.strip().splitlines()[-3:])
        log(f"{seed}: Terra ask finished rc={rc}{' TIMED OUT' if timed_out else ''}: {tail[:300]}")
        check_stop()
        now_dir = latest()
        after = read_rows(now_dir / "answers.jsonl") if now_dir else []
        new = after[len(rows):] if now_dir == run_dir else after
        if not [u for u in units if u[0] not in {r["task_id"] for r in after if r["status"] != "error"}]:
            return now_dir
        new_err = sum(r["status"] == "error" for r in new)
        if new_err and not any(r["status"] != "error" for r in new):      # only failed requests: an outage
            with STATE_LOCK:
                n = STATE["terra_error_rows"] = STATE.get("terra_error_rows", 0) + new_err
                pause = outages >= len(OUTAGE_WAITS) and n >= TERRA_ERROR_ROW_CAP
                if pause:        # only after both long waits failed: a sustained outage, not a blip
                    STATE["terra_paused"] = f"{n} failed Terra requests by {now()}"
                save_state()
            if outages >= len(OUTAGE_WAITS):
                log(f"{seed}: Terra ask got only failed requests ({new_err}; night total {n})"
                    + ("; Terra paused for the night" if pause else "; giving up this ask"))
                return now_dir
            log(f"{seed}: Terra ask got only failed requests ({new_err}; night total {n}); "
                f"waiting {OUTAGE_WAITS[outages] // 60} minutes")
            sleep(OUTAGE_WAITS[outages])
            outages += 1
            continue
        attempts += 1
        sleep(120)
    return latest()


def grade(run_dir, seed, jobs=GRADE_JOBS, exclusive=False):
    """run_testgen.py grade in the no-network container (resumes). Returns results rows or None."""
    for attempt in range(MAX_STEP_FAILURES):
        answers = [r for r in read_rows(run_dir / "answers.jsonl") if r["status"] != "error"]
        graded = {r["task_id"] for r in read_rows(run_dir / "results.jsonl")}
        if answers and all(a["task_id"] in graded for a in answers):
            break
        if not answers:
            return []
        ensure_docker()
        with ExitStack() as held:
            if exclusive:
                held.enter_context(QUIET)
                held.enter_context(HEAVY)
            held.enter_context(HEAVY)
            log(f"{seed}: grading {rel(run_dir)} ({len(answers) - len(graded & {a['task_id'] for a in answers})} suites)")
            cmd = docker_cmd("gengrade", seed, "--network", "none",
                             "-v", f"{REPO}/scripts:/work/scripts:ro", "-v", f"{REPO}/tasks_gen:/work/tasks_gen:ro",
                             "-v", f"{REPO}/results/gen:/work/results/gen", "-w", "/work", "rtl-env",
                             "python3", "scripts/run_testgen.py", "grade", rel(run_dir), "--mutants", str(MUTANTS),
                             "--jobs", str(jobs))
            rc, out, timed_out = run_proc(cmd, 4 * 3600, f"grade {seed}")
        (run_dir / f"grade_{attempt}.log").write_text(out)
        if rc != 0:
            log(f"{seed}: grade rc={rc}{' TIMED OUT' if timed_out else ''}: {out.strip()[-300:]!r}")
            sleep(60)
    answers = {r["task_id"] for r in read_rows(run_dir / "answers.jsonl") if r["status"] != "error"}
    rows = [r for r in read_rows(run_dir / "results.jsonl") if r["task_id"] in answers]
    return rows if {r["task_id"] for r in rows} == answers else None


def regrade_timeouts(run_dir, seed):
    """A suite that timed out on the golden design while the machine was busy scores 0 for a reason that is not
    the model's. Such suites are graded once more, alone (both runner slots held, fewer jobs). Returns rows."""
    marker = run_dir / "regraded_timeouts.json"
    rows = read_rows(run_dir / "results.jsonl")
    bad = [r["task_id"] for r in rows if "did not finish within" in r.get("reason", "") or "timed out)" in r.get("reason", "")]
    if bad and not marker.exists():
        log(f"{seed}: {len(bad)} suites had timeouts in {rel(run_dir)}; grading them again with the runner's other "
            f"heavy jobs held off")
        backup = run_dir / "results.before_regrade.jsonl"
        if not backup.exists():
            backup.write_text((run_dir / "results.jsonl").read_text())
        (run_dir / "results.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows if r["task_id"] not in bad))
        regraded = grade(run_dir, seed, jobs=4, exclusive=True)
        if regraded is not None:          # only a finished regrade counts; otherwise it happens again next time
            marker.write_text(json.dumps(bad) + "\n")
        return regraded
    answers = {r["task_id"] for r in read_rows(run_dir / "answers.jsonl") if r["status"] != "error"}
    return [r for r in rows if r["task_id"] in answers]


def golden_details(run_dir, seed):
    """{task_id: {grade_reason, status, failures: [{test, message, line, context}]}} for suites failing golden."""
    if not any(r.get("golden_failed") for r in read_rows(run_dir / "results.jsonl")):
        return {}
    cmd = docker_cmd("gendetail", seed, "--network", "none",
                     "-v", f"{REPO}/scripts:/work/scripts:ro", "-v", f"{REPO}/tasks_gen:/work/tasks_gen:ro",
                     "-v", f"{REPO}/results/gen:/work/results/gen:ro", "-v", f"{EXP}/golden_detail.py:/gd/gd.py:ro",
                     "-w", "/work", "rtl-env", "python3", "/gd/gd.py", rel(run_dir))
    for attempt in range(2):
        ensure_docker()
        rc, out, _ = run_proc(cmd, 3600, f"golden detail {seed}")
        try:
            d = json.loads(out.strip().splitlines()[-1])
            (run_dir / "golden_detail.json").write_text(json.dumps(d, indent=1) + "\n")
            return d
        except Exception:
            log(f"{seed}: golden detail failed rc={rc}: {out.strip()[-300:]!r}")
            sleep(30)
    return {}


def summarize_rows(rows):
    n = len(rows)
    return {"n": n, "strict": sum(r["score"] for r in rows) / n if n else None,
            "partial": sum(r["partial_score"] for r in rows) / n if n else None,
            "scores": [round(r["score"], 3) for r in rows], "partials": [round(r["partial_score"], 3) for r in rows],
            "statuses": dict(Counter(r["status"] for r in rows)),
            "golden_fail": [r["task_id"] for r in rows if r.get("golden_failed")]}


# ---------------------------------------------------------------- per-design steps
def D(seed):
    return STATE["designs"][seed]


def set_stage(seed, stage, **extra):
    with STATE_LOCK:
        D(seed).update(stage=stage, **extra)
        save_state()
    log(f"{seed}: -> {stage}")


def write_prompt(seed, kind, text):
    d = EXP / "calls" / seed
    d.mkdir(parents=True, exist_ok=True)
    p = d / f"next_prompt_{len(D(seed)['gen_calls']) + 1:02d}_{kind}.txt"
    p.write_text(text)
    with STATE_LOCK:
        D(seed)["next_prompt"] = {"kind": kind, "file": rel(p)}
        save_state()


def step_failed(seed, step, why):
    """Count a failure of one step; after MAX_STEP_FAILURES the design is given up. A stop is never a failure."""
    check_stop()
    with STATE_LOCK:
        f = D(seed).setdefault("step_failures", {})
        f[step] = f.get(step, 0) + 1
        n = f[step]
        save_state()
    log(f"{seed}: {step} failed ({n}/{MAX_STEP_FAILURES}): {why}")
    if n >= MAX_STEP_FAILURES:
        give_up(seed, f"{step} failed {n} times: {why}")
        return True
    sleep(60 * n)
    return False


def step_ok(seed, step):
    with STATE_LOCK:
        D(seed).setdefault("step_failures", {})[step] = 0
        save_state()


def give_up(seed, why):
    """Drop the design, or, if an earlier version passed the gates and is installed, keep that one and go on
    to the final solve with it."""
    st = D(seed)
    if st.get("versions") and st["stage"] != "final":
        v = st["versions"][-1]["v"]
        with STATE_LOCK:
            st.setdefault("notes", []).append(f"{now()} redesign abandoned ({why}); final uses installed version v{v}")
        log(f"{seed}: redesign abandoned ({why}); continuing with installed version v{v}")
        set_stage(seed, "decide" if MODE.selection else "final")
    else:
        set_stage(seed, "dropped", dropped_reason=why)


def snapshot(seed, name, files_from, extra=None):
    d = EXP / "snapshots" / seed / name
    d.mkdir(parents=True, exist_ok=True)
    for f in (f"{seed}.v", "spec.md", "diff.json", "meta.json"):
        if (files_from / f).exists():
            shutil.copy(files_from / f, d / f)
    for k, v in (extra or {}).items():
        (d / k).write_text(v)
    return d


def do_gen(seed, rnd, maker):
    st = D(seed)
    np = st["next_prompt"]
    prompt = (REPO / np["file"]).read_text()
    sb = SB_ROOT / seed
    timeout = GEN_TIMEOUT_INITIAL if np["kind"] == "initial" else GEN_TIMEOUT
    rec = claude_call(seed, maker, prompt, kind=f"generate ({np['kind']})", cwd=sb, timeout=timeout,
                      tag=f"gen_{np['kind']}", generator=True, effort=MODE.gen_effort)
    snap = snapshot(seed, rec["name"], sb, {"final_message.txt": rec.get("result", "")})
    with STATE_LOCK:
        st["gen_calls"].append({k: rec[k] for k in ("name", "tag", "model", "start", "minutes", "ok", "timed_out",
                                                     "input_tokens", "output_tokens", "thinking_tokens", "num_turns",
                                                     "denials", "error")} | {"kind": np["kind"], "snapshot": rel(snap)})
        save_state()
    if not rec["ok"] and not rec["timed_out"]:
        give_up(seed, f"generator call failed {MAX_STEP_FAILURES} times: {rec['error'][:200]}")
        return
    set_stage(seed, "gate")


def do_gate(seed, rnd):
    st = D(seed)
    ensure_docker()
    with HEAVY:
        log(f"{seed}: gate check started")
        rc, out, timed_out = run_proc([str(EXP / "check_design.sh"), str(SB_ROOT / seed), seed, rnd["top"], rnd["pins"]],
                                      1400, f"gate {seed}", env=dict(os.environ, GEN_MODE=MODE.name, GEN_CHECK_JOBS="8"))
    check_stop()                       # a gate killed by a stop is not a result
    name = st["gen_calls"][-1]["name"] if st["gen_calls"] else "pre"
    snapshot(seed, name, SB_ROOT / seed, {"gate.txt": out})
    last = [l for l in out.splitlines() if l.startswith("RESULT:")]
    if not last:
        step_failed(seed, "gate", f"check did not report a result (rc={rc}): {out.strip()[-200:]!r}")
        return
    step_ok(seed, "gate")
    if rc == 0 and last[-1].startswith("RESULT: PASS"):
        log(f"{seed}: gates PASS: {last[-1]}")
        with STATE_LOCK:
            st["gate_retries_phase"] = 0
            st["last_gate"] = last[-1]
        set_stage(seed, "install")
        return
    log(f"{seed}: gates FAIL: {last[-1][:200]}")
    if st["gate_retries_phase"] >= MAX_GATE_RETRIES:
        give_up(seed, f"gates still failing after {MAX_GATE_RETRIES} retries: {last[-1][:200]}")
        return
    with STATE_LOCK:
        st["gate_retries_phase"] += 1
        st["gate_retries_total"] = st.get("gate_retries_total", 0) + 1
    _, retries = seed_prompts(seed)
    write_prompt(seed, "gates", fill(retries["GATES"], CHECK_OUTPUT=out.strip()))
    set_stage(seed, "gen")


def summary_counts(tasks_dir):
    """caught single bugs (bugfix kept + capped) and the hidden-bug pool, from build_tasks' summary.txt."""
    text = (tasks_dir / "summary.txt").read_text()
    row = next(l for l in text.splitlines() if l.split() and l.split()[0] not in ("seed", "TOTAL", "by"))
    v = row.split()
    made, nocomp, hang, survived, capped, bugfix, m2, m3, m4, comp, mod, total = map(int, v[1:13])
    return {"made": made, "no_compile": nocomp, "hang": hang, "survived": survived, "caught": bugfix + capped,
            "bugfix": bugfix, "multibug": m2 + m3 + m4, "pool": bugfix + m2 + m3 + m4, "total_tasks": total}


def do_install(seed, rnd):
    st = D(seed)
    top = rnd["top"]
    sb = SB_ROOT / seed
    staging = EXP / "install_staging" / seed
    if staging.exists():
        shutil.rmtree(staging)
    staging.mkdir(parents=True)
    shutil.copy(sb / f"{seed}.v", staging / f"{top}.v")          # build_tasks reads designs/<seed>/<top>.v
    for f in ("spec.md", "diff.json", "meta.json"):
        shutil.copy(sb / f, staging / f)
    tmp_tasks = REPO / "tasks_gen" / f"_staging_{seed}"
    ensure_docker()
    with HEAVY:
        log(f"{seed}: building tasks (install)")
        cmd = docker_cmd("genbuild", seed, "--network", "none", "-e", "PYTHONDONTWRITEBYTECODE=1",
                         "-v", f"{REPO}/scripts:/work/scripts:ro", "-v", f"{staging}:/work/designs/{seed}:ro",
                         "-v", f"{REPO}/tasks_gen:/work/tasks_gen", "-w", "/work", "rtl-env", "python3",
                         "scripts/build_tasks.py", seed, "--out", f"/work/tasks_gen/_staging_{seed}",
                         "--jobs", str(BUILD_JOBS))
        rc, out, timed_out = run_proc(cmd, 3600, f"build {seed}")
    check_stop()
    try:
        counts = summary_counts(tmp_tasks)
    except Exception as e:
        step_failed(seed, "install", f"build rc={rc}{' timed out' if timed_out else ''}, no summary ({e}): "
                                     f"{out.strip()[-300:]!r}")
        return
    if counts["caught"] < 40 or counts["pool"] < 40:
        step_failed(seed, "install", f"build gave {counts['caught']} caught / {counts['pool']} bug tasks (< 40)")
        return
    # Swap in the new version only now, so a failed install leaves the last good one in place.
    dest, tasks = REPO / "designs" / seed, REPO / "tasks_gen" / seed
    if dest.exists():
        shutil.rmtree(dest)
    shutil.copytree(staging, dest)
    if tasks.exists():
        shutil.rmtree(tasks)
    tmp_tasks.rename(tasks)
    shutil.rmtree(staging, ignore_errors=True)
    step_ok(seed, "install")
    lines = len((dest / f"{top}.v").read_text().splitlines())
    with STATE_LOCK:
        v = len(st["versions"]) + 1
        st["versions"].append({"v": v, "lines": lines, **counts, "installed": now(), "probes": [],
                               "from_call": st["gen_calls"][-1]["name"] if st["gen_calls"] else None})
        save_state()
    log(f"{seed}: installed v{v}: {lines} lines, {counts['caught']} caught bugs, pool {counts['pool']}")
    if rnd.get("hold"):              # hard_ab rounds: never go on to paid probes from this runner
        set_stage(seed, "held")
        return
    set_stage(seed, "probe")


def do_probe(seed):
    st = D(seed)
    ver = st["versions"][-1]
    out_dir = MODE.results / "probe" / seed / f"v{ver['v']}_p{len(ver['probes'])}"
    run_dir = terra_ask(seed, MODE.probe_samples, out_dir)
    if run_dir is None or not [r for r in read_rows(run_dir / "answers.jsonl") if r["status"] != "error"]:
        if STATE.get("terra_paused") or LEDGER.available() < 0.35:
            why = f"Terra paused ({STATE['terra_paused']})" if STATE.get("terra_paused") else "no Terra budget left"
            # selection: the Claude probe needs no Terra budget, so a candidate under the gate still gets it
            t = pooled(ver)
            nxt = ("cprobe" if t["n"] and t["strict"] <= CLAUDE_PROBE_GATE and "cprobe" not in ver else "select") \
                if MODE.selection else "final"
            log(f"{seed}: {why}; no probe, going to the "
                + {"cprobe": "Claude probe", "select": "selection", "final": "final solve"}[nxt])
            with STATE_LOCK:
                D(seed).setdefault("notes", []).append(f"{now()} probe skipped: {why}")
            set_stage(seed, nxt)
        else:
            step_failed(seed, "probe", "no Terra answers")
        return
    rows = grade(run_dir, seed)
    if rows is not None:
        rows = regrade_timeouts(run_dir, seed)
    if rows is None:
        step_failed(seed, "probe", f"grading {rel(run_dir)} did not finish")
        return
    s = summarize_rows(rows)
    details = golden_details(run_dir, seed) if s["golden_fail"] else {}
    step_ok(seed, "probe")
    with STATE_LOCK:
        ver["probes"].append({"dir": rel(run_dir), **s, "golden_detail": bool(details)})
        save_state()
    log(f"{seed}: probe v{ver['v']}: strict {s['strict']:.1%} partial {s['partial']:.1%} over {s['n']} suites, "
        f"{len(s['golden_fail'])} failing golden" if s["n"] else f"{seed}: probe graded 0 suites")
    set_stage(seed, "decide" if MODE.hardness_loop else "final")


def format_failures(details, limit=20):
    items = [(tid, d, f) for tid, d in sorted(details.items()) for f in (d["failures"] or [{"test": "?", "message": "",
                                                                                          "line": None, "context": []}])]
    blocks = []
    for n, (tid, d, f) in enumerate(items[:limit], 1):
        b = [f"Failure {n} (suite {tid.split('#')[-1]}, test `{f['test']}`):"]
        if f.get("context"):
            b.append(f"  the failing check is test file line {f['line']} (marked >), with the lines before it:")
            b += ["    " + c for c in f["context"]]
        b.append(f"  what happened: {f.get('message') or d.get('grade_reason', '')}")
        blocks.append("\n".join(b))
    if len(items) > limit:
        blocks.append(f"({len(items) - limit} more failures not shown)")
    return "\n\n".join(blocks)


def do_decide(seed):
    st = D(seed)
    ver = st["versions"][-1]
    p = ver["probes"][-1] if ver["probes"] else None
    _, retries = seed_prompts(seed)
    if p and p["golden_fail"] and st["disputes_used"] < MAX_DISPUTES:
        det = json.loads((REPO / p["dir"] / "golden_detail.json").read_text()) if p.get("golden_detail") else {}
        if not det:      # no rerun detail: fall back to the grade output's first failure per suite
            det = {r["task_id"]: {"grade_reason": r.get("reason", ""), "failures": [
                {"test": t.split(":")[-1], "message": r.get("reason", ""), "line": None, "context": []}
                for t in r["golden_failed"]]} for r in read_rows(REPO / p["dir"] / "results.jsonl") if r.get("golden_failed")}
        with STATE_LOCK:
            st["disputes_used"] += 1
            st["gate_retries_phase"] = 0
        write_prompt(seed, "disputes", fill(retries["SPEC DISPUTES"], GOLDEN_FAILURES=format_failures(det)))
        log(f"{seed}: {len(p['golden_fail'])} probe suites failed golden -> RETRY: SPEC DISPUTES")
        set_stage(seed, "gen")
    elif MODE.selection:
        t = pooled(ver)
        if len(ver["probes"]) == 1 and t["n"] and REPROBE_BAND[0] <= t["strict"] <= REPROBE_BAND[1]:
            log(f"{seed}: pooled Terra strict {t['strict']:.1%} over {t['n']} suites is in the re-probe band -> probe again")
            set_stage(seed, "probe")
        elif t["n"] and t["strict"] <= CLAUDE_PROBE_GATE and "cprobe" not in ver:
            set_stage(seed, "cprobe")
        else:
            set_stage(seed, "select")
    elif p and p["n"] and p["strict"] >= TOO_EASY and st["too_easy_used"] < MAX_TOO_EASY:
        with STATE_LOCK:
            st["too_easy_used"] += 1
            st["gate_retries_phase"] = 0
        write_prompt(seed, "too_easy", fill(retries["TOO EASY"], CAUGHT_PCT=round(100 * p["strict"])))
        log(f"{seed}: probe strict {p['strict']:.1%} >= 75% -> RETRY: TOO EASY ({st['too_easy_used']}/{MAX_TOO_EASY})")
        set_stage(seed, "gen")
    else:
        set_stage(seed, "final")


def solver_state(seed, solver):
    with STATE_LOCK:
        return D(seed).setdefault("final", {}).setdefault(solver, {})


def final_terra(seed):
    fs = solver_state(seed, "terra")
    if fs.get("done"):
        return
    run_dir = terra_ask(seed, MODE.final_samples, MODE.results / "final" / seed / "terra")
    if run_dir is None:
        with STATE_LOCK:
            fs.update(done=True, error="no Terra run (cap?)")
            save_state()
        return
    finish_solver(seed, "terra", run_dir)


def make_claude_run(seed, model_key, samples, out_dir):
    out_dir.mkdir(parents=True, exist_ok=True)
    runs = sorted(out_dir.glob("testgen_*"))
    if runs:
        return runs[-1]
    run_dir = out_dir / f"testgen_claude-code-{MODELS[model_key]}_{datetime.now().strftime('%Y%m%d-%H%M')}"
    run_dir.mkdir()
    cfg = {"model": f"claude-code:{MODELS[model_key]}", "effort": "medium", "mode": "suite",
           "prompt_version": SUITE_PROMPT, "started": datetime.now().isoformat(timespec="seconds"),
           "tasks": f"/work/tasks_gen/{seed}", "seeds": seed, "per_seed": 5, "samples": samples, "max_output": None,
           "price_in": 0.0, "price_out": 0.0, "budget": 0.0,
           "via": "claude -p on the subscription: " + shlex.join(
               [x if x != run_testgen.SYSTEM else "<run_testgen.SYSTEM>" for x in solver_cmd(model_key)[2:]])}
    (run_dir / "config.json").write_text(json.dumps(cfg, indent=2) + "\n")
    return run_dir


def final_claude(seed, model_key):
    fs = solver_state(seed, model_key)
    if fs.get("done"):
        return
    run_dir = claude_suites(seed, model_key, MODE.final_samples, MODE.results / "final" / seed / model_key)
    finish_solver(seed, model_key, run_dir)


def claude_suites(seed, model_key, samples, out_dir):
    """`samples` suites from one Claude model into a run dir under out_dir (resumes). Returns the run dir."""
    run_dir = make_claude_run(seed, model_key, samples, out_dir)
    cfg = host_config(seed, samples)
    units = run_testgen.pick_units(cfg)
    done = {r["task_id"] for r in read_rows(run_dir / "answers.jsonl") if r["status"] != "error"}
    todo = [u for u in units if u[0] not in done]

    def one(u):
        meta, prompt = run_testgen.build_prompt(u, cfg)
        rec = claude_call(seed, model_key, prompt, kind="solve", cwd=SOLVER_CWD, timeout=SOLVE_TIMEOUT,
                          tag=f"solve_{model_key}_{u[0].split('#')[-1]}", generator=False)
        row = {"task_id": u[0], "seed": meta["seed"], "task_type": "suite", "label": "suite", "prompt_task": u[1].name}
        if rec["ok"]:
            text = rec["result"]
            row.update(status="answered", prompt_tokens=rec["input_tokens"], output_tokens=rec["output_tokens"],
                       reasoning_tokens=rec["thinking_tokens"], hit_token_limit=rec["stop_reason"] == "max_tokens",
                       answer=text, thinking="", code=run_testgen.extract(text), cost=0.0, minutes=rec["minutes"],
                       call=f"{seed}/{rec['name']}")
        else:
            row.update(status="error", reason=f"claude call failed: {rec['error'][:300]}", cost=0.0,
                       call=f"{seed}/{rec['name']}")
        with ANS_LOCK:
            with (run_dir / "answers.jsonl").open("a") as f:
                f.write(json.dumps(row) + "\n")

    if todo:
        log(f"{seed}: {MODELS[model_key]} solving {len(todo)} suites -> {rel(run_dir)}")
        with ThreadPoolExecutor(len(todo)) as pool:
            list(pool.map(one, todo))
    check_stop()
    return run_dir


# ---------------------------------------------------------------- selection (one winner per product)
def pooled(ver):
    """Terra probes of one version, pooled over suites."""
    scores = [x for p in ver.get("probes", []) for x in p.get("scores", [])]
    partials = [x for p in ver.get("probes", []) for x in p.get("partials", [])]
    n = len(scores)
    return {"n": n, "strict": sum(scores) / n if n else None, "partial": sum(partials) / n if n else None,
            "scores": scores}


def interval(scores, reps=2000):
    """95% bootstrap interval of the mean over suites (fixed seed, so the report is stable)."""
    import random
    if not scores:
        return None
    r = random.Random(12345)
    means = sorted(sum(r.choice(scores) for _ in scores) / len(scores) for _ in range(reps))
    return means[int(0.025 * reps)], means[int(0.975 * reps) - 1]


def unresolved(st):
    """Golden failures in the current version's probes after the SPEC DISPUTES retry is used up."""
    ver = st["versions"][-1] if st.get("versions") else {}
    return st.get("disputes_used", 0) >= MAX_DISPUTES and any(p.get("golden_fail") for p in ver.get("probes", []))


def choose_winner(cands):
    """cands: {seed: {"terra": pooled strict or None, "terra_partial", "claude": Claude probe strict or None,
    "unresolved": bool}}. Hardness = max(Terra, Claude probe), lower is harder (a design is hard only if hard for
    both families); a missing Terra probe counts as 1.0. Within TIE_MARGIN, lower Terra partial wins. A candidate
    with unresolved golden failures wins only if every candidate has them (then the product is flagged for audit).
    Returns {"winner", "scores", "tier", "audit"}."""
    def hardness(c):
        t = 1.0 if c.get("terra") is None else c["terra"]
        return t if c.get("claude") is None else max(t, c["claude"])
    scores = {s: hardness(c) for s, c in cands.items()}
    clean = [s for s, c in cands.items() if not c.get("unresolved")]
    pool = clean or list(cands)
    best = min(pool, key=lambda s: scores[s])
    close = [s for s in pool if scores[s] - scores[best] <= TIE_MARGIN]
    if len(close) > 1:
        best = min(close, key=lambda s: (1.0 if cands[s].get("terra_partial") is None else cands[s]["terra_partial"],
                                         scores[s]))
    return {"winner": best, "scores": scores, "tier": "hard" if scores[best] <= HARD_FLOOR else "medium",
            "audit": not clean and len(cands) > 1}


def do_cprobe(seed):
    """Cross-family Claude probe: the model that did not generate the design writes CLAUDE_PROBE_SAMPLES suites."""
    st = D(seed)
    ver = st["versions"][-1]
    other = "fable" if st["maker"] == "opus" else "opus"
    run_dir = claude_suites(seed, other, CLAUDE_PROBE_SAMPLES, MODE.results / "cprobe" / seed / f"v{ver['v']}")
    rows = grade(run_dir, seed)
    if rows is not None:
        rows = regrade_timeouts(run_dir, seed)
    if rows is None:
        step_failed(seed, "cprobe", f"grading {rel(run_dir)} did not finish")
        return
    s = summarize_rows(rows)
    step_ok(seed, "cprobe")
    with STATE_LOCK:
        ver["cprobe"] = {"model": other, "dir": rel(run_dir), **s}
        save_state()
    if s["n"]:
        log(f"{seed}: Claude probe ({MODELS[other]}): strict {s['strict']:.1%} partial {s['partial']:.1%} over {s['n']} suites")
    set_stage(seed, "select")


SELECT_LOCK = threading.Lock()


def do_select(seed):
    """Wait until the product's other candidate has finished probing (or dropped), then pick one winner: it goes on
    to the final solve, the other stops as not_selected with its probes and installed tasks kept."""
    st = D(seed)
    rnd = st["round"]
    seeds = [f"gen_r{rnd}_{m}" for m in ("opus", "fable")]
    while True:
        check_stop()
        with STATE_LOCK:
            prod = STATE.get("products", {}).get(str(rnd))
            stages = {s: STATE["designs"].get(s, {}).get("stage") for s in seeds}
        if prod:
            return
        if all(x in ("select", "dropped") for x in stages.values()):
            break
        sleep(30)
    with SELECT_LOCK, STATE_LOCK:
        if STATE.get("products", {}).get(str(rnd)):
            return
        cands = {}
        for s in seeds:
            d = STATE["designs"][s]
            if d["stage"] == "dropped" or not d.get("versions"):
                continue
            ver = d["versions"][-1]
            t = pooled(ver)
            cands[s] = {"terra": t["strict"], "terra_partial": t["partial"], "terra_n": t["n"],
                        "claude": (ver.get("cprobe") or {}).get("strict"), "unresolved": unresolved(d), "v": ver["v"]}
        if not cands:
            STATE.setdefault("products", {})[str(rnd)] = {"winner": None, "candidates": {}, "decided": now()}
            save_state()
            return
        res = choose_winner(cands)
        STATE.setdefault("products", {})[str(rnd)] = {**res, "candidates": cands, "decided": now(),
                                                       "prompt_version": SUITE_PROMPT}
        for s in cands:
            STATE["designs"][s]["selected"] = s == res["winner"]
            STATE["designs"][s]["tier"] = res["tier"] if s == res["winner"] else None
        save_state()
    log(f"round {rnd}: winner {res['winner']} (tier {res['tier']}; hardness "
        + ", ".join(f"{s} {v:.1%}" for s, v in res["scores"].items()) + ")" + (" AUDIT: both have unresolved golden "
        "failures" if res["audit"] else ""))
    for s in cands:
        set_stage(s, "final" if s == res["winner"] else "not_selected")


def finish_solver(seed, solver, run_dir):
    fs = solver_state(seed, solver)
    rows = grade(run_dir, seed)
    if rows is not None:
        rows = regrade_timeouts(run_dir, seed)
    if rows is None:
        raise RuntimeError(f"grading {rel(run_dir)} did not finish")
    s = summarize_rows(rows)
    details = golden_details(run_dir, seed) if s["golden_fail"] else {}
    with STATE_LOCK:
        fs.update(dir=rel(run_dir), done=True, golden_detail=bool(details), **s)
        save_state()
    if s["n"]:
        log(f"{seed}: final {solver}: strict {s['strict']:.1%} partial {s['partial']:.1%} over {s['n']} suites")


def do_final(seed):
    st = D(seed)
    with STATE_LOCK:
        st.setdefault("final", {})
    jobs = [("terra", lambda: final_terra(seed)), ("opus", lambda: final_claude(seed, "opus")),
            ("fable", lambda: final_claude(seed, "fable"))]
    errors = []
    with ThreadPoolExecutor(3) as pool:
        futs = {name: pool.submit(fn) for name, fn in jobs}
        for name, f in futs.items():
            try:
                f.result()
            except Stopped:
                raise
            except Exception as e:
                errors.append(f"{name}: {type(e).__name__}: {e}")
                log(f"{seed}: final {name} error: {traceback.format_exc()[-600:]}")
    check_stop()
    if errors:
        step_failed(seed, "final", "; ".join(errors))
        return
    step_ok(seed, "final")
    try:
        cluster_spec_errors(seed)
    except Stopped:
        raise
    except Exception as e:
        log(f"{seed}: spec-error grouping failed: {e}")
    set_stage(seed, "done")
    write_report()


CLUSTER_PROMPT = """Below is the specification of a hardware block, then checks from independent test suites that FAILED on
the block's reference implementation (the implementation is ground truth for scoring). Each check has an id and the
solver that wrote it.

Group the failed checks that are about the same specified behavior: the same register, field, flag, output or event,
governed by the same spec rule, even when the checks exercise it in different ways (for example two checks that both
expect an output to change at a different cycle than the implementation does). Every id goes in at most one group; a
check that matches no other check is left out. Reply with only a JSON list in a ```json block:
[{{"behavior": "<one sentence, naming the spec section>", "ids": ["<id>", ...]}}]

## Specification

{spec}

## Failed checks

{items}
"""


def cluster_spec_errors(seed):
    st = D(seed)
    items, by_id = [], {}
    for solver, fs in st.get("final", {}).items():
        if not fs.get("golden_detail"):
            continue
        det = json.loads((REPO / fs["dir"] / "golden_detail.json").read_text())
        for tid, d in sorted(det.items()):
            for k, f in enumerate(d["failures"]):
                i = f"{solver}.{tid.split('#')[-1]}.{k}"
                by_id[i] = {"solver": solver, "suite": tid, "test": f["test"], "message": f["message"][:300]}
                ctx = "\n".join("    " + c for c in f["context"][-3:])
                items.append(f"[{i}] solver {solver}, test {f['test']}:\n{ctx}\n    -> {f['message'][:300]}")
    solvers = {v["solver"] for v in by_id.values()}
    if len(solvers) < 2:
        with STATE_LOCK:
            st["spec_error_groups"] = []
            save_state()
        return
    spec = (REPO / "designs" / seed / "spec.md").read_text()
    prompt = CLUSTER_PROMPT.format(spec=spec, items="\n\n".join(items[:120]))
    rec = claude_call(seed, "opus", prompt, kind="group golden failures", cwd=SOLVER_CWD, timeout=SOLVE_TIMEOUT,
                      tag="cluster", generator=False, system="You are an expert hardware verification engineer.")
    groups = []
    m = re.findall(r"```(?:json)?\s*\n(.*?)```", rec.get("result", ""), re.S)
    try:
        raw = json.loads(m[-1] if m else rec.get("result", ""))
        for g in raw:
            ids = [i for i in g.get("ids", []) if i in by_id]
            if len({by_id[i]["solver"] for i in ids}) >= 2:
                groups.append({"behavior": g.get("behavior", ""), "items": [by_id[i] | {"id": i} for i in ids]})
    except Exception as e:
        log(f"{seed}: could not parse the grouping answer: {e}")
        groups = None
    with STATE_LOCK:
        st["spec_error_groups"] = groups
        save_state()


def pipeline(seed, rnd, maker):
    try:
        with STATE_LOCK:
            st = STATE["designs"].setdefault(seed, {
                "round": rnd["round"], "maker": maker, "top": rnd["top"], "stage": "gen", "gen_calls": [],
                "versions": [], "gate_retries_phase": 0, "gate_retries_total": 0, "disputes_used": 0,
                "too_easy_used": 0, "final": {}, "notes": [], "crashes": 0})
            save_state()
        sb = ensure_sandbox(seed, rnd)
        if not st.get("next_prompt"):
            write_prompt(seed, "initial", (sb / "TASK.md").read_text())
        steps = {"gen": lambda: do_gen(seed, rnd, maker), "gate": lambda: do_gate(seed, rnd),
                 "install": lambda: do_install(seed, rnd), "probe": lambda: do_probe(seed),
                 "decide": lambda: do_decide(seed), "cprobe": lambda: do_cprobe(seed),
                 "select": lambda: do_select(seed), "final": lambda: do_final(seed)}
        while True:
            check_stop()
            stage = D(seed)["stage"]
            if stage in TERMINAL:
                log(f"{seed}: {stage}" + (f" ({D(seed).get('dropped_reason')})" if stage == "dropped" else ""))
                write_report()
                return
            order = ["gen", "gate", "install", "probe", "decide", "cprobe", "select", "final"]
            if MODE.stop_after and order.index(stage) > order.index(MODE.stop_after):
                log(f"{seed}: already past {MODE.stop_after} (at {stage}); stopping as asked")
                return
            try:
                steps[stage]()
                if MODE.stop_after == stage:
                    log(f"{seed}: stopping after {stage} as asked")
                    return
            except Stopped:
                raise
            except Exception:
                tb = traceback.format_exc()
                log(f"{seed}: CRASH in {stage}: {tb[-1500:]}")
                with STATE_LOCK:
                    D(seed)["crashes"] = D(seed).get("crashes", 0) + 1
                    n = D(seed)["crashes"]
                    save_state()
                if n >= MAX_STEP_FAILURES:
                    set_stage(seed, "dropped", dropped_reason=f"runner crashed {n} times (last in {stage}): "
                                                              f"{tb.strip().splitlines()[-1][:200]}")
                else:
                    sleep(60)
    except Stopped:
        log(f"{seed}: stopped ({STOP_REASON[0]})")


# ---------------------------------------------------------------- report
def pct(x):
    return "n/a" if x is None else f"{100 * x:.1f}"


def cell(fs):
    if not fs or not fs.get("n"):
        return "n/a"
    return f"{pct(fs['strict'])} / {pct(fs['partial'])} (n={fs['n']})"


REPORT_LOCK = threading.Lock()


def products_section(S):
    """Rounds decided by selection: both candidates, their probes with n and 95% intervals, winner and tier."""
    prods = S.get("products", {})
    if not prods:
        return []
    L = ["", "## Products (selection: Opus and Fable each made one candidate, the harder one was solved)", "",
         f"Probes and finals use solver prompt {SUITE_PROMPT}. Hardness = max(Terra pooled strict, cross-family "
         f"Claude probe strict); lower is harder; within {TIE_MARGIN:.0%} the lower Terra partial wins; hard tier "
         f"<= {HARD_FLOOR:.0%}. Terra probes: {MODE.probe_samples} suites, one more {MODE.probe_samples} when pooled "
         f"strict is {REPROBE_BAND[0]:.0%} to {REPROBE_BAND[1]:.0%}; Claude probe ({CLAUDE_PROBE_SAMPLES} suites, "
         f"the model that did not make it) when Terra pooled strict <= {CLAUDE_PROBE_GATE:.0%}.", "",
         "| round | candidate | version | Terra probe strict (n, 95% interval) | Terra partial | Claude probe strict (model, n) "
         "| hardness | result |", "|---|---|---|---|---|---|---|---|"]
    for rnd, pr in sorted(prods.items(), key=lambda kv: int(kv[0])):
        for seed, c in pr.get("candidates", {}).items():
            ver = S["designs"][seed]["versions"][-1]
            t = pooled(ver)
            ci = interval(t["scores"])
            cp = ver.get("cprobe")
            res = (f"**winner, {pr['tier']}**" if seed == pr.get("winner") else "not selected") + (
                ", unresolved golden failures" if c.get("unresolved") else "")
            L.append(f"| {rnd} | {seed} | v{ver['v']} | {pct(t['strict'])} (n={t['n']}"
                     + (f", {pct(ci[0])} to {pct(ci[1])})" if ci else ")") + f" | {pct(t['partial'])} | "
                     + (f"{pct(cp['strict'])} ({cp['model']}, n={cp['n']})" if cp and cp.get("n") else "skipped")
                     + f" | {pct(pr['scores'].get(seed))} | {res} |")
        if pr.get("audit"):
            L.append(f"| {rnd} | | | | | | | AUDIT before reporting: both candidates have unresolved golden failures |")
    return L


def write_report():
    with REPORT_LOCK:
        _write_report()


def _write_report():
    if MODE.name != "run":
        path = EXP / "REPORT_smoke.md"
    else:
        path = EXP / "REPORT.md"
    with STATE_LOCK:
        S = json.loads(json.dumps(STATE))
    designs = S.get("designs", {})
    calls = [json.loads(l) for l in (EXP / "calls.jsonl").read_text().splitlines()] if (EXP / "calls.jsonl").exists() else []
    calls = [c for c in calls if c.get("mode") == MODE.name]
    L = [f"# AI-generated designs, cross-solved ({'smoke test' if MODE.name != 'run' else 'overnight run'})", "",
         f"Started {S.get('started')}, report written {now()}. "
         + (f"Run STOPPED: {S['stopped']['reason']} ({S['stopped']['at']})." if S.get("stopped") else
            "All rounds finished." if designs and all(d["stage"] in TERMINAL for d in designs.values())
            and len(designs) == 2 * len(ROUNDS) else "Run in progress or not finished."),
         "", "Scores are strict / partial % caught of 40 hidden bugs, mean over the suites (n). "
         + (S["audit"]["summary"] if S.get("audit") else
            "All results are unaudited: a low score is not trusted until its failures are checked."), "",
         "| design | made by | lines | gate retries | regenerations (disputes, too easy) | caught bugs (bug tasks) "
         "| probe strict % by version | Opus | Fable | Terra |", "|---|---|---|---|---|---|---|---|---|---|"]
    for seed, d in designs.items():
        v = d["versions"][-1] if d.get("versions") else {}
        probes = "; ".join(f"v{x['v']}: " + ", ".join(pct(p["strict"]) for p in x["probes"]) for x in d.get("versions", [])
                           if x["probes"]) or "n/a"
        f = d.get("final", {})
        status = "" if d["stage"] == "done" else f" ({d['stage']})"
        L.append(f"| {seed}{status} | {d['maker']} | {v.get('lines', 'n/a')} | {d.get('gate_retries_total', 0)} "
                 f"| {d.get('disputes_used', 0)}, {d.get('too_easy_used', 0)} | {v.get('caught', 'n/a')} ({v.get('pool', 'n/a')}) "
                 f"| {probes} | {cell(f.get('opus'))} | {cell(f.get('fable'))} | {cell(f.get('terra'))} |")
    L += products_section(S)
    L += ["", "## Own design vs the other model's design", ""]
    for solver in ("opus", "fable"):
        own = [d["final"][solver]["strict"] for d in designs.values() if d["maker"] == solver
               and d.get("final", {}).get(solver, {}).get("n")]
        other = [d["final"][solver]["strict"] for d in designs.values() if d["maker"] != solver
                 and d.get("final", {}).get(solver, {}).get("n")]
        mean = lambda xs: sum(xs) / len(xs) if xs else None
        pc = lambda x: "n/a" if x is None else f"{pct(x)}%"
        L.append(f"- {solver.capitalize()} as solver: own designs {pc(mean(own))} strict over {len(own)} design(s), "
                 f"the other model's designs {pc(mean(other))} over {len(other)}.")
        for d_seed, d in designs.items():
            fs = d.get("final", {}).get(solver, {})
            if fs.get("n"):
                L.append(f"  - {d_seed} ({'own' if d['maker'] == solver else 'other'}): {pct(fs['strict'])}% strict, "
                         f"{pct(fs['partial'])}% partial, suites {fs['scores']}")
    hard = [s for s, d in designs.items() if d.get("final", {}).get("terra", {}).get("n")
            and d["final"]["terra"]["strict"] < 0.5]
    L += ["", "## Hard designs (Terra final strict mean under 50%)", "",
          ", ".join(f"{s} ({pct(designs[s]['final']['terra']['strict'])}%)" for s in hard) or "none so far"]
    L += ["", "## Likely spec errors" + (" (flagged during the run, then audited)" if S.get("audit") else " (unaudited)"), "",
          "Checks that failed on the golden design for 2 or more solvers on the same behavior (grouped by an Opus "
          "call over the failing checks; verify before trusting any of it)."]
    if S.get("audit"):
        L += ["", S["audit"]["spec_errors"], ""]
    for s, d in designs.items():
        groups = d.get("spec_error_groups")
        if groups is None and d.get("stage") == "done":
            L.append(f"- {s}: grouping failed; see golden_detail.json in each final run dir")
        for g in groups or []:
            L.append(f"- {s}: {g['behavior']}")
            for it in g["items"][:6]:
                L.append(f"  - {it['solver']} {it['suite']} `{it['test']}`: {it['message'][:220]}")
    L += ["", "## Dropped designs", ""]
    dropped = [f"- {s}: {d.get('dropped_reason')}" for s, d in designs.items() if d["stage"] == "dropped"]
    L += dropped or ["none"]
    notes = [f"- {s}: {n}" for s, d in designs.items() for n in d.get("notes", [])] + [f"- {n}" for n in S.get("notes", [])]
    if notes:
        L += ["", "## Notes", ""] + notes
    runs = []
    for c in sorted(MODE.results.rglob("config.json")):
        try:
            if json.loads(c.read_text()).get("model") == TERRA:
                runs.append(c.parent)
        except ValueError:
            pass
    rowsets = {r: read_rows(r / "answers.jsonl") for r in runs}
    ok_cost = sum(x.get("cost", 0) for rs in rowsets.values() for x in rs if x["status"] != "error")
    err_rows = [x for rs in rowsets.values() for x in rs if x["status"] == "error"]
    unrec = S.get("terra_unrecorded", 0.0)
    L += ["", f"## Terra spend (this run: {rel(MODE.results)})", "",
          f"${ok_cost + sum(x.get('cost', 0) for x in err_rows) + unrec:.2f} counted against the ${TERRA_CAP:.0f} cap, at "
          f"$2/$10 per 1M tokens in/out (twice the list price): answered requests ${ok_cost:.2f}; failed requests "
          f"charged at their worst case ${sum(x.get('cost', 0) for x in err_rows):.2f} ({len(err_rows)} rows); asks "
          f"killed before finishing ${unrec:.2f} (granted, not recorded)."
          + (f" Terra was paused: {S['terra_paused']}." if S.get("terra_paused") else ""),
          "", "Per run: " + "; ".join(f"{rel(r)} ${sum(x.get('cost', 0) for x in rs):.3f}" for r, rs in rowsets.items())]
    L += ["", "## Claude usage", "", "Generator calls:", "",
          "| design | call | model | minutes | input tokens (incl. cache) | output tokens | turns | ok |",
          "|---|---|---|---|---|---|---|---|"]
    for c in calls:
        if c["tag"].startswith("gen_"):
            L.append(f"| {c['seed']} | {c['name']} | {c['model']} | {c['minutes']} | {c['input_tokens']:,} "
                     f"| {c['output_tokens']:,} | {c['num_turns']} | {'yes' if c['ok'] else 'TIMEOUT' if c['timed_out'] else 'no'} |")
    agg = defaultdict(list)
    for c in calls:
        if c["tag"].startswith("solve_"):
            agg[(c["seed"], c["model"])].append(c)
    L += ["", "Solver calls (each row is one design and model; every call is in calls.jsonl):", "",
          "| design | model | calls | failed | minutes mean / max | input tokens mean | output tokens mean |",
          "|---|---|---|---|---|---|---|"]
    for (s, m), cs in sorted(agg.items()):
        ok = [c for c in cs if c["ok"]]
        mm = [c["minutes"] for c in ok] or [0]
        L.append(f"| {s} | {m} | {len(cs)} | {len(cs) - len(ok)} | {sum(mm) / len(mm):.1f} / {max(mm):.1f} "
                 f"| {sum(c['input_tokens'] for c in ok) // max(len(ok), 1):,} | {sum(c['output_tokens'] for c in ok) // max(len(ok), 1):,} |")
    other = [c for c in calls if not c["tag"].startswith(("gen_", "solve_"))]
    if other:
        L.append(f"\nOther calls (failure grouping): {len(other)}, {sum(c['minutes'] for c in other):.1f} minutes.")
    L.append(f"\nPlan usage-limit waits: {S.get('limit_waits', 0)} of {MAX_LIMIT_WAITS}.")
    sb = "/<sandbox>"
    L += ["", "## Exact flags", "",
          "Generator (cwd = the sandbox, prompt on stdin):", "", "```",
          shlex.join(generator_cmd("opus", MODE.gen_effort, Path(sb))).replace(MODELS["opus"], "<claude-opus-5-5|claude-fable-5-2>"),
          "```", "",
          "Solver (cwd = an empty folder, prompt from run_testgen.build_prompt on stdin):", "", "```",
          shlex.join(solver_cmd("opus")).replace(MODELS["opus"], "<model>"), "```", "",
          "Both run with a clean environment: HOME, USER, LOGNAME, TMPDIR, LANG, SHELL, PATH, "
          "CLAUDE_CODE_DISABLE_AUTO_MEMORY=1, CLAUDE_CODE_NO_MODEL_FALLBACK=1, CLAUDE_CODE_DISABLE_REFUSAL_FALLBACK=1; "
          "generators also BASH_DEFAULT_TIMEOUT_MS=BASH_MAX_TIMEOUT_MS=1500000 and CLAUDE_CODE_DISABLE_BACKGROUND_TASKS=1. "
          "Generator check.sh runs use 6 parallel simulations, the runner's gates 8.", "",
          "Changes from RUN_OVERNIGHT.md, all found in the smoke test or before it:",
          "- `--model fable` resolves to claude-fable-5-1 in this Claude Code version (2.1.301); `--model "
          "claude-fable-5-2` reaches Fable 5.2, so it is used, and every call's modelUsage is checked (the run stops "
          "on a mismatch).",
          "- Sandboxes are in /Users/Shared/rtl-env-gen/sandboxes (experiments/gen_designs/sandboxes links there): "
          "Claude Code always asks before writing under /Users/swarchisk./ (trailing dot), and in -p mode that is a "
          "denial, so a generator in the repo could not write files.",
          "- `--allowedTools` also lists Read,Write,Edit (dontAsk otherwise denies every write); `--restricted` keeps "
          "them inside the sandbox. check.sh and TASK.md are denied to Write/Edit and carry the macOS uchg flag.",
          "- The installed RTL is designs/<seed>/<top>.v (build_tasks.py reads <top>.v), copied from <seed>.v.",
          "- A probe is repeated after a SPEC DISPUTES retry, so the too-easy decision uses the current design.",
          "- Solver calls time out after 40 minutes, not 20 (the same deadline Terra's requests get in llm.py): the "
          "smoke test's Fable suite took 16.3 minutes at medium effort (100k output tokens), so 20 would have cut many "
          "Fable suites on larger designs. A solver call that times out gets one more try.",
          "- Each sandbox's examples/ also has diff_format.md, a reference of every diff.json field the checker reads "
          "(TASK.md asks for phases, rules and timeouts, which examples/diff.json does not show; the smoke-test "
          "generator could not find the phases format).",
          "- The gate's self-check also fails when a compared output is X or Z (TASK.md bans behavior that depends "
          "on undefined values).",
          "- Solvers see, besides SYSTEM and the prompt: Claude Code's one-line SDK identity before SYSTEM, the "
          "account email, and a short environment block (cwd, platform, date)."]
    path.write_text("\n".join(L) + "\n")


# ---------------------------------------------------------------- main
def cleanup_stale():
    """Kill process groups and containers left by an earlier runner of the same mode, and count the reservations of
    Terra asks that runner left unfinished (killed or rebooted: their in-flight requests may be billed)."""
    for name in list(STATE.get("terra_inflight", {})):
        settle_ask(name, clean=False)
    for pid, what in list(STATE.get("running_pgids", {}).items()):
        try:
            os.killpg(int(pid), signal.SIGTERM)
            log(f"killed leftover process group {pid} ({what})")
        except (ProcessLookupError, PermissionError):
            pass
    STATE["running_pgids"] = {}
    kill_containers()


def runner_alive():
    try:
        with open(LOCK_PATH, "a+") as f:
            fcntl.flock(f, fcntl.LOCK_SH | fcntl.LOCK_NB)
        return False
    except OSError:
        return True


def main():
    global MODE, LOCK_FD, RUN_RESULTS, MAX_LIMIT_WAITS
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=["run", "smoke", "report", "status"])
    ap.add_argument("--stop-after", choices=["gen", "gate", "install", "probe"])
    ap.add_argument("--smoke", action="store_true", help="report/status for the smoke test")
    ap.add_argument("--run-results", default=RUN_RESULTS,
                    help=f"name of this run: results/gen/<name>, and per-run counters (limit waits) start fresh "
                         f"the first time a name is used (default {RUN_RESULTS})")
    ap.add_argument("--max-limit-waits", type=int, default=MAX_LIMIT_WAITS,
                    help=f"30-minute plan usage-limit waits before the run stops (default {MAX_LIMIT_WAITS})")
    a = ap.parse_args()
    RUN_RESULTS, MAX_LIMIT_WAITS = a.run_results, a.max_limit_waits
    if a.cmd in ("run", "smoke"):      # one runner at a time (they share the Terra ledger and the Claude limit)
        LOCK_FD = open(LOCK_PATH, "a+")
        try:
            fcntl.flock(LOCK_FD, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            sys.exit(f"another runner is running (it holds {LOCK_PATH}); not starting a second one")
    MODE = Mode("smoke" if a.cmd == "smoke" or a.smoke else "run")
    MODE.stop_after = a.stop_after
    if MODE.state_path.exists():
        STATE.update(json.loads(MODE.state_path.read_text()))
    STATE.setdefault("designs", {})
    if a.cmd == "report":
        write_report()
        print(f"wrote {'REPORT.md' if MODE.name == 'run' else 'REPORT_smoke.md'}")
        return
    if a.cmd == "status":
        for s, d in STATE["designs"].items():
            sel = "" if "selected" not in d else f" selected={d['selected']}" + (f" tier={d['tier']}" if d.get("tier") else "")
            print(f"{s:<14} {d['stage']:<12} calls {len(d['gen_calls'])} versions {len(d['versions'])} "
                  f"gate retries {d.get('gate_retries_total', 0)} disputes {d['disputes_used']} easy {d['too_easy_used']}{sel}")
        print(f"runner alive: {runner_alive()} (last pid {STATE.get('runner_pid')}); Terra counted ${LEDGER.spent():.2f} "
              f"of ${TERRA_CAP:.2f} this run ({rel(MODE.results)}), available ${LEDGER.available():.2f}; "
              f"limit waits {STATE.get('limit_waits', 0)}; stopped: {STATE.get('stopped')}; "
              f"paid Fable ${fable_api_spent():.2f} of ${FABLE_API_CAP:.2f}")
        return
    try:
        os.setsid()          # own session: survives the terminal or app that launched it
    except OSError:
        pass
    keep_awake = subprocess.Popen(["caffeinate", "-i", "-w", str(os.getpid())], start_new_session=True)
    STATE.pop("stopped", None)
    STATE.setdefault("started", now())
    if MODE.name == "run" and RUN_RESULTS not in STATE.get("runs", {}):
        old = {k: STATE.pop(k) for k in ("terra_unrecorded", "terra_error_rows", "terra_paused", "limit_waits")
               if k in STATE}
        STATE.setdefault("runs", {})[RUN_RESULTS] = {"started": now(), "previous_night_counters": old}
    STATE["runner_pid"] = os.getpid()
    try:
        preflight()
        cleanup_stale()
    except Stopped:
        log(f"runner {MODE.name} could not start: {STOP_REASON[0]}")
        write_report()
        return
    save_state()
    log(f"runner {MODE.name} started (pid {os.getpid()})")

    def on_signal(signum, frame):
        threading.Thread(target=stop_run, args=(f"signal {signum}",), daemon=False).start()

    signal.signal(signal.SIGTERM, on_signal)
    signal.signal(signal.SIGINT, on_signal)

    if MODE.name == "smoke":
        jobs = [[("gen_smoke2", ROUNDS[0], "opus")]]
    else:      # every unfinished round at once (rounds 1-3 finished on 2026-11-10)
        todo = [r for r in ROUNDS if not all(STATE["designs"].get(f"gen_r{r['round']}_{m}", {}).get("stage") in TERMINAL
                                             for m in ("opus", "fable"))]
        jobs = [[(f"gen_r{r['round']}_{m}", r, m) for r in todo for m in ("opus", "fable")]]
    for round_jobs in jobs:
        if STOP.is_set():
            break
        threads = [threading.Thread(target=pipeline, args=j, name=j[0]) for j in round_jobs]
        for t in threads:
            t.start()
        while any(t.is_alive() for t in threads):
            for t in threads:
                t.join(timeout=5)
        if MODE.stop_after:
            break
    if STOP.is_set():
        kill_children()                # idempotent; the signal thread may still be on its way
    write_report()
    log(f"runner {MODE.name} finished" + (f" (stopped: {STOP_REASON[0]})" if STOP.is_set() else ""))


if __name__ == "__main__":
    main()
