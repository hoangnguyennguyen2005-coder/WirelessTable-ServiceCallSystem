"""PBL4 – UT-10, UT-11, UT-12: data evidence (input -> output -> database -> event log).

Khong sua code du an. Script goi truc tiep lop Service/Store cua nhanh test-v2 voi CSDL tam
va dong ho dieu khien, in ra TUNG frame vao, TUNG frame ra, bang requests/outbox va nhat ky
su kien truoc/sau moi buoc, roi so sanh voi ket qua ky vong cua phieu logbook.

Chay tai thu muc goc du an (Windows):
    .\\.venv\\Scripts\\python.exe evidence\\cong-cu\\bang_chung_du_lieu.py
    .\\.venv\\Scripts\\python.exe evidence\\cong-cu\\bang_chung_du_lieu.py --ut 11
Ket qua: evidence\\UT-10\\du-lieu\\, evidence\\UT-11\\du-lieu\\, evidence\\UT-12\\du-lieu\\
(file .log + cac bang .csv mo duoc bang Excel + file .sqlite3 de mo bang DB Browser).
"""

import argparse
import csv
import io
import json
import os
import platform
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import uuid4

ROOT = Path.cwd()
if not (ROOT / "backend" / "app").is_dir():
    sys.exit("Hay chay lenh nay tai thu muc goc du an (thu muc co backend/ va evidence/).")
sys.path.insert(0, str(ROOT / "backend"))
# app.main tao ung dung mac dinh khi import: tro vao thu muc tam, khong dung data/ that.
os.environ["PBL_DATA_DIR"] = tempfile.mkdtemp(prefix="pbl4-evidence-")
os.environ["PBL_MODE"] = "simulation"
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

from app.db.store import Store  # noqa: E402
from app.domain.models import Action, DeviceEvent, DomainError  # noqa: E402
from app.domain.service import Service, iso  # noqa: E402

LOCAL = timezone(timedelta(hours=7))
# Controlled clock: 01/12/2026 09:00:00 +07:00. Labelled as simulated time in every log.
T0 = datetime(2026, 12, 1, 9, 0, 0, tzinfo=LOCAL).timestamp()
STAFF_DEVICE = {1: 101, 2: 102}


# ============================================================== recording helpers
class Clock:
    def __init__(self, now=T0):
        self.now = now

    def __call__(self):
        return self.now


class Recorder:
    """Writes every line to the console and to the evidence log."""

    def __init__(self, path):
        self.path = path
        self.file = open(path, "w", encoding="utf-8", newline="\n")
        self.passed = self.failed = 0
        self.row_pass = self.row_fail = 0
        self.rows = []
        self.started = time.perf_counter()

    def __call__(self, text=""):
        stamp = f"+{time.perf_counter() - self.started:08.3f}s "
        for line in str(text).split("\n"):
            out = stamp + line if line else ""
            print(out)
            self.file.write(out + "\n")

    def section(self, title):
        self("")
        self("=" * 100)
        self(title)
        self("=" * 100)

    def sub(self, title):
        self("")
        self(f"-- {title}")

    def check(self, label, expected, actual, ok=None):
        ok = (expected == actual) if ok is None else ok
        if ok:
            self.passed += 1
            self.row_pass += 1
        else:
            self.failed += 1
            self.row_fail += 1
        self(f"{'PASS' if ok else 'FAIL'} {label} | expected={fmt(expected)} | actual={fmt(actual)}")
        return ok

    def start_row(self, number, action, expected):
        self.row_pass = self.row_fail = 0
        self.section(f"ROW {number} | Action/input: {action}")
        self(f"Expected: {expected}")

    def end_row(self, number):
        result = "PASS" if self.row_fail == 0 else "FAIL"
        self("")
        self(f"ROW {number} RESULT: {result} ({self.row_pass} checks passed, {self.row_fail} failed)")
        self.rows.append((number, result, self.row_pass, self.row_fail))

    def close(self):
        self.file.close()


def fmt(value):
    if isinstance(value, float):
        return f"{value:.3f}"
    if isinstance(value, (list, tuple)) and len(value) > 30:
        return f"[{len(value)} items: {', '.join(map(str, value[:6]))}, ...]"
    return str(value)


def short(request_id):
    return (request_id or "-")[:8]


def clock_text(ts):
    """HH:MM:SS.mmm of the central clock (Asia/Ho_Chi_Minh)."""
    return "-" if ts is None else iso(ts)[11:23]


def table(log, rows, columns):
    """Fixed-width text table: columns = [(header, function(row))]."""
    cells = [[h for h, _ in columns]] + [
        ["-" if (v := f(r)) is None or v == "" else str(v) for _, f in columns] for r in rows
    ]
    widths = [max(len(c[i]) for c in cells) for i in range(len(columns))]
    for n, line in enumerate(cells):
        log("  " + " | ".join(c.ljust(w) for c, w in zip(line, widths)))
        if n == 0:
            log("  " + "-+-".join("-" * w for w in widths))
    if not rows:
        log("  (no rows)")


def dump_requests(log, svc, title="DB table requests", where="1=1", args=()):
    rows = svc.store.read(f"SELECT * FROM requests WHERE {where} ORDER BY seq", args)
    log.sub(title + f" ({len(rows)} rows)")
    table(
        log,
        rows,
        [
            ("seq", lambda r: r["seq"]),
            ("table", lambda r: r["table_id"]),
            ("category", lambda r: r["category"]),
            ("state", lambda r: r["state"]),
            ("dispatch", lambda r: svc.stage(r)),
            ("registered_at", lambda r: clock_text(r["received_at"])),
            ("ack_at", lambda r: clock_text(r["acknowledged_at"])),
            ("staff", lambda r: r["staff_id"]),
            ("asg_rev", lambda r: r["assignment_revision"]),
            ("delivered_at", lambda r: clock_text(r["delivered_at"])),
            ("accepted_at", lambda r: clock_text(r["accepted_at"])),
            ("completed_at", lambda r: clock_text(r["completed_at"])),
            ("overdue_at", lambda r: clock_text(r["reminded_at"])),
            ("led_rev", lambda r: r["led_revision"]),
            ("ver", lambda r: r["version"]),
            ("request_id", lambda r: short(r["id"])),
        ],
    )
    return rows


def dump_events(log, svc, title="DB table events (event record)", after_id=0):
    rows = svc.store.read(
        "SELECT * FROM events WHERE id>? ORDER BY id", (after_id,)
    )
    log.sub(title + f" ({len(rows)} rows)")
    table(
        log,
        rows,
        [
            ("id", lambda e: e["id"]),
            ("time (+07:00)", lambda e: clock_text(e["received_at"])),
            ("type", lambda e: e["type"]),
            ("result", lambda e: e["result"]),
            ("table", lambda e: e["table_id"]),
            ("cat", lambda e: e["category"]),
            ("seq", lambda e: e["request_seq"]),
            ("request_id", lambda e: short(e["request_id"])),
            ("staff", lambda e: e["staff_id"]),
            ("actor", lambda e: e["actor"]),
            ("reason/detail", lambda e: e["reason"]),
        ],
    )
    return rows


def dump_outbox(log, svc, title="DB table outbox (commands owed to devices)", where="1=1", args=()):
    rows = svc.store.read(f"SELECT rowid,* FROM outbox WHERE {where} ORDER BY rowid", args)
    log.sub(title + f" ({len(rows)} rows)")
    table(
        log,
        rows,
        [
            ("rowid", lambda o: o["rowid"]),
            ("channel", lambda o: o["channel"]),
            ("target", lambda o: o["target"]),
            ("type", lambda o: o["type"]),
            ("rev", lambda o: o["revision"]),
            ("status", lambda o: o["status"]),
            ("attempts", lambda o: o["attempts"]),
            ("led", lambda o: json.loads(o["payload"])["payload"].get("led")),
            ("request_id", lambda o: short(o["request_id"])),
            ("command_id", lambda o: short(o["command_id"])),
        ],
    )
    return rows


