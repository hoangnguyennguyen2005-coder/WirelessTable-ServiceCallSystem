"""Phòng test UT-10, UT-11, UT-12: chạy từng ca có minh hoạ trên trình duyệt để xem và quay video.

    .venv\\Scripts\\python.exe evidence\\cong-cu\\phong-test\\phong_test.py            mở giao diện
    .venv\\Scripts\\python.exe evidence\\cong-cu\\phong-test\\phong_test.py --tat-ca   chạy nhanh, không giao diện
"""

import argparse
import sys
import threading
import webbrowser
from pathlib import Path

from may_test import ROOT, PhienTest, mo_ta, phien_ban
from kich_ban import CAC_CA

import uvicorn
from starlette.applications import Starlette
from starlette.responses import FileResponse, JSONResponse, RedirectResponse
from starlette.routing import Route

GIAO_DIEN = Path(__file__).with_name("giao-dien.html")


class PhongTest:
    def __init__(self):
        self.phien, self.lich_su, self.khoa = None, {}, threading.Lock()

    def bat_dau(self, ca_id, nguoi, toc_do, tung_buoc):
        ca = next(c for c in CAC_CA if c["id"] == ca_id)
        with self.khoa:
            self.dung()
            p = self.phien = PhienTest(ca, nguoi, toc_do, tung_buoc)

        def chay():
            p.chay()
            if p.ket_qua != "ĐÃ DỪNG":
                self.lich_su[ca_id] = dict(ket_qua=p.ket_qua, run_id=p.run_id, dat=sum(c["dat"] for c in p.checks), tong=len(p.checks))

        p.luong = threading.Thread(target=chay, daemon=True)
        p.luong.start()

    def dung(self):
        p = self.phien
        if p:
            with p.cv:
                p.huy = True
                p.cv.notify_all()
            p.luong.join(15)
            p.don()
        self.phien = None


phong = PhongTest()


async def trang(request):
    return FileResponse(GIAO_DIEN, headers={"Cache-Control": "no-store"})


def danh_sach(request):
    return JSONResponse(dict(ca=[mo_ta(c) for c in CAC_CA], lich_su=phong.lich_su, phien_ban=phien_ban()))


def anh(request):
    p = phong.phien
    if p is None:
        return JSONResponse(None)
    if request.query_params.get("v") == str(p.v) and not p.clock.thuc:
        return JSONResponse(dict(v=p.v, nhu_cu=True))
    return JSONResponse(p.anh())


async def lenh(request):
    # Chỉ nhận lệnh từ chính trang này trên máy này.
    if request.headers.get("sec-fetch-site", "same-origin") not in ("same-origin", "none"):
        return JSONResponse(dict(loi="Nguồn không hợp lệ"), status_code=403)
    d = await request.json()
    viec, p = d.get("viec"), phong.phien
    if viec == "bat_dau":
        from starlette.concurrency import run_in_threadpool

        await run_in_threadpool(phong.bat_dau, d["ca"], d.get("nguoi", ""), float(d.get("toc_do", 1)), bool(d.get("tung_buoc")))
    elif viec == "ve_danh_sach":
        from starlette.concurrency import run_in_threadpool

        await run_in_threadpool(phong.dung)
    elif p:
        with p.cv:
            if viec == "tam_dung":
                p.tam_dung = not p.tam_dung
            elif viec == "tiep":
                p.duoc_di += p.cho_bam
            elif viec == "toc_do":
                p.toc_do = float(d["toc_do"])
            elif viec == "tung_buoc":
                p.tung_buoc = bool(d["tung_buoc"])
            elif viec == "do_man_hinh" and p.ca.get("can_man_hinh") and p.do_man_hinh is None:
                p.do_man_hinh = [
                    dict(ms=float(m[0]), ban_1=int(m[1]), ban_2=int(m[2]), ban_3=int(m[3]), ban_4=int(m[4]), tab_hien=bool(m[5]))
                    for m in d["mau"][:20000]
                ]
            p.v += 1
            p.cv.notify_all()
    return JSONResponse(dict(ok=True))


