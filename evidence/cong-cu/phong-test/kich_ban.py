"""Test plan của UT-10, UT-11, UT-12 dưới dạng kịch bản chạy được.

Mỗi ca gồm: phần kế hoạch (mục tiêu, chuẩn bị, input, từng bước, output phải thấy, điều kiện đạt)
và hàm thực hiện đúng các bước đó trên backend thật của dự án.
"""

import csv
import io
from datetime import datetime, timedelta

from fastapi.testclient import TestClient

from may_test import DEN, LOAI, Config, HongKhiLuu, PhienTest, Service, gio, ma, ten_ban

CAC_CA = []


def ca(ut, dong, phieu, ten, muc_tieu, chuan_bi, dau_vao, dat_khi, buoc, ban, **them):
    def gan(fn):
        CAC_CA.append(
            dict(
                id=f"{ut}-{dong}", ut=ut, dong=dong, phieu=phieu, ten=ten, muc_tieu=muc_tieu,
                chuan_bi=chuan_bi, dau_vao=dau_vao, dat_khi=dat_khi, ban=ban,
                buoc=[dict(ten=a, lam=b, thay=c) for a, b, c in buoc], chay=fn, **them,
            )
        )
        return fn

    return gan


DB_TRONG = "Database tạm, trống, có sẵn 24 bàn và 2 máy nhân viên. Không đụng dữ liệu thật trong thư mục data."

# ================================================================ UT-10
THU_TU = [7, 3, 24, 1, 15, 10, 22, 5, 18, 2, 12, 20, 9, 16, 4, 23, 11, 6, 19, 14, 8, 21, 13, 17]


@ca(
    "UT-10", "1", "Dòng 1", "24 bàn gọi cùng một thời điểm",
    "Khi 24 bàn gọi trùng giờ, trung tâm vẫn nhận đủ 24 yêu cầu và xếp đúng thứ tự đến.",
    [DB_TRONG, "Đồng hồ đứng yên ở 09:00:00.000 để cả 24 yêu cầu có giờ giống hệt nhau."],
    "24 gói GỌI, mỗi bàn một gói. Thứ tự gửi cố ý xáo trộn: Bàn 07, 03, 24, 01, 15…",
    "Đủ 24 mã khác nhau, chỉ 1 mốc giờ, số thứ tự 1 đến 24, và hàng đợi trùng với thứ tự gửi.",
    [
        ("Chuẩn bị", "Kiểm tra database trống và cho đồng hồ đứng yên.", "24 đèn bàn đều tắt, hàng đợi trống."),
        ("24 bàn lần lượt gọi", "Gửi 24 gói GỌI theo thứ tự xáo trộn trong khi đồng hồ không chạy.", "Từng đèn chuyển đỏ; hàng đợi dài thêm từng dòng, bàn nào đến trước đứng trước."),
        ("Đếm yêu cầu", "Đọc database: có bao nhiêu mã, bao nhiêu mốc giờ, bao nhiêu sự kiện.", "24 mã khác nhau nhưng chỉ có 1 mốc giờ."),
        ("Kiểm tra thứ tự FIFO", "So hàng đợi của trung tâm với danh sách đã gửi.", "Số thứ tự 1 đến 24 và thứ tự bàn trùng khớp, dù giờ giống nhau."),
        ("Đối chiếu dashboard", "Mở dashboard thật của quản lý trên cùng dữ liệu này.", "Dashboard hiện 24 yêu cầu, Bàn 07 đứng đầu hàng đợi."),
    ],
    list(range(1, 25)),
)
def ut10_1(t: PhienTest):
    t.sang_buoc()
    t.kiem("Số yêu cầu ban đầu", 0, len(t.tat_ca()))
    t.sang_buoc()
    den = []
    for i, n in enumerate(THU_TU):
        t.loi_dan = f"Lượt {i + 1}/24: {ten_ban(n)} gọi. Đồng hồ vẫn là {gio(t.clock())}."
        frames = t.gui(t.goi("CALL", n, category="BILL" if n % 2 else "SERVICE"), nhip=0.6)
        den.append(frames[0]["payload"]["led"])
    t.kiem("Số bàn được trả lời \"đã lưu, đèn đỏ\"", 24, den.count("RED"))
    t.sang_buoc()
    rows = t.tat_ca()
    t.kiem("Số mã yêu cầu khác nhau", 24, len({r["id"] for r in rows}))
    t.kiem("Số yêu cầu đang mở", 24, len(t.dang_mo()))
    t.kiem("Số mốc giờ khác nhau", 1, len({r["received_at"] for r in rows}))
    t.kiem("Số sự kiện ĐĂNG KÝ trong nhật ký", 24, t.dem("REGISTERED"))
    t.sang_buoc()
    hang = t.dang_mo()
    t.kiem("Số thứ tự", "1 → 24 liên tục", "1 → 24 liên tục" if [r["seq"] for r in hang] == list(range(1, 25)) else str([r["seq"] for r in hang]))
    t.kiem("Thứ tự bàn trong hàng đợi", " ".join(map(str, THU_TU)), " ".join(str(r["table_id"]) for r in hang), 2.5)
    t.sang_buoc()
    snap = TestClient(t.app).get("/api/snapshot").json()["requests"]
    t.ban_bao_den(*THU_TU)
    t.dashboard(8, "Dashboard thật, đọc cùng database. Cột phải là hàng đợi. Giờ trên web tự chạy tiếp từ giờ trung tâm gửi.")
    t.kiem("Số yêu cầu dashboard nhận được", 24, len(snap))
    t.kiem("Bàn đứng đầu trên dashboard", ten_ban(THU_TU[0]), ten_ban(snap[0]["table_id"]))


@ca(
    "UT-10", "2", "Dòng 2", "Gửi lại không tạo yêu cầu trùng",
    "Một bàn đang có yêu cầu mở thì mọi lần gửi thêm đều về đúng yêu cầu cũ, không đổi loại, giờ hay thứ tự.",
    [DB_TRONG, "Dùng Bàn 01 (gửi lặp) và Bàn 02 (tám gói đầu tiên đến cùng lúc)."],
    "Gói gọi Thanh toán, gói gọi Phục vụ khi đang mở, gói cũ phát lại, và hai đợt 8 gói song song.",
    "Mỗi bàn chỉ có 1 yêu cầu. Mã, loại, giờ và số thứ tự của Bàn 01 không đổi sau mọi lần gửi.",
    [
        ("Bàn 01 gọi Thanh toán", "Gửi gói GỌI Thanh toán lúc 09:00:00.", "Yêu cầu số 1 được tạo, đèn đỏ."),
        ("Khách bấm thêm Phục vụ", "30 giây sau, Bàn 01 gửi thêm GỌI Phục vụ khi yêu cầu cũ còn mở.", "Vẫn là Thanh toán, vẫn số 1. Nhật ký ghi DUPLICATE và loại bị bỏ qua."),
        ("Phát lại gói cũ", "Gửi lại nguyên gói đầu tiên, như khi nút bàn không nhận được trả lời.", "Trả về đúng mã cũ, giờ vẫn 09:00:00."),
        ("Khởi động lại rồi gửi lại", "Tắt và mở lại phần mềm trung tâm, sau đó gửi lại gói cũ lần nữa.", "Vẫn đúng mã cũ, không có dòng mới."),
        ("8 gói cùng lúc vào Bàn 01", "Tám luồng cùng gửi GỌI vào bàn đang có yêu cầu.", "Cả 8 luồng nhận về cùng một mã."),
        ("8 gói cùng lúc vào bàn trống", "Tám luồng cùng gửi GỌI vào Bàn 02, lúc bàn chưa có yêu cầu nào.", "Chỉ một luồng tạo được yêu cầu, 7 luồng còn lại dùng chung mã đó."),
    ],
    [1, 2],
)
def ut10_2(t: PhienTest):
    t.sang_buoc()
    goc = t.goi("CALL", 1, category="BILL")
    t.gui(goc)
    r0 = t.dang_mo(1)[0]
    t.kiem("Yêu cầu được tạo", "số 1 · Thanh toán", f"số {r0['seq']} · {LOAI[r0['category']]}")

    def giu_nguyen(luc):
        rows = t.tat_ca(1)
        r = rows[0]
        t.kiem(f"{luc}: số yêu cầu của Bàn 01", 1, len(rows))
        t.kiem(f"{luc}: mã, loại, giờ, số", f"{ma(r0['id'])} · Thanh toán · 09:00:00.000 · số 1", f"{ma(r['id'])} · {LOAI[r['category']]} · {gio(r['received_at'])} · số {r['seq']}", 1.4)

    t.sang_buoc()
    t.dat_gio(30)
    t.gui(t.goi("CALL", 1, token=2, category="SERVICE"), cu=True, nhan="LOẠI KHÁC")
    giu_nguyen("Sau khi gọi Phục vụ")
    ly_do = t.s.event_log(kind="DUPLICATE")["items"][0]["reason"]
    t.kiem("Nhật ký ghi lại loại bị bỏ qua", "CALL:active_request_exists:ignored_SERVICE", ly_do)
    t.sang_buoc()
    t.dat_gio(35)
    t.gui(goc, cu=True)
    giu_nguyen("Sau khi phát lại")
    t.sang_buoc()
    t.dat_gio(40)
    t.khoi_dong_lai()
    t.gui(goc, cu=True)
    giu_nguyen("Sau khởi động lại")
    t.sang_buoc()
    t.dat_panel("luong", tieu_de="8 luồng cùng gửi vào Bàn 01", luong=[""] * 8)
    t.cho(1.2)
    ids = t.tam_goi_cung_luc([t.goi("CALL", 1, token=3, category="BILL") for _ in range(8)])
    t.dat_panel("luong", tieu_de="8 luồng cùng gửi vào Bàn 01", luong=[ma(i) for i in ids])
    t.cho(2.2)
    t.kiem("Mã mà 8 luồng nhận được", ma(r0["id"]), " ".join(sorted({ma(i) for i in ids})))
    giu_nguyen("Sau 8 luồng")
    t.sang_buoc()
    t.dat_panel("luong", tieu_de="8 luồng cùng gửi vào Bàn 02 đang trống", luong=[""] * 8)
    t.cho(1.2)
    ids = t.tam_goi_cung_luc([t.goi("CALL", 2, token=100 + i, category="SERVICE") for i in range(8)])
    t.dat_panel("luong", tieu_de="8 luồng cùng gửi vào Bàn 02 đang trống", luong=[ma(i) for i in ids])
    t.cho(2.2)
    t.kiem("Số yêu cầu của Bàn 02", 1, len(t.tat_ca(2)))
    t.kiem("Số mã khác nhau 8 luồng nhận được", 1, len(set(ids)))
    t.kiem("Tổng sự kiện ĐĂNG KÝ (mỗi bàn một)", 2, t.dem("REGISTERED"))