def last_event_id(svc):
    return svc.store.read("SELECT COALESCE(MAX(id),0) AS n FROM events")[0]["n"]


def count(svc, kind, request_id=None):
    sql, args = "SELECT COUNT(*) AS n FROM events WHERE type=?", [kind]
    if request_id:
        sql += " AND request_id=?"
        args.append(request_id)
    return svc.store.read(sql, args)[0]["n"]


def save_tables(svc, folder, prefix):
    """CSV copies of the database tables for Excel, with readable +07:00 times."""
    folder.mkdir(parents=True, exist_ok=True)
    for name in ("requests", "events", "outbox", "assignments"):
        rows = svc.store.read(f"SELECT * FROM {name} ORDER BY rowid")
        path = folder / f"{prefix}_{name}.csv"
        with open(path, "w", encoding="utf-8-sig", newline="") as f:
            if not rows:
                f.write("(empty)\n")
                continue
            columns = list(rows[0])
            extra = [c for c in columns if c.endswith("_at") and c not in ("expires_at", "next_at")]
            writer = csv.writer(f)
            writer.writerow(columns + [c + "_iso" for c in extra])
            for r in rows:
                writer.writerow([r[c] for c in columns] + [iso(r[c]) if r[c] else "" for c in extra])


def copy_db(svc, folder, name):
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / name
    if target.exists():
        target.unlink()
    src = sqlite3.connect(svc.store.path)
    dst = sqlite3.connect(target)
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()


# ============================================================== frame builders
def call(node=1, token=1, boot=123, category="SERVICE", event_id=None, venue=1):
    return DeviceEvent(
        venue_id=venue, message_type="CALL", event_id=event_id or uuid4().hex[:16],
        node_id=node, boot_id=boot, call_token=token, payload=dict(category=category),
    )


def frame(kind, node=1, token=1, boot=123, event_id=None, payload=None, venue=1):
    return DeviceEvent(
        venue_id=venue, message_type=kind, event_id=event_id or uuid4().hex[:16],
        node_id=node, boot_id=boot, call_token=token, payload=payload or {},
    )


def staff(kind="STAFF_POLL", staff_id=1, boot=777, request=None, revision=None, **payload):
    if request is not None:
        payload.setdefault("assignment_revision", revision or request["assignment_revision"])
    return DeviceEvent(
        venue_id=1, message_type=kind, event_id=uuid4().hex[:16],
        node_id=STAFF_DEVICE[staff_id], boot_id=boot,
        request_id=request["id"] if request else None, payload=payload,
    )


def act(version, **kwargs):
    return Action(expected_version=version, idempotency_key=uuid4().hex, **kwargs)


def tx_text(e):
    p = e.payload.model_dump(exclude_none=True)
    who = f"staff_device={e.node_id}" if e.message_type.startswith("STAFF") else f"table_node={e.node_id}"
    extra = f" request={short(e.request_id)}" if e.request_id else ""
    return (
        f"TX {e.message_type} venue={e.venue_id} {who} boot={e.boot_id} token={e.call_token}"
        f"{extra} event_id={e.event_id} payload={json.dumps(p, ensure_ascii=False)}"
    )


def rx_text(f):
    p = dict(f.get("payload") or {})
    return (
        f"RX {f['message_type']} -> node={f['node_id']} request={short(f.get('request_id'))} "
        f"command={short(f.get('command_id'))} payload={json.dumps(p, ensure_ascii=False)}"
    )


def send(log, svc, e, label=None):
    """Device frame in, every reply frame out, exactly as the gateway would see them."""
    if label:
        log(f"[{label}]")
    log(f"  t={clock_text(svc.clock())} " + tx_text(e))
    frames = svc.exchange(e)
    if not frames:
        log("  RX (nothing returned to the device)")
    for f in frames:
        log("  " + rx_text(f))
    return frames


def rid_of(frames):
    """Request ID from the CALL_RECEIPT among the frames returned to the table."""
    return next(f for f in frames if f["message_type"] == "CALL_RECEIPT")["request_id"]


def manager(log, svc, request, kind, **kwargs):
    a = act(request["version"], **kwargs)
    log(
        f"  t={clock_text(svc.clock())} WEB {kind} request={short(request['id'])} "
        f"expected_version={a.expected_version} {json.dumps(kwargs) if kwargs else ''}"
    )
    try:
        r = svc.action(request["id"], kind, a)
        log(f"  -> 200 state={r['state']} dispatch={svc.stage(r)} staff={r['staff_id']} version={r['version']}")
        return r, None
    except DomainError as error:
        log(f"  -> {error.status} rejected: {error.reason}")
        return None, error


def get(svc, request_id):
    return svc.detail(request_id)["request"]


def new_service(folder, name, clock=None, **kwargs):
    path = folder / name
    for suffix in ("", "-wal", "-shm"):
        p = Path(str(path) + suffix)
        if p.exists():
            p.unlink()
    clock = clock or Clock()
    return Service(Store(str(path), True), clock, **kwargs), clock


def header(log, ut, title, scope, run_id):
    commit = branch = "unknown"
    try:
        commit = subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True, cwd=ROOT).stdout.strip() or commit
        branch = subprocess.run(["git", "rev-parse", "--abbrev-ref", "HEAD"], capture_output=True, text=True, cwd=ROOT).stdout.strip() or branch
        dirty = subprocess.run(["git", "status", "--porcelain", "backend"], capture_output=True, text=True, cwd=ROOT).stdout.strip()
    except OSError:
        dirty = ""
    log(f"PBL4 {ut} | {title}")
    log(f"Run ID: {run_id}")
    log(f"Branch {branch}, commit {commit}" + (" (backend has local changes!)" if dirty else " (backend unchanged)"))
    log(f"Started: {datetime.now(LOCAL).isoformat(timespec='seconds')}")
    log(f"Host: {platform.platform()} | Python {platform.python_version()}")
    log("Method: evidence/cong-cu/bang_chung_du_lieu.py drives the unmodified central Service/Store")
    log("        (backend/app) with a temporary SQLite database. Every device frame sent (TX), every")
    log("        frame returned (RX), the database rows and the event record are printed before/after.")
    log(f"Controlled clock: starts {iso(T0)} (simulated time, not wall-clock time).")
    log(f"Scope: {scope}")