async def video(request):
    """Nhận video do trình duyệt quay và lưu vào đúng thư mục của lần chạy vừa xong."""
    p = phong.phien
    if request.headers.get("sec-fetch-site", "same-origin") != "same-origin":
        return JSONResponse(dict(loi="Nguồn không hợp lệ"), status_code=403)
    if p is None or request.query_params.get("run") != p.run_id or not p.noi_luu:
        return JSONResponse(dict(loi="Không còn lần chạy này"), status_code=409)
    duoi = "mp4" if "mp4" in request.headers.get("content-type", "") else "webm"
    noi = ROOT / p.noi_luu / f"quay-man-hinh.{duoi}"
    with open(noi, "xb") as f:
        async for chunk in request.stream():
            f.write(chunk)
    return JSONResponse(dict(noi_luu=str(noi.relative_to(ROOT))))


phong_app = Starlette(
    routes=[
        Route("/test", trang),
        Route("/test/api/danh-sach", danh_sach),
        Route("/test/api/anh", anh),
        Route("/test/api/lenh", lenh, methods=["POST"]),
        Route("/test/api/video", video, methods=["POST"]),
    ]
)


async def cong(scope, receive, send):
    """/test là phòng test; mọi địa chỉ khác là dashboard thật chạy trên database của ca đang mở."""
    if scope["type"] == "lifespan":
        return await phong_app(scope, receive, send)
    if scope["path"].startswith("/test"):
        host = dict(scope["headers"]).get(b"host", b"").decode().rsplit(":", 1)[0]
        if host not in ("127.0.0.1", "localhost"):
            return await JSONResponse(dict(loi="Chỉ dùng trên máy này"), status_code=403)(scope, receive, send)
        return await phong_app(scope, receive, send)
    if phong.phien is None:
        return await RedirectResponse("/test")(scope, receive, send)

    async def gui(message):
        # Dashboard thật cấm nhúng khung. Chỉ ở phòng test, cho phép trang cùng địa chỉ nhúng nó.
        if message["type"] == "http.response.start":
            message["headers"] = [
                (k, v.replace(b"frame-ancestors 'none'", b"frame-ancestors 'self'")) for k, v in message["headers"]
            ]
        await send(message)

    await phong.phien.app(scope, receive, gui)


def chay_het(nguoi):
    hong = 0
    for ca in CAC_CA:
        if ca.get("can_man_hinh"):
            print(f"{ca['id']:<10} BỎ QUA  cần mở trên trình duyệt")
            continue
        p = PhienTest(ca, nguoi, toc_do=0, co_man_hinh=False)
        p.chay()
        print(f"{ca['id']:<10} {p.ket_qua}  {sum(c['dat'] for c in p.checks)}/{len(p.checks)} kiểm tra  {p.noi_luu}")
        for c in p.checks:
            if not c["dat"]:
                print(f"           HỎNG bước {c['buoc']}: {c['ten']} | mong đợi {c['mong_doi']} | thực tế {c['thuc_te']}")
        hong += p.ket_qua != "ĐẠT"
        p.don()
    return 1 if hong else 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--tat-ca", action="store_true", help="chạy hết các ca, không mở giao diện")
    parser.add_argument("--nguoi", default="", help="tên người chạy, ghi vào bằng chứng")
    parser.add_argument("--port", type=int, default=8010)
    parser.add_argument("--khong-mo", action="store_true", help="không tự mở trình duyệt")
    a = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    if a.tat_ca:
        sys.exit(chay_het(a.nguoi))
    url = f"http://127.0.0.1:{a.port}/test"
    print(f"Phòng test: {url}\nĐóng cửa sổ này hoặc bấm Ctrl+C để dừng.")
    if not a.khong_mo:
        threading.Timer(1.5, webbrowser.open, (url,)).start()
    uvicorn.run(cong, host="127.0.0.1", port=a.port, log_level="warning", timeout_graceful_shutdown=2)
