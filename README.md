# LM Hub Export (standalone)

Thu muc **doc lap** - **khong** dung cookie / `paths` / `cookie_login` cua `C:\SPX_Launcher`
(tru khi ban bat `--launcher-cookie`, OFF mac dinh).

## Cau truc

```
C:\lm_hub_export\
  export_lm_hubs.py              # entry
  google_sheets_export.py        # API CSVs -> Google Sheet named tabs
  requirements-sheets.txt        # optional: gspread + google-auth
  secrets\                       # LOCAL ONLY: google_service_account.json
  spx_cookies.py                 # doc cookie JSON + headers SPX
  chrome_cookie_import.py / .bat # lay cookie tu Chrome
  Huong_dan_cai_dat_va_chay.xlsx
  README.md
  run_test.bat                   # wrapper -> scripts\run_test.bat
  data\
    hubs.csv                     # danh sach station_id (mac dinh --hubs)
    chrome_debug_profile\        # Chrome debug profile (cookie import)
    smoke\                       # hub CSV nho cho smoke test
  cookies\
    README.txt
    cookies.json                 # BAN TU COPY / import VAO DAY
  output\                        # CSV API thuong (mac dinh --out-dir)
    roster\                       # roster_today_export*.csv (mac dinh cua roster API)
  scripts\
    run_test.bat
  archive\                       # bak script, _js_scan, CDP capture
    roster\                       # roster smoke CSV, backup, guide cu
```

## Cookie (khac launcher)

| | Launcher | Pack nay |
|--|----------|----------|
| Path | `C:\SPX_Launcher\config\cookies\cookies_assign_pick.json` | `C:\lm_hub_export\cookies\cookies.json` |
| Loader | `core/cookie_login.py` | `spx_cookies.py` (minimal) |
| Refresh | Launcher **LAM MOI COOKIE** | Copy file cookie moi vao `cookies\cookies.json` |

Format `cookies.json`: JSON **array** `[{name,value,domain,...}, ...]`, can co **`fms_user_skey`**.

Vi du copy 1 lan (thu cong):

```bat
copy C:\SPX_Launcher\config\cookies\cookies_assign_pick.json C:\lm_hub_export\cookies\cookies.json
```

Hoac: `set LM_HUB_COOKIE_FILE=D:\path\cookies.json` / `--cookie-file ...`

## Chay

```bat
cd /d C:\lm_hub_export
run_test.bat
```

```bat
py -3.14 export_lm_hubs.py --apis order_volume,backlog --out-suffix _full
```