@ca(
    "UT-10", "3", "Dòng 3", "Lệnh cũ không đóng được yêu cầu mới",
    "Sau khi bàn hoàn tất và gọi lần mới, các gói cũ đến muộn không được đóng nhầm hay làm sống lại yêu cầu.",
    [DB_TRONG, "Dùng Bàn 01. Lần gọi thứ nhất có token 1, lần thứ hai có token 2."],
    "Một vòng gọi, xác nhận, hoàn tất; một lần gọi mới; rồi ba gói cũ của lần gọi thứ nhất.",
    "Yêu cầu mới có mã mới và vẫn mở. Yêu cầu cũ vẫn đóng. Báo cáo đèn xanh cũ bị từ chối.",
    [
        ("Lần gọi thứ nhất", "Bàn 01 gọi Phục vụ. Quản lý xác nhận. Bàn hỏi trạng thái và báo đèn đã xanh.", "Yêu cầu số 1, đèn đỏ rồi chuyển xanh."),
        ("Hoàn tất lần thứ nhất", "Nhân viên bấm đúp nút chìm tại bàn.", "Yêu cầu số 1 đóng, đèn tắt."),
        ("Lần gọi thứ hai", "Khách gọi Thanh toán ở cùng bàn.", "Yêu cầu số 2 có mã mới, đèn đỏ."),
        ("Phát lại HOÀN TẤT cũ", "Gửi lại gói HOÀN TẤT của lần thứ nhất, một lần nguyên gói và một lần với mã gói mới.", "Trung tâm chỉ nhắc lại rằng số 1 đã đóng. Số 2 vẫn mở, đèn vẫn đỏ."),
        ("Phát lại trạng thái cũ", "Gửi báo cáo \"đèn đang xanh\" của lần thứ nhất.", "Bị từ chối với lý do stale_device_status."),
    ],
    [1],
)
def ut10_3(t: PhienTest):
    t.sang_buoc()
    t.gui(t.goi("CALL", 1, category="SERVICE"))
    r1 = t.dang_mo(1)[0]
    t.dat_gio(20)
    t.quan_ly(r1["id"], "ack")
    t.dat_gio(22)
    t.gui(t.goi("STATUS_POLL", 1))
    t.gui(t.goi("STATUS_APPLIED", 1, led="GREEN", revision=2))
    t.kiem("Đèn Bàn 01 sau khi quản lý xác nhận", "XANH", DEN[t.den[1]["led"]])
    t.sang_buoc()
    t.dat_gio(80)
    done = t.goi("DONE", 1)
    t.gui(done)
    dong = t.yc(r1["id"])
    t.kiem("Yêu cầu số 1", "COMPLETED", dong["state"])
    t.sang_buoc()
    t.dat_gio(110)
    t.gui(t.goi("CALL", 1, token=2, category="BILL"))
    r2 = t.dang_mo(1)[0]
    t.kiem("Yêu cầu mới có mã khác", True, r2["id"] != r1["id"])
    t.kiem("Số thứ tự mới", 2, r2["seq"])
    t.sang_buoc()
    t.dat_gio(120)
    t.gui(done, cu=True, nhip=2.2)
    t.gui(t.goi("DONE", 1, token=1), cu=True, nhip=2.2)
    t.kiem("Yêu cầu số 2 (mới)", "REGISTERED", t.yc(r2["id"])["state"])
    t.kiem("Phiên bản của số 2 không đổi", 1, t.yc(r2["id"])["version"])
    t.kiem("Yêu cầu số 1 (cũ) giữ giờ hoàn tất", gio(dong["completed_at"]), gio(t.yc(r1["id"])["completed_at"]))
    t.kiem("Số sự kiện HOÀN TẤT", 1, t.dem("COMPLETED"))
    t.kiem("Đèn Bàn 01", "ĐỎ", DEN[t.den[1]["led"]])
    t.sang_buoc()
    f = t.gui(t.goi("STATUS_APPLIED", 1, led="GREEN", revision=2), cu=True, nhip=2.2)
    t.kiem("Trung tâm trả lời", "stale_device_status", f[0]["payload"].get("reason") if f else None)
    t.kiem("Yêu cầu đang mở của Bàn 01", "chỉ số 2", "chỉ số 2" if [r["seq"] for r in t.dang_mo(1)] == [2] else str([r["seq"] for r in t.dang_mo(1)]))