# ================================================================ UT-10
def ut10(log, out):
    header(
        log, "UT-10", "Central admission FIFO and de-duplication",
        "central workflow service only; no radio, gateway or UI. Frames are built as the USB gateway delivers them.",
        log.run_id,
    )

    # ------------------------------------------------------------ row 1
    log.start_row(
        1, "Admit 24 distinct table registrations with equal wall-clock timestamps.",
        "24 unique active request IDs; monotonic acceptance sequence resolves FIFO without timestamp tie ambiguity.",
    )
    svc, clock = new_service(out, "UT10_R1.sqlite3")
    order = [7, 3, 24, 1] + [n for n in range(1, 25) if n not in (7, 3, 24, 1)]
    log(f"Admission order (table nodes): {order}")
    log(f"Clock is NOT advanced: all 24 CALL frames arrive at {iso(clock.now)}.")
    log.sub("INPUT -> OUTPUT (24 CALL frames, one per table)")
    ids = []
    for n in order:
        frames = send(log, svc, call(node=n, token=n, category="BILL" if n % 2 else "SERVICE"))
        ids.append(rid_of(frames))
    dump_requests(log, svc, "DB table requests after admission")
    queue = svc.snapshot()["requests"]
    log.sub("Manager queue as served to the dashboard (Service.snapshot()['requests'], top = first served)")
    table(log, list(enumerate(queue, 1)), [
        ("position", lambda x: x[0]), ("seq", lambda x: x[1]["seq"]), ("table", lambda x: x[1]["table_id"]),
        ("category", lambda x: x[1]["category"]), ("registered_at (epoch)", lambda x: f"{x[1]['received_at']:.3f}"),
        ("request_id", lambda x: short(x[1]["id"]))])
    log.sub("Check")
    log.check("24 unique request IDs", 24, len(set(ids)))
    log.check("distinct registration timestamps (tie)", 1, len({r["received_at"] for r in queue}))
    log.check("acceptance sequence 1..24", list(range(1, 25)), [r["seq"] for r in queue])
    log.check("queue order (table) = admission order", order, [r["table_id"] for r in queue])
    log.check("all states REGISTERED", {"REGISTERED"}, {r["state"] for r in queue})
    log.check("REGISTERED events", 24, count(svc, "REGISTERED"))
    save_tables(svc, out, "UT10_R1")
    copy_db(svc, out, "UT10_R1_result.sqlite3")
    log.end_row(1)

    # ------------------------------------------------------------ row 2
    log.start_row(
        2, "Replay attempts; send another category from a table already active.",
        "No second active entry or overwritten category; original ID/time/order preserved.",
    )
    svc, clock = new_service(out, "UT10_R2.sqlite3")
    first = call(node=1, token=1, category="BILL", event_id="ut10-r2-bill")
    log.sub("Step 2.1 Table 01 registers BILL")
    frames = send(log, svc, first)
    rid = rid_of(frames)
    original = get(svc, rid)
    dump_requests(log, svc, "requests (before replays)")

    clock.now += 30
    log.sub("Step 2.2 +30 s: Table 01 sends SERVICE (other category, new call token) while BILL is active")
    send(log, svc, call(node=1, token=2, category="SERVICE"))
    clock.now += 5
    log.sub("Step 2.3 +35 s: the same BILL frame is replayed (same event_id, node did not see the receipt)")
    send(log, svc, first)
    clock.now += 5
    log.sub("Step 2.4 +40 s: central application restarts (new Service object on the same DB file), BILL replayed")
    svc = Service(Store(svc.store.path, True), clock)
    send(log, svc, first)
    log.sub("Step 2.5 8 concurrent copies of a new BILL attempt (token 3) from Table 01 (4 threads)")
    results = []
    lock = threading.Lock()

    def worker(i):
        e = call(node=1, token=3, category="BILL")
        r = svc.event(e)
        with lock:
            results.append((i, e.event_id, r["request_id"]))

    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(worker, range(8)))
    for i, eid, got in sorted(results):
        log(f"  thread copy {i + 1}: event_id={eid} -> request {short(got)}")
    after = dump_requests(log, svc, "requests (after all replays)")
    dump_events(log, svc)
    log.sub("Check (before vs after)")
    a = after[0]
    log.check("active requests for Table 01", 1, len(after))
    log.check("request ID unchanged", short(original["id"]), short(a["id"]))
    log.check("category still BILL (SERVICE ignored)", "BILL", a["category"])
    log.check("registration time unchanged", clock_text(original["received_at"]), clock_text(a["received_at"]))
    log.check("sequence unchanged", 1, a["seq"])
    log.check("all 8 concurrent copies -> same ID", {short(rid)}, {short(x[2]) for x in results})
    log.check("REGISTERED events", 1, count(svc, "REGISTERED"))
    log.check("DUPLICATE events (1 SERVICE + 2 replays + 8 copies)", 11, count(svc, "DUPLICATE"))
    ignored = svc.store.read("SELECT reason FROM events WHERE type='DUPLICATE' ORDER BY id LIMIT 1")[0]["reason"]
    log.check("SERVICE attempt recorded as ignored", "CALL:active_request_exists:ignored_SERVICE", ignored)
    save_tables(svc, out, "UT10_R2")
    copy_db(svc, out, "UT10_R2_result.sqlite3")
    log.end_row(2)

    # ------------------------------------------------------------ row 3
    log.start_row(
        3, "Complete current request and admit a new one for that table. Replay old completion/state.",
        "New request receives new ID; old command cannot close or reactivate it.",
    )
    svc, clock = new_service(out, "UT10_R3.sqlite3")
    log.sub("Step 3.1 Table 01 registers SERVICE (token 1); manager acknowledges; table confirms GREEN")
    frames = send(log, svc, call(node=1, token=1, category="SERVICE"))
    old = get(svc, rid_of(frames))
    clock.now += 20
    old, _ = manager(log, svc, old, "ack")
    clock.now += 2
    send(log, svc, frame("STATUS_POLL", node=1, token=1))
    send(log, svc, frame("STATUS_APPLIED", node=1, token=1, payload=dict(led="GREEN", revision=2)))
    clock.now += 60
    log.sub("Step 3.2 Guest double-presses DONE (token 1) -> request closed")
    done_old = frame("DONE", node=1, token=1, event_id="ut10-r3-done-old")
    send(log, svc, done_old)
    old = get(svc, old["id"])
    clock.now += 30
    log.sub("Step 3.3 New hold on Table 01 (token 2) -> new request")
    frames = send(log, svc, call(node=1, token=2, category="BILL"))
    new = get(svc, rid_of(frames))
    dump_requests(log, svc, "requests after the new request (before replays)")
    before_new = dict(new)
    clock.now += 10
    log.sub("Step 3.4 Replay of the OLD completion (same event_id, token 1)")
    send(log, svc, done_old)
    log.sub("Step 3.5 Late OLD state report: STATUS_APPLIED GREEN revision 2 of token 1")
    send(log, svc, frame("STATUS_APPLIED", node=1, token=1, payload=dict(led="GREEN", revision=2)))
    log.sub("Step 3.6 Old completion with a NEW event_id but the old token 1")
    send(log, svc, frame("DONE", node=1, token=1))
    after = dump_requests(log, svc, "requests after replays")
    dump_events(log, svc)
    new_after = get(svc, new["id"])
    old_after = get(svc, old["id"])
    log.sub("Check")
    log.check("new request has a new ID", True, new["id"] != old["id"], ok=new["id"] != old["id"])
    log.check("new request seq", 2, new["seq"])
    log.check("old request state", "COMPLETED", old_after["state"])
    log.check("old request not reactivated (version)", old["version"], old_after["version"])
    log.check("new request still REGISTERED", "REGISTERED", new_after["state"])
    log.check("new request version unchanged by replays", before_new["version"], new_after["version"])
    log.check("new request completed_at", None, new_after["completed_at"])
    log.check("COMPLETED events", 1, count(svc, "COMPLETED"))
    stale = svc.store.read("SELECT reason FROM events WHERE type='FAILURE'")
    log.check("late GREEN rejected", True, any("stale_device_status" in s["reason"] for s in stale),
              ok=any("stale_device_status" in s["reason"] for s in stale))
    log.check("active requests", 1, len([r for r in after if r["state"] != "COMPLETED"]))
    save_tables(svc, out, "UT10_R3")
    copy_db(svc, out, "UT10_R3_result.sqlite3")
    log.end_row(3)

    # ------------------------------------------------------------ row 4
    log.start_row(
        4, "Send duplicate acceptance/completion and restart-reconciliation commands.",
        "Transitions have at-most-once effect on matching current identity; one failed table does not block unrelated admission.",
    )
    svc, clock = new_service(out, "UT10_R4.sqlite3")
    log.sub("Step 4.1 Table 01 BILL; manager dispatches to staff 1 (device 101); device shows the task")
    r1 = get(svc, rid_of(send(log, svc, call(node=1, token=1, category="BILL"))))
    clock.now += 5
    r1, _ = manager(log, svc, r1, "dispatch", staff_id=1)
    clock.now += 2
    send(log, svc, staff("STAFF_POLL", 1))
    send(log, svc, staff("STAFF_APPLIED", 1, request=r1, task="SHOWN"))
    clock.now += 3
    log.sub("Step 4.2 Staff presses Accept, then the same acceptance arrives again (duplicate)")
    send(log, svc, staff("STAFF_ACCEPT", 1, request=r1))
    v_after_first = get(svc, r1["id"])["version"]
    accepted_at = get(svc, r1["id"])["accepted_at"]
    clock.now += 1
    send(log, svc, staff("STAFF_ACCEPT", 1, request=r1))
    r1b = get(svc, r1["id"])
    log.sub("Step 4.3 Manager acknowledgement sent twice (double click, two keys)")
    a1, _ = manager(log, svc, r1b, "ack")
    a2, _ = manager(log, svc, r1b, "ack")
    log.sub("Step 4.4 Table 02 SERVICE, then node 02 restarts (cells replaced): NODE_HELLO boot=999")
    r2 = get(svc, rid_of(send(log, svc, call(node=2, token=1, category="SERVICE"))))
    clock.now += 60
    send(log, svc, frame("NODE_HELLO", node=2, token=0, boot=999))
    log.sub("Step 4.5 Table 01 completion: DONE, then the same DONE again")
    clock.now += 5
    d = frame("DONE", node=1, token=1)
    send(log, svc, d)
    send(log, svc, d)
    log.sub("Step 4.6 Table 05 is faulty (invalid frames) while Table 04 calls normally")
    send(log, svc, frame("DONE", node=5, token=9), "Table 05: DONE without any request")
    send(log, svc, frame("STATUS_APPLIED", node=5, token=9, payload=dict(led="GREEN", revision=7)), "Table 05: unknown state report")
    send(log, svc, call(node=5, token=9, venue=2), "Table 05 configured for another venue (venue=2)")
    send(log, svc, call(node=30, token=1), "Unknown node 30")
    r4 = get(svc, rid_of(send(log, svc, call(node=4, token=1, category="BILL"), "Table 04: normal BILL")))
    dump_requests(log, svc, "requests (end of row 4)")
    dump_events(log, svc)
    log.sub("Check")
    log.check("ACCEPTED events for Table 01", 1, count(svc, "ACCEPTED", r1["id"]))
    log.check("duplicate acceptance: version unchanged", v_after_first, r1b["version"])
    log.check("duplicate acceptance: accepted_at unchanged", clock_text(accepted_at), clock_text(r1b["accepted_at"]))
    log.check("second ack returns same version (no 2nd transition)", a1["version"], a2["version"])
    log.check("ACKNOWLEDGED events", 1, count(svc, "ACKNOWLEDGED", r1["id"]))
    log.check("COMPLETED events for Table 01", 1, count(svc, "COMPLETED", r1["id"]))
    r2a = get(svc, r2["id"])
    log.check("restart: RECONCILED to the original request", 1, count(svc, "RECONCILED", r2["id"]))
    log.check("restart: same registration time", clock_text(r2["received_at"]), clock_text(r2a["received_at"]))
    log.check("restart: still one request on Table 02", 1, len(svc.store.read("SELECT * FROM requests WHERE table_id=2")))
    log.check("Table 05 created no request", 0, len(svc.store.read("SELECT * FROM requests WHERE table_id=5")))
    log.check("Table 04 registered normally", ("REGISTERED", "BILL"), (r4["state"], r4["category"]))
    log.check("FAILURE events recorded for the faulty frames", True, count(svc, "FAILURE") >= 3, ok=count(svc, "FAILURE") >= 3)
    save_tables(svc, out, "UT10_R4")
    copy_db(svc, out, "UT10_R4_result.sqlite3")
    log.end_row(4)


