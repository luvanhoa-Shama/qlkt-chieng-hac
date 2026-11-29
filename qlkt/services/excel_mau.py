"""Mẫu Excel gửi các phòng và nhập hồ sơ từ mẫu đã điền.

Quy trình (mô hình C): Phòng VH-XH xuất mẫu cho từng phong trào → gửi các phòng qua
iOffice → phòng điền và gửi lại kèm tờ trình → VH-XH nhập vào phần mềm.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.worksheet.datavalidation import DataValidation

from qlkt.services.nghiep_vu import LoiNghiepVu, NghiepVu, chuan_hoa

PHIEN_BAN_MAU = "2"
SHEET_TT, SHEET_DS, SHEET_META = "Thông tin", "Danh sách", "_meta"

# (khóa, nhãn, ghi chú hướng dẫn)
O_THONG_TIN = [
    ("don_vi", "Đơn vị đề nghị", "Tên phòng/đơn vị"),
    ("ttr_dv_so", "Số Tờ trình của đơn vị", "VD: 08/TTr-BCH"),
    ("ttr_dv_ngay", "Ngày Tờ trình", "dd/mm/yyyy"),
    ("bb_so", "Số Biên bản họp xét", ""),
    ("bb_ngay", "Ngày họp xét", "dd/mm/yyyy"),
    ("bb_to_chuc_hop", "Tổ/Hội đồng họp xét", ""),
    ("bb_so_du", "Số thành viên dự họp", "số"),
    ("bb_tong_so", "Tổng số thành viên", "số"),
    ("bb_ty_le", "Tỷ lệ biểu quyết nhất trí", "VD: 100%"),
]
COT_DS = [
    ("stt", "STT", 6), ("loai", "Loại (Tập thể/Cá nhân)", 14), ("danh_xung", "Ông/Bà", 8),
    ("cap_bac", "Cấp bậc (chỉ Quân sự, Công an)", 16),
    ("ten", "Họ và tên / Tên tập thể", 30), ("chuc_vu", "Chức vụ", 22),
    ("don_vi_cong_tac", "Đơn vị công tác", 28), ("thanh_tich", "Tóm tắt thành tích", 45),
    ("nguoi_dai_dien", "Người đại diện (tập thể)", 22), ("ghi_chu", "Ghi chú", 18),
]
DONG_TIEU_DE_DS = 3
VIEN = Border(*(Side(style="thin", color="999999"),) * 4)
NEN_TIEU_DE = PatternFill("solid", fgColor="DCE6F1")


def ngay_iso(gia_tri) -> str | None:
    """Đọc ngày từ ô Excel (kiểu ngày hoặc chuỗi dd/mm/yyyy). Sai định dạng → ValueError."""
    if gia_tri in (None, ""):
        return None
    if isinstance(gia_tri, (datetime, date)):
        return gia_tri.strftime("%Y-%m-%d")
    m = re.fullmatch(r"\s*(\d{1,2})[/.-](\d{1,2})[/.-](\d{4})\s*", str(gia_tri))
    if not m:
        raise ValueError(f"Ngày không đúng dạng dd/mm/yyyy: {gia_tri}")
    d, mth, y = map(int, m.groups())
    return date(y, mth, d).isoformat()


CAP_BAC_GOI_Y = ["Binh nhì", "Binh nhất", "Hạ sĩ", "Trung sĩ", "Thượng sĩ", "Thiếu úy", "Trung úy", "Thượng úy",
                 "Đại úy", "Thiếu tá", "Trung tá", "Thượng tá", "Đại tá"]
NEN_BAT_BUOC = PatternFill("solid", fgColor="FCE4D6")
NEN_O_NHAP = PatternFill("solid", fgColor="FFFFF0")
SO_DONG_NHAP = 300

# (cột, nội dung hướng dẫn) hiện khi bấm vào ô của cột đó
NHAC_COT = {
    "loai": "Chọn Tập thể hoặc Cá nhân.",
    "danh_xung": "Cá nhân: chọn Ông/Bà (bỏ trống thì phần mềm suy theo giới tính). Tập thể: để trống.",
    "cap_bac": "Chỉ ghi với Quân sự, Công an (VD: Đại úy). Cơ quan hành chính để trống.",
    "ten": "Cá nhân: họ và tên đầy đủ. Tập thể: tên tập thể (VD: Tổ Dân quân bản …).",
    "thanh_tich": "Tóm tắt thành tích, 1–2 câu. Bắt buộc.",
    "nguoi_dai_dien": "Chỉ với tập thể: người nhận thay.",
}

HUONG_DAN = [
    ("MẪU NHẬP HỒ SƠ ĐỀ NGHỊ KHEN THƯỞNG", "tieu_de"),
    ("Dùng cho các phòng, đơn vị gửi danh sách đề nghị khen thưởng về Phòng Văn hóa – Xã hội qua iOffice.", ""),
    ("", ""),
    ("CÁCH ĐIỀN", "muc"),
    ("1. Sheet \"Thông tin\": ghi tên đơn vị, số và ngày Tờ trình, Biên bản họp xét vào cột B.", ""),
    ("    Ngày ghi dạng dd/mm/yyyy, VD 25/11/2026. Ô \"Đơn vị đề nghị\" (màu cam) bắt buộc.", ""),
    ("2. Sheet \"Danh sách\": mỗi tập thể hoặc cá nhân một dòng, bắt đầu từ dòng 4.", ""),
    ("    Cột màu cam bắt buộc: Loại, Họ và tên / Tên tập thể, Tóm tắt thành tích.", ""),
    ("3. Cột Loại và Ông/Bà: chọn trong danh sách thả xuống. Cấp bậc chỉ ghi với Quân sự, Công an.", ""),
    ("4. Ghi tập thể trước, cá nhân sau (không bắt buộc, phần mềm tự sắp).", ""),
    ("5. Lưu file (giữ định dạng .xlsx), gửi kèm Tờ trình, Biên bản qua iOffice.", ""),
    ("", ""),
    ("KHÔNG ĐƯỢC", "muc"),
    ("• Đổi tên sheet, sửa dòng tiêu đề, chèn cột, xóa sheet ẩn: phần mềm sẽ không đọc được.", ""),
    ("• Ghi số CCCD, số tài khoản vào file này. Số tài khoản (nếu cần chi trả) gửi riêng cho kế toán.", ""),
    ("• Gộp ô, ghi nhiều người trong một dòng.", ""),
    ("", ""),
    ("VÍ DỤ (dữ liệu giả)", "muc"),
]
VI_DU = [
    ["STT", "Loại", "Ông/Bà", "Cấp bậc", "Họ và tên / Tên tập thể", "Chức vụ", "Đơn vị công tác", "Tóm tắt thành tích",
     "Người đại diện"],
    [1, "Tập thể", "", "", "Tổ Dân quân bản Mẫu A", "", "Bản Mẫu A", "Hoàn thành xuất sắc nhiệm vụ huấn luyện năm …",
     "Lò Văn Mẫu"],
    [2, "Cá nhân", "Ông", "Đại úy", "Nguyễn Văn Mẫu", "Phó Chỉ huy trưởng", "Ban CHQS xã",
     "Có thành tích xuất sắc trong …", ""],
    [3, "Cá nhân", "Bà", "", "Trần Thị Mẫu", "Công chức", "Phòng Văn hóa – Xã hội", "Hoàn thành xuất sắc nhiệm vụ …",
     ""],
]


def _sheet_huong_dan(wb: Workbook) -> None:
    hd = wb.create_sheet("Hướng dẫn", 0)
    hd.sheet_view.showGridLines = False
    r = 1
    for text, kieu in HUONG_DAN:
        c = hd.cell(r, 1, text)
        if kieu == "tieu_de":
            c.font = Font(bold=True, size=14, color="12355B")
        elif kieu == "muc":
            c.font = Font(bold=True, color="C00000" if text == "KHÔNG ĐƯỢC" else "12355B")
        r += 1
    for i, dong in enumerate(VI_DU):
        for j, v in enumerate(dong, start=1):
            c = hd.cell(r + i, j, v)
            c.border = VIEN
            c.alignment = Alignment(wrap_text=True, vertical="top")
            if i == 0:
                c.font, c.fill = Font(bold=True), NEN_TIEU_DE
    for col, w in zip("ABCDEFGHI", (6, 10, 8, 10, 26, 20, 24, 40, 16)):
        hd.column_dimensions[col].width = w
    # Dòng hướng dẫn: không gộp ô, chữ tràn sang các ô trống bên phải (đọc được cả trên màn hình và khi in)
    hd.page_setup.orientation = "landscape"
    hd.page_setup.paperSize = hd.PAPERSIZE_A4
    hd.page_setup.fitToWidth, hd.page_setup.fitToHeight = 1, 0
    hd.sheet_properties.pageSetUpPr.fitToPage = True


def xuat_mau(duong_dan: str | Path, phong_trao: dict | None = None, ten_don_vi: str = "",
             ds_don_vi: list[str] | None = None) -> Path:
    """phong_trao: dict có id, ten, nam, han_nop_ho_so; None = mẫu chung (chọn phong trào khi nhập).
    ds_don_vi: danh sách tên đơn vị để chọn ở ô "Đơn vị đề nghị" (vẫn cho gõ tên khác)."""
    wb = Workbook()
    tt = wb.active
    tt.title = SHEET_TT
    if phong_trao:
        tt["A1"] = f"HỒ SƠ ĐỀ NGHỊ KHEN THƯỞNG – {phong_trao['ten']} năm {phong_trao['nam']}".upper()
    else:
        tt["A1"] = "HỒ SƠ ĐỀ NGHỊ KHEN THƯỞNG"
    tt["A1"].font = Font(bold=True, size=13)
    han = (phong_trao or {}).get("han_nop_ho_so")
    tt["A2"] = ("Hạn gửi Phòng VH-XH: " + datetime.fromisoformat(han).strftime("%d/%m/%Y")) if han else ""
    tt["A2"].font = Font(italic=True, color="C00000")
    for i, (khoa, nhan, hd) in enumerate(O_THONG_TIN, start=4):
        tt.cell(i, 1, nhan + (" *" if khoa == "don_vi" else "")).font = Font(bold=True)
        c = tt.cell(i, 2, ten_don_vi if i == 4 and ten_don_vi else None)
        c.border = VIEN
        c.fill = NEN_BAT_BUOC if khoa == "don_vi" else NEN_O_NHAP
        if khoa.endswith("_ngay"):
            c.number_format = "dd/mm/yyyy"
        elif khoa in ("ttr_dv_so", "bb_so", "bb_ty_le"):
            c.number_format = "@"   # giữ nguyên "08/TTr-BCH", "100%" dạng chữ
        tt.cell(i, 3, hd).font = Font(italic=True, color="808080")
    so = DataValidation(type="whole", operator="between", formula1="0", formula2="1000", allow_blank=True,
                        showErrorMessage=True, errorTitle="Chưa đúng", error="Ghi số nguyên, VD: 7")
    so.add("B10:B11")
    tt.add_data_validation(so)
    if ds_don_vi:
        an = wb.create_sheet("_ds")
        for i, ten in enumerate(ds_don_vi, start=1):
            an.cell(i, 1, ten)
        an.sheet_state = "hidden"
        dv = DataValidation(type="list", formula1=f"='_ds'!$A$1:$A${len(ds_don_vi)}", allow_blank=True,
                            showErrorMessage=False)
        dv.add("B4")
        tt.add_data_validation(dv)
    tt.column_dimensions["A"].width = 32
    tt.column_dimensions["B"].width = 40
    tt.column_dimensions["C"].width = 22
    tt.cell(len(O_THONG_TIN) + 6, 1, "Điền danh sách ở sheet \"Danh sách\". Xem cách điền ở sheet \"Hướng dẫn\".")
    tt.cell(len(O_THONG_TIN) + 7, 1, "Không ghi CCCD, số tài khoản vào file này.").font = Font(color="C00000")

    ds = wb.create_sheet(SHEET_DS)
    ds["A1"] = "DANH SÁCH ĐỀ NGHỊ KHEN THƯỞNG"
    ds["A1"].font = Font(bold=True, size=13)
    ds["A2"] = "Cột màu cam là bắt buộc. Bấm vào ô để xem hướng dẫn. Không sửa dòng tiêu đề."
    ds["A2"].font = Font(italic=True, color="808080")
    bat_buoc = {"loai", "ten", "thanh_tich"}
    cuoi = DONG_TIEU_DE_DS + SO_DONG_NHAP
    for j, (khoa, nhan, rong) in enumerate(COT_DS, start=1):
        c = ds.cell(DONG_TIEU_DE_DS, j, nhan)
        c.font = Font(bold=True)
        c.fill = NEN_BAT_BUOC if khoa in bat_buoc else NEN_TIEU_DE
        c.border = VIEN
        c.alignment = Alignment(wrap_text=True, vertical="center", horizontal="center")
        ds.column_dimensions[c.column_letter].width = rong
        if khoa in NHAC_COT:
            nh = DataValidation(allow_blank=True, showInputMessage=True, promptTitle=nhan[:32], prompt=NHAC_COT[khoa])
            nh.add(f"{c.column_letter}{DONG_TIEU_DE_DS + 1}:{c.column_letter}{cuoi}")
            ds.add_data_validation(nh)
    ds.row_dimensions[DONG_TIEU_DE_DS].height = 48
    for r in range(DONG_TIEU_DE_DS + 1, DONG_TIEU_DE_DS + 31):   # kẻ khung sẵn 30 dòng
        for j in range(1, len(COT_DS) + 1):
            ds.cell(r, j).border = VIEN
            ds.cell(r, j).alignment = Alignment(wrap_text=True, vertical="top")
    ds.freeze_panes = ds.cell(DONG_TIEU_DE_DS + 1, 1)
    dv = DataValidation(type="list", formula1='"Tập thể,Cá nhân"', allow_blank=True, showErrorMessage=True,
                        errorTitle="Chưa đúng", error="Chọn Tập thể hoặc Cá nhân.",
                        showInputMessage=True, promptTitle="Loại", prompt=NHAC_COT["loai"])
    dv.add(f"B{DONG_TIEU_DE_DS + 1}:B{cuoi}")
    ds.add_data_validation(dv)
    dv2 = DataValidation(type="list", formula1='"Ông,Bà"', allow_blank=True, showErrorMessage=True,
                         errorTitle="Chưa đúng", error="Chỉ ghi Ông hoặc Bà. Cấp bậc ghi ở cột Cấp bậc.",
                         showInputMessage=True, promptTitle="Ông/Bà", prompt=NHAC_COT["danh_xung"])
    dv2.add(f"C{DONG_TIEU_DE_DS + 1}:C{cuoi}")
    ds.add_data_validation(dv2)
    dv3 = DataValidation(type="list", formula1='"' + ",".join(CAP_BAC_GOI_Y) + '"', allow_blank=True,
                         showErrorMessage=False, showInputMessage=True, promptTitle="Cấp bậc",
                         prompt=NHAC_COT["cap_bac"])
    dv3.add(f"D{DONG_TIEU_DE_DS + 1}:D{cuoi}")
    ds.add_data_validation(dv3)
    ds.page_setup.orientation = "landscape"
    ds.page_setup.paperSize = ds.PAPERSIZE_A4
    ds.page_setup.fitToWidth, ds.page_setup.fitToHeight = 1, 0
    ds.sheet_properties.pageSetUpPr.fitToPage = True
    ds.print_title_rows = f"{DONG_TIEU_DE_DS}:{DONG_TIEU_DE_DS}"

    _sheet_huong_dan(wb)
    wb.active = wb.index(wb["Hướng dẫn"])

    meta = wb.create_sheet(SHEET_META)
    meta["A1"], meta["B1"] = "phien_ban_mau", PHIEN_BAN_MAU
    meta["A2"], meta["B2"] = "phong_trao_id", (phong_trao or {}).get("id")
    meta.sheet_state = "hidden"
    duong_dan = Path(duong_dan)
    wb.save(duong_dan)
    return duong_dan


@dataclass
class KetQuaDoc:
    phong_trao_id: int | None = None
    thong_tin: dict = field(default_factory=dict)
    dong: list[dict] = field(default_factory=list)
    loi: list[str] = field(default_factory=list)


def doc_mau(duong_dan: str | Path) -> KetQuaDoc:
    kq = KetQuaDoc()
    try:
        wb = load_workbook(duong_dan, data_only=True)
    except Exception as e:  # noqa: BLE001 - file hỏng, sai định dạng
        kq.loi.append(f"Không mở được file: {e}")
        return kq
    if SHEET_TT not in wb.sheetnames or SHEET_DS not in wb.sheetnames:
        kq.loi.append("File không đúng mẫu của phần mềm (thiếu sheet \"Thông tin\" hoặc \"Danh sách\").")
        return kq
    if SHEET_META in wb.sheetnames:
        v = wb[SHEET_META]["B2"].value
        kq.phong_trao_id = int(v) if v not in (None, "") else None

    tt = wb[SHEET_TT]
    for i, (khoa, nhan, _) in enumerate(O_THONG_TIN, start=4):
        v = tt.cell(i, 2).value
        try:
            if khoa.endswith("_ngay"):
                v = ngay_iso(v)
            elif khoa in ("bb_so_du", "bb_tong_so") and v not in (None, ""):
                v = int(v)
            elif v is not None:
                v = str(v).strip() or None
        except (ValueError, TypeError):
            kq.loi.append(f"Sheet Thông tin – \"{nhan}\": giá trị không hợp lệ ({v}).")
            v = None
        kq.thong_tin[khoa] = v
    if not kq.thong_tin.get("don_vi"):
        kq.loi.append("Sheet Thông tin: chưa ghi Đơn vị đề nghị.")

    ds = wb[SHEET_DS]
    tieu_de = [ds.cell(DONG_TIEU_DE_DS, j).value for j in range(1, len(COT_DS) + 1)]
    if tieu_de != [n for _, n, _ in COT_DS]:
        kq.loi.append("Sheet Danh sách: dòng tiêu đề đã bị sửa, không đúng mẫu.")
        return kq
    for r in range(DONG_TIEU_DE_DS + 1, ds.max_row + 1):
        gia_tri = {k: ds.cell(r, j).value for j, (k, _, _) in enumerate(COT_DS, start=1)}
        if all(v in (None, "") for k, v in gia_tri.items() if k != "stt"):
            continue
        d = {k: (str(v).strip() if v is not None else None) or None for k, v in gia_tri.items()}
        loai = chuan_hoa(d["loai"])
        if loai in ("tập thể", "tap the"):
            d["loai"] = "tap_the"
        elif loai in ("cá nhân", "ca nhan"):
            d["loai"] = "ca_nhan"
        else:
            kq.loi.append(f"Dòng {r}: cột Loại phải là \"Tập thể\" hoặc \"Cá nhân\".")
            continue
        if not d["ten"]:
            kq.loi.append(f"Dòng {r}: chưa có họ tên / tên tập thể.")
            continue
        if d["danh_xung"]:
            dx = {"ông": "Ông", "bà": "Bà"}.get(chuan_hoa(d["danh_xung"]))
            if dx is None:
                kq.loi.append(f"Dòng {r}: cột Ông/Bà chỉ ghi \"Ông\" hoặc \"Bà\" "
                              f"(cấp bậc như \"{d['danh_xung']}\" ghi ở cột Cấp bậc).")
                continue
            d["danh_xung"] = dx
        if not d["thanh_tich"]:
            kq.loi.append(f"Dòng {r} ({d['ten']}): chưa có tóm tắt thành tích.")
        d["dong_excel"] = r
        kq.dong.append(d)
    da_gap: dict[tuple, int] = {}
    for d in kq.dong:
        khoa = (d["loai"], chuan_hoa(d["ten"]), chuan_hoa(d["don_vi_cong_tac"]))
        if khoa in da_gap:
            kq.loi.append(f"Dòng {d['dong_excel']}: trùng với dòng {da_gap[khoa]} ({d['ten']}).")
        da_gap.setdefault(khoa, d["dong_excel"])
    if not kq.dong and not kq.loi:
        kq.loi.append("Sheet Danh sách chưa có dòng nào.")
    return kq


@dataclass
class KetQuaNhap:
    ho_so_id: int
    them_moi: int = 0
    da_co: int = 0
    canh_bao: list[str] = field(default_factory=list)


def nhap_ho_so(nv: NghiepVu, kq: KetQuaDoc, hinh_thuc_id: int, trich_yeu: str,
               han_xu_ly: str | None = None) -> KetQuaNhap:
    """Tạo hồ sơ từ kết quả đọc mẫu. Chỉ gọi khi kq.loi rỗng."""
    if kq.loi:
        raise LoiNghiepVu("File còn lỗi, chưa nhập được.")
    c = nv.c
    ten_dv = kq.thong_tin["don_vi"]
    dv = next((r for r in c.execute("SELECT * FROM don_vi") if chuan_hoa(r["ten"]) == chuan_hoa(ten_dv)), None)
    dv_id = dv["id"] if dv else nv.luu_danh_muc("don_vi", {"ten": ten_dv, "loai": "khac"})
    tt = {k: v for k, v in kq.thong_tin.items() if k != "don_vi"}
    ho_so_id = nv.tao_ho_so({**tt, "phong_trao_id": kq.phong_trao_id, "don_vi_id": dv_id,
                             "hinh_thuc_id": hinh_thuc_id, "trich_yeu": trich_yeu, "han_xu_ly": han_xu_ly})
    ket_qua = KetQuaNhap(ho_so_id)
    for d in kq.dong:
        cu = nv.tim_doi_tuong_trung(d["loai"], d["ten"], d["don_vi_cong_tac"])
        if cu:
            dt_id = cu["id"]
            ket_qua.da_co += 1
            # cập nhật chức vụ mới nếu mẫu ghi khác
            if d["chuc_vu"] and d["chuc_vu"] != cu["chuc_vu"]:
                nv.sua_doi_tuong(dt_id, {"chuc_vu": d["chuc_vu"]})
        else:
            dt_id = nv.them_doi_tuong({k: d[k] for k in ("loai", "ten", "danh_xung", "cap_bac", "chuc_vu",
                                                          "don_vi_cong_tac", "nguoi_dai_dien", "ghi_chu")}
                                      | {"don_vi_id": dv_id})
            ket_qua.them_moi += 1
        cb = nv.them_vao_ho_so(ho_so_id, dt_id, d["thanh_tich"])
        if cb:
            ket_qua.canh_bao.append(f"{d['ten']}: {cb}")
    return ket_qua