@ca(
    "UT-10", "4", "Dòng 4", "Lệnh lặp chỉ có tác dụng một lần, bàn lỗi không chặn bàn khác",
    "Nhận việc hay hoàn tất gửi hai lần chỉ tính một lần. Bàn khởi động lại nhận đúng yêu cầu cũ. Bàn lỗi không ảnh hưởng bàn khác.",
    [DB_TRONG, "Bàn 01 thử lệnh lặp, Bàn 02 thử thay pin, Bàn 05 gửi gói lỗi, Bàn 04 gọi bình thường."],
    "Hai lần nhận việc, hai lần hoàn tất, một lần khởi động lại nút bàn, ba gói lỗi, một gói gọi hợp lệ.",
    "Mỗi loại sự kiện chỉ có một lần. Bàn 02 giữ nguyên mã và giờ. Bàn 05 không tạo yêu cầu. Bàn 04 gọi được.",
    [
        ("Giao việc cho máy 101", "Bàn 01 gọi Thanh toán. Quản lý giao cho máy 101, máy hiện việc.", "Máy 101 hiện Bàn 01 và chờ bấm nhận."),
        ("Bấm nhận việc hai lần", "Máy 101 gửi NHẬN VIỆC, rồi gửi lại lần nữa 5 giây sau.", "Giờ nhận giữ nguyên lần đầu. Lần hai ghi DUPLICATE."),
        ("Hoàn tất hai lần", "Bàn 01 gửi HOÀN TẤT, rồi gửi lại nguyên gói.", "Chỉ một sự kiện HOÀN TẤT."),
        ("Bàn 02 thay pin", "Bàn 02 gọi Phục vụ. 60 giây sau nút bàn khởi động lại và hỏi trung tâm.", "Nhận lại đúng yêu cầu cũ, giờ gọi không bị đặt lại."),
        ("Bàn 05 gửi gói lỗi", "Bàn 05 gửi HOÀN TẤT khi không có yêu cầu, gửi sai mã quán, và một nút lạ số 99 gọi.", "Cả ba bị từ chối và ghi FAILURE."),
        ("Bàn 04 vẫn gọi được", "Ngay sau đó Bàn 04 gọi Thanh toán.", "Bàn 04 được ghi nhận bình thường."),
    ],
    [1, 2, 4, 5], nv=True,
)
def ut10_4(t: PhienTest):
    t.sang_buoc()
    t.gui(t.goi("CALL", 1, category="BILL"))
    r = t.dang_mo(1)[0]
    r, _ = t.quan_ly(r["id"], "dispatch", staff_id=1)
    t.gui(t.goi_nv("STAFF_POLL", 101))
    t.gui(t.goi_nv("STAFF_APPLIED", 101, r, task="SHOWN"))
    t.kiem("Trạng thái giao việc", "DELIVERED", t.s.stage(t.yc(r["id"])))
    t.sang_buoc()
    t.dat_gio(10)
    t.gui(t.goi_nv("STAFF_ACCEPT", 101, r))
    lan1 = t.yc(r["id"])
    t.dat_gio(15)
    t.gui(t.goi_nv("STAFF_ACCEPT", 101, r), nhan="LẦN HAI")
    lan2 = t.yc(r["id"])
    t.kiem("Giờ nhận việc", "09:00:10.000", gio(lan2["accepted_at"]))
    t.kiem("Phiên bản không tăng ở lần hai", lan1["version"], lan2["version"])
    t.kiem("Số sự kiện NHẬN VIỆC", 1, t.dem("ACCEPTED"))
    t.sang_buoc()
    t.dat_gio(40)
    done = t.goi("DONE", 1)
    t.gui(done)
    t.dat_gio(42)
    t.gui(done, cu=True)
    t.kiem("Số sự kiện HOÀN TẤT của Bàn 01", 1, t.dem("COMPLETED", r["id"]))
    t.kiem("Giờ hoàn tất giữ lần đầu", "09:00:40.000", gio(t.yc(r["id"])["completed_at"]))
    t.sang_buoc()
    t.dat_gio(50)
    t.gui(t.goi("CALL", 2, category="SERVICE"))
    r2 = t.dang_mo(2)[0]
    t.dat_gio(110)
    t.den[2] = dict(led="OFF", boot=0, token=0)
    t.noi("Nút Bàn 02 vừa thay pin: đèn tắt, bộ nhớ trống.", 2)
    f = t.gui(t.goi("NODE_HELLO", 2, token=0, boot=9999), nhip=2)
    t.kiem("Mã yêu cầu trung tâm trả lại", ma(r2["id"]), ma(f[0]["request_id"]))
    t.kiem("Giờ gọi của Bàn 02", "09:00:50.000", gio(t.yc(r2["id"])["received_at"]))
    t.kiem("Số yêu cầu của Bàn 02", 1, len(t.tat_ca(2)))
    t.kiem("Đèn Bàn 02 được khôi phục", "ĐỎ", DEN[t.den[2]["led"]])
    t.sang_buoc()
    ly_do = []
    for e in (t.goi("DONE", 5), t.goi("CALL", 5, venue=2, category="BILL"), t.goi("CALL", 99, category="BILL")):
        f = t.gui(e, cu=True, nhan="GÓI LỖI")
        ly_do.append(f[0]["payload"].get("reason"))
    t.kiem("Lý do từ chối", "no_request_for_correlation, wrong_venue, unknown_node", ", ".join(map(str, ly_do)), 1.5)
    t.kiem("Số yêu cầu của Bàn 05", 0, len(t.tat_ca(5)))
    t.kiem("Số sự kiện FAILURE", 3, t.dem("FAILURE"))
    t.sang_buoc()
    t.gui(t.goi("CALL", 4, category="BILL"))
    t.kiem("Yêu cầu của Bàn 04", "REGISTERED", (t.dang_mo(4) or [dict(state=None)])[0]["state"])
    t.kiem("Các bàn đang có yêu cầu mở", "2, 4", ", ".join(str(r["table_id"]) for r in t.dang_mo()))


# ================================================================ UT-11
@ca(
    "UT-11", "1", "Dòng 1", "Lưu lỗi thì không được báo thành công",
    "Trung tâm chỉ trả lời \"đã lưu\" hoặc \"đã đóng\" sau khi dữ liệu nằm chắc trên đĩa.",
    [DB_TRONG, "Thay bước commit bằng bản cố ý báo lỗi đĩa, rồi trả lại bản bình thường."],
    "Một gói GỌI và một gói HOÀN TẤT, mỗi gói gửi hai lần: lần đầu lưu lỗi, lần sau lưu được.",
    "Lưu lỗi: 0 gói trả lời và database không đổi. Gửi lại: đúng 1 yêu cầu, đúng 1 lần hoàn tất.",
    [
        ("Đăng ký khi đĩa lỗi", "Bật lỗi commit, Bàn 01 gọi Thanh toán.", "Không có trả lời, đèn không đỏ, database vẫn trống."),
        ("Bàn gửi lại, đĩa bình thường", "Tắt lỗi, Bàn 01 gửi lại đúng gói đó.", "Trả lời \"đã lưu\", đèn đỏ. Đọc bằng kết nối khác vẫn thấy dữ liệu."),
        ("Hoàn tất khi đĩa lỗi", "Bật lại lỗi commit, bàn gửi HOÀN TẤT.", "Không có trả lời, yêu cầu vẫn mở, đèn vẫn đỏ."),
        ("Gửi lại HOÀN TẤT", "Tắt lỗi, bàn gửi lại đúng gói đó.", "Trả lời \"đã đóng\", đèn tắt, chỉ một sự kiện HOÀN TẤT."),
    ],
    [1],
)
def ut11_1(t: PhienTest):
    import sqlite3

    hong = lambda: Service(HongKhiLuu(t.path, True), t.clock)  # noqa: E731
    t.sang_buoc()
    call = t.goi("CALL", 1, category="BILL")
    f = t.gui(call, service=hong(), nhip=3)
    t.kiem("Số gói trả lời cho bàn", 0, len(f))
    t.kiem("Số yêu cầu trong database", 0, len(t.tat_ca()))
    t.kiem("Đèn Bàn 01", "TẮT", DEN[t.den[1]["led"]])
    t.sang_buoc()
    t.dat_gio(1)
    f = t.gui(call, nhip=2)
    khac = sqlite3.connect(t.path)
    tren_dia = khac.execute("SELECT seq,state,category FROM requests").fetchall()
    khac.close()
    t.kiem("Gói trả lời", "CALL_RECEIPT", ", ".join(x["message_type"] for x in f))
    t.kiem("Kết nối SQLite độc lập đọc được", "[(1, 'REGISTERED', 'BILL')]", str(tren_dia))
    t.kiem("Đèn Bàn 01", "ĐỎ", DEN[t.den[1]["led"]])
    t.sang_buoc()
    t.dat_gio(60)
    done = t.goi("DONE", 1)
    f = t.gui(done, service=hong(), nhip=3)
    t.kiem("Số gói trả lời cho bàn", 0, len(f))
    t.kiem("Yêu cầu vẫn mở", "REGISTERED", t.tat_ca()[0]["state"])
    t.kiem("Đèn Bàn 01", "ĐỎ", DEN[t.den[1]["led"]])
    t.sang_buoc()
    t.dat_gio(61)
    f = t.gui(done, nhip=2)
    t.kiem("Gói trả lời", "DONE_RECEIPT", ", ".join(x["message_type"] for x in f))
    t.kiem("Yêu cầu", "COMPLETED", t.tat_ca()[0]["state"])
    t.kiem("Số sự kiện HOÀN TẤT", 1, t.dem("COMPLETED"))
    t.kiem("Đèn Bàn 01", "TẮT", DEN[t.den[1]["led"]])


BA_LUC = [
    ("truoc_khi_luu", "đã ghi nháp, chưa commit", "DA_GHI_NHAP"),
    ("sau_khi_luu", "đã commit, chưa trả lời", "DA_COMMIT"),
    ("sau_khi_tra_loi", "đã commit, đã trả lời", "DA_TRA_LOI"),
]


def cho_bi_tat(dau):
    """Đổi dấu mốc mà tiến trình con in ra ngay trước khi bị tắt thành lời."""
    return next((loi for _, loi, d in BA_LUC if dau.split(" ")[0] == d), dau or "không rõ")