# ================================================================ UT-11
class BrokenCommit(Store):
    """Store whose commit fails, as with a full disk or power loss before the sync."""

    @contextmanager
    def transaction(self):
        with super().transaction() as db:
            yield db
            raise sqlite3.OperationalError("disk I/O error (injected at commit boundary)")


CHILD = r'''
import json, os, sys
from contextlib import contextmanager
sys.path.insert(0, sys.argv[1])
from app.db.store import Store
from app.domain.models import DeviceEvent
from app.domain.service import Service
mode, path, now = sys.argv[2], sys.argv[3], float(sys.argv[4])
e = DeviceEvent.model_validate_json(sys.argv[5])
class KillBeforeCommit(Store):
    @contextmanager
    def transaction(self):
        with super().transaction() as db:
            yield db
            print("CHILD: rows written, process killed BEFORE commit", flush=True)
            os._exit(9)
store = KillBeforeCommit(path, True) if mode == "before_commit" else Store(path, True)
s = Service(store, lambda: now)
if mode == "after_commit":
    s.event(e)
    print("CHILD: committed, process killed BEFORE the reply was written", flush=True)
    os._exit(9)
frames = s.exchange(e)
print("CHILD: reply written to gateway:", json.dumps([f["message_type"] for f in frames]), flush=True)
os._exit(9)
'''


