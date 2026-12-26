"""Bộ máy của Phòng test: chạy từng bước trên đúng backend của dự án và giữ trạng thái cho màn hình.

Không sửa backend. Mỗi ca dùng một database SQLite tạm và một đồng hồ do ca test điều khiển.
"""

import csv
import html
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

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "backend"))
# app.main mở một database mặc định khi import: trỏ nó vào thư mục tạm, không đụng tới data/.
os.environ["PBL_DATA_DIR"] = tempfile.mkdtemp(prefix="pbl4-phong-test-")
os.environ["PBL_MODE"] = "simulation"

from app import main as central  # noqa: E402
from app.config import Config  # noqa: E402
from app.db.store import SCHEMA_VERSION, Store  # noqa: E402
from app.domain.models import (  # noqa: E402
    PROTOCOL_VERSION,
    Action,
    DeviceEvent,
    DomainError,
)
from app.domain.service import Service  # noqa: E402

VN = timezone(timedelta(hours=7))
LOAI = {"SERVICE": "Phục vụ", "BILL": "Thanh toán"}
DEN = {"RED": "ĐỎ", "GREEN": "XANH", "OFF": "TẮT"}
TRANG_THAI = {
    "REGISTERED": "Đã ghi nhận",
    "ACKNOWLEDGED": "Quản lý đã xác nhận",
    "COMPLETED": "Đã hoàn tất",
}
GIAO_VIEC = {
    "NONE": "Chưa giao",
    "DISPATCHED": "Đã gửi, chưa tới máy",
    "DELIVERED": "Đã tới máy, chờ bấm nhận",
    "ACCEPTED": "Nhân viên đã nhận",
}


class Dung(Exception):
    """Người dùng bấm dừng giữa ca."""


class DongHo:
    """Đồng hồ giả: chỉ đổi khi ca test đổi. thuc=True thì dùng giờ thật của máy."""

    offset = 0.0

    def __init__(self, thuc=False):
        self.thuc = thuc
        today = datetime.now(VN).replace(hour=9, minute=0, second=0, microsecond=0)
        self.now = self.t0 = time.time() if thuc else today.timestamp()

    def __call__(self):
        return time.time() if self.thuc else self.now


def gio(ts, ngay=False):
    if ts is None:
        return "—"
    d = datetime.fromtimestamp(ts, VN)
    text = d.strftime("%H:%M:%S.") + f"{d.microsecond // 1000:03d}"
    return d.strftime("%d/%m/%Y ") + text if ngay else text


def ma(request_id):
    return "—" if not request_id else request_id[:8]


def ten_ban(n):
    return f"Bàn {n:02d}"


class HongKhiLuu(Store):
    """Store có bước commit bị lỗi, như khi đầy đĩa hoặc hỏng ổ đĩa."""

    @contextmanager
    def transaction(self):
        with super().transaction() as db:
            yield db
            raise sqlite3.OperationalError("disk I/O error (lỗi cố ý tại bước commit)")


# Tiến trình con thật: xử lý một gói tin rồi bị tắt ngay (os._exit) đúng thời điểm cần thử.
TIEN_TRINH_CON = r"""
import os, sys
from contextlib import contextmanager
sys.path.insert(0, sys.argv[1])
from app.db.store import Store
from app.domain.models import DeviceEvent
from app.domain.service import Service
luc, path, now = sys.argv[2], sys.argv[3], float(sys.argv[4])
goi = DeviceEvent.model_validate_json(sys.argv[5])
class TatTruocKhiLuu(Store):
    @contextmanager
    def transaction(self):
        with super().transaction() as db:
            yield db
            print("DA_GHI_NHAP", flush=True)
            os._exit(9)
s = Service((TatTruocKhiLuu if luc == "truoc_khi_luu" else Store)(path, True), lambda: now)
if luc == "sau_khi_luu":
    s.event(goi)
    print("DA_COMMIT", flush=True)
    os._exit(9)
frames = s.exchange(goi)
print("DA_TRA_LOI " + ",".join(f["message_type"] for f in frames), flush=True)
os._exit(9)
"""