@ca(
    "UT-11", "2A", "Dòng 2, phần đăng ký", "Tắt đột ngột lúc đang đăng ký",
    "Phần mềm bị tắt cứng ở bất kỳ lúc nào khi đăng ký cũng không mất yêu cầu đã báo và không tạo bản trùng.",
    [DB_TRONG, "Mỗi lần thử chạy trung tâm trong một tiến trình Windows riêng rồi tắt cứng (mã thoát 9)."],
    "Ba gói GỌI của Bàn 01, 02, 03. Mỗi gói bị tắt ở một thời điểm khác nhau, sau đó bàn gửi lại.",
    "Trước khi lưu: không còn gì, gửi lại mới có. Sau khi lưu: còn đúng mã và giờ cũ. Mỗi bàn đúng 1 yêu cầu.",
    [
        ("Tắt trước khi lưu", "Bàn 01 gọi. Tiến trình bị tắt khi đã ghi nháp nhưng chưa commit.", "Mở lại: không có yêu cầu nào của Bàn 01."),
        ("Bàn 01 gửi lại", "Bàn chưa nhận trả lời nên gửi lại sau 5 giây.", "Tạo đúng 1 yêu cầu, giờ là lúc gửi lại."),
        ("Tắt sau khi lưu, chưa trả lời", "Bàn 02 gọi. Tiến trình bị tắt ngay sau commit.", "Mở lại: yêu cầu của Bàn 02 vẫn còn dù bàn chưa hề nhận trả lời."),
        ("Bàn 02 gửi lại", "Bàn gửi lại sau 5 giây.", "Vẫn mã cũ, giờ cũ. Nhật ký thêm DUPLICATE."),
        ("Tắt sau khi đã trả lời", "Bàn 03 gọi, đã nhận trả lời, rồi tiến trình bị tắt. Sau đó bàn gửi lại.", "Vẫn đúng 1 yêu cầu, mã và giờ không đổi."),
    ],
    [1, 2, 3],
)
def ut11_2a(t: PhienTest):
    def thu(i):
        luc, loi, _ = BA_LUC[i]
        e = t.goi("CALL", i + 1, category="BILL")
        rc, out = t.tat_dot_ngot(luc, e)
        t.kiem("Tiến trình bị tắt đúng chỗ", f"{loi}, mã thoát 9", f"{cho_bi_tat(out)}, mã thoát {rc}")
        t.khoi_dong_lai("Mở lại trung tâm sau khi bị tắt cứng")
        return e, t.tat_ca(i + 1)

    t.sang_buoc()
    e, con = thu(0)
    t.kiem("Yêu cầu của Bàn 01 sau khi mở lại", 0, len(con))
    t.sang_buoc()
    t.dat_gio(5)
    t.gui(e)
    r = t.tat_ca(1)
    t.kiem("Số yêu cầu của Bàn 01", 1, len(r))
    t.kiem("Giờ ghi nhận", "09:00:05.000", gio(r[0]["received_at"]))
    t.sang_buoc()
    t.dat_gio(20)
    e, con = thu(1)
    t.kiem("Yêu cầu của Bàn 02 sau khi mở lại", 1, len(con))
    t.sang_buoc()
    t.dat_gio(25)
    t.gui(e)
    r = t.tat_ca(2)
    t.kiem("Mã yêu cầu", ma(con[0]["id"]), ma(r[0]["id"]))
    t.kiem("Giờ ghi nhận gốc", "09:00:20.000", gio(r[0]["received_at"]))
    t.kiem("Số yêu cầu của Bàn 02", 1, len(r))
    t.kiem("Số sự kiện DUPLICATE của Bàn 02", 1, t.dem("DUPLICATE", r[0]["id"]))
    t.sang_buoc()
    t.dat_gio(40)
    e, con = thu(2)
    t.dat_gio(45)
    t.gui(e)
    r = t.tat_ca(3)
    t.kiem("Mã và giờ của Bàn 03", f"{ma(con[0]['id'])} · 09:00:40.000", f"{ma(r[0]['id'])} · {gio(r[0]['received_at'])}")
    t.kiem("Số yêu cầu của Bàn 03", 1, len(r))
    t.kiem("Thứ tự hàng đợi", "1, 2, 3", ", ".join(str(x["table_id"]) for x in t.dang_mo()))


@ca(
    "UT-11", "2B", "Dòng 2, phần hoàn tất (ca bổ sung)", "Tắt đột ngột lúc đang hoàn tất",
    "Phần mềm bị tắt cứng khi đang đóng yêu cầu thì không đóng giả và không đóng hai lần.",
    ["Database tạm. Bàn 01, 02, 03 đã có yêu cầu mở từ 09:00:00.", "Tắt cứng bằng tiến trình Windows riêng, giống ca 2A."],
    "Ba gói HOÀN TẤT, mỗi gói bị tắt ở một thời điểm khác nhau, sau đó bàn gửi lại.",
    "Trước khi lưu: yêu cầu vẫn mở. Sau khi lưu: vẫn đóng, giữ giờ hoàn tất đầu tiên. Mỗi bàn đúng 1 sự kiện HOÀN TẤT.",
    [
        ("Chuẩn bị ba yêu cầu", "Bàn 01, 02, 03 lần lượt gọi.", "Ba đèn đỏ, ba yêu cầu mở."),
        ("Tắt trước khi lưu", "Bàn 01 gửi HOÀN TẤT, tiến trình bị tắt trước commit. Mở lại rồi bàn gửi lại.", "Sau khi mở lại vẫn mở, không đóng giả. Gửi lại mới đóng."),
        ("Tắt sau khi lưu, chưa trả lời", "Bàn 02 gửi HOÀN TẤT, tiến trình bị tắt ngay sau commit. Mở lại rồi bàn gửi lại.", "Sau khi mở lại đã đóng. Gửi lại chỉ nhận trả lời, giờ hoàn tất không đổi."),
        ("Tắt sau khi đã trả lời", "Bàn 03 gửi HOÀN TẤT, đã nhận trả lời, rồi tiến trình bị tắt. Mở lại rồi bàn gửi lại.", "Vẫn đóng, giờ hoàn tất không đổi."),
        ("Tổng kết", "Đếm yêu cầu còn mở và sự kiện HOÀN TẤT của cả ba bàn.", "0 yêu cầu mở, mỗi bàn đúng 1 lần hoàn tất."),
    ],
    [1, 2, 3],
)
def ut11_2b(t: PhienTest):
    t.sang_buoc()
    for n in (1, 2, 3):
        t.gui(t.goi("CALL", n, category="BILL"), nhip=1)
    t.kiem("Số yêu cầu đang mở", 3, len(t.dang_mo()))
    for i, (luc, loi, _) in enumerate(BA_LUC):
        n = i + 1
        t.sang_buoc()
        t.dat_gio(60 * n)
        done = t.goi("DONE", n)
        rc, out = t.tat_dot_ngot(luc, done)
        t.kiem("Tiến trình bị tắt đúng chỗ", f"{loi}, mã thoát 9", f"{cho_bi_tat(out)}, mã thoát {rc}")
        t.khoi_dong_lai("Mở lại trung tâm sau khi bị tắt cứng")
        r = t.tat_ca(n)[0]
        t.kiem(f"{ten_ban(n)} sau khi mở lại", "REGISTERED" if i == 0 else "COMPLETED", r["state"])
        t.dat_gio(60 * n + 5)
        f = t.gui(done)
        r = t.tat_ca(n)[0]
        t.kiem("Gói trả lời khi gửi lại", "DONE_RECEIPT", f[0]["message_type"] if f else None)
        t.kiem("Giờ hoàn tất", f"09:0{n}:0{5 if i == 0 else 0}.000", gio(r["completed_at"]))
    t.sang_buoc()
    t.kiem("Số yêu cầu còn mở", 0, len(t.dang_mo()))
    for n in (1, 2, 3):
        t.kiem(f"Số sự kiện HOÀN TẤT của {ten_ban(n)}", 1, t.dem("COMPLETED", t.tat_ca(n)[0]["id"]))