def ut11(log, out):
    header(
        log, "UT-11", "Persistent commit recovery and event export",
        "persistence/recovery/export of the central application; temporary on-disk SQLite only. "
        "Process termination is a real child Python process ended with os._exit(9).",
        log.run_id,
    )

    # ------------------------------------------------------------ row 1
    log.start_row(
        1, "Commit registration/closure with a spy on success-confirmation output.",
        "Confirmation authorization occurs only after successful durable commit; failed commit authorizes no confirmed indication.",
    )
    svc, clock = new_service(out, "UT11_R1.sqlite3")
    path = svc.store.path
    spy = []
    reg = call(node=1, token=1, category="BILL", event_id="ut11-r1-call")
    log.sub("Step 1.1 Registration with commit failure injected (BrokenCommit)")
    broken = Service(BrokenCommit(path, True), clock)
    log("  " + tx_text(reg))
    try:
        spy.extend(broken.exchange(reg))
        log("  RX " + str(spy))
    except sqlite3.OperationalError as error:
        log(f"  exception at commit: {error}")
    log(f"  SPY confirmation frames sent to the node: {spy}")
    healthy = Service(Store(path, True), clock)
    dump_requests(log, healthy, "requests after failed commit")
    dump_events(log, healthy, "events after failed commit")
    log.check("no confirmation after failed commit", [], spy)
    log.check("requests in DB after failed commit", 0, len(healthy.store.read("SELECT * FROM requests")))
    log.sub("Step 1.2 Node repeats the same attempt; commit succeeds")
    clock.now += 1
    frames = send(log, healthy, reg)
    # Independent connection: the row is on disk at the moment the receipt exists.
    raw = sqlite3.connect(path)
    on_disk = raw.execute("SELECT seq,state,category FROM requests").fetchall()
    raw.close()
    log(f"  independent SQLite connection reads: {on_disk}")
    log.check("confirmation frame", ["CALL_RECEIPT"], [f["message_type"] for f in frames])
    log.check("confirmation LED", "RED", frames[0]["payload"]["led"])
    log.check("row durable when receipt is returned", [(1, "REGISTERED", "BILL")], on_disk)

    log.sub("Step 1.3 Completion with commit failure injected")
    clock.now += 60
    done = frame("DONE", node=1, token=1, event_id="ut11-r1-done")
    spy = []
    log("  " + tx_text(done))
    try:
        spy.extend(Service(BrokenCommit(path, True), clock).exchange(done))
    except sqlite3.OperationalError as error:
        log(f"  exception at commit: {error}")
    log(f"  SPY confirmation frames sent to the node: {spy}")
    rows = dump_requests(log, healthy, "requests after failed completion commit")
    log.check("no DONE_RECEIPT after failed commit", [], spy)
    log.check("request still open", "REGISTERED", rows[0]["state"])
    log.sub("Step 1.4 Table retries DONE (same identity)")
    clock.now += 1
    frames = send(log, healthy, done)
    rows = dump_requests(log, healthy, "requests after retry")
    dump_events(log, healthy)
    log.check("receipt after commit", ("DONE_RECEIPT", "OFF"), (frames[0]["message_type"], frames[0]["payload"]["led"]))
    log.check("state", "COMPLETED", rows[0]["state"])
    log.check("COMPLETED events", 1, count(healthy, "COMPLETED"))
    save_tables(healthy, out, "UT11_R1")
    copy_db(healthy, out, "UT11_R1_result.sqlite3")
    log.end_row(1)

    # ------------------------------------------------------------ row 2
    log.start_row(
        2, "Terminate test process before commit, after commit/before reply and after reply; reopen store.",
        "All authorized registrations recover with original identity/time/order/state; no partial write generates false closure/duplicate.",
    )
    folder = out / "UT11_R2_kill"
    folder.mkdir(parents=True, exist_ok=True)
    results = {}
    for n, mode in enumerate(("before_commit", "after_commit", "after_reply"), start=1):
        log.sub(f"Step 2.{n} Kill {mode.replace('_', ' ')}")
        dbpath = folder / f"{mode}.sqlite3"
        for suffix in ("", "-wal", "-shm"):
            p = Path(str(dbpath) + suffix)
            if p.exists():
                p.unlink()
        Store(str(dbpath), True)
        e = call(node=n, token=1, category="BILL", event_id=f"ut11-kill-{mode}")
        log("  child " + tx_text(e))
        child = subprocess.run(
            [sys.executable, "-c", CHILD, str(ROOT / "backend"), mode, str(dbpath), str(T0), e.model_dump_json()],
            capture_output=True, text=True,
        )
        for line in (child.stdout + child.stderr).strip().splitlines():
            log("  " + line)
        log(f"  child exit code: {child.returncode}")
        clock = Clock(T0 + 5)
        s = Service(Store(str(dbpath), True), clock)
        before = dump_requests(log, s, "after reopen (central restarted), BEFORE node retry")
        log("  node retries the same frame after restart:")
        frames = send(log, s, e)
        after = dump_requests(log, s, "after node retry")
        dump_events(log, s)
        results[mode] = (child.returncode, before, after, frames, s)
    rc, before, after, frames, s = results["before_commit"]
    log.sub("Check")
    log.check("kill before commit: child exit code", 9, rc)
    log.check("kill before commit: nothing on disk after reopen", 0, len(before))
    log.check("kill before commit: retry registers once, at retry time", (1, clock_text(T0 + 5)), (len(after), clock_text(after[0]["received_at"])))
    rc, before, after, frames, s = results["after_commit"]
    log.check("kill after commit: request recovered", 1, len(before))
    log.check("kill after commit: retry -> same ID", short(before[0]["id"]), short(frames[0]["request_id"]))
    log.check("kill after commit: original time kept", clock_text(T0), clock_text(after[0]["received_at"]))
    log.check("kill after commit: events REGISTERED+DUPLICATE", ["REGISTERED", "DUPLICATE"], [x["type"] for x in s.store.read("SELECT type FROM events ORDER BY id")])
    rc, before, after, frames, s = results["after_reply"]
    log.check("kill after reply: request recovered, same ID", short(before[0]["id"]), short(after[0]["id"]))
    log.check("kill after reply: no duplicate request", 1, len(after))

    log.sub("Step 2.4 Mixed-state queue survives restart (3 requests, ACK / ACCEPTED / REGISTERED)")
    svc, clock = new_service(out, "UT11_R2_mixed.sqlite3")
    a = get(svc, rid_of(send(log, svc, call(node=1, category="BILL"))))
    clock.now += 5
    b = get(svc, rid_of(send(log, svc, call(node=2))))
    clock.now += 5
    send(log, svc, call(node=3))
    a, _ = manager(log, svc, a, "ack")
    b, _ = manager(log, svc, b, "dispatch", staff_id=2)
    send(log, svc, staff("STAFF_POLL", 2))
    send(log, svc, staff("STAFF_APPLIED", 2, request=b, task="SHOWN"))
    send(log, svc, staff("STAFF_ACCEPT", 2, request=b))
    before = dump_requests(log, svc, "BEFORE restart")
    outbox_before = dump_outbox(log, svc, "outbox BEFORE restart")
    restarted = Service(Store(svc.store.path, True), clock)
    log("  ... central application restarted (new Service/Store on the same file) ...")
    after = dump_requests(log, restarted, "AFTER restart")
    outbox_after = restarted.store.read("SELECT rowid,* FROM outbox ORDER BY rowid")
    log.check("requests identical before/after restart", before, after)
    log.check("outbox identical before/after restart", outbox_before, outbox_after)
    log.check("(seq,state,dispatch)", [(1, "ACKNOWLEDGED", "NONE"), (2, "REGISTERED", "ACCEPTED"), (3, "REGISTERED", "NONE")],
              [(r["seq"], r["state"], restarted.stage(r)) for r in after])
    log("  Table 01 polls after restart:")
    frames = send(log, restarted, frame("STATUS_POLL", node=1))
    log.check("pending GREEN command still delivered", "GREEN", frames[0]["payload"]["led"])
    save_tables(restarted, out, "UT11_R2_mixed")
    copy_db(restarted, out, "UT11_R2_mixed_result.sqlite3")
    log.end_row(2)

    # ------------------------------------------------------------ row 3
    log.start_row(
        3, "Write all eight observable event types and export CSV.",
        "Applicable ID/table/category/time preserved, CSV parses correctly and contains no guest identifiers.",
    )
    ut11_row3(log, out)
    log.end_row(3)

    # ------------------------------------------------------------ row 4
    log.start_row(
        4, "Use labelled controlled-clock records around 30-day retention and restart.",
        "No deletion before 30 days; retained events survive restart. Simulated age is recorded, not claimed as a month-long live trial.",
    )
    svc, clock = new_service(out, "UT11_R4.sqlite3", retention_days=30)
    r = get(svc, rid_of(send(log, svc, call(node=1, category="BILL"))))
    clock.now += 60
    send(log, svc, frame("DONE", node=1))
    dump_events(log, svc, "events written on day 0")
    events0 = svc.store.read("SELECT * FROM events WHERE request_id=? ORDER BY id", (r["id"],))
    n0 = len(events0)
    day = 86400
    # Copy for the backup/restore check while the day-0 events still exist.
    data = out / "UT11_R4_backup"
    if data.exists():
        shutil.rmtree(data)
    data.mkdir(parents=True)
    live = data / "simulation.sqlite3"
    src = sqlite3.connect(svc.store.path)
    dst = sqlite3.connect(live)
    src.backup(dst)
    dst.close()
    src.close()
    log.sub("Restart + prune on simulated days 29, 30, 31 after registration (retention_days=30)")
    rows = []
    for d in (29, 30, 31):
        clock.now = T0 + d * day
        s = Service(Store(svc.store.path, True), clock, retention_days=30)
        cutoff = clock.now - s.retention_days * day
        removed = s.prune()
        left = len(s.store.read("SELECT * FROM events WHERE request_id=?", (r["id"],)))
        rows.append(dict(day=d, now=iso(clock.now), cutoff=iso(cutoff), removed=removed, left=left,
                         age=", ".join(f"{(clock.now - e['received_at']) / day:.4f}" for e in events0)))
    table(log, rows, [("sim. day", lambda x: x["day"]), ("clock now", lambda x: x["now"]),
                      ("delete if received_at <", lambda x: x["cutoff"]),
                      ("age of the day-0 events (days)", lambda x: x["age"]), ("deleted", lambda x: x["removed"]),
                      ("events kept", lambda x: x["left"])])
    log.check("day 29 kept", n0, rows[0]["left"])
    log.check("day 30 kept", n0, rows[1]["left"])
    log.check("day 31 pruned", 0, rows[2]["left"])
    hist = s.history()["total"]
    log.check("request still in history", 1, hist)
    low = Service(Store(svc.store.path, True), clock, retention_days=1).retention_days
    log.check("retention_days=1 raised by service to", 30, low)
    from app.config import Config
    try:
        Config(retention_days=29)
        msg = "accepted"
    except ValueError as error:
        msg = str(error)
    log.check("Config(retention_days=29) rejected", "PBL_RETENTION_DAYS must be at least 30 (ER-F11)", msg)

    def summary(p):
        c = sqlite3.connect(p)
        try:
            return dict(
                requests=c.execute("SELECT COUNT(*) FROM requests").fetchone()[0],
                events=c.execute("SELECT COUNT(*) FROM events").fetchone()[0],
                requests_rows=c.execute("SELECT id,seq,state,received_at,completed_at FROM requests ORDER BY seq").fetchall(),
            )
        finally:
            c.close()

    log.sub("Online backup / restore with tools/backup.py (copy of the day-0 database)")
    log(f"  live before backup: {summary(live)['requests']} requests, {summary(live)['events']} events")
    archive = data / "backup.sqlite3"

    for args in (["backup"], ["restore", "--confirm-restore"]):
        if args[0] == "restore":
            c = sqlite3.connect(live)
            c.execute("DELETE FROM events")
            c.commit()
            c.close()
            log(f"  live DB damaged on purpose (events deleted): {summary(live)['events']} events left")
        cmd = [sys.executable, str(ROOT / "tools" / "backup.py"), *args, "--mode", "simulation",
               "--data-dir", str(data), "--file", str(archive)]
        p = subprocess.run(cmd, capture_output=True, text=True)
        log(f"  $ python tools/backup.py {' '.join(args)} --mode simulation --file backup.sqlite3 -> exit {p.returncode}: {(p.stdout + p.stderr).strip().replace(str(ROOT), '.')}")
    log(f"  live after restore: {summary(live)['requests']} requests, {summary(live)['events']} events")
    log(f"  archive:            {summary(archive)['requests']} requests, {summary(archive)['events']} events")
    log.check("restore = backup (requests rows)", summary(archive)["requests_rows"], summary(live)["requests_rows"])
    log.check("restore = backup (event count)", summary(archive)["events"], summary(live)["events"])
    log.check("events back after restore", 2, summary(live)["events"])
    save_tables(s, out, "UT11_R4")
    log.end_row(4)