def git(*args):
    try:
        p = subprocess.run(
            ["git", *args], cwd=ROOT, capture_output=True, text=True, timeout=10
        )
        return p.stdout.strip() if p.returncode == 0 else ""
    except (OSError, subprocess.SubprocessError):
        return ""


def phien_ban():
    commit = git("rev-parse", "HEAD")
    doi = git("status", "--porcelain", "--", "backend/app", "frontend/src")
    return dict(
        nhanh=git("rev-parse", "--abbrev-ref", "HEAD") or "không đọc được git",
        commit=commit or "không đọc được git",
        code_da_sua_chua_commit=("có" if doi else "không") if commit else "không rõ",
        schema_database=SCHEMA_VERSION,
        giao_thuc_usb=PROTOCOL_VERSION,
        python=platform.python_version(),
        may=platform.platform(),
    )


class PhienTest:
    """Một lần chạy một ca. Luồng riêng chạy kịch bản; màn hình đọc self.anh()."""

    def __init__(self, ca, nguoi_chay="", toc_do=1.0, tung_buoc=False, co_man_hinh=True):
        self.ca, self.nguoi_chay = ca, nguoi_chay.strip()
        self.toc_do, self.tung_buoc, self.co_man_hinh = toc_do, tung_buoc, co_man_hinh
        self.cv = threading.Condition()
        self.tam_dung = self.huy = False
        self.duoc_di = 0
        self.bat_dau = datetime.now(VN)
        self.run_id = self._run_id()
        self.thu_muc = Path(tempfile.mkdtemp(prefix="pbl4-ca-"))
        self.clock = DongHo(ca.get("gio_thuc", False))
        self.retention = ca.get("giu_nhat_ky", 90)
        self.buoc_so = -1
        self.buoc = [dict(trang_thai="cho", dat=0, hong=0) for _ in ca["buoc"]]
        self.checks, self.khung_tin, self.nhat_ky = [], [], []
        self.den, self.may = {}, {101: None, 102: None}
        self.flow = self.panel = None
        self.pc = dict(trang_thai="chay", ghi_chu="Đang chạy")
        self.db = dict(trang_thai="", ghi_chu="Database trống")
        self.man = "minh_hoa"
        self.loi_dan = ""
        self.ket_qua, self.ket_thuc, self.noi_luu = None, None, None
        self.do_man_hinh = None
        self.v = 0
        self.mo_app()

    def _run_id(self):
        goc = ROOT / "evidence" / self.ca["ut"] / "minh-hoa"
        ten = f"{self.ca['ut'].replace('-', '')}-{self.ca['dong']}-{self.bat_dau:%Y%m%d}"
        n = 1
        while (goc / f"{ten}-{n:02d}").exists():
            n += 1
        return f"{ten}-{n:02d}"

    # ------------------------------------------------------------ backend thật của dự án
    def mo_app(self):
        central.DemoClock = lambda: self.clock
        self.app = central.create_app(
            Config(data_dir=str(self.thu_muc), retention_days=self.retention)
        )
        # Tắt bàn và máy nhân viên giả lập có sẵn của dashboard: nếu để chúng tự gửi tin
        # thì ca test không còn kiểm soát được ai gửi gì và gửi lúc nào.
        self.app.state.simulator.tick = lambda: None
        self.s = self.app.state.service
        self.path = self.s.store.path
        self.lan_mo = getattr(self, "lan_mo", 0) + 1

    def khoi_dong_lai(self, noi="Phần mềm trung tâm tắt rồi mở lại trên cùng file database"):
        self.dat_pc("tat", "Đã tắt")
        self.cho(1.2)
        self.mo_app()
        self.dat_db("ok", "Dữ liệu đọc từ đĩa")
        self.dat_pc("chay", "Vừa mở lại")
        self.ghi(noi)
        self.cho(1.0)

    # ------------------------------------------------------------ nhịp chạy
    def doi(self):
        with self.cv:
            self.v += 1
            self.cv.notify_all()

    def cho(self, giay):
        het = time.monotonic() + giay * self.toc_do
        with self.cv:
            while True:
                if self.huy:
                    raise Dung
                if self.tam_dung:
                    self.cv.wait(0.2)
                    het = max(het, time.monotonic() + 0.1)
                    continue
                con = het - time.monotonic()
                if con <= 0:
                    return
                self.cv.wait(min(con, 0.1))

    def sang_buoc(self):
        """Đóng bước đang làm, mở bước tiếp theo trong kế hoạch của ca."""
        self.dong_buoc()
        if self.tung_buoc and self.buoc_so >= 0:
            can = self.duoc_di + 1
            with self.cv:
                self.cho_bam = True
                self.v += 1
                while self.duoc_di < can and not self.huy and self.tung_buoc:
                    self.cv.wait(0.2)
                self.cho_bam = False
            if self.huy:
                raise Dung
        self.buoc_so += 1
        b = self.ca["buoc"][self.buoc_so]
        self.buoc[self.buoc_so]["trang_thai"] = "dang"
        self.loi_dan = b["lam"]
        self.flow = None
        self.ghi(f"BƯỚC {self.buoc_so + 1}: {b['ten']}")
        self.doi()
        self.cho(min(5.0, 1.6 + len(b["lam"]) / 38))

    cho_bam = False

    def dong_buoc(self):
        if self.buoc_so >= 0:
            b = self.buoc[self.buoc_so]
            b["trang_thai"] = "hong" if b["hong"] else "dat"
            self.doi()

    def noi(self, text, giay=2.0):
        self.loi_dan = text
        self.ghi(text)
        self.doi()
        self.cho(giay)

    def ghi(self, text):
        t = (datetime.now(VN) - self.bat_dau).total_seconds()
        self.nhat_ky.append(f"+{t:08.3f}s [đồng hồ ca {gio(self.clock(), True)}] {text}")

    def dat_pc(self, trang_thai, ghi_chu):
        self.pc = dict(trang_thai=trang_thai, ghi_chu=ghi_chu)
        self.doi()

    def dat_db(self, trang_thai, ghi_chu):
        self.db = dict(trang_thai=trang_thai, ghi_chu=ghi_chu)
        self.doi()

    def dat_panel(self, loai, **data):
        self.panel = dict(loai=loai, **data)
        self.doi()

    def dat_gio(self, tuoi, noi=None):
        """Đặt đồng hồ giả về đúng t0 + tuoi giây."""
        self.clock.now = self.clock.t0 + tuoi
        self.ghi(noi or f"Đặt đồng hồ ca test: {gio(self.clock.now, True)}")
        self.doi()
        self.cho(0.8)

    def dashboard(self, giay, text):
        self.man = "dashboard"
        self.noi(text, giay)
        self.man = "minh_hoa"
        self.doi()

    # ------------------------------------------------------------ gói tin
    def goi(self, kind, ban, token=1, boot=None, event_id=None, venue=1, **payload):
        return DeviceEvent(
            venue_id=venue,
            message_type=kind,
            event_id=event_id or uuid4().hex,
            node_id=ban,
            boot_id=1000 + ban if boot is None else boot,
            call_token=token,
            payload=payload,
        )

    def goi_nv(self, kind, may, request=None, lan_giao=None, **payload):
        if request:
            payload["assignment_revision"] = lan_giao or request["assignment_revision"]
        return DeviceEvent(
            venue_id=1,
            message_type=kind,
            event_id=uuid4().hex,
            node_id=may,
            boot_id=777,
            request_id=request["id"] if request else None,
            payload=payload,
        )

    @staticmethod
    def ta_goi(e):
        p, k = e.payload, e.message_type
        return {
            "CALL": f"GỌI · {LOAI.get(p.category, '')}",
            "DONE": "HOÀN TẤT (bấm đúp nút chìm)",
            "STATUS_POLL": "HỎI TRẠNG THÁI",
            "STATUS_APPLIED": f"BÁO: đèn đang {DEN.get(p.led, '')}",
            "NODE_HELLO": "VỪA KHỞI ĐỘNG LẠI, hỏi trung tâm",
            "STAFF_POLL": "HỎI CÓ VIỆC MỚI KHÔNG",
            "STAFF_APPLIED": "BÁO: đã hiện việc"
            if p.task == "SHOWN"
            else "BÁO: đã xóa việc"
            if p.task == "CLEARED"
            else "BÁO: đang làm",
            "STAFF_ACCEPT": "BẤM NHẬN VIỆC",
        }.get(k, k)

    @staticmethod
    def ta_tra(f):
        p, k = f["payload"], f["message_type"]
        if k == "CALL_RECEIPT":
            return f"ĐÃ LƯU · số {p['request_seq']} · đèn {DEN[p['led']]}"
        if k == "DONE_RECEIPT":
            return f"ĐÃ ĐÓNG số {p['request_seq']} · đèn TẮT"
        if k == "SET_REQUEST_STATUS":
            return f"Đèn {DEN[p['led']]}"
        if k == "DISPATCH":
            return f"VIỆC: {p['table_name']} · {LOAI[p['category']]}"
        if k == "DISPATCH_CANCEL":
            return "HỦY VIỆC trên máy này"
        if k == "ACCEPT_RECEIPT":
            return "ĐÃ GHI NHẬN bạn nhận việc"
        if k == "ERROR":
            return f"TỪ CHỐI: {p['reason']}"
        return "Không có gì mới" if k == "STAFF_STATUS" else k

    def nguon(self, e):
        return f"Máy NV {e.node_id}" if e.node_id > 100 else ten_ban(e.node_id)

    def _ghi_khung(self, e, frames, ket=""):
        self.khung_tin.append(
            dict(
                buoc=self.buoc_so + 1,
                gio_ca=gio(self.clock(), True),
                chieu="GỬI",
                nguon=self.nguon(e),
                loai=e.message_type,
                event_id=e.event_id,
                boot_id=e.boot_id,
                call_token=e.call_token,
                request_id=e.request_id or "",
                noi_dung=json.dumps(e.payload.model_dump(exclude_none=True), ensure_ascii=False),
            )
        )
        self.ghi(f"GỬI  {self.nguon(e)}: {e.message_type} token={e.call_token} · {self.ta_goi(e)}")
        for f in frames:
            self.khung_tin.append(
                dict(
                    buoc=self.buoc_so + 1,
                    gio_ca=gio(self.clock(), True),
                    chieu="TRẢ",
                    nguon=self.nguon(e),
                    loai=f["message_type"],
                    event_id="",
                    boot_id=f.get("boot_id", ""),
                    call_token=f.get("call_token", ""),
                    request_id=f.get("request_id") or "",
                    noi_dung=json.dumps(f["payload"], ensure_ascii=False),
                )
            )
            self.ghi(f"TRẢ  {self.nguon(e)}: {f['message_type']} yêu cầu {ma(f.get('request_id'))} · {self.ta_tra(f)}")
        if ket:
            self.ghi(ket)

    def gui(self, e, nhip=1.6, cu=False, service=None, nhan=""):
        """Gửi một gói tin vào đúng hàm mà gateway USB gọi; trả về các gói trung tâm trả lại."""
        ban = e.node_id <= 100
        if ban and not cu:
            d = self.den.setdefault(e.node_id, dict(led="OFF", boot=0, token=0))
            if (d["boot"], d["token"]) != (e.boot_id, e.call_token):
                d.update(boot=e.boot_id, token=e.call_token)
        loi = ""
        try:
            frames = (service or self.s).exchange(e)
        except sqlite3.Error as error:
            frames, loi = [], str(error)
        self._ghi_khung(e, frames, f"LỖI  {loi}" if loi else "")
        for f in frames:
            p = f["payload"]
            if ban:
                d = self.den.get(e.node_id)
                if d and p.get("led") and (f.get("boot_id"), f.get("call_token")) == (d["boot"], d["token"]):
                    d["led"] = p["led"]
            elif f["message_type"] == "DISPATCH":
                self.may[e.node_id] = dict(viec=f"{p['table_name']} · {LOAI[p['category']]}", tt="Đang rung, chờ bấm nhận")
            elif f["message_type"] == "DISPATCH_CANCEL":
                self.may[e.node_id] = dict(viec="", tt="Việc đã bị hủy trên máy này")
            elif f["message_type"] == "ACCEPT_RECEIPT" and self.may[e.node_id]:
                self.may[e.node_id]["tt"] = "Đã nhận việc"
        self.flow = dict(
            id=uuid4().hex[:6],
            nguon=self.nguon(e),
            nv=not ban,
            gui=self.ta_goi(e),
            nhan=nhan or ("PHÁT LẠI GÓI CŨ" if cu else ""),
            tra=[self.ta_tra(f) for f in frames],
            tu_choi=any(f["message_type"] == "ERROR" for f in frames),
            mat=False,
            loi=loi,
        )
        if loi:
            self.dat_db("loi", "Lưu lỗi, đã hủy thay đổi")
        else:
            self.dat_db("ok", "Đã lưu xuống đĩa")
        self.cho(nhip)
        return frames

    def ban_bao_den(self, *ban):
        """Bàn báo lại đèn đang sáng, như nút thật vẫn làm định kỳ. Không vẽ lên màn hình."""
        for n in ban:
            r = self.dang_mo(n)[0]
            d = self.den[n]
            e = self.goi("STATUS_APPLIED", n, token=d["token"], boot=d["boot"], led=d["led"], revision=r["led_revision"])
            self._ghi_khung(e, self.s.exchange(e))

    def mat_song(self, e, nhip=2.0):
        """Thiết bị gửi nhưng gói không bao giờ tới trung tâm."""
        self.ghi(f"MẤT SÓNG  {self.nguon(e)}: {self.ta_goi(e)} (gói không tới trung tâm)")
        self.flow = dict(id=uuid4().hex[:6], nguon=self.nguon(e), nv=e.node_id > 100, gui=self.ta_goi(e), nhan="MẤT SÓNG", tra=[], tu_choi=False, mat=True, loi="")
        self.doi()
        self.cho(nhip)

    def quan_ly(self, request_id, kind, nhip=1.6, **kwargs):
        """Thao tác của quản lý trên web. Trả về (yêu cầu, lý do bị từ chối)."""
        r = self.yc(request_id)
        ten = {"ack": "BẤM XÁC NHẬN", "dispatch": "GIAO VIỆC"}[kind]
        if kwargs.get("staff_id"):
            ten += f" cho máy {100 + kwargs['staff_id']}"
        if kwargs.get("confirm"):
            ten += " (đồng ý giao lại)"
        loi = None
        try:
            self.s.action(request_id, kind, Action(expected_version=r["version"], idempotency_key=uuid4().hex, **kwargs))
        except DomainError as error:
            loi = error.reason
        self.ghi(f"WEB  Quản lý: {ten} · {'TỪ CHỐI: ' + loi if loi else 'thành công'}")
        self.flow = dict(id=uuid4().hex[:6], nguon="Quản lý", web=True, nv=False, gui=ten, nhan="", tra=[f"TỪ CHỐI: {loi}" if loi else "ĐÃ LƯU"], tu_choi=bool(loi), mat=False, loi="")
        self.dat_db("ok", "Không đổi" if loi else "Đã lưu xuống đĩa")
        self.cho(nhip)
        return self.yc(request_id), loi

    def tam_goi_cung_luc(self, goi):
        """Tám gói gửi song song từ 8 luồng, cùng xuất phát."""
        rao = threading.Barrier(len(goi))

        def mot(e):
            rao.wait()
            return self.s.event(e)["request_id"]

        with ThreadPoolExecutor(len(goi)) as pool:
            ids = list(pool.map(mot, goi))
        for e, rid in zip(goi, ids):
            self.ghi(f"LUỒNG  {self.nguon(e)} {e.message_type} event={e.event_id[:8]} token={e.call_token} -> yêu cầu {ma(rid)}")
        self.dat_db("ok", "Đã lưu xuống đĩa")
        return ids

    def tat_dot_ngot(self, luc, e):
        """Chạy trung tâm trong một tiến trình riêng, xử lý gói e rồi bị tắt cứng tại thời điểm luc."""
        self.dat_pc("chay", "Tiến trình thử đang xử lý")
        self.flow = dict(id=uuid4().hex[:6], nguon=self.nguon(e), nv=False, gui=self.ta_goi(e), nhan="", tra=[], tu_choi=False, mat=False, loi="")
        self.dat_db("", "Đang ghi…")
        self.cho(1.0)
        p = subprocess.Popen(
            [sys.executable, "-c", TIEN_TRINH_CON, str(ROOT / "backend"), luc, self.path, repr(self.clock()), e.model_dump_json()],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8",
        )
        out, err = p.communicate(timeout=60)
        dau = out.strip().splitlines()[-1] if out.strip() else ""
        self.ghi(f"TIẾN TRÌNH {p.pid}: {dau or err.strip()[-300:]} · mã thoát {p.returncode}")
        self.khung_tin.append(dict(buoc=self.buoc_so + 1, gio_ca=gio(self.clock(), True), chieu="TẮT CỨNG", nguon=self.nguon(e), loai=e.message_type, event_id=e.event_id, boot_id=e.boot_id, call_token=e.call_token, request_id="", noi_dung=f"{luc}; pid={p.pid}; {dau}; exit={p.returncode}"))
        self.dat_pc("tat", f"ĐÃ BỊ TẮT CỨNG (tiến trình {p.pid}, mã thoát {p.returncode})")
        self.cho(1.8)
        return p.returncode, dau

    # ------------------------------------------------------------ đọc dữ liệu
    def yc(self, request_id):
        return self.s.store.read("SELECT * FROM requests WHERE id=?", (request_id,))[0]

    def tat_ca(self, ban=None):
        rows = self.s.store.read("SELECT * FROM requests ORDER BY seq")
        return [r for r in rows if ban is None or r["table_id"] == ban]

    def dang_mo(self, ban=None):
        rows = self.s.snapshot()["requests"]
        return [r for r in rows if ban is None or r["table_id"] == ban]

    def dem(self, loai, request_id=None):
        sql, args = "SELECT COUNT(*) AS n FROM events WHERE type=?", [loai]
        if request_id:
            sql, args = sql + " AND request_id=?", [*args, request_id]
        return self.s.store.read(sql, tuple(args))[0]["n"]

    def kiem(self, ten, mong_doi, thuc_te, nhip=0.75):
        """So sánh giá trị thật với kỳ vọng. Không có cách nào khác để một mục được tính ĐẠT."""
        dat = mong_doi == thuc_te
        hien = lambda v: "có" if v is True else "không" if v is False else "không có" if v in (None, [], ()) else str(v)  # noqa: E731
        self.checks.append(dict(buoc=self.buoc_so + 1, ten=ten, mong_doi=hien(mong_doi), thuc_te=hien(thuc_te), dat=dat))
        self.buoc[self.buoc_so]["dat" if dat else "hong"] += 1
        self.ghi(f"{'ĐẠT ' if dat else 'HỎNG'} {ten} | mong đợi: {hien(mong_doi)} | thực tế: {hien(thuc_te)}")
        self.doi()
        self.cho(nhip)
        return dat

    # ------------------------------------------------------------ chạy và lưu
    def chay(self):
        try:
            self.ca["chay"](self)
            self.dong_buoc()
            thieu = [b for b in self.buoc if b["trang_thai"] == "cho"]
            hong = sum(not c["dat"] for c in self.checks)
            self.ket_qua = "HỎNG" if hong or thieu or not self.checks else "ĐẠT"
        except Dung:
            self.ket_qua = "ĐÃ DỪNG"
        except Exception as error:  # lỗi bất ngờ luôn là HỎNG, không được che đi
            import traceback

            self.ghi("LỖI BẤT NGỜ\n" + traceback.format_exc())
            if self.buoc_so >= 0:
                self.buoc[self.buoc_so].update(trang_thai="hong")
            self.loi_dan = f"Lỗi bất ngờ: {error}"
            self.ket_qua = "HỎNG"
        self.ket_thuc = datetime.now(VN)
        self.ghi(f"KẾT QUẢ: {self.ket_qua}")
        try:
            if self.ket_qua != "ĐÃ DỪNG":
                self.noi_luu = str(self.luu().relative_to(ROOT))
        except OSError as error:
            self.noi_luu = f"KHÔNG LƯU ĐƯỢC: {error}"
        self.doi()

    def thong_tin(self):
        return dict(
            ma_lan_chay=self.run_id,
            unit_test=self.ca["ut"],
            dong_phieu=self.ca["phieu"],
            ten_ca=self.ca["ten"],
            ket_qua=self.ket_qua,
            so_kiem_tra_dat=sum(c["dat"] for c in self.checks),
            so_kiem_tra_hong=sum(not c["dat"] for c in self.checks),
            nguoi_chay=self.nguoi_chay or "(chưa ghi)",
            nguoi_duyet="(để trống, người duyệt tự ghi)",
            bat_dau_gio_that=self.bat_dau.isoformat(timespec="seconds"),
            ket_thuc_gio_that=self.ket_thuc.isoformat(timespec="seconds"),
            dong_ho_trong_du_lieu="GIỜ THẬT của máy" if self.clock.thuc else f"GIỜ GIẢ LẬP, bắt đầu {gio(self.clock.t0, True)} (+07:00)",
            pham_vi="Phần mềm trung tâm. Không có sóng radio, gateway USB hay nút bàn thật.",
            **phien_ban(),
        )

    def luu(self):
        out = ROOT / "evidence" / self.ca["ut"] / "minh-hoa" / self.run_id
        out.mkdir(parents=True)
        info = self.thong_tin()
        (out / "thong-tin.json").write_text(json.dumps(info, ensure_ascii=False, indent=2), encoding="utf-8")
        (out / "nhat-ky.txt").write_text("\n".join(self.nhat_ky) + "\n", encoding="utf-8")

        def bang(ten, rows):
            if not rows:
                return
            with open(out / ten, "w", newline="", encoding="utf-8-sig") as f:
                w = csv.DictWriter(f, list(rows[0]))
                w.writeheader()
                w.writerows(rows)

        bang("kiem-tra.csv", [dict(c, dat="ĐẠT" if c["dat"] else "HỎNG") for c in self.checks])
        bang("khung-tin.csv", self.khung_tin)
        bang("bang-requests.csv", self.s.store.read("SELECT * FROM requests ORDER BY seq"))
        bang("bang-events.csv", self.s.store.read("SELECT * FROM events ORDER BY id"))
        if self.do_man_hinh:
            bang("do-dong-ho-man-hinh.csv", self.do_man_hinh)
        if getattr(self, "csv_xuat", None):
            (out / "pbl4-events.csv").write_bytes(self.csv_xuat)
        src, dst = sqlite3.connect(self.path), sqlite3.connect(out / "database.sqlite3")
        src.backup(dst)
        dst.close()
        src.close()
        (out / "bao-cao.html").write_text(self.bao_cao(info), encoding="utf-8")
        return out

    def bao_cao(self, info):
        e = html.escape
        dong = "".join(f"<tr><th>{e(k.replace('_', ' '))}</th><td>{e(str(v))}</td></tr>" for k, v in info.items())
        phan = ""
        for i, b in enumerate(self.ca["buoc"], 1):
            ks = "".join(
                f"<tr><td>{e(c['ten'])}</td><td>{e(c['mong_doi'])}</td><td>{e(c['thuc_te'])}</td><td class={'d' if c['dat'] else 'h'}>{'ĐẠT' if c['dat'] else 'HỎNG'}</td></tr>"
                for c in self.checks if c["buoc"] == i
            )
            phan += f"<h3>Bước {i}. {e(b['ten'])}</h3><p><b>Làm:</b> {e(b['lam'])}</p><p><b>Output phải thấy:</b> {e(b['thay'])}</p>"
            if ks:
                phan += f"<table><tr><th>Kiểm tra</th><th>Mong đợi</th><th>Thực tế</th><th>Kết luận</th></tr>{ks}</table>"
        return (
            "<!doctype html><html lang=vi><meta charset=utf-8><title>" + e(self.run_id) + "</title><style>"
            "body{font:15px/1.5 'Segoe UI',Arial,sans-serif;max-width:1000px;margin:32px auto;padding:0 20px;color:#21332f}"
            "table{border-collapse:collapse;width:100%;margin:8px 0 20px}th,td{border:1px solid #dbe2dc;padding:6px 9px;text-align:left;vertical-align:top;overflow-wrap:anywhere}"
            "th{background:#f4f5f1}.d{color:#247356;font-weight:700}.h{color:#ac3932;font-weight:700}</style>"
            f"<h1>{e(self.ca['ut'])} · {e(self.ca['ten'])}</h1><p>Kết quả: <b class={'d' if self.ket_qua == 'ĐẠT' else 'h'}>{e(self.ket_qua)}</b></p>"
            f"<p><b>Mục tiêu:</b> {e(self.ca['muc_tieu'])}</p><p><b>Điều kiện đạt:</b> {e(self.ca['dat_khi'])}</p>{phan}<h2>Thông tin lần chạy</h2><table>{dong}</table>"
            "<p>Người chạy ký: ____________________ &nbsp; Người duyệt ký: ____________________ &nbsp; Ngày: __________</p></html>"
        )

    def don(self):
        shutil.rmtree(self.thu_muc, ignore_errors=True)

    # ------------------------------------------------------------ ảnh trạng thái cho màn hình
    def anh(self):
        rows = self.tat_ca()
        now = self.clock()
        stage = self.s.stage
        cu_nhat = {}
        for r in rows:
            cu_nhat[r["table_id"]] = r
        return dict(
            v=self.v,
            run_id=self.run_id,
            ca=mo_ta(self.ca),
            buoc_so=self.buoc_so,
            buoc=self.buoc,
            loi_dan=self.loi_dan,
            dong_ho=dict(text=gio(now), ngay=datetime.fromtimestamp(now, VN).strftime("%d/%m/%Y"), thuc=self.clock.thuc, troi=round(now - self.clock.t0, 1)),
            flow=self.flow,
            pc=self.pc,
            db=dict(self.db, so=len(rows), mo=sum(r["state"] != "COMPLETED" for r in rows)),
            ban=[
                dict(
                    so=n,
                    ten=ten_ban(n),
                    led=self.den.get(n, {}).get("led", "OFF"),
                    yc=None if n not in cu_nhat else dict(seq=cu_nhat[n]["seq"], loai=LOAI[cu_nhat[n]["category"]], mo=cu_nhat[n]["state"] != "COMPLETED"),
                )
                for n in self.ca["ban"]
            ],
            hang_doi=[
                dict(
                    seq=r["seq"], ban=ten_ban(r["table_id"]), loai=LOAI[r["category"]], ma=ma(r["id"]), gio=gio(r["received_at"]),
                    tt=TRANG_THAI[r["state"]], giao=GIAO_VIEC[stage(r)] if stage(r) != "NONE" else "", nguoi=100 + r["staff_id"] if r["staff_id"] else None,
                    mo=r["state"] != "COMPLETED", tuoi=round(now - r["received_at"], 1), nhac=gio(r["reminded_at"]) if r["reminded_at"] else "",
                )
                for r in rows
            ],
            may=[dict(so=k, **(v or dict(viec="", tt="Chưa có việc"))) for k, v in self.may.items()] if self.ca.get("nv") else [],
            su_kien=[
                dict(id=x["id"], gio=gio(x["received_at"]), loai=x["type"], ban=x["table_id"], ly_do=x["reason"] or "")
                for x in self.s.store.read("SELECT * FROM events ORDER BY id DESC LIMIT 7")
            ],
            panel=self.panel,
            checks=self.checks,
            man=self.man,
            lan_mo=self.lan_mo,
            tam_dung=self.tam_dung,
            tung_buoc=self.tung_buoc,
            cho_bam=self.cho_bam,
            toc_do=self.toc_do,
            ket_qua=self.ket_qua,
            noi_luu=self.noi_luu,
            giay=round(((self.ket_thuc or datetime.now(VN)) - self.bat_dau).total_seconds(), 1),
        )


def mo_ta(ca):
    return {k: v for k, v in ca.items() if k != "chay"}