@ca(
    "UT-11", "2C", "Dòng 2, phần trạng thái", "Khởi động lại khi hàng đợi có nhiều trạng thái",
    "Mở lại phần mềm thì mã, giờ, thứ tự, trạng thái và lệnh đang chờ gửi đều còn nguyên.",
    [DB_TRONG, "Tạo ba yêu cầu ở ba trạng thái khác nhau trước khi khởi động lại."],
    "Bàn 01 đã được quản lý xác nhận, Bàn 02 đã có nhân viên nhận, Bàn 03 mới gọi.",
    "Mọi cột của bảng yêu cầu và hàng đợi lệnh giống hệt trước khi tắt. Lệnh đèn xanh vẫn tới Bàn 01.",
    [
        ("Tạo ba trạng thái", "Ba bàn gọi cách nhau 5 giây. Quản lý xác nhận Bàn 01, giao Bàn 02 cho máy 102 và nhân viên bấm nhận.", "Ba dòng với ba trạng thái khác nhau."),
        ("Tắt và mở lại", "Chụp lại toàn bộ bảng, tắt phần mềm, rồi mở lại từ cùng file.", "Phần mềm chạy lại, hàng đợi hiện đủ ba dòng."),
        ("So sánh trước và sau", "So từng cột của bảng yêu cầu và bảng lệnh chờ gửi.", "Giống nhau hoàn toàn."),
        ("Lệnh chờ gửi vẫn còn", "Bàn 01 hỏi trạng thái lần đầu sau khi trung tâm mở lại.", "Nhận được lệnh đèn xanh đã tạo từ trước khi tắt."),
    ],
    [1, 2, 3], nv=True,
)
def ut11_2c(t: PhienTest):
    t.sang_buoc()
    for i, n in enumerate((1, 2, 3)):
        t.clock.now = t.clock.t0 + 5 * i
        t.gui(t.goi("CALL", n, category="BILL" if n == 1 else "SERVICE"), nhip=1)
    a, b, _ = t.dang_mo()
    t.quan_ly(a["id"], "ack")
    b, _ = t.quan_ly(b["id"], "dispatch", staff_id=2)
    t.gui(t.goi_nv("STAFF_POLL", 102))
    t.gui(t.goi_nv("STAFF_APPLIED", 102, b, task="SHOWN"))
    t.gui(t.goi_nv("STAFF_ACCEPT", 102, b))
    ba = lambda: " | ".join(f"{r['table_id']}: {r['state']}/{t.s.stage(r)}" for r in t.dang_mo())  # noqa: E731
    mong = "1: ACKNOWLEDGED/NONE | 2: REGISTERED/ACCEPTED | 3: REGISTERED/NONE"
    t.kiem("Ba trạng thái", mong, ba(), 2)
    t.sang_buoc()
    truoc = t.tat_ca()
    lenh = t.s.store.read("SELECT rowid,* FROM outbox ORDER BY rowid")
    t.khoi_dong_lai()
    t.kiem("Số yêu cầu sau khi mở lại", 3, len(t.dang_mo()))
    t.sang_buoc()
    sau = t.tat_ca()
    khac = [k for x, y in zip(truoc, sau) for k in x if x[k] != y[k]]
    t.kiem(f"Số cột khác nhau (3 dòng × {len(truoc[0])} cột)", 0, len(khac))
    t.kiem("Bảng lệnh chờ gửi giống hệt", True, lenh == t.s.store.read("SELECT rowid,* FROM outbox ORDER BY rowid"))
    t.kiem("Ba trạng thái", mong, ba(), 2)
    t.sang_buoc()
    t.dat_gio(20)
    f = t.gui(t.goi("STATUS_POLL", 1), nhip=2)
    t.kiem("Lệnh Bàn 01 nhận được", "đèn XANH", f"đèn {DEN[f[0]['payload']['led']]}")
    t.kiem("Đèn Bàn 01", "XANH", DEN[t.den[1]["led"]])


TAM = [
    ("REGISTERED", "Đăng ký"), ("DUPLICATE", "Gửi trùng"), ("FAILURE", "Lỗi"), ("ACKNOWLEDGED", "Quản lý xác nhận"),
    ("DISPATCHED", "Giao việc"), ("ACCEPTED", "Nhân viên nhận"), ("OVERDUE", "Quá hạn"), ("COMPLETED", "Hoàn tất"),
]
COT = "id time epoch event table_id table_name category request_seq request_id staff_id staff_name source actor detail".split()


@ca(
    "UT-11", "3", "Dòng 3", "Đủ 8 loại sự kiện và xuất CSV",
    "Nhật ký ghi đủ 8 loại sự kiện, file CSV đọc được và không chứa thông tin của khách.",
    [DB_TRONG, "Bàn 01 đi hết một vòng phục vụ. Bàn 05 tạo sự kiện lỗi."],
    "Các thao tác lần lượt sinh ra 8 loại sự kiện, sau đó tải /api/events.csv của phần mềm.",
    "Đủ 8 loại. 14 cột đúng thiết kế. Mọi dòng của Bàn 01 đúng bàn, loại, mã. Giờ theo chuẩn ISO 8601 múi +07:00.",
    [
        ("Đăng ký, gửi trùng, lỗi", "Bàn 01 gọi Thanh toán rồi gửi trùng. Bàn 05 gửi HOÀN TẤT khi không có yêu cầu.", "3 ô đầu sáng: Đăng ký, Gửi trùng, Lỗi."),
        ("Xác nhận, giao, nhận", "Quản lý xác nhận và giao cho máy 101. Nhân viên bấm nhận.", "Thêm 3 ô sáng: Xác nhận, Giao việc, Nhân viên nhận."),
        ("Quá hạn, hoàn tất", "Đưa đồng hồ tới 300 giây, chạy bộ nhắc, rồi bấm đúp tại bàn.", "Đủ 8 ô sáng."),
        ("Xuất CSV", "Tải file CSV từ đúng địa chỉ mà nút Tải CSV trên web dùng.", "Bảng CSV hiện từng dòng theo thời gian."),
        ("Kiểm tra nội dung", "Đọc lại file CSV và so với dữ liệu gốc.", "Đủ loại, đúng cột, đúng bàn, không có cột về khách."),
    ],
    [1, 5], nv=True,
)
def ut11_3(t: PhienTest):
    def tam():
        t.dat_panel("tam", o=[dict(ma=k, ten=v, so=t.dem(k)) for k, v in TAM])

    t.sang_buoc()
    tam()
    t.gui(t.goi("CALL", 1, category="BILL"))
    tam()
    t.dat_gio(2)
    t.gui(t.goi("CALL", 1, category="BILL"), nhan="GỬI TRÙNG")
    tam()
    t.gui(t.goi("DONE", 5), cu=True, nhan="GÓI LỖI")
    tam()
    r = t.dang_mo(1)[0]
    t.kiem("Số loại đã có", 3, sum(t.dem(k) > 0 for k, _ in TAM))
    t.sang_buoc()
    t.dat_gio(10)
    t.quan_ly(r["id"], "ack")
    tam()
    r, _ = t.quan_ly(r["id"], "dispatch", staff_id=1)
    tam()
    t.dat_gio(12)
    t.gui(t.goi_nv("STAFF_POLL", 101))
    t.gui(t.goi_nv("STAFF_APPLIED", 101, r, task="SHOWN"))
    t.dat_gio(15)
    t.gui(t.goi_nv("STAFF_ACCEPT", 101, r))
    tam()
    t.kiem("Số loại đã có", 6, sum(t.dem(k) > 0 for k, _ in TAM))
    t.sang_buoc()
    t.dat_gio(300)
    t.s.remind()
    tam()
    t.cho(1.2)
    t.dat_gio(320)
    t.gui(t.goi("DONE", 1))
    tam()
    t.kiem("Số loại đã có", 8, sum(t.dem(k) > 0 for k, _ in TAM), 1.5)
    t.sang_buoc()
    tra = TestClient(t.app).get("/api/events.csv")
    t.csv_xuat = tra.content
    rows = list(csv.DictReader(io.StringIO(tra.content.decode("utf-8-sig"))))
    t.dat_panel("csv", dong=[[x["id"], x["time"], x["event"], x["table_name"], x["category"], x["request_seq"], ma(x["request_id"]), x["staff_name"], x["detail"]] for x in rows])
    t.kiem("Mã trả lời của máy chủ", 200, tra.status_code)
    t.kiem("Số dòng CSV = số sự kiện trong database", t.s.event_log(limit=1)["total"], len(rows))
    t.cho(4)
    t.sang_buoc()
    co = {x["event"] for x in rows}
    t.kiem("Loại sự kiện còn thiếu", [], [k for k, _ in TAM if k not in co])
    t.kiem("14 cột đúng thiết kế, không có cột về khách", " ".join(COT), " ".join(rows[0]), 1.5)
    cua1 = [x for x in rows if x["event"] in dict(TAM) and x["event"] != "FAILURE"]
    t.kiem("Các dòng của Bàn 01 đúng bàn, loại, số, mã", f"Bàn 01/BILL/1/{ma(r['id'])}", " ".join(sorted({f"{x['table_name']}/{x['category']}/{x['request_seq']}/{ma(x['request_id'])}" for x in cua1})))
    lech = [x["id"] for x in rows if datetime.fromisoformat(x["time"]).utcoffset() != timedelta(hours=7) or abs(datetime.fromisoformat(x["time"]).timestamp() - float(x["epoch"])) > 0.002]
    t.kiem("Dòng có giờ sai chuẩn hoặc sai múi +07:00", [], lech)
    loi = [x for x in rows if x["event"] == "FAILURE"][0]
    t.kiem("Dòng lỗi ghi đúng bàn, không gán bừa mã", "Bàn 05 / trống", f"{loi['table_name']} / {loi['request_id'] or 'trống'}")