def ut11_row3(log, out):
    from fastapi.testclient import TestClient
    from app.config import Config
    from app.main import EVENT_COLUMNS, create_app

    data = Path(tempfile.mkdtemp(prefix="pbl4-ut11-csv-"))
    app = create_app(Config(data_dir=str(data)))
    log("Live application (create_app, simulation profile, real wall clock), driven over its HTTP API.")
    with TestClient(app) as c:
        sim = app.state.simulator

        def http(method, url, body=None, expect=200):
            response = c.request(method, url, json=body)
            text = response.text if len(response.text) < 160 else response.text[:157] + "..."
            log(f"  HTTP {method} {url} {json.dumps(body, ensure_ascii=False) if body else ''} -> {response.status_code} {text}")
            log.check(f"HTTP status {url}", expect, response.status_code)
            return response

        log.sub("Producing the eight observable event types")
        log("  [REGISTERED] guest holds BILL 5 s on simulated Table 01")
        with sim.lock:
            sim.press(1, True, "BILL")
            sim.node(1)["hold_at"] -= 5
            sim.tick()
        r = c.get("/api/snapshot").json()["requests"][0]
        log(f"  -> request {short(r['id'])} seq={r['seq']} category={r['category']}")
        log("  [DUPLICATE] the same table sends another CALL after a reboot (boot 4242)")
        dup = call(node=1, token=1, boot=4242, category="BILL").model_dump()
        http("POST", "/api/sim/event", dup)
        log("  [FAILURE] Table 05 sends DONE without a request")
        http("POST", "/api/sim/event", frame("DONE", node=5).model_dump(), 409)

        def action(kind, **extra):
            nonlocal r
            body = dict(expected_version=r["version"], idempotency_key=uuid4().hex, **extra)
            r = http("POST", f"/api/requests/{r['id']}/{kind}", body).json()

        log("  [ACKNOWLEDGED] manager acknowledges")
        action("ack")
        with sim.lock:
            sim.node(1)["next_poll"] = 0
            sim.tick()
        log("  [DISPATCHED] manager dispatches to staff 1")
        action("dispatch", staff_id=1)
        with sim.lock:
            sim.staff.device(1).poll(app.state.service.clock())
        log("  [ACCEPTED] staff 1 presses Accept on the staff device")
        http("POST", "/api/staff-device/1/accept", {"request_id": r["id"]})
        log("  [OVERDUE] simulated clock advanced 300 s")
        http("POST", "/api/sim/action", {"action": "advance", "seconds": 300})
        log("  [COMPLETED] recessed control pressed twice at Table 01")
        for _ in range(2):
            http("POST", "/api/sim/action", {"action": "hidden", "node_id": 1})

        log.sub("Export: GET /api/events.csv")
        response = c.get("/api/events.csv")
        raw = response.content
        (out / "UT11_R3_pbl4-events.csv").write_bytes(raw)
        text = raw.decode("utf-8").lstrip("﻿")
        log(f"  status {response.status_code}, content-type {response.headers.get('content-type')}, {len(raw)} bytes, saved as UT11_R3_pbl4-events.csv")
        log("  Raw CSV (verbatim):")
        for line in text.splitlines():
            log("    " + line)
        rows = list(csv.DictReader(io.StringIO(text)))
        log.sub("Count per event type")
        counts = {}
        for row in rows:
            counts[row["event"]] = counts.get(row["event"], 0) + 1
        table(log, sorted(counts.items()), [("event", lambda x: x[0]), ("rows", lambda x: x[1])])
        eight = ["REGISTERED", "ACKNOWLEDGED", "DISPATCHED", "ACCEPTED", "OVERDUE", "COMPLETED", "DUPLICATE", "FAILURE"]
        log.sub("Check")
        log.check("CSV header (no guest columns)", EVENT_COLUMNS, list(rows[0]))
        missing = [k for k in eight if k not in counts]
        log.check("all eight event types present (missing)", [], missing)
        for kind in eight[:-1]:
            row = next(x for x in rows if x["event"] == kind)
            log.check(f"{kind}: table/category/seq/request", ("1", "Bàn 01", "BILL", "1", short(r["id"])),
                      (row["table_id"], row["table_name"], row["category"], row["request_seq"], short(row["request_id"])))
        bad_time = []
        for row in rows:
            stamp = datetime.fromisoformat(row["time"])
            if stamp.utcoffset() != timedelta(hours=7) or abs(stamp.timestamp() - float(row["epoch"])) > 0.002:
                bad_time.append(row["id"])
        log.check("every time is ISO 8601 +07:00 and equals epoch", [], bad_time)
        ids = [int(x["id"]) for x in rows]
        log.check("ids ascending", sorted(ids), ids)
        guest = [h for h in rows[0] if any(w in h.lower() for w in ("guest", "phone", "customer", "email"))]
        log.check("guest-identifying columns", [], guest)