Mac dinh: `--hubs data\hubs.csv`, `--out-dir output` (API thuong ghi vao `output\`; roster ghi vao `output\roster\` neu khong truyen `--out-dir`).

## Xuất zone theo hub

Chạy `export_hub_zones.bat` riêng. Script đọc chung `cookies/cookies.json`
với cookie launcher, hỗ trợ `LM_HUB_COOKIE_FILE` và `--cookie-file`.

Chạy `export_hub_zones.bat` để lấy zone của hub đang chọn trên SPX.
Script tìm hub trong API danh sách station zone và lấy `id` của bản có
`division_version` cao nhất làm `station_zone_id` để gọi API chi tiết.
Có thể truyền `--hub-id HUB_ID` để chọn hub hoặc `--station-zone-id ZONE_ID`
để chỉ định mã station zone.

Cột `id` trong kết quả là `station_id` của hub đang chạy. Cột `Tên hub` lấy
từ API danh sách station zone, với `data/hubs.csv` làm danh sách dự phòng.
CSV nằm ở
`output/hub_zones/<timestamp>/hub_zones.csv`, gồm `id`, `Tên hub`, `zone_id`,
`zone_name`, `zone_geo_info`, `order_count_daily`, `top_rider_list`.
Hai cột chứa cấu trúc JSON được lưu dưới dạng JSON trong ô CSV.

## Parallel API execution

Khi `--apis` co nhieu API, cac API chay dong thoi. `--workers` van la so worker cho tung API (va tung worker xu ly cac hub); vi vay toi da co the la `so_API * workers` request workers. Moi API van ghi dung file output rieng, dung cookie hien tai va giu nguyen column allowlists.

**Mac dinh `--workers 2`.** Cho **roster**, hub pool auto-cap o 2 (ke ca khi ban truyen `--workers 8`); ops_calendar POSTs con bi **global rate-limit** (~2 concurrent, ~3 req/s) de tranh retcode `-100409` soft maintenance. Cac API khac (order_volume / backlog / ...) van dung dung so `--workers` ban truyen.

Khuyen nghi roster: `--workers 2` (hoac bo trong --workers). Tranh `--workers 8` cho roster â€" flag van hop le nhung calendar path se rate-limit / cap.

Vi du: `py -3.14 export_lm_hubs.py --apis order_volume,backlog,delivery_progress,fm_order_volume,roster --workers 2`.


## API (mac dinh)

Mac dinh van la `order_volume,backlog`; FM / delivery_progress / roster chi chay khi them vao `--apis` (hoac `--apis all`).


- **order_volume** -> `operation__lm_order_volume__10m_v4`
  - body `{"station_id": int}`
  - inbound = `lm_hub_inbounded_order_qty_eod`
  - delivered = `lm_hub_delivered_order_qty_eod`
- **backlog** -> `operation__lm_backlog__10m_v3`
  - body `{"is_all": 0, "station_id": int}` (thieu is_all -> retcode -21001)

Backlog CSV columns (in order): `station_id`, `station_name`, the nine allowlisted metrics below, and `fetched_at`.

- `lm_hub_backlog_gte_1d_order_qty_td`
- `lm_hub_leg_backlog_gte_1d_order_qty_td`
- `lm_hub_to_deliver_backlog_eq_1d_order_qty_td` through `lm_hub_to_deliver_backlog_eq_6d_order_qty_td`
- `lm_hub_to_deliver_backlog_gte_7d_order_qty_td`

## API (FM order volume)

- **fm_order_volume** -> `operation__fm_order_volume_hub__10m`
  - body first tries `{"station_id": int}`
  - if the response is `retcode=-21001`, retries with `{"is_all": 0, "station_id": int}`
  - `data` is a **single object**, not a list
  - CSV: **1 dong / hub** (`output\fm_order_volume_hubs_export.csv`)
  - columns: `station_id`, `station_name`, `data_from_time`, `sla_flag`, `total_inbounded_order_qty_eoh`, `total_outbounded_order_qty_eoh`, `total_picked_order_qty_eoh`, `update_at_timestamp`, `fetched_at`

Smoke test:

```bat
py -3.14 export_lm_hubs.py --apis fm_order_volume --hubs data\smoke\_hubs_smoke_fm.csv --out-suffix _smoke
```

## API (them)

- **delivery_progress** -> `operation__lm_delivery_progress_all_fleets__10m_v3`
  - body `{"station_id": int}` (giong order_volume)
  - CSV: **1 dong / driver** (`data.list[]`), khong 1 dong / hub
  - output: `output\lm_delivery_progress_export.csv` (+ `--out-suffix`)
  - cot (allowlist, theo thu tu): `station_id`, `station_name`, `agency_name`, `contract_type`, `driver_id`, `driver_name`, `lm_hub_fleet_assigned_order_qty_td`, `lm_hub_fleet_delivered_order_qty_eod`, `lm_hub_fleet_delivered_pct_eod`, `lm_hub_fleet_delivering_in_system_order_qty_eod`, `lm_hub_fleet_failed_delivery_order_qty_eod`, `fetched_at`

```bat
py -3.14 export_lm_hubs.py --apis delivery_progress --hubs data\smoke\_hubs_smoke_dp.csv --out-suffix _smoke
py -3.14 export_lm_hubs.py --apis order_volume,backlog,delivery_progress
py -3.14 export_lm_hubs.py --apis fm_order_volume
```

## API (roster / event_list) â€" TODAY ONLY hub summary

- **roster** (alias **event_list**) combines 2 WFM APIs (path `/api/wfm/...`, **KHONG** data_api mart).
- Auth: cung cookie pack (`cookies\cookies.json` / `spx_cookies.py`) â€" `fms_user_skey` + `csrftoken`.
- **Khong** con dung `event_list_v2` / `event_add_staff_search`.

### 1) Ops calendar (scheduled / present)

- `POST https://spx.shopee.vn/api/wfm/admin/ops_calendar/ops_calendar_list`
- body: `{"pageno":1,"count":100,"station_id": int, "agency_id": 0, "range_start_time": unix, "range_end_time": unix}`
- **Mac dinh TODAY ONLY** (Asia/Saigon): `range_start_time = range_end_time = today_00:00` (vd `1790874000`).
- Paginate khi `total > count`.
- `agency_id` mac dinh **0** (all agencies, includes OS/BPO); use `--agency-id 9` for in-house only (matches SPX UI).
- **Important SPX quirk:** even with `station_id` and `range_start_time = range_end_time = today_00:00`, `data.total` can be the full agency roster (for example `1388`), not today's count. The exporter never uses that value as the cooked total: it filters returned rows by today's Event Station and logs the result as `today_kept`. For large agency-0 totals it reads only a bounded five-page sample, then merges the today-scoped agency-9 query, rather than walking hundreds of pages.

**Filter KEEP** (chi `list.event_list` co gia tri):

- Chi dem nguoi FM/LM co `list.event_list` **non-empty** cho hub hom nay:
  - `event_list[]` item voi `event_station_id == station_id`
  - va `event_date`/`attendance_date` = today khi co
- **Khong** dem nguoi chi co `attendance_list` (khong co `event_list`).
- `scheduled_count` = so nguoi KEEP; `present_count` = KEEP co `clock_in_time` != 0/empty.
- Labor FTE/OS/BPO van uu tien attendance khi day du label (khong doi).

### 2) Attendance stats (late)

- `GET https://spx.shopee.vn/api/wfm/admin/attendance/clock/statistic_data_list?pageno&count=50&staff_type=2&start_time=TODAY_MIDNIGHT&end_time=END_OF_TODAY` (today-only; **current-station scoped** ? exporter POSTs `/api/admin/basicserver/change_station/` per hub first, then GETs this list; a bare `station_id` query for another hub returns empty; cookie user must include that hub in `current_user/station_list`). Paginate until list empty or `total` reached; cached per hub. Soft maintenance retries capped at **3** (1-3s backoff). On change_station fail, roster continues calendar-only for that hub (`late=0` from attendance).
- Calendar keep filter for scheduled/present uses **today + Event Station only** via non-empty `event_list[].event_station_id` (never Profile Station; never attendance_list-only).
- Retry noise is collapsed to one `recovered retries=N` line; final failures print `SKIPPED` / `FINAL SKIPPED` with `hub_ok` / `hub_skip` in the end summary. Hubs with `data:null` are tagged `skip_reason=data:null`.
- `end_time` = `today 23:59:59` VN (vd `1790960399`). Paginate.
- Filter client: `event_station_id` / `station_id` == hub, and `date` / `operation_date` is today when those fields are present.
- `late_count`: `clock_in_status_name == "Late In"` **hoac** `clock_in_status == 3`.
- The same filtered attendance rows are the source of the labor mix; this is independent of the calendar `agency_id`.

### Labor type FTE / OS / BPO

**Prefer attendance** for `fte_count` / `os_count` / `bpo_count` when every ops FM/LM
attendance row for the hub has agency/contract labels (complete + labeled).
Otherwise use kept `ops_calendar` labor (+ unmatched attendance extras / supplemental
Part-time OS shells). Fall back to attendance when calendar has no labels.
`scheduled_count` / `present_count` always come from calendar; `late_count` prefers
attendance (calendar fills gaps). `late_count` only counts `clock_in_status_name == "Late In"` (or status `3`); Early In is on-time.

Classify order:

1. If **agency** is `in-house` / `inhouse` â†' **FTE**
2. Else look **contract_type**: `Part-time` â†' **OS**; `Full-time` â†' **BPO**

Calendar scheduled/present uses `--agency-id` (default **0** = all agencies including OS/BPO; `9` = in-house). Calendar soft retries: throttle `-100409` up to **3** tries; other soft up to **2** tries, plus one quiet maintenance pass. Recommend `--workers 2` for roster.


### Cooked metrics

| Metric | Cong thuc |
|--------|-----------|
| `scheduled_count` | so nguoi co event_list KEEP (khong dem attendance_list-only) |
| `present_count` | KEEP co clock-in |
| `late_count` | so dong attendance Late In (status 3) |
| `fte_count` / `os_count` / `bpo_count` | prefer attendance khi day du label; else calendar (+ att extras); fallback attendance |
| `attendance_pct` | `100 * present / scheduled` (blank neu scheduled=0) |

`off_count` **da drop** (khong con `event_add_staff_search`).

### CSV

- Output: `output\roster\roster_today_export.csv` (+ `--out-suffix`)
- **1 dong / hub** (khong con grain=event / slot).
- Cot: `station_id`, `station_name`, `event_date_iso`, `scheduled_count`, `present_count`, `late_count`, `fte_count`, `os_count`, `bpo_count`, `attendance_pct`, `fetched_at`
- Da drop (API cu): `grain`, `slot_code`, `labor_type`, `agency_name`, `scheduled_headcount`, `actual_headcount`, `planned_headcount`, `off_count`, `event_department_name`, ...

Smoke:

The default roster run uses `agency_id=0` (all agencies on calendar, so OS/BPO appear). Pass `--agency-id 9` for in-house only. For a one-hub check:

```bat
py -3.14 export_lm_hubs.py --apis roster --hubs data\smoke\_hubs_smoke_roster_912.csv --out-suffix _smoke_912
```

```bat
py -3.14 export_lm_hubs.py --apis roster --hubs data\smoke\_hubs_smoke_roster.csv --out-suffix _smoke
py -3.14 export_lm_hubs.py --apis roster --hubs data\smoke\_hubs_smoke_roster_58_25.csv --out-suffix _58_25
py -3.14 export_lm_hubs.py --apis roster --hubs data\smoke\_hubs_smoke_roster.csv --out-suffix _smoke_allag
# 2026-10-02 smoke (hub 912): scheduled=14, present=13, late=0, FTE=10, OS=2, BPO=2
py -3.14 export_lm_hubs.py --apis event_list --hubs data\smoke\_hubs_smoke_roster.csv --out-suffix _smoke
```


Hub fail -> SKIP. Exit 0 neu >=1 OK. `--strict` = fail neu co skip.


## Roster throttle / logging

- Soft Shopee maintenance on calendar is often `retcode -100409` under high parallel POSTs.
- Retry noise is collapsed to one `recovered retries=N` line; final failures print `SKIPPED` / `FINAL SKIPPED`.
- Final skip lines: `SKIPPED` / `FINAL SKIPPED` with `skip_reason=...` (e.g. `data:null`, `soft_throttle`).
- End of each API: `=== hub_ok=N | hub_skip=M | ... ===` then `======== SUMMARY (hub_ok / hub_skip) ========`.
- Recommend: `py -3.14 export_lm_hubs.py --apis roster --workers 2`

## Luu y

- Can `requests` (`py -3.14 -m pip install requests`).
- Khong sua cookie flow trong SPX_Launcher.

## Google Sheets export (multi-tab)

After selected APIs finish writing local CSVs, the exporter **sequentially** overwrites
**named tabs** on a fixed Google Spreadsheet. Local CSVs are **always** kept.

Fixed sheet (default):

- URL: https://docs.google.com/spreadsheets/d/1_tgFNXYfbNoz3OF8sqD9QIwazwvjT6Va_OpxmbdZFEQ/edit
- Spreadsheet ID: `1_tgFNXYfbNoz3OF8sqD9QIwazwvjT6Va_OpxmbdZFEQ`
- Does **not** delete the spreadsheet.

### Tab map

| API (`--apis`) | Worksheet title |
|----------------|-----------------|
| `roster` | `Roster D0` |
| `backlog` | `Backlog D0` |
| `delivery_progress` | `Delivery Progress D0` |
| `order_volume` + `fm_order_volume` | `Order Volume D0` (one shared tab) |

`order_volume` and `fm_order_volume` are **not** written to separate tabs. After either
(or both) runs, the exporter outer-joins the two local CSVs on `station_id` (a hub only
on one side is kept; the other side is blank) and writes
`output\order_volume_fm_combined.csv` (same `--out-suffix`). If only one API is selected,
the other CSV is still read when that file already exists from a previous run.

Combined columns, in order:

- `station_id`, `station_name`
- Order Volume inbound `lm_hub_inbounded_order_qty_eod` (this API has no column named total inbound)
- Order Volume delivered `lm_hub_delivered_order_qty_eod`
- FM outbound `total_outbounded_order_qty_eoh`
- FM total picked `total_picked_order_qty_eoh`

**D0 rename:** existing tabs `Roster`, `Backlog`, `Delivery Progress`, and `Order Volume`
are renamed in place to the ` D0` titles (no duplicate). `FM Order Volume` is removed
once `Order Volume D0` exists (or renamed to it if `Order Volume` was missing).
`Backlog Hub` and `FM_Ontime` are left alone. `Sheet1` / `Sheet2` is renamed to
`Roster D0` only when that title is still missing.

Flags `--google-sheet-id`, `--google-credentials`, `--no-google-sheet` apply to **all**
selected APIs (not roster-only). Soft-fail per tab: a Sheets error prints FAILED and
keeps the local CSV.

### One-time setup (service account - recommended on Windows)

1. Install deps:

```bat
cd /d C:\lm_hub_export
py -3.14 -m pip install -r requirements-sheets.txt
```

2. In Google Cloud Console: create a project (or reuse one) -> enable **Google Sheets API**
   (and Drive API if prompted) -> create a **Service Account** -> create a JSON key ->
   download it.

3. Save the JSON key locally (do **not** commit):

```bat
mkdir secrets
copy %USERPROFILE%\Downloads\your-sa-key.json C:\lm_hub_export\secrets\google_service_account.json
```

   Or set env:

```bat
setx GOOGLE_APPLICATION_CREDENTIALS C:\lm_hub_export\secrets\google_service_account.json
```

4. Open the spreadsheet -> **Share** -> add the service account email
   (`client_email` inside the JSON, looks like `...@....iam.gserviceaccount.com`)
   as **Editor**.

5. (Optional) Override sheet ID via env / flag:

```bat
setx LM_HUB_GOOGLE_SHEET_ID 1_tgFNXYfbNoz3OF8sqD9QIwazwvjT6Va_OpxmbdZFEQ
```

### Re-run commands

Normal multi-API run (local CSVs **and** named Sheet tabs when creds exist):

```bat
cd /d C:\lm_hub_export
py -3.14 export_lm_hubs.py --apis order_volume,backlog,delivery_progress,fm_order_volume,roster --workers 2
```

Roster only:

```bat
py -3.14 export_lm_hubs.py --apis roster --workers 2
```

Skip Sheets (local CSV only):

```bat
py -3.14 export_lm_hubs.py --apis roster --no-google-sheet
```

Custom sheet / credentials:

```bat
py -3.14 export_lm_hubs.py --apis order_volume,roster --google-sheet-id 1_tgFNXYfbNoz3OF8sqD9QIwazwvjT6Va_OpxmbdZFEQ --google-credentials secrets\google_service_account.json
```

Push an **existing** local CSV without re-fetching Shopee:

```bat
py -3.14 google_sheets_export.py --csv output\roster\roster_today_export.csv --api roster
py -3.14 google_sheets_export.py --csv output\order_volume_fm_combined.csv --sheet-tab "Order Volume D0"
py -3.14 google_sheets_export.py --csv output\roster\roster_today_export.csv --check-auth
```

### OAuth fallback

If you already have an authorized-user token JSON (`type: authorized_user` with
`refresh_token`), place it at `secrets\google_oauth_token.json` or pass
`--google-credentials`. Prefer the service-account path for unattended Windows runs.

Đổi sheet nhanh: copy `.env.example` rồi `set` / `setx` biến (script **không** tự đọc file `.env`). Không set thì vẫn dùng spreadsheet mặc định `1_tgFNXYfbNoz3OF8sqD9QIwazwvjT6Va_OpxmbdZFEQ`.

### Flags / env

| Flag / env | Meaning |
|------------|---------|
| `--google-sheet-id` / `LM_HUB_GOOGLE_SHEET_ID` / `GOOGLE_SHEET_ID` | Spreadsheet ID chung (default = fixed sheet above) |
| `LM_HUB_ROSTER_SHEET_ID` / `ROSTER_SHEET_ID` | Spreadsheet riêng tab Roster D0 (trống = ID chung) |
| `LM_HUB_BACKLOG_SHEET_ID` / `BACKLOG_SHEET_ID` | Spreadsheet riêng tab Backlog D0 (trống = ID chung) |
| `LM_HUB_DELIVERY_PROGRESS_SHEET_ID` / `DELIVERY_PROGRESS_SHEET_ID` | Spreadsheet riêng tab Delivery Progress D0 |
| `LM_HUB_ORDER_VOLUME_SHEET_ID` / `ORDER_VOLUME_SHEET_ID` | Spreadsheet riêng tab Order Volume D0 |
| `--google-credentials` / `LM_HUB_GOOGLE_CREDENTIALS` / `GOOGLE_APPLICATION_CREDENTIALS` | Path to SA or OAuth JSON |
| `--no-google-sheet` | Skip Sheets for all selected APIs; still write local CSV |

If credentials are missing, export continues and prints
`Google Sheet SKIP: no credentials...`.


## Cookie import (Chrome)

spx_cookies.py = **loader** (doc cookie cho export).  
chrome_cookie_import.py = **importer** (lay cookie tu Chrome).

Refresh:

```bat
cd /d C:\lm_hub_export
chrome_cookie_import.bat
```

Lenh khac: --cdp, --import-json FILE, --status, --dry-run.

Ghi **chi** cookies\cookies.json. Khong sua cookie SPX_Launcher.

## Cookie launcher (tu kiem tra + refresh cookie + export dinh ky)

```bat
cd /d C:\lm_hub_export
cookie_launcher.bat
```
(= `py -3.14 cookie_launcher.py`, mở giao diện tiếng Việt; chưa chạy API cho đến khi bấm **Bắt đầu**.)

Giao diện hiển thị số cookie còn hạn / tổng số, đếm ngược hạn phiên `fms_user_skey`,
đếm ngược lượt chạy tiếp theo, kết quả lượt trước và nhật ký trực tiếp.
Số cookie còn hạn chỉ dựa trên metadata trong file, không khẳng định phiên đăng nhập còn hợp lệ;
launcher xác nhận phiên bằng API khi chạy.

- Chọn **Chạy một lần** hoặc **Chạy lặp**, nhập chu kỳ (từ 1 phút).
- Bật **Chạy ngay khi bấm bắt đầu** để chạy lượt đầu ngay; bỏ chọn để đợi đủ chu kỳ.
- Chọn từng API: sản lượng LM, đơn tồn, tiến độ giao, sản lượng FM, nhân sự hôm nay.
- **Chỉ kiểm tra / làm mới cookie** bỏ qua export, vẫn kiểm tra phiên qua API.
- **Chạy ngay lượt kế** rút ngắn thời gian chờ khi đã đặt lịch.
- **Dừng** hủy lịch và dừng export do cửa sổ này khởi chạy. Các thao tác mạng/Chrome đang thực hiện
  cần hoàn tất trước khi dừng; đóng cửa sổ cũng chờ giải phóng tác vụ và khóa launcher.
- **Mở log** / **Mở output** truy cập nhật ký và kết quả. Cấu hình bị khóa trong khi chạy.

Chạy console như trước: `py -3.14 cookie_launcher.py --cli` (Ctrl+C để dừng).
Truyền flag vào `.bat` vẫn chạy console; thêm `--gui` để mở giao diện với cấu hình ban đầu.

Moi 60 phut (1 tieng) launcher:
1. Doc han `fms_user_skey` trong `cookies\cookies.json` va goi thu 1 API SPX read-only.
   In 1 dong: `[11:52] Cookie OK | con 5.2 gio | next check 12:02`.
2. Cookie het han / API tu choi / con duoi 30 phut: chi dong **Chrome SPX rieng**
   (profile `data\chrome_debug_profile`, port 9222; Chrome ban dang dung KHONG bi dong),
   mo lai, lay cookie qua CDP, kiem tra API roi moi ghi `cookies.json` (co backup).
3. Neu session SPX het han han (mo lai van ra trang login): popup + beep,
   login SPX trong cua so Chrome SPX vua mo; launcher tu lay cookie trong 10 phut.
   Qua 10 phut chua login thi thu lai o lan kiem tra sau.
4. Moi lan cookie OK: chay `export_lm_hubs.py --apis ...` (cac API da chon, mac dinh tat ca).
   Export dang chay thi khong mo them; export lau hon 60 phut thi kiem tra ngay sau khi xong.

Log: `output\cookie_launcher.log` (ca log export). Khong in gia tri cookie.

| Flag | Y nghia |
|---|---|
| `--interval-min N` | Phut giua 2 lan kiem tra (mac dinh 60) |
| `--refresh-before-min N` | Refresh khi cookie con duoi N phut (mac dinh 30) |
| `--wait-login-sec N` | Doi login SPX toi da N giay (mac dinh 600) |
| `--no-export` | Chi kiem tra / refresh cookie, khong chay export |
| `--once` | Chay 1 lan roi thoat (test) |
| `--show-export-output` | In log export ra man hinh (mac dinh chi ghi file log) |
| `--port N` | CDP port Chrome SPX rieng (mac dinh 9222) |
| `--apis order_volume,backlog` | Chỉ xuất các API đã chọn (mặc định `all`; hỗ trợ `event_list=roster`) |
| `--gui` / `--cli` | Mở giao diện / chạy console |
| `--start-delayed` | Chờ đủ chu kỳ trước lượt đầu tiên |

Vi du: `cookie_launcher.bat --once --no-export` (chi kiem tra cookie 1 lan).

## Attendance D-1 và lịch sử một tháng

Script riêng: `export_attendance_history.py`, dùng cookie và danh sách hub giống `export_lm_hubs.py`.
Chỉ xuất file cục bộ, không ghi Google Sheets. Dừng launcher/export đang chạy trước khi chạy lịch sử:
các API attendance dùng chung hub hiện tại của phiên SPX. Script đổi từng hub tuần tự rồi khôi phục hub ban đầu.

```bat
export_attendance_history.bat
```

Mặc định lấy mọi Ops (`staff_type=2`) trong `data\hubs.csv`, từ hôm qua lùi một tháng lịch,
không lấy hôm nay. Ví dụ chạy ngày 05/10/2026: lấy **05/09/2026 đến 04/10/2026**, bao gồm cả hai đầu.
Nếu muốn đúng 30 ngày, dùng `--days 30`; lọc Ops FM/LM giống roster D0 bằng `--scope fm-lm`.

```bat
py -3.14 export_attendance_history.py --days 30 --scope fm-lm
py -3.14 export_attendance_history.py --station-ids 93,4232 --days 2
py -3.14 export_attendance_history.py --date-from 2026-09-05 --date-to 2026-10-04
```

Mặc định **4 worker** lấy các ngày của cùng hub song song, mỗi worker nghỉ **0,05 giây** sau một ngày.
Mỗi worker dùng HTTP session riêng và tái sử dụng kết nối. Script đợi mọi request của hub hiện tại hoàn tất
trước khi đổi hub tiếp theo hoặc khôi phục hub ban đầu. File kết quả vẫn sắp theo ngày/hub.
Tăng lên 8 worker bằng lệnh sau; dùng `--workers 1` để chạy tuần tự:

```bat
py -3.14 export_attendance_history.py --workers 8 --request-delay 0.05
```

Kết quả ở `output\attendance\<ngày đầu>_<ngày cuối>\`:

| File | Nội dung |
|---|---|
| `attendance_daily_summary.csv` | Một dòng/ngày/hub: tổng người, đi làm, vắng, nghỉ phép, ngày nghỉ, đi muộn, claim OT và giờ |
| `attendance_staff_daily.csv` | Một dòng/người/ngày/hub: trạng thái, giờ làm, giờ kế hoạch, nghỉ giữa ca, OT, kênh chấm công |
| `attendance_period_summary.csv` | Tổng cả kỳ theo hub: số người duy nhất, lượt người/ngày và tổng giờ |
| `attendance_staff_period.csv` | Tổng ngày làm/nghỉ/claim và giờ theo nhân viên/hub |
| `attendance_overall_summary.csv` | Tổng toàn bộ hub, số người duy nhất được khử trùng giữa các hub |
| `attendance_claim_summary.csv` | Người và giờ OT theo trạng thái claim được API cung cấp |
| `raw_attendance.jsonl` | Dữ liệu API theo ngày/hub để đối chiếu và tổng hợp lại |
| `run_report.json` | Số ngày/hub thành công, thiếu trang, thất bại và lỗi khôi phục hub |

Định nghĩa:

- **Tổng người**: số mã nhân viên duy nhất được API attendance trả về cho ngày/hub đó,
  không phải tổng biên chế nhân sự. Một người có nhiều ca vẫn tính một người; giờ các ca cộng lại.
- **Đi làm**: có clock-in/clock-out, giờ làm thực tế dương hoặc trạng thái vào ca Early In / On Time / Late In.
- **Vắng mặt**: không đi làm, không có nghỉ phép/ngày nghỉ, và có giờ kế hoạch dương hoặc trạng thái `Absence`.
  Thiếu các bằng chứng này thì ghi `unknown`, không tự tính là vắng.
- **Nghỉ phép**: có `sick_or_leave` hoặc `leave_status`; tên/trạng thái được giữ trong chi tiết.
  **Ngày nghỉ** lấy từ `off_day_flag`. Hai cờ này có thể trùng với đi làm nếu làm một phần ngày;
  không cộng các cột người này để suy ra tổng người.
- **Claim OT**: `ot_applied > 0`. Tổng giờ yêu cầu lấy `ot_applied`; giờ OT thực làm lấy `ot_worked`.
  Endpoint attendance hiện không trả trạng thái duyệt claim: ghi `status_not_provided`, không suy đoán
  Pending/Approved từ số giờ hay kênh chấm công. Nếu API trả trạng thái thì giữ từng trạng thái.
- **Giờ làm** lấy trực tiếp `actual_hours` dạng giờ thập phân. `9.2` giờ là 9 giờ 12 phút,
  không phải 9 giờ 20 phút. Không lấy clock-out trừ clock-in để thay giờ thực tế.
- **Thiếu giờ/trang**: kiểm tra `missing_actual_hours_rows`, `data_status`, `partial_days` và `failed_days`.
  Ngày lấy lỗi để trống chỉ số; tổng cả kỳ là phần dữ liệu quan sát được, có thể thiếu nếu có lỗi.

CSV dùng UTF-8 BOM để mở tiếng Việt trong Excel. Dữ liệu chi tiết/raw chứa thông tin nhân viên, được lưu trong `output`.
Exit code: `0` đầy đủ; `1` thiếu dữ liệu/lỗi; `3` tác vụ khác đang giữ khóa; `130` người dùng dừng.

Tổng hợp lại từ raw file mà không gọi API (chọn cùng ngày/hub đã lấy):

```bat
py -3.14 export_attendance_history.py --from-raw output\attendance\2026-09-05_2026-10-04\raw_attendance.jsonl --date-from 2026-09-05 --date-to 2026-10-04 --out-dir output\attendance\rebuild
```

## Backlog cuối ngày theo hub

Chạy `export_backlog_eod.bat` hoặc:

```bat
py -3.14 export_backlog_eod.py --workers 4
```

File riêng dùng danh sách `data/hubs.csv` và cookie hiện có, hỗ trợ `--hubs`,
`--cookie-file`, `--workers`, `--retries`, `--out-dir`.
Mỗi hub gọi hai API với body `{"is_all": 0, "station_id": <hub ID>}`:

- `operation__lm_operation_progress__10m_v4`: lấy duy nhất chỉ số
  `lm_hub_total_forward_inbound_lt_hub_cot_order_qty_eod`.
- `operation__lm_backlog__10m_v3`: cộng đúng bảy trường
  `lm_hub_to_deliver_backlog_eq_1d_order_qty_td` đến `eq_6d` và `gte_7d`.

`backlog_d_minus_1` = tổng bảy nhóm tuổi đơn trên.
`backlog_eod_total` = `backlog_d_minus_1` + inbound EOD.
Ví dụ mẫu: `49 + 40 + 6 + 7 + 8 + 7 + 414 = 531`; tổng cuối ngày `531 + 2780 = 3311`.
Không cộng thêm nhóm leg, return, transfer hoặc tổng gte_1d (tránh đếm trùng).
Mặc định dùng `lm_hub` theo mẫu; `--backlog-prefix lm_in_hub` chỉ dùng khi chủ động
muốn đổi nhóm chỉ số, không tự chuyển nhóm khi thiếu trường.

Kết quả ở `output/backlog_eod/<thời điểm chạy>/backlog_eod.csv`, mỗi hub một dòng,
gồm bảy nhóm tuổi đơn, hai thành phần, tổng và trạng thái lỗi.
`raw_responses.jsonl` lưu phản hồi hai API để đối chiếu. Thiếu/null chỉ số hoặc hub
không khớp sẽ để trống tổng và báo lỗi, không thay bằng 0. Exit 0 nếu tất cả hub
đầy đủ, 1 nếu có hub lỗi, 2 nếu lỗi cookie.

Đây là snapshot tại thời điểm chạy của hai API 10 phút; muốn chốt cuối ngày cần chạy
vào thời điểm chốt. D-1 ở đây là tuổi backlog từ 1 ngày trở lên, không phải truy vấn
lịch sử ngày hôm qua. Hai API có thể có thời điểm cập nhật khác nhau; CSV lưu
`operation_update_at` và `backlog_update_at` để kiểm tra.

Backlog EOD hiện xuất CSV chính và Google Sheets chỉ gồm 5 cột:
`station_id`, `station_name`, `fetched_at`, `total_backlog_d0`, `inbound`.
`total_backlog_d0` là tổng backlog cuối ngày theo công thức trên.
Chi tiết phục vụ đối chiếu lưu riêng trong `backlog_eod_details.csv` và raw JSONL.
Script tự ghi đè tab `Backlog EOD` sau khi tất cả hub lấy dữ liệu đầy đủ,
dùng cấu hình Google Sheets/credentials hiện có. Có thể chỉ định
`--google-sheet-id ID --google-credentials PATH --google-sheet-tab "Backlog EOD"`.
`--no-google-sheet` chỉ xuất file local. Nếu có hub lỗi, lượt đó không đẩy Sheets.
File delivered đã có trên Sheets không cần đọc lại cho lượt xuất backlog này.

## Lịch sử DTC nhiều ngày

`export_dtc_history.py` đọc delivered từ Google Sheets, lấy snapshot backlog mới
bằng API forecast + backlog, tính DTC và append vào tab `DTC History`.

```bat
py -3.14 export_dtc_history.py --google-sheet-id YOUR_SHEET_ID --delivered-tab "TEN_TAB_DELIVERED"
```

Cũng có thể đặt `DTC_GOOGLE_SHEET_ID` và `DTC_DELIVERED_TAB` trong môi trường để
chạy `export_dtc_history.bat` không cần nhập lại. Không tự đọc `.env`.
Google credentials dùng cấu hình hiện có hoặc `--google-credentials PATH`.
Tab delivered phải có header `Date`, `Hub Name`, `#Delivered`; ngày dạng ISO
`YYYY-MM-DD` hoặc `DD/MM/YYYY`. Dùng 14 ngày có delivered gần nhất trước ngày snapshot,
không coi giá trị trống là 0. Hub thiếu delivered để trống DTC và ghi lý do trong report local.

Mỗi snapshot gồm `snapshot_id`, ngày, hub ID/tên, thời gian fetch, backlog D-1,
inbound, tổng backlog, khoảng ngày delivered, số ngày, tổng/trung bình delivered và DTC.
Lịch sử được append theo lô, không xóa dòng cũ. Chạy lại cùng snapshot và cùng kết quả
sẽ bỏ qua cặp `snapshot_id`/hub ID đã có; snapshot mới được append thêm.
Chỉ chạy một tiến trình ghi lịch sử tại một thời điểm; kiểm tra trùng trên Sheets
không phải giao dịch đồng thời giữa nhiều máy.

CSV + report local nằm trong `output/dtc_history/<thời điểm chạy>`.
Để replay file cũ không gọi mạng:

```bat
py -3.14 export_dtc_history.py --backlog output\backlog_eod\TIMESTAMP\backlog_eod.csv --delivered-csv "1. Database back-end - Delivered 14d.csv" --no-google-sheet
```

`--backlog` dùng lại snapshot đã lưu; nếu có `backlog_eod_details.csv` thì tự chọn
file chi tiết. `--history-tab` đổi tên tab đích. Nếu header tab lịch sử không khớp,
script báo lỗi và giữ nguyên dữ liệu; hãy chọn tab mới trống.

## FM hub riêng

Chạy `export_fm_hubs.bat` hoặc `py -3.14 export_fm_hubs.py --workers 4`.
File mới gọi riêng `operation__fm_order_volume_hub__10m` và
`operation__fm_order_progress_hub__10m`, ghép một dòng mỗi hub.
Cookie và danh sách hub mặc định dùng cấu hình dự án; hỗ trợ `--hubs`,
`--cookie-file`, `--workers`, `--out-dir`.

- `pending_outbound` = `in_hub_order_qty_td`.
- `pending_pickup` = `from_seller_pending_pickup_order_qty_td` (seller).
- `pending_pickup_svp` = `from_svp_pending_pickup_order_qty_td`.
- `pending_pickup_total` = `pending_pickup_order_qty_td` (API tổng).
- `inbound`, `outbound`, `picked` lấy các trường `total_*_order_qty_eoh` từ volume.

Xuất thêm pickup done, received, packed, LH packed, SOC transporting, FM side orders.
Không cộng các stage/subtotal với nhau. Missing/null count báo lỗi, không thay bằng 0.
API volume/progress dùng body station_id; chỉ thử thêm is_all=0 nếu retcode=-21001.
CSV nằm ở `output/fm_hubs/<timestamp>/fm_hubs.csv`, raw giữ đầy đủ response.

Xuất thêm lên tab riêng `FM Hubs D0` khi chỉ định spreadsheet đích:

```bat
py -3.14 export_fm_hubs.py --google-sheet-id YOUR_SHEET_ID
```

Có thể dùng `--google-sheet-tab` và `--google-credentials`. Có ít nhất một hub
đầy đủ thì chỉ xuất các hub thành công vào CSV/Sheets; hub `no_data` hoặc lỗi
bị bỏ qua, thông tin lỗi vẫn lưu trong log/raw. Lỗi xác thực SPX vẫn chặn upload và trả exit 4 để launcher
refresh một lần. Không thực hiện migration các tab khác. Exit 0 thành công (có thể
có hub bị bỏ qua), 1 nếu không hub nào đầy đủ hoặc xuất Sheets thất bại,
2 lỗi cookie. Cách gọi FM cũ của `export_lm_hubs.py` vẫn được giữ để tương thích
với launcher và báo cáo Order Volume D0 hiện có.

### Launcher: tách FM / LM trên Sheets

Launcher hiện chạy `export_fm_hubs.py` khi chọn mục FM: lấy volume, progress và backlog pending pickup,
ghi volume/progress vào `FM Order Volume D0`, backlog seller vào tab riêng
`FM Pending Pickup Backlog D0`. Mục sản lượng LM ghi `LM Order Volume D0`.
Hai tab volume độc lập; không còn ghép vào `Order Volume D0` khi xuất dữ liệu mới.
Tab ghép cũ được giữ nguyên để tham khảo. FM dùng `LM_HUB_FM_SHEET_ID` / `FM_SHEET_ID`
nếu có; tiếp theo dùng cấu hình sheet order volume chung rồi sheet chung dự án.
Nếu đang mở launcher, đóng và mở lại `cookie_launcher.bat` để nhận thay đổi.

### FM: backlog pending pickup chạy chung trong launcher

Chọn **FM: sản lượng, tiến độ và backlog**, rồi bấm **Bắt đầu**. Cả ba API
chạy trong cùng lượt và theo cùng chu kỳ FM; không cần chọn thêm tác vụ.
API backlog là `operation__fm__order_pending_from_item_backlog_hub__10m_v2`,
gọi từng hub bằng payload `{"station_id_list": [370]}` (370 thay bằng ID hub đang lấy).

Backlog xuất riêng vào `output/fm_hubs/<timestamp>/fm_pending_pickup_backlog.csv`
và tab **FM Pending Pickup Backlog D0** trong cùng spreadsheet đích của FM.
Tab tự tạo khi xuất thành công lần đầu. Ngoài `snapshot_date`, `station_id`,
`station_name`, `fetched_at`, chỉ giữ đúng bốn cột backlog:

- `pending_pickup_from_seller_backlog_1_2_days`
- `pending_pickup_from_seller_backlog_3_5_days`
- `pending_pickup_from_seller_backlog_gt_5_days`
- `pending_pickup_from_seller_backlog`

Tên cột bỏ hậu tố `_order_qty_td` của API. Ví dụ hub 370 lần lượt là 388, 14, 0, 402.
Tổng giữ đúng giá trị API. Không xuất backlog SVP/tài xế/hub, SLA hoặc timestamp
cập nhật API thành cột. `raw_responses.jsonl` vẫn lưu đầy đủ ba phản hồi để đối chiếu.
Volume/progress giữ CSV `fm_hubs.csv` và tab **FM Order Volume D0**, không chứa cột backlog.
Mỗi tab chỉ xuất hub có dữ liệu đầy đủ cho nhóm API tương ứng; lỗi backlog không
chặn dữ liệu volume/progress và ngược lại. Thiếu/null số đơn báo lỗi, không thay bằng 0.
Lỗi xác thực ở bất kỳ API nào vẫn chặn toàn bộ upload và làm mới cookie một lần
qua launcher. Có thể đổi tên tab backlog bằng `--google-backlog-tab` khi chạy
`export_fm_hubs.py`; tên phải khác tab volume.

Chạy một lượt từ console:

```bat
py -3.14 cookie_launcher.py --cli --once --apis fm_order_volume
```

### Lịch riêng cho mỗi tác vụ

Giao diện launcher có ô **Phút** và đếm ngược **Lượt kế** ở mỗi tác vụ.
Mặc định `delivery_progress` chạy mỗi 15 phút, `order_volume` mỗi 30 phút;
backlog, FM và roster theo chu kỳ mặc định 60 phút. Có thể chỉnh từng ô trước
khi bấm Bắt đầu. Bỏ chọn tác vụ để không lên lịch cho nó.

Console cũng hỗ trợ:

```bat
py -3.14 cookie_launcher.py --cli --apis order_volume,delivery_progress --api-intervals delivery_progress=15,order_volume=30
```

Chu kỳ riêng tính từ lúc tác vụ hoàn tất (kể cả lượt lỗi), không chạy chồng và không
dồn các lượt bị trễ. Cookie được kiểm tra trước mỗi tác vụ; khi không có tác vụ đến
hạn, vẫn có lịch kiểm tra cookie riêng theo `--interval-min`.
Chạy ngay bắt đầu tất cả tác vụ đã chọn; **Chạy ngay lượt kế** gọi tất cả tác vụ đã
chọn ngay và tính lại lịch của chúng. `--start-delayed` đợi đúng chu kỳ riêng
của từng tác vụ trước lượt đầu. `--once` chạy mỗi tác vụ đã chọn đúng một lượt rồi thoát.

### Nhân sự theo ca

Tác vụ `roster` dùng API danh sách ca và nhân viên, xuất tổng HUB vào `Roster D0`
và từng ca vào `Roster Shifts D0`. Cột Planned Total chỉ lấy scheduled_headcount;
actual giữ API1, còn FTE/BPO đếm nhân viên có check-in hoặc Claim trong API2.
Chi tiết phân loại, giờ làm và OT nằm ở mục “Roster D0: API ca và danh sách nhân viên” bên dưới.

### Cột volume xuất ra Sheets

FM xuất theo thứ tự: `snapshot_date`, `station_id`, `station_name`,
`Total FM Inbound`, `Outbound`, `Picked`, `pending_outbound`,
`pending_pickup_total`, `handover`, `progress_update_at`, `data_status`, `fetched_at`.
`handover` lấy từ `pickup_done_order_qty_td`. Các cột chi tiết pending seller/SVP,
received/packing/transporting, FM side orders, volume update và error không xuất
trong bảng chính; raw/log vẫn phục vụ đối chiếu.

LM giữ ID/tên hub, `lm_hub_inbounded_order_qty_eod`,
`lm_hub_delivered_order_qty_eod`, `update_at_timestamp` và `fetched_at`; không xuất data_from_time,
hai trung bình 7 ngày, hai chỉ số return và max_time.

### Backlog D0 từ tiến độ giao theo hub

Launcher có tác vụ riêng `backlog_d0`, mặc định mỗi 15 phút, ghi tab
`LM Backlog D0`. API `operation__lm_delivery_progress__10m_v3` trả một object
mỗi hub; không phải API all_fleets dùng cho danh sách tài xế Delivery Progress.

```bat
py -3.14 export_lm_hubs.py --apis backlog_d0
```

CSV `output/lm_backlog_d0_export.csv` và tab Sheets gồm ID/tên hub,
`backlog_d0`, ba chỉ số:
`lm_hub_fleet_received_in_system_order_qty_td`,
`lm_hub_fleet_delivering_in_system_order_qty_eod`,
`lm_hub_fleet_onhold_in_system_order_qty_eod`,
thêm `lm_hub_fleet_delivered_order_qty_eod`, `lm_hub_total_driver_qty_eod`,
và `fetched_at` ở cuối. Backlog D0 là tổng ba trường trên, không cộng delivered.
Mẫu `1350 + 4203 + 34 = 5587`. Thiếu/null thành phần hoặc sai hub thì bỏ qua hub,
không coi thiếu là 0. API tracking_list/search D0 cũ đã được bỏ khỏi luồng và mã.
Tác vụ backlog theo tuổi đơn chỉ lấy API backlog, không gọi thêm API D0 nữa.
Sheet ID có thể cấu hình `LM_HUB_BACKLOG_D0_SHEET_ID`/`BACKLOG_D0_SHEET_ID`,
nếu không có sẽ theo cấu hình sheet backlog chung rồi sheet chung dự án.
# Roster D0: API ca và danh sách nhân viên

Tác vụ `roster` trong cookie launcher dùng chung cơ chế với `attendance_event_api_test.py`:
POST `event_list_v2` với `event_type=2`, gọi riêng từng ngày với `event_date_from=event_date_to` là 00:00 hôm trước hoặc ngày báo cáo tại Việt Nam và station_id của HUB; GET `event_detail_staff_list` với event_id, station_id, page_no và count=24, lấy đủ các trang. API2 truyền station_id của HUB; hỗ trợ nhân viên chỉ có biz_staff_id, không có id/staff_id. Nhân viên được phân ca (is_pre_assigned) nhưng thiếu cả check-in và check-out không tính hiện diện.

- `Roster D0`: một dòng/HUB/ngày; scheduled, present, FTE/BPO/OS, attendance %, male_count, female_count, unknown_gender_count, avg_work_hours và OT. Không xuất late_count.
- `Roster Shifts D0`: một dòng/ca; Planned Total (`planned_people = scheduled_headcount`), actual_people, actual_fte/bpo/os, ba cột giới tính, avg_work_hours và OT. Không xuất planned_fte/bpo/os, shift_start, shift_end hay work_hours_people_count.
- `actual_people` và `present_count` giữ actual từ API1. Tổng phân loại FTE+BPO+OS và chênh lệch với API1 được lưu trong CSV `_debug`; không điều chỉnh số API1 để ép bằng tổng phân loại.
- FTE/BPO đếm nhân viên có clock_in_time > 0 hoặc Claim (thiếu check-in nhưng có check-out) trong API2. Không yêu cầu check-out để tính hiện diện, kể cả ca đã kết thúc vì nhân viên có thể tăng ca. Thiếu cả hai mốc mới là Không có mặt. Không lọc station_name hay origin_station_id của nhân viên. Inhouse-Full-time là FTE; Agency Full-time, Agency Full-time Skilled và Inhouse Full-time Skilled là BPO, kể cả tên có nhiều dấu cách. OS lấy tổng actual_headcount trong event_list_agency_list của API1, không đếm lại OS từ API2.
- Khi agency_actual bằng actual của ca thì bỏ API2. Các ca còn lại luôn gọi lại API2, hoàn toàn không đọc hay ghi cache Attendance.
- `avg_work_hours`: chỉ tính cho ca đã kết thúc theo giờ lịch ca, gồm cả ca qua đêm. Ca đang chạy hoặc thiếu giờ kết thúc để trống. Bảng tổng HUB chỉ lấy các ca đã kết thúc và tính trung bình có trọng số theo số nhân viên có giờ làm, không lấy trung bình của các trung bình ca. Giờ làm lấy clock-out trừ clock-in; nếu chưa clock-out thì lấy thời điểm fetch trừ clock-in và đánh dấu `work_hours_source=in_progress` trong chi tiết. Không trừ giờ nghỉ vì API không có mốc nghỉ. Claim thiếu check-in và giờ chấm công không hợp lệ để trống giờ làm/OT, không suy ra giờ vào từ lịch ca.
- `ot_people`: số nhân viên/ca có giờ OT vượt 1 giờ; `ot_hours`: tổng giờ OT của những người đó. OT = giờ làm - 9 giờ; chỉ ghi khi OT > 1 giờ (làm quá 10 giờ), đúng 10 giờ không tính. Kiểm tra ngưỡng trên thời gian thực trước khi bỏ phần thập phân của ot_hours (2,9 giờ xuất 2 giờ). Tổng OT của ca/HUB cộng thời gian thực rồi bỏ phần thập phân; avg_work_hours giữ hai chữ số thập phân.
- Số người có giờ làm chỉ dùng nội bộ để tính trung bình, không xuất cột work_hours_people_count. Một mã nhân viên chỉ tính một lần trong mỗi ca. Ca OS bỏ API2 không có giờ làm; các chỉ số giờ chỉ bao gồm chi tiết API2 đã lấy, không suy diễn giờ cho OS từ headcount. Nếu không có giờ để tính thì để trống, ca đã kết thúc hoàn toàn không có người thì 0. Hiện diện và OT giữ quy tắc đã chốt, không bị giới hạn chỉ ca kết thúc.
- CSV `_staff` giữ gender và thêm gender_name: 1 = Nam, 2 = Nữ, 3 = Chưa rõ; mã thiếu/không nhận diện cũng là Chưa rõ. unknown_gender_count của bảng tổng/ca lấy actual API1 trừ male và female API1, để trống nếu thiếu hoặc mâu thuẫn nguồn.
- Không tính hoặc xuất chỉ số late trong luồng Roster. Ca lỗi API2 giữ phần dữ liệu nguồn đã có và ghi lỗi trong debug; strict mode báo lỗi nếu chi tiết chưa đầy đủ.
- API2 chỉ dùng event_detail_staff_list cũ. Nếu không lấy đủ chi tiết, ghi lỗi vào debug và không ghi đè Sheets bằng dữ liệu thiếu.
- Khi `planned_headcount` khác `actual_headcount` (dùng `scheduled_headcount` nếu thiếu planned), gọi `event_detail_all_staff_list` theo event và lấy đủ các trang. Debug CSV ghi `actual_detail_headcount` là số nhân viên duy nhất có check-in hoặc check-out, `actual_detail_gap` là số đó trừ Actual từ API1, và `actual_detail_error` nếu đối chiếu thất bại. Các cột Actual của báo cáo vẫn lấy từ API1.
- Khi cookie launcher chạy tác vụ Roster, `output/roster/roster_today_export_actual_staff.csv` lưu danh sách staff của các ca đã đối chiếu. File ghi mã và tên staff, ca, giờ check-in/check-out, trạng thái và `counted_in_actual` để biết từng dòng có được tính vào Actual hay không. Danh sách này lưu cục bộ.
- Nếu cấu hình cả `D0_SUPABASE_URL` và `D0_SUPABASE_SECRET_KEY` trong môi trường chạy cookie launcher, tác vụ Roster còn upsert các dòng Actual Staff lấy được vào `public.roster_actual_staff`. Bảng được tạo bằng `schemas/roster_actual_staff.sql` và chỉ cấp quyền Data API cho `service_role`. Chạy lại cùng hub, ca và mã staff cập nhật dòng hiện có. Các ca không lấy được chi tiết vẫn được ghi lỗi ở CSV debug.
- Khi actual API1 lớn hơn FTE+BPO+agency_actual, giữ FTE/BPO đã nhận diện từ API2 và bù theo thời lượng ca: dưới 8 giờ vào OS, từ 8 giờ vào FTE. classification_status=Bù FTE hoặc Bù OS; debug/review ghi fte_inferred_count, os_inferred_count và actual_headcount_gap trước khi bù để đối chiếu. CSV `_unresolved` lưu các ca được bù FTE/OS hoặc lỗi chưa có dữ liệu; không tạo tab Sheets mới. Chưa rõ ở gender_name chỉ là giới tính, không phải loại hợp đồng.

CSV launcher nằm trong output/roster: roster_today_export.csv, roster_today_export_shifts.csv, roster_today_export_staff.csv, roster_today_export_debug.csv và roster_today_export_unresolved.csv. Hai CSV đầu tiếp tục được đẩy lên Roster D0 và Roster Shifts D0 theo cấu hình Sheets hiện có; staff/debug lưu cục bộ. Không tạo hoặc cập nhật Roster Mismatch D0 nữa; chênh lệch actual vẫn có trong debug cục bộ.

Kiểm tra cục bộ, không cập nhật Google Sheets:

```powershell
py -3.14 export_lm_hubs.py --apis roster --no-google-sheet --roster-no-cache
```

Chạy tác vụ roster qua launcher:

```powershell
py -3.14 cookie_launcher.py --apis roster
```

Các tham số cache cũ vẫn được chấp nhận để lệnh cũ chạy được, nhưng cache đã bị bỏ hoàn toàn.

Attendance lấy toàn bộ ca của ngày báo cáo và thêm ca hôm trước có giờ kết thúc sau 00:00 ngày báo cáo. Không lấy ca hôm trước đã kết thúc hoặc kết thúc đúng 00:00; ca thiếu giờ kết thúc không tự suy diễn. Mỗi event_id chỉ lấy một lần. event_date_iso là ngày báo cáo, shift_date_iso là ngày ca bắt đầu để phân biệt ca qua đêm. Tổng HUB gộp vào ngày báo cáo; giờ làm/OT của ca qua đêm dùng mốc chấm công thực tế, Avg chỉ có sau khi hết ca.

Ca qua đêm hỗ trợ cả slot_end_time dạng giờ trong ngày (10:00 = 36000) và dạng cộng ngày (10:00 hôm sau = 122400). Không cộng thêm ngày lần nữa khi API đã trả số giây vượt 86400.

File/tab Roster Shifts D0 bỏ các ca mà planned_people và actual_people đều bằng 0. Giữ ca có planned hoặc actual lớn hơn 0; dữ liệu thiếu không tự xem là 0.

Attendance chỉ lấy department FLM (tên API FM/LM) hoặc SOC. Loại Tea Lady, Security, All và OLM; nếu thiếu tên nhưng event_department_id=44 thì xem là FM/LM. Phần actual thiếu sau FTE/BPO/agency_actual được bù theo thời lượng ca: dưới 8 giờ vào OS, từ 8 giờ vào FTE.

Quy tắc phần bù Attendance: dựa trên thời lượng ca đã lên lịch (slot_start_time/slot_end_time), không dựa trên giờ chấm công. Ca dưới 8 giờ bù OS; ca từ 8 giờ trở lên bù FTE. Nếu thiếu thời lượng, giữ bù FTE theo cơ chế hiện tại. Debug/review tách fte_inferred_count và os_inferred_count. Quy tắc chỉ áp dụng phần actual thiếu, giữ nguyên FTE/BPO nhận diện và agency actual.

Launcher chế độ Chạy lặp mặc định thêm một lượt chạy tất cả API lúc 23:30 giờ Việt Nam mỗi ngày, ngoài các chu kỳ từng tác vụ. Lượt này chạy tất cả API kể cả tác vụ không được chọn cho chu kỳ riêng; chờ tác vụ đang chạy hoàn tất, không chạy chồng và không chạy lại ngay nếu thất bại. Sau lượt tất cả, chu kỳ từng tác vụ tính lại từ lúc hoàn tất. Chế độ Chạy một lần/Chỉ kiểm tra cookie không áp dụng lịch này. Giữ launcher mở và bấm Bắt đầu. Đổi giờ trong ô Chạy tất cả mỗi ngày, hoặc dùng --daily-all-at HH:MM; nhập off để tắt. Khởi động sau giờ đã đặt sẽ chờ tới ngày kế tiếp.