@ca(
    "UT-11", "4", "Dòng 4", "Giữ nhật ký ít nhất 30 ngày",
    "Sự kiện không bị xóa trước 30 ngày, kể cả khi phần mềm khởi động lại nhiều lần.",
    ["Database tạm, đặt thời hạn giữ là 30 ngày (mức thấp nhất được phép; mặc định của phần mềm là 90).", "Đồng hồ giả nhảy tới ngày 29, 30, 31. Đây không phải lần chạy thật kéo dài một tháng."],
    "Một yêu cầu đã hoàn tất ở ngày 0, có 2 sự kiện.",
    "Ngày 29 và 30 còn đủ 2 sự kiện. Ngày 31 mới xóa. Không thể đặt thời hạn dưới 30 ngày.",
    [
        ("Ngày 0", "Bàn 01 gọi rồi hoàn tất sau 60 giây.", "Nhật ký có 2 sự kiện của yêu cầu này."),
        ("Ngày 29", "Tua đồng hồ tới ngày 29, khởi động lại, chạy dọn nhật ký.", "Còn đủ 2 sự kiện."),
        ("Ngày 30", "Tua tới đúng ngày 30, khởi động lại, chạy dọn nhật ký.", "Vẫn còn đủ 2 sự kiện."),
        ("Ngày 31", "Tua tới ngày 31, khởi động lại, chạy dọn nhật ký.", "2 sự kiện đã quá hạn bị xóa. Yêu cầu vẫn còn trong lịch sử."),
        ("Thử đặt dưới 30 ngày", "Thử cấu hình thời hạn 29 ngày.", "Phần mềm từ chối cấu hình."),
    ],
    [1], giu_nhat_ky=30,
)
def ut11_4(t: PhienTest):
    t.sang_buoc()
    t.gui(t.goi("CALL", 1, category="BILL"))
    r = t.dang_mo(1)[0]
    t.dat_gio(60)
    t.gui(t.goi("DONE", 1))
    con = lambda: len(t.s.store.read("SELECT id FROM events WHERE request_id=?", (r["id"],)))  # noqa: E731
    t.kiem("Số sự kiện của yêu cầu", 2, con())
    ngay = [dict(ngay=d, con=None, mong=m) for d, m in ((0, 2), (29, 2), (30, 2), (31, 0))]
    ngay[0]["con"] = con()
    t.dat_panel("ngay", ngay=ngay)
    for i, (d, mong) in enumerate(((29, 2), (30, 2), (31, 0)), 1):
        t.sang_buoc()
        t.dat_gio(d * 86400, f"Tua đồng hồ giả tới ngày {d}")
        t.khoi_dong_lai()
        xoa = t.s.prune()
        t.ghi(f"Dọn nhật ký ngày {d}: xóa {xoa} dòng")
        ngay[i]["con"] = con()
        t.dat_panel("ngay", ngay=ngay)
        t.cho(1.2)
        t.kiem(f"Ngày {d}: số sự kiện còn lại", mong, con())
    t.kiem("Yêu cầu vẫn còn trong lịch sử", 1, t.s.history()["total"])
    t.sang_buoc()
    try:
        Config(retention_days=29)
        loi = "được chấp nhận"
    except ValueError as error:
        loi = str(error)
    t.kiem("Kết quả khi đặt 29 ngày", "PBL_RETENTION_DAYS must be at least 30 (ER-F11)", loi, 2)


# ================================================================ UT-12
@ca(
    "UT-12", "1", "Dòng 1a, 1b, 1c", "Nhắc đúng mốc 300 giây, đúng một lần",
    "Chưa đủ 5 phút thì không nhắc. Đủ 5 phút thì nhắc một lần và không nhắc lặp.",
    [DB_TRONG, "Bàn 01 gọi lúc 0 giây (yêu cầu A). Bàn 02 gọi lúc 10 giây (yêu cầu B)."],
    "Đồng hồ giả đặt lần lượt để tuổi yêu cầu là 299,9 rồi 300,0 rồi 300,1 giây.",
    "299,9 giây: 0 nhắc. 300,0 giây: 1 nhắc, kiểm lại và khởi động lại vẫn không nhắc thêm. 300,1 giây: B được nhắc 1 lần.",
    [
        ("Tạo hai yêu cầu", "Bàn 01 gọi lúc 0 giây, Bàn 02 gọi lúc 10 giây.", "Hai yêu cầu A và B trong hàng đợi."),
        ("1a. A được 299,9 giây", "Đặt đồng hồ tới 299,9 giây rồi chạy bộ nhắc.", "0 lần nhắc."),
        ("1b. A được 300,0 giây", "Đặt đúng 300,0 giây, chạy bộ nhắc hai lần, khởi động lại rồi chạy lần nữa.", "Chỉ lần đầu nhắc. Hai lần sau là 0."),
        ("1c. B được 300,1 giây", "Đặt đồng hồ tới 310,1 giây, lúc này B được 300,1 giây.", "B được nhắc 1 lần, A không bị nhắc lại."),
        ("Đối chiếu dashboard", "Mở dashboard thật trên cùng dữ liệu.", "Thanh nhắc ghi 2 yêu cầu quá 5 phút, thứ tự vẫn là Bàn 01 rồi Bàn 02."),
    ],
    [1, 2],
)
def ut12_1(t: PhienTest):
    moc = []

    def nhac(ten, tuoi):
        n = t.s.remind()
        moc.append(dict(ten=ten, tuoi=tuoi, nhac=n))
        t.dat_panel("moc", moc=list(moc))
        t.ghi(f"Bộ nhắc chạy: {n} yêu cầu mới bị nhắc")
        t.cho(1.4)
        return n

    t.sang_buoc()
    t.gui(t.goi("CALL", 1, category="SERVICE"))
    t.dat_gio(10)
    t.gui(t.goi("CALL", 2, category="BILL"))
    a, b = t.dang_mo()
    t.kiem("Số yêu cầu đang mở", 2, len(t.dang_mo()))
    t.sang_buoc()
    t.dat_gio(299.9)
    t.kiem("Số lần nhắc ở 299,9 giây", 0, nhac("A", "299,9"))
    t.sang_buoc()
    t.dat_gio(300)
    t.kiem("Số lần nhắc ở 300,0 giây", 1, nhac("A", "300,0"))
    t.kiem("Chạy bộ nhắc lần hai", 0, nhac("A, chạy lại", "300,0"))
    t.khoi_dong_lai()
    t.kiem("Chạy sau khi khởi động lại", 0, nhac("A, sau khởi động lại", "300,0"))
    t.kiem("Giờ nhắc của A", "09:05:00.000", gio(t.yc(a["id"])["reminded_at"]))
    t.kiem("B mới 290 giây nên chưa bị nhắc", None, t.yc(b["id"])["reminded_at"])
    t.sang_buoc()
    t.dat_gio(310.1)
    t.kiem("Số lần nhắc khi B được 300,1 giây", 1, nhac("B", "300,1"))
    t.kiem("Sự kiện QUÁ HẠN của A", 1, t.dem("OVERDUE", a["id"]))
    t.kiem("Sự kiện QUÁ HẠN của B", 1, t.dem("OVERDUE", b["id"]))
    t.sang_buoc()
    t.ban_bao_den(1, 2)
    t.dashboard(8, "Dashboard thật: thanh nhắc phía trên ghi 2 yêu cầu chưa hoàn tất sau 5 phút, Bàn 01 rồi Bàn 02.")
    t.kiem("Thứ tự hàng đợi không đổi", "1, 2", ", ".join(str(r["table_id"]) for r in t.dang_mo()))