# ================================================================ UT-12
def ut12(log, out):
    header(
        log, "UT-12", "Waiting age reminder and assignment states",
        "central reminder and assignment logic with a controlled clock. Screen rendering of the waiting "
        "time is covered by the existing screen evidence (evidence/UT-12/dong-ho-cho*).",
        log.run_id,
    )
    svc, clock = new_service(out, "UT12_R1.sqlite3")
    log(f"Reminder threshold: {svc.reminder_seconds} s from registration (ER-F08).")
    a = get(svc, rid_of(send(log, svc, call(node=1, category="SERVICE"), "Request A: Table 01 at t=0 s")))
    clock.now += 10
    b = get(svc, rid_of(send(log, svc, call(node=2, category="BILL"), "Request B: Table 02 at t=10 s")))

    def age_rows():
        rows = svc.store.read("SELECT * FROM requests WHERE state!='COMPLETED' ORDER BY seq")
        table(log, rows, [
            ("seq", lambda r: r["seq"]), ("table", lambda r: r["table_id"]), ("state", lambda r: r["state"]),
            ("dispatch", lambda r: svc.stage(r)),
            ("registered_at", lambda r: clock_text(r["received_at"])),
            ("now", lambda r: clock_text(clock.now)),
            ("age_s", lambda r: f"{clock.now - r['received_at']:.1f}"),
            ("overdue_at", lambda r: clock_text(r["reminded_at"])),
        ])

    # ------------------------------------------------------------ 1a
    log.start_row("1a", "Advance an incomplete request to 299.9 s from registration.",
                  "No early reminder. Waiting-age output refreshes at least once per second.")
    clock.now = T0 + 299.9
    log(f"  clock set to {iso(clock.now)} (A age 299.9 s)")
    n = svc.remind()
    log(f"  remind() -> {n} new reminder(s)")
    age_rows()
    log.check("reminders at 299.9 s", 0, n)
    log.check("OVERDUE events", 0, count(svc, "OVERDUE"))
    log("  Screen refresh (>= 1/s) is not part of this data script: see evidence/UT-12/dong-ho-cho-40s.txt.")
    log.end_row("1a")

    # ------------------------------------------------------------ 1b
    log.start_row("1b", "Advance the request to 300.0 s from registration.",
                  "Eligible from 300 s; reminder at next scheduled update; no duplicate.")
    clock.now = T0 + 300.0
    n1 = svc.remind()
    log(f"  t={clock_text(clock.now)} remind() -> {n1}")
    n2 = svc.remind()
    log(f"  t={clock_text(clock.now)} remind() again -> {n2}")
    svc = Service(Store(svc.store.path, True), clock)
    n3 = svc.remind()
    log(f"  central restarted, remind() -> {n3}")
    age_rows()
    dump_events(log, svc, "OVERDUE events so far", after_id=0)
    log.check("first check at 300.0 s", 1, n1)
    log.check("repeated check", 0, n2)
    log.check("check after restart", 0, n3)
    ra = get(svc, a["id"])
    log.check("A overdue_at", clock_text(T0 + 300), clock_text(ra["reminded_at"]))
    log.check("B not yet overdue (age 290 s)", None, get(svc, b["id"])["reminded_at"])
    log.end_row("1b")

    # ------------------------------------------------------------ 1c
    log.start_row("1c", "Advance the request to 300.1 s from registration.",
                  "Eligible (>= 300 s); reminder at next scheduled update if not already shown.")
    clock.now = T0 + 10 + 300.1
    n = svc.remind()
    log(f"  t={clock_text(clock.now)} (B age 300.1 s) remind() -> {n}")
    age_rows()
    dump_events(log, svc)
    log.check("B reminded at 300.1 s", 1, n)
    log.check("A not reminded again", 1, count(svc, "OVERDUE", a["id"]))
    log.check("total OVERDUE", 2, count(svc, "OVERDUE"))
    save_tables(svc, out, "UT12_R1")
    copy_db(svc, out, "UT12_R1_result.sqlite3")
    log.end_row("1c")

    # ------------------------------------------------------------ 2
    log.start_row("2", "Repeat with acknowledged and accepted states.",
                  "Both still become overdue while incomplete; no age/order reset on ACK, dispatch or acceptance.")
    svc, clock = new_service(out, "UT12_R2.sqlite3")
    c = get(svc, rid_of(send(log, svc, call(node=1), "Request C: Table 01 at t=0")))
    clock.now += 5
    d = get(svc, rid_of(send(log, svc, call(node=2, category="BILL"), "Request D: Table 02 at t=5")))
    before = dump_requests(log, svc, "requests BEFORE ACK/dispatch/accept")
    clock.now = T0 + 30
    log.sub("t=30 s: manager acknowledges C; dispatches D to staff 1; device shows; staff accepts")
    c, _ = manager(log, svc, c, "ack")
    d, _ = manager(log, svc, d, "dispatch", staff_id=1)
    clock.now += 2
    send(log, svc, staff("STAFF_POLL", 1))
    send(log, svc, staff("STAFF_APPLIED", 1, request=d, task="SHOWN"))
    clock.now += 3
    send(log, svc, staff("STAFF_ACCEPT", 1, request=d))
    mid = dump_requests(log, svc, "requests AFTER ACK/dispatch/accept (t=35 s)")
    clock.now = T0 + 300.0
    n1 = svc.remind()
    clock.now = T0 + 305.0
    n2 = svc.remind()
    log(f"  t=300.0 s remind() -> {n1}; t=305.0 s remind() -> {n2}")
    after = dump_requests(log, svc, "requests after reminders")
    dump_events(log, svc)
    log.check("C (ACKNOWLEDGED) overdue at 300 s", clock_text(T0 + 300), clock_text(after[0]["reminded_at"]))
    log.check("D (ACCEPTED) overdue at its own 300 s", clock_text(T0 + 305), clock_text(after[1]["reminded_at"]))
    log.check("registration time unchanged", [clock_text(r["received_at"]) for r in before], [clock_text(r["received_at"]) for r in after])
    log.check("seq / order unchanged", [(r["seq"], r["table_id"]) for r in before], [(r["seq"], r["table_id"]) for r in after])
    log.check("states at reminder", [("ACKNOWLEDGED", "NONE"), ("REGISTERED", "ACCEPTED")], [(r["state"], svc.stage(r)) for r in after])
    reasons = [e["reason"] for e in svc.store.read("SELECT reason FROM events WHERE type='OVERDUE' ORDER BY id")]
    log.check("OVERDUE reasons", ["state=ACKNOWLEDGED;dispatch=NONE", "state=REGISTERED;dispatch=ACCEPTED"], reasons)
    save_tables(svc, out, "UT12_R2")
    copy_db(svc, out, "UT12_R2_result.sqlite3")
    log.end_row("2")

    # ------------------------------------------------------------ 3
    log.start_row("3", "Deliver dispatch receipt, withhold acceptance, then inject explicit matching acceptance.",
                  "Delivered and accepted distinct; no fabricated acceptance or table completion. Pending remains visible.")
    svc, clock = new_service(out, "UT12_R3.sqlite3")
    r = get(svc, rid_of(send(log, svc, call(node=1, category="BILL"))))
    r, _ = manager(log, svc, r, "dispatch", staff_id=1)
    s1 = svc.stage(get(svc, r["id"]))
    clock.now += 3
    log.sub("Staff device polls -> DISPATCH frame")
    frames = send(log, svc, staff("STAFF_POLL", 1))
    s2 = svc.stage(get(svc, r["id"]))
    log.sub("Device reports the task is SHOWN (delivery receipt)")
    send(log, svc, staff("STAFF_APPLIED", 1, request=r, task="SHOWN"))
    s3 = get(svc, r["id"])
    log.sub("Table confirms RED; then staff link lost: the Accept press never reaches the centre")
    send(log, svc, frame("STATUS_APPLIED", node=1, payload=dict(led="RED", revision=1)))
    log("  12 s pass; the table keeps polling every 4 s; the worker runs watch() every 2 s")
    flags = []
    for i in range(6):
        clock.now += 2
        if i % 2 == 1:
            svc.exchange(frame("STATUS_POLL", node=1))
        found = svc.watch()
        flags.append(f"t+{2 * (i + 1)}s:{found}")
    log("  new unresolved flags per watch(): " + ", ".join(flags))
    s4 = get(svc, r["id"])
    snap = next(x for x in svc.snapshot()["requests"] if x["id"] == r["id"])
    log(f"  manager snapshot: dispatch={svc.stage(snap)} staff_command={snap['staff_command']}")
    log.sub("Link restored: explicit matching STAFF_ACCEPT")
    clock.now += 1
    send(log, svc, staff("STAFF_ACCEPT", 1, request=r))
    s5 = get(svc, r["id"])
    dump_requests(log, svc)
    dump_outbox(log, svc)
    dump_events(log, svc)
    log.check("stage after dispatch", "DISPATCHED", s1)
    log.check("DISPATCH payload", dict(table_id=1, table_name="Bàn 01", category="BILL", assignment_revision=1, request_seq=1, task="SHOWN"),
              frames[0]["payload"])
    log.check("stage after frame left (not yet shown)", "DISPATCHED", s2)
    log.check("after SHOWN: (stage, delivered, accepted)", ("DELIVERED", clock_text(T0 + 3), None),
              (svc.stage(s3), clock_text(s3["delivered_at"]), s3["accepted_at"]))
    log.check("after 12 s without acceptance: still DELIVERED, not accepted", ("DELIVERED", None), (svc.stage(s4), s4["accepted_at"]))
    log.check("after explicit accept", ("ACCEPTED", clock_text(clock.now)), (svc.stage(s5), clock_text(s5["accepted_at"])))
    log.check("acceptance does not complete / change LED", ("REGISTERED", None, 1), (s5["state"], s5["completed_at"], s5["led_revision"]))
    log.check("events for request", ["REGISTERED", "DISPATCHED", "DELIVERED", "FAILURE", "ACCEPTED"],
              [e["type"] for e in svc.store.read("SELECT type FROM events WHERE request_id=? ORDER BY id", (r["id"],))])
    log.check("pending made visible to manager (FAILURE reason)", ["staff_device_contact_lost"],
              [e["reason"] for e in svc.store.read("SELECT reason FROM events WHERE type='FAILURE'")])
    save_tables(svc, out, "UT12_R3")
    copy_db(svc, out, "UT12_R3_result.sqlite3")
    log.end_row("3")

    # ------------------------------------------------------------ 4
    log.start_row("4", "Reassign and replay old assignment acceptance; complete request then advance clock.",
                  "Old acceptance does not override current assignment; closed request no longer produces an outstanding/reminder presentation.")
    svc, clock = new_service(out, "UT12_R4.sqlite3")
    r = get(svc, rid_of(send(log, svc, call(node=1))))
    r, _ = manager(log, svc, r, "dispatch", staff_id=1)
    send(log, svc, staff("STAFF_POLL", 1))
    send(log, svc, staff("STAFF_APPLIED", 1, request=r, task="SHOWN"))
    old = dict(get(svc, r["id"]))
    send(log, svc, staff("STAFF_ACCEPT", 1, request=old))
    r = get(svc, r["id"])
    clock.now += 20
    log.sub("Manager reassigns to staff 2 without confirmation, then with confirmation")
    _, err = manager(log, svc, r, "dispatch", staff_id=2)
    r2, _ = manager(log, svc, r, "dispatch", staff_id=2, confirm=True)
    clock.now += 2
    log.sub("Old device (staff 1) polls")
    cancel = send(log, svc, staff("STAFF_POLL", 1))
    log.sub("Late acceptance from the OLD assignment (staff 1, revision 1)")
    send(log, svc, staff("STAFF_ACCEPT", 1, request=old, revision=1))
    cur = get(svc, r["id"])
    dump_requests(log, svc, "requests after late old acceptance")
    log.sub("DB table assignments")
    table(log, svc.store.read("SELECT * FROM assignments ORDER BY revision"), [
        ("rev", lambda a: a["revision"]), ("staff", lambda a: a["staff_id"]), ("device", lambda a: a["device_id"]),
        ("assigned", lambda a: clock_text(a["assigned_at"])), ("accepted", lambda a: clock_text(a["accepted_at"])),
        ("revoked", lambda a: clock_text(a["revoked_at"])), ("reason", lambda a: a["revoke_reason"])])
    log.sub("Table completes the request, clock +600 s")
    clock.now += 30
    send(log, svc, frame("DONE", node=1))
    clock.now += 600
    n = svc.remind()
    log(f"  t={clock_text(clock.now)} remind() -> {n}; active requests in snapshot: {len(svc.snapshot()['requests'])}")
    dump_events(log, svc)
    log.check("reassign of accepted task needs confirmation", "Cần xác nhận giao lại việc đã nhận", err.reason if err else None)
    log.check("after reassignment (staff, rev, accepted_at)", (2, 2, None), (r2["staff_id"], r2["assignment_revision"], r2["accepted_at"]))
    kinds_old = [(f["message_type"], f["payload"].get("assignment_revision"), f["payload"].get("reason")) for f in cancel]
    log.check("old device told to drop rev 1", True, ("DISPATCH_CANCEL", 1, "reassigned") in kinds_old, ok=("DISPATCH_CANCEL", 1, "reassigned") in kinds_old)
    log.check("late old acceptance did not change current assignment", (2, 2, None, "DISPATCHED"),
              (cur["staff_id"], cur["assignment_revision"], cur["accepted_at"], svc.stage(cur)))
    fail = svc.store.read("SELECT reason FROM events WHERE type='FAILURE'")
    log.check("late acceptance recorded as stale", True, any("stale_assignment" in f["reason"] for f in fail),
              ok=any("stale_assignment" in f["reason"] for f in fail))
    log.check("closed request + 600 s: reminders", 0, n)
    log.check("OVERDUE events", 0, count(svc, "OVERDUE"))
    log.check("no outstanding request on screen", 0, len(svc.snapshot()["requests"]))
    save_tables(svc, out, "UT12_R4")
    copy_db(svc, out, "UT12_R4_result.sqlite3")
    log.end_row("4")


# ================================================================ main
def main():
    parser = argparse.ArgumentParser(description="PBL4 UT-10..12 data evidence")
    parser.add_argument("--ut", choices=["10", "11", "12", "all"], default="all")
    parser.add_argument("--run", default=None, help="so lan chay, vi du 01 (mac dinh: so tiep theo chua dung trong ngay)")
    args = parser.parse_args()
    stamp = datetime.now(LOCAL)
    suite = dict(
        **{"10": ut10, "11": ut11, "12": ut12}
    )
    chosen = list(suite) if args.ut == "all" else [args.ut]
    overall = 0
    run = args.run
    if run is None:
        # Next free number today, shared by all three UTs: 01, 02, ...
        n = 1
        while any((ROOT / "evidence" / f"UT-{u}" / "du-lieu" / f"UT{u}-{stamp:%Y%m%d}-{n:02d}").exists() for u in suite):
            n += 1
        run = f"{n:02d}"
    summary = []
    for ut in chosen:
        run_id = f"UT{ut}-{stamp:%Y%m%d}-{run}"
        out = ROOT / "evidence" / f"UT-{ut}" / "du-lieu" / run_id
        out.mkdir(parents=True, exist_ok=True)
        log = Recorder(out / f"{run_id}.log")
        log.run_id = run_id
        try:
            suite[ut](log, out)
        except Exception as error:  # an unexpected crash is a FAIL, never hidden
            import traceback
            log("CRASH " + "".join(traceback.format_exception(error)))
            log.failed += 1
        log.section(f"SUMMARY {run_id}")
        table(log, log.rows, [("row", lambda r: r[0]), ("result", lambda r: r[1]),
                              ("checks passed", lambda r: r[2]), ("failed", lambda r: r[3])])
        log(f"RESULT {log.passed} checks passed, {log.failed} failed -> Overall: {'PASS' if log.failed == 0 else 'FAIL'}")
        log(f"Evidence folder: {out.relative_to(ROOT)}")
        log(f"Finished: {datetime.now(LOCAL).isoformat(timespec='seconds')}")
        log.close()
        # temporary working databases are not evidence; keep only *_result.sqlite3
        for p in out.glob("*.sqlite3*"):
            if "_result" not in p.name and p.is_file():
                try:
                    p.unlink()
                except OSError:
                    pass
        overall |= log.failed > 0
        summary.append((run_id, log.passed, log.failed, out))
    print("")
    print("=" * 70)
    for run_id, passed, failed, out in summary:
        print(f"{run_id}: {passed} passed, {failed} failed -> {'PASS' if failed == 0 else 'FAIL'}  ({out.relative_to(ROOT)})")
    print("=" * 70)
    sys.exit(1 if overall else 0)


if __name__ == "__main__":
    main()