@ca(
    "UT-12", "1M", "Dòng 1a, phần màn hình", "Đồng hồ chờ chạy đều trên dashboard thật",
    "Thời gian chờ trên màn hình quản lý cập nhật ít nhất mỗi giây, không đứng và không nhảy số.",
    ["Dùng GIỜ THẬT của máy, không dùng đồng hồ giả.", "Giữ tab này ở phía trước trong suốt 40 giây, không thu nhỏ cửa sổ."],
    "Bốn bàn gọi cách nhau khoảng 0,7 giây. Trình duyệt tự đọc bốn đồng hồ trên dashboard suốt 40 giây.",
    "Mỗi lần đổi số đều là +1 giây, 0 lần nhảy số, và số trên màn hình không bao giờ lệch quá 1 giây so với tuổi thật.",
    [
        ("Bốn bàn gọi", "Bàn 01 đến 04 gọi cách nhau khoảng 0,7 giây theo giờ thật.", "Bốn yêu cầu có giờ khác nhau."),
        ("Đo 40 giây trên dashboard thật", "Đọc bốn đồng hồ chờ ở mỗi khung hình và lưu lại toàn bộ số liệu.", "Bốn đồng hồ tăng đều từng giây."),
        ("Phân tích số liệu", "Đếm số lần đổi, tìm lần nhảy số, tính khoảng cách giữa hai lần đổi.", "0 lần nhảy, lệch tối đa 1 giây."),
    ],
    [1, 2, 3, 4], gio_thuc=True, can_man_hinh=True,
)
def ut12_1m(t: PhienTest):
    t.sang_buoc()
    for n in (1, 2, 3, 4):
        t.gui(t.goi("CALL", n, category="BILL" if n % 2 else "SERVICE"), nhip=0.7 / max(t.toc_do, 0.05))
    bat = [r["received_at"] for r in t.dang_mo()]
    t.kiem("Số yêu cầu đang mở", 4, len(bat))
    t.sang_buoc()
    t.man = "do"
    t.doi()
    import time as tm

    het, bao = tm.monotonic() + 75, 0
    while t.do_man_hinh is None and tm.monotonic() < het:
        with t.cv:
            t.cv.wait(0.2)
        if tm.monotonic() > bao:
            bao = tm.monotonic() + 4
            t.ban_bao_den(1, 2, 3, 4)  # nút bàn vẫn liên lạc như khi phục vụ thật
        if t.huy:
            t.cho(0)
    t.man = "minh_hoa"
    mau = t.do_man_hinh or []
    t.kiem("Đã nhận số liệu đo từ trình duyệt", True, len(mau) > 0)
    if not mau:
        t.noi("Trình duyệt không gửi số liệu. Hãy mở lại ca này và giữ tab ở phía trước.", 1)
        return
    dai = (mau[-1]["ms"] - mau[0]["ms"]) / 1000
    t.kiem("Đo đủ 40 giây", True, dai >= 39.5)
    t.kiem("Tab luôn ở phía trước khi đo", True, all(m["tab_hien"] for m in mau))
    t.sang_buoc()
    kq, tong, nhay, cach, lech = [], 0, 0, [], 0.0
    for i in range(4):
        truoc, luc, doi = None, None, 0
        for m in mau:
            v = m[f"ban_{i + 1}"]
            # Số nguyên trên màn hình so với tuổi thật; 0 nếu khớp phần nguyên.
            lech = max(lech, abs(int(max(0, m["ms"] / 1000 - bat[i])) - v))
            if truoc is not None and v != truoc:
                doi += 1
                nhay += v - truoc != 1
                if luc is not None:
                    cach.append((m["ms"] - luc) / 1000)
                luc = m["ms"]
            truoc = v
        tong += doi
        kq.append(doi)
    cach.sort()
    tb = sum(cach) / len(cach)
    sd = (sum((x - tb) ** 2 for x in cach) / (len(cach) - 1)) ** 0.5
    p95 = cach[min(len(cach) - 1, int(0.95 * len(cach)))]
    t.dat_panel("do", so=[("Số mẫu đã lưu", len(mau)), ("Số lần đổi", tong), ("Lần nhảy số", nhay), ("Trung bình", f"{tb:.3f} s"), ("Độ lệch chuẩn", f"{sd:.3f} s"), ("p95", f"{p95:.3f} s"), ("Lâu nhất", f"{cach[-1]:.3f} s")], cach=[round(x, 3) for x in cach])
    t.ghi(f"Khoảng cách giữa hai lần đổi: n={len(cach)} trung bình={tb:.3f} sd={sd:.3f} p95={p95:.3f} max={cach[-1]:.3f} giây")
    t.cho(3)
    t.kiem("Số lần không phải +1 giây", 0, nhay)
    t.kiem("Mỗi đồng hồ đổi ít nhất 39 lần trong 40 giây", True, min(kq) >= 39)
    t.kiem("Số trên màn hình lệch tối đa so với tuổi thật", "≤ 1 giây", "≤ 1 giây" if lech <= 1 else f"{lech} giây", 2)


@ca(
    "UT-12", "2", "Dòng 2 và phần lấy mẫu (có 7 ca bổ sung)", "Ba mốc giờ trong bốn trạng thái",
    "Quản lý xác nhận hay nhân viên đã nhận thì vẫn bị nhắc khi quá 5 phút. Đã hoàn tất thì không bao giờ bị nhắc.",
    [DB_TRONG, "Mỗi mốc giờ dùng bốn bàn mới, mỗi bàn một trạng thái."],
    "12 tổ hợp: 299,9 / 300,0 / 300,1 giây × mới ghi nhận / đã xác nhận / đã nhận việc / đã hoàn tất.",
    "299,9 giây: không ai bị nhắc. 300,0 và 300,1 giây: ba trạng thái chưa xong bị nhắc, hoàn tất thì không. Giờ gọi và thứ tự không đổi.",
    [
        ("Mốc 299,9 giây", "Bốn bàn 01 đến 04 gọi, đưa vào bốn trạng thái, rồi chạy bộ nhắc ở 299,9 giây.", "Cột đầu: cả bốn ô không nhắc."),
        ("Mốc 300,0 giây", "Làm lại với bàn 05 đến 08, chạy bộ nhắc ở đúng 300,0 giây.", "Cột giữa: ba ô nhắc, ô hoàn tất không nhắc."),
        ("Mốc 300,1 giây", "Làm lại với bàn 09 đến 12, chạy bộ nhắc ở 300,1 giây.", "Cột cuối: ba ô nhắc, ô hoàn tất không nhắc."),
        ("Kiểm tra giờ và thứ tự", "So giờ gọi và số thứ tự của 12 yêu cầu với lúc mới gọi.", "Không có dòng nào thay đổi."),
    ],
    list(range(1, 13)), nv=True,
)
def ut12_2(t: PhienTest):
    ten = ["Mới ghi nhận", "Quản lý đã xác nhận", "Nhân viên đã nhận", "Đã hoàn tất"]
    o = [[None] * 3 for _ in range(4)]
    goc = {}
    t0 = t.clock.t0

    def ve(dang=None):
        t.dat_panel("ma_tran", hang=ten, cot=["299,9 giây", "300,0 giây", "300,1 giây"], o=[list(x) for x in o], dang=dang)

    for cot, tuoi in enumerate((299.9, 300.0, 300.1)):
        t.sang_buoc()
        t.clock.t0 = t0 + cot * 1000  # mỗi mốc bắt đầu ở một giây tròn mới
        t.dat_gio(0)
        ve(cot)
        ban = [cot * 4 + i + 1 for i in range(4)]
        for n in ban:
            t.gui(t.goi("CALL", n, category="SERVICE"), nhip=0.5)
        rs = [t.dang_mo(n)[0] for n in ban]
        goc.update({r["id"]: (r["received_at"], r["seq"]) for r in rs})
        t.dat_gio(30)
        t.quan_ly(rs[1]["id"], "ack", nhip=0.8)
        r, _ = t.quan_ly(rs[2]["id"], "dispatch", nhip=0.8, staff_id=1)
        t.gui(t.goi_nv("STAFF_POLL", 101), nhip=0.6)
        t.gui(t.goi_nv("STAFF_APPLIED", 101, r, task="SHOWN"), nhip=0.6)
        t.gui(t.goi_nv("STAFF_ACCEPT", 101, r), nhip=0.8)
        t.gui(t.goi("DONE", ban[3]), nhip=0.8)
        t.dat_gio(tuoi)
        t.noi(f"Tuổi yêu cầu là {tuoi:.1f} giây. Chạy bộ nhắc.".replace(".", ",", 1), 1.2)
        n = t.s.remind()
        for h, r in enumerate(rs):
            o[h][cot] = t.yc(r["id"])["reminded_at"] is not None
        ve(cot)
        t.cho(1.5)
        cho = tuoi >= 300
        t.kiem(f"Tổng số lần nhắc ở {tuoi:.1f} giây".replace(".", ",", 1), 3 if cho else 0, n)
        for h in range(4):
            t.kiem(f"{ten[h]} ở {tuoi:.1f} giây".replace(".", ",", 1), cho and h < 3, o[h][cot], 0.4)
        # Đóng nhóm này để mốc sau chỉ có bốn bàn mới.
        for n in ban[:3]:
            t.gui(t.goi("DONE", n), nhip=0.15)
        t.gui(t.goi_nv("STAFF_POLL", 101), nhip=0.15)
    t.sang_buoc()
    doi = [r["seq"] for r in t.tat_ca() if (r["received_at"], r["seq"]) != goc[r["id"]]]
    t.kiem("Số yêu cầu đã kiểm tra", 12, len(goc))
    t.kiem("Yêu cầu bị đổi giờ gọi hoặc số thứ tự", [], doi)
    t.kiem("Tổng sự kiện QUÁ HẠN", 6, t.dem("OVERDUE"))


@ca(
    "UT-12", "3", "Dòng 3", "Đã tới máy không có nghĩa là đã nhận việc",
    "Trung tâm phân biệt đã gửi, đã tới máy và nhân viên đã bấm nhận. Mất sóng thì vẫn hiện là đang chờ.",
    [DB_TRONG, "Bàn 01 gọi Thanh toán, giao cho máy 101."],
    "Giao việc, máy báo đã hiện, nhân viên bấm nhận khi mất sóng, rồi bấm nhận khi có sóng lại.",
    "Trạng thái đi đúng DISPATCHED, DELIVERED, ACCEPTED. Khi mất sóng không tự nhận. Nhận việc không làm yêu cầu hoàn tất.",
    [
        ("Giao việc", "Bàn 01 gọi. Quản lý bấm giao cho máy 101 nhưng máy chưa liên lạc.", "Trạng thái: đã gửi, chưa tới máy."),
        ("Việc hiện trên máy", "Máy 101 hỏi việc, nhận việc và báo đã hiện.", "Trạng thái: đã tới máy, chờ bấm nhận. Giờ nhận còn trống."),
        ("Bấm nhận khi mất sóng", "Nhân viên bấm nhận nhưng gói không tới trung tâm. Chờ 12 giây.", "Vẫn là chờ bấm nhận. Trung tâm ghi FAILURE mất liên lạc với máy."),
        ("Đối chiếu dashboard", "Mở dashboard thật khi đang mất sóng.", "Mục Cần chú ý báo máy nhân viên mất liên lạc."),
        ("Có sóng lại", "Máy 101 gửi lại NHẬN VIỆC.", "Trạng thái: nhân viên đã nhận. Yêu cầu vẫn mở, đèn bàn vẫn đỏ."),
    ],
    [1], nv=True,
)
def ut12_3(t: PhienTest):
    t.sang_buoc()
    t.gui(t.goi("CALL", 1, category="BILL"))
    r = t.dang_mo(1)[0]
    r, _ = t.quan_ly(r["id"], "dispatch", staff_id=1)
    bac = []

    def buoc(ten):
        bac.append(dict(ten=ten, gio=gio(t.clock())))
        t.dat_panel("bac", bac=["DISPATCHED", "DELIVERED", "ACCEPTED"], hien=t.s.stage(t.yc(r["id"])), ghi=list(bac))

    buoc("Quản lý giao việc")
    t.kiem("Trạng thái giao việc", "DISPATCHED", t.s.stage(t.yc(r["id"])))
    t.sang_buoc()
    t.dat_gio(3)
    t.gui(t.goi_nv("STAFF_POLL", 101))
    t.kiem("Gói vừa rời trung tâm, máy chưa báo hiện", "DISPATCHED", t.s.stage(t.yc(r["id"])))
    t.gui(t.goi_nv("STAFF_APPLIED", 101, r, task="SHOWN"))
    buoc("Máy 101 báo đã hiện việc")
    x = t.yc(r["id"])
    t.kiem("Trạng thái giao việc", "DELIVERED", t.s.stage(x))
    t.kiem("Giờ tới máy", "09:00:03.000", gio(x["delivered_at"]))
    t.kiem("Giờ nhận việc", None, x["accepted_at"])
    t.sang_buoc()
    t.ban_bao_den(1)
    t.mat_song(t.goi_nv("STAFF_ACCEPT", 101, r))
    buoc("Bấm nhận nhưng mất sóng")
    for i in range(6):
        t.clock.now += 2
        if i % 2:
            t.ban_bao_den(1)  # nút bàn vẫn liên lạc bình thường
        t.s.watch()
        t.loi_dan = f"Đã chờ {2 * (i + 1)} giây. Trung tâm vẫn chưa nhận được gói NHẬN VIỆC."
        t.doi()
        t.cho(0.6)
    x = t.yc(r["id"])
    t.kiem("Sau 12 giây mất sóng", "DELIVERED", t.s.stage(x))
    t.kiem("Giờ nhận việc", None, x["accepted_at"])
    t.kiem("Lý do FAILURE", "staff_device_contact_lost", ", ".join(e["reason"] for e in t.s.event_log(kind="FAILURE")["items"]))
    t.sang_buoc()
    t.dashboard(8, "Dashboard thật: yêu cầu của Bàn 01 vẫn chờ nhân viên nhận và có cảnh báo mất liên lạc.")
    snap = TestClient(t.app).get("/api/snapshot").json()["requests"][0]
    t.kiem("Dashboard nhận giờ nhận việc là", None, snap["accepted_at"])
    t.sang_buoc()
    t.clock.now = t.clock.t0 + 16
    t.gui(t.goi_nv("STAFF_ACCEPT", 101, r), nhan="CÓ SÓNG LẠI")
    buoc("Trung tâm nhận được gói")
    x = t.yc(r["id"])
    t.kiem("Trạng thái giao việc", "ACCEPTED", t.s.stage(x))
    t.kiem("Giờ nhận việc", "09:00:16.000", gio(x["accepted_at"]))
    t.kiem("Yêu cầu chưa hoàn tất", "REGISTERED", x["state"])
    t.kiem("Đèn Bàn 01 vẫn", "ĐỎ", DEN[t.den[1]["led"]])


@ca(
    "UT-12", "4", "Dòng 4", "Giao lại cho người khác",
    "Khi việc đã giao lại, lệnh nhận muộn của người cũ không được ghi đè. Yêu cầu đã đóng thì không bị nhắc nữa.",
    [DB_TRONG, "Bàn 01 đã giao cho máy 101 và nhân viên đã nhận."],
    "Giao lại cho máy 102, phát lại lệnh nhận cũ của máy 101, hoàn tất tại bàn, rồi tua thêm 600 giây.",
    "Người phụ trách là 102, lệnh cũ bị từ chối stale_assignment, và 0 lần nhắc sau khi đóng.",
    [
        ("Máy 101 nhận việc", "Bàn 01 gọi, giao cho 101, nhân viên bấm nhận.", "Máy 101: đã nhận việc."),
        ("Giao lại cho máy 102", "Quản lý giao cho 102, lần đầu chưa xác nhận, lần sau đồng ý giao lại.", "Lần đầu bị chặn để hỏi lại. Lần sau chuyển sang 102, giờ nhận bị xóa."),
        ("Máy 101 bị hủy việc", "Máy 101 liên lạc với trung tâm.", "Máy 101 nhận lệnh hủy việc."),
        ("Lệnh nhận cũ đến muộn", "Phát lại lệnh NHẬN VIỆC của lần giao cho 101.", "Bị từ chối. Người phụ trách vẫn là 102."),
        ("Hoàn tất rồi tua 600 giây", "Bấm đúp tại bàn, tua đồng hồ thêm 600 giây, chạy bộ nhắc.", "0 lần nhắc, hàng đợi trống."),
    ],
    [1], nv=True,
)
def ut12_4(t: PhienTest):
    t.sang_buoc()
    t.gui(t.goi("CALL", 1, category="SERVICE"))
    r = t.dang_mo(1)[0]
    cu, _ = t.quan_ly(r["id"], "dispatch", staff_id=1)
    t.gui(t.goi_nv("STAFF_POLL", 101))
    t.gui(t.goi_nv("STAFF_APPLIED", 101, cu, task="SHOWN"), nhip=1)
    t.gui(t.goi_nv("STAFF_ACCEPT", 101, cu))
    t.kiem("Người phụ trách và trạng thái", "101 · ACCEPTED", f"{100 + t.yc(r['id'])['staff_id']} · {t.s.stage(t.yc(r['id']))}")
    t.sang_buoc()
    t.dat_gio(20)
    _, loi = t.quan_ly(r["id"], "dispatch", nhip=2.4, staff_id=2)
    t.kiem("Lần đầu bị chặn vì", "Cần xác nhận giao lại việc đã nhận", loi)
    x, loi = t.quan_ly(r["id"], "dispatch", nhip=2, staff_id=2, confirm=True)
    t.kiem("Người phụ trách mới", 102, 100 + x["staff_id"])
    t.kiem("Lần giao thứ", 2, x["assignment_revision"])
    t.kiem("Giờ nhận việc", None, x["accepted_at"])
    t.sang_buoc()
    t.dat_gio(22)
    f = t.gui(t.goi_nv("STAFF_POLL", 101), nhip=2)
    huy = [y for y in f if y["message_type"] == "DISPATCH_CANCEL"]
    t.kiem("Máy 101 nhận lệnh", "hủy lần giao 1", f"hủy lần giao {huy[0]['payload']['assignment_revision']}" if huy else None)
    t.sang_buoc()
    f = t.gui(t.goi_nv("STAFF_ACCEPT", 101, cu, lan_giao=1), nhip=2.4, nhan="LỆNH CŨ ĐẾN MUỘN")
    t.kiem("Trung tâm từ chối", "stale_assignment", next((y["payload"]["reason"] for y in f if y["message_type"] == "ERROR"), None))
    x = t.yc(r["id"])
    t.kiem("Người phụ trách, trạng thái", "102 · DISPATCHED", f"{100 + x['staff_id']} · {t.s.stage(x)}")
    t.sang_buoc()
    t.dat_gio(50)
    t.gui(t.goi("DONE", 1))
    t.dat_gio(650)
    t.kiem("Số lần nhắc sau 600 giây", 0, t.s.remind())
    t.kiem("Sự kiện QUÁ HẠN", 0, t.dem("OVERDUE"))
    t.kiem("Yêu cầu còn mở", 0, len(t.dang_mo()))
