"""Native, dependency-free control panel for the SPX cookie launcher."""
from __future__ import annotations

import argparse
import math
import os
import queue
import threading
import time
import tkinter as tk
from tkinter import ttk

import cookie_launcher as cl

BG = "#eef2f4"
SURFACE = "#ffffff"
INK = "#182b35"
MUTED = "#647680"
ACCENT = "#137c70"


def duration(seconds):
    seconds = max(0, math.ceil(seconds))
    hours, remainder = divmod(seconds, 3600)
    minutes, seconds = divmod(remainder, 60)
    return f"{hours:02d}:{minutes:02d}:{seconds:02d}"


def cookie_summary(cookies, now):
    """Local metadata only; session validity still requires an API check."""
    active = expired = unknown = 0
    for cookie in cookies:
        expiry = cookie.get("expiry", cookie.get("expires", cookie.get("expirationDate")))
        try:
            expiry = float(expiry)
        except (TypeError, ValueError):
            expiry = 0
        if not math.isfinite(expiry) or expiry <= 0:
            unknown += 1
        elif expiry > now:
            active += 1
        else:
            expired += 1
    return active, expired, unknown


class LauncherWindow:
    def __init__(self, root, defaults):
        self.root = root
        self.defaults = defaults
        self.events = queue.Queue()
        self.worker = None
        self.stop_event = threading.Event()
        self.run_now_event = threading.Event()
        self.due = None
        self.phase = "idle"
        self.closing = False
        self.cookies = []
        self.cookie_stamp = object()
        self.controls = []
        self.root.title("SPX · Cookie launcher")
        self.root.geometry("1120x780")
        self.root.minsize(980, 640)
        self.root.configure(bg=BG)
        self.root.protocol("WM_DELETE_WINDOW", self.close)
        self.interval = tk.StringVar(value=f"{defaults.interval_min:g}")
        self.daily_all_at = tk.StringVar(value=defaults.daily_all_at or "off")
        self.refresh = tk.StringVar(value=f"{defaults.refresh_before_min:g}")
        self.mode = tk.StringVar(value="once" if defaults.once else "repeat")
        self.immediate = tk.BooleanVar(value=not defaults.start_delayed)
        self.no_export = tk.BooleanVar(value=defaults.no_export)
        self.export_hub_zones = tk.BooleanVar(value=getattr(defaults, "export_hub_zones", False))
        self.apis = {key: tk.BooleanVar(value=key in cl.parse_apis(defaults.apis).split(","))
                     for key in cl.API_OPTIONS}
        self.api_intervals = {key: tk.StringVar(value=f"{minutes:g}")
                              for key, minutes in cl.task_intervals(defaults).items()}
        self.api_next = {key: tk.StringVar(value="—") for key in cl.API_OPTIONS}
        self.task_due = {}
        self.active_task = None
        self.state_text = tk.StringVar(value="Sẵn sàng")
        self.error_text = tk.StringVar()
        self.last_text = tk.StringVar(value="Chưa chạy lần nào")
        self.next_text = tk.StringVar(value="Chưa đặt lịch")
        self.session_text = tk.StringVar(value="—")
        self.session_detail = tk.StringVar()
        self.count_text = tk.StringVar(value="—")
        self.count_detail = tk.StringVar()
        self.selection_text = tk.StringVar()
        self._styles()
        self._layout()
        for variable in [self.no_export, *self.apis.values()]:
            variable.trace_add("write", lambda *_: self.selection_changed())
        self.selection_changed()
        cl.LOG_LISTENER = lambda line: self.events.put(("log", line))
        self.tick()

    def _styles(self):
        style = ttk.Style(self.root)
        style.theme_use("clam")
        style.configure("TFrame", background=SURFACE)
        style.configure("TLabel", background=SURFACE, foreground=INK, font=("Segoe UI", 10))
        style.configure("Muted.TLabel", foreground=MUTED)
        style.configure("Title.TLabel", font=("Segoe UI", 12, "bold"))
        style.configure("TCheckbutton", background=SURFACE, foreground=INK,
                        font=("Segoe UI", 10), padding=2)
        style.map("TCheckbutton", background=[("active", "#edf6f4")])
        style.configure("TRadiobutton", background=SURFACE, font=("Segoe UI", 10), padding=3)
        style.configure("TEntry", padding=4, font=("Segoe UI", 10))
        style.configure("TButton", font=("Segoe UI", 10, "bold"), padding=(12, 6),
                        background="#e7edef", foreground=INK, borderwidth=0)
        style.map("TButton", background=[("active", "#d7e3e6")],
                  foreground=[("disabled", "#8b999f")])
        style.configure("Primary.TButton", background=ACCENT, foreground="white")
        style.map("Primary.TButton", background=[("disabled", "#a9c9c4"), ("active", "#0b665c")],
                  foreground=[("disabled", "#ffffff")])

    def panel(self, parent, row, column, **grid):
        panel = ttk.Frame(parent, padding=16)
        panel.grid(row=row, column=column, sticky="nsew", **grid)
        return panel

    def _layout(self):
        outer = tk.Frame(self.root, bg=BG)
        outer.pack(fill="both", expand=True, padx=18, pady=12)
        outer.columnconfigure(0, weight=1)
        outer.rowconfigure(2, weight=3, minsize=140)
        outer.rowconfigure(5, weight=2, minsize=90)
        header = tk.Frame(outer, bg=BG)
        header.grid(row=0, column=0, sticky="ew", pady=(0, 8))
        tk.Label(header, text="SPX  /  VẬN HÀNH DỮ LIỆU", bg=BG, fg=ACCENT,
                 font=("Segoe UI", 10, "bold")).pack(anchor="w")
        tk.Label(header, text="Cookie launcher", bg=BG, fg=INK,
                 font=("Segoe UI", 18, "bold")).pack(side="left")
        tk.Label(header, textvariable=self.state_text, bg="#dcece8", fg=ACCENT,
                 font=("Segoe UI", 10, "bold"), padx=12, pady=5).pack(side="right", pady=3)

        metrics = tk.Frame(outer, bg=BG)
        metrics.grid(row=1, column=0, sticky="ew", pady=(0, 8))
        for i in range(3):
            metrics.columnconfigure(i, weight=1, uniform="metrics")
        cards = [("Cookie còn hạn", self.count_text, self.count_detail),
                 ("Phiên SPX còn lại", self.session_text, self.session_detail),
                 ("Lần chạy tiếp theo", self.next_text, self.last_text)]
        for i, (title, value, detail) in enumerate(cards):
            card = ttk.Frame(metrics, padding=(10, 8))
            card.grid(row=0, column=i, sticky="nsew", padx=(0 if i == 0 else 8, 0))
            ttk.Label(card, text=title, style="Muted.TLabel", font=("Segoe UI", 9)).pack(anchor="w")
            ttk.Label(card, textvariable=value, font=("Consolas", 16, "bold")).pack(anchor="w", pady=(3, 2))
            detail_label = ttk.Label(card, textvariable=detail, style="Muted.TLabel", font=("Segoe UI", 8),
                                     wraplength=270)
            detail_label.pack(anchor="w")
            card.bind("<Configure>", lambda event, label=detail_label:
                      label.configure(wraplength=max(120, event.width-20)))

        settings_area = tk.Frame(outer, bg=BG)
        settings_area.grid(row=2, column=0, sticky="nsew", pady=(0, 8))
        settings_area.columnconfigure(0, weight=1)
        settings_area.rowconfigure(0, weight=1)
        self.settings_canvas = tk.Canvas(settings_area, bg=BG, highlightthickness=0, height=280)
        self.settings_canvas.grid(row=0, column=0, sticky="nsew")
        settings_scroll = ttk.Scrollbar(settings_area, orient="vertical", command=self.settings_canvas.yview)
        settings_scroll.grid(row=0, column=1, sticky="ns")
        self.settings_canvas.configure(yscrollcommand=settings_scroll.set)
        settings = tk.Frame(self.settings_canvas, bg=BG)
        settings_window = self.settings_canvas.create_window((0, 0), window=settings, anchor="nw")
        settings.bind("<Configure>", lambda event: self.settings_canvas.configure(
            scrollregion=self.settings_canvas.bbox("all")))
        def resize_settings(event):
            self.settings_canvas.itemconfigure(settings_window, width=event.width)
            stacked = event.width < schedule.winfo_reqwidth() + api_panel.winfo_reqwidth() + 8
            schedule.grid_configure(row=0, column=0, padx=(0, 0 if stacked else 8), pady=(0, 8 if stacked else 0))
            api_panel.grid_configure(row=1 if stacked else 0, column=0 if stacked else 1)
            settings.columnconfigure(1, weight=0 if stacked else 1, uniform="" if stacked else "settings")
            settings.columnconfigure(0, weight=1, uniform="" if stacked else "settings")
        self.settings_canvas.bind("<Configure>", resize_settings)
        def scroll_settings(event):
            if event.delta:
                self.settings_canvas.yview_scroll(-1 if event.delta > 0 else 1, "units")
                return "break"
        self.root.bind("<MouseWheel>", lambda event: scroll_settings(event)
                       if str(event.widget).startswith(str(settings)) or event.widget == self.settings_canvas else None,
                       add="+")
        settings.columnconfigure(0, weight=1, uniform="settings")
        settings.columnconfigure(1, weight=1, uniform="settings")
        schedule = self.panel(settings, 0, 0, padx=(0, 8))
        schedule.configure(padding=10)
        ttk.Label(schedule, text="01  Lịch chạy", style="Title.TLabel").pack(anchor="w", pady=(0, 8))
        modes = ttk.Frame(schedule)
        modes.pack(fill="x")
        for value, label in [("once", "Chạy một lần"), ("repeat", "Chạy lặp")]:
            widget = ttk.Radiobutton(modes, text=label, value=value, variable=self.mode)
            widget.pack(side="left", padx=(0, 16))
            self.controls.append(widget)
        self.check(schedule, "Chạy ngay khi bấm bắt đầu", self.immediate).pack(anchor="w", pady=(6, 8))
        fields = ttk.Frame(schedule)
        fields.pack(fill="x")
        for row, (label, variable) in enumerate([
                ("Kiểm tra cookie riêng (phút)", self.interval), ("Làm mới khi còn dưới (phút)", self.refresh),
                ("Chạy tất cả mỗi ngày (giờ VN)", self.daily_all_at)]):
            ttk.Label(fields, text=label).grid(row=row, column=0, sticky="w", pady=5)
            entry = ttk.Entry(fields, textvariable=variable, width=6)
            entry.grid(row=row, column=1, padx=(18, 0), pady=5)
            self.controls.append(entry)
        ttk.Label(schedule, text="Bỏ chọn chạy ngay để đợi đủ chu kỳ trước lượt đầu.\n"
                  "Mỗi tác vụ giữ chu kỳ riêng. Thêm lượt chạy tất cả lúc 23:30 mỗi ngày.\n"
                  "Nhập HH:MM hoặc off để tắt; chỉ áp dụng chế độ Chạy lặp.",
                  style="Muted.TLabel", font=("Segoe UI", 9), wraplength=440).pack(anchor="w", pady=(8, 0))
        api_panel = self.panel(settings, 0, 1)
        api_panel.configure(padding=10)
        api_header = ttk.Frame(api_panel)
        api_header.pack(fill="x", pady=(0, 8))
        ttk.Label(api_header, text="02  API cần chạy", style="Title.TLabel").pack(side="left")
        select = ttk.Button(api_header, text="Chọn tất cả", command=self.select_all)
        select.pack(side="right")
        self.controls.append(select)
        task_rows = ttk.Frame(api_panel)
        task_rows.pack(fill="x")
        ttk.Label(task_rows, text="Tác vụ", style="Muted.TLabel").grid(row=0, column=0, sticky="w")
        ttk.Label(task_rows, text="Phút", style="Muted.TLabel").grid(row=0, column=1)
        ttk.Label(task_rows, text="Lượt kế", style="Muted.TLabel").grid(row=0, column=2)
        task_rows.columnconfigure(0, weight=1)
        for row, (key, (label, description)) in enumerate(cl.API_OPTIONS.items(), 1):
            self.check(task_rows, label, self.apis[key]).grid(row=row, column=0, sticky="w", pady=1)
            entry = ttk.Entry(task_rows, textvariable=self.api_intervals[key], width=5)
            entry.grid(row=row, column=1, padx=6, pady=1)
            self.controls.append(entry)
            ttk.Label(task_rows, textvariable=self.api_next[key], font=("Consolas", 10)).grid(row=row, column=2)
        self.check(api_panel, "Chỉ kiểm tra / làm mới cookie", self.no_export).pack(anchor="w", pady=(8, 0))
        self.check(api_panel, "Xuất zone của tất cả hub", self.export_hub_zones).pack(anchor="w", pady=(4, 0))
        ttk.Label(api_panel, textvariable=self.selection_text, style="Muted.TLabel").pack(anchor="w", pady=(5, 0))

        actions = tk.Frame(outer, bg=BG)
        actions.grid(row=3, column=0, sticky="ew", pady=(0, 6))
        self.start_button = ttk.Button(actions, text="Bắt đầu", style="Primary.TButton", command=self.start)
        self.start_button.pack(side="left")
        self.now_button = ttk.Button(actions, text="Chạy ngay lượt kế", command=self.run_now, state="disabled")
        self.now_button.pack(side="left", padx=8)
        self.stop_button = ttk.Button(actions, text="Dừng", command=self.stop, state="disabled")
        self.stop_button.pack(side="left")
        ttk.Button(actions, text="Mở output", command=lambda: self.open_path(cl.LOG_FILE.parent)).pack(side="right")
        ttk.Button(actions, text="Mở log", command=lambda: self.open_path(cl.LOG_FILE)).pack(side="right", padx=8)
        tk.Label(outer, textvariable=self.error_text, bg=BG, fg="#ad4535",
                 anchor="w", font=("Segoe UI", 10), wraplength=1020).grid(row=4, column=0, sticky="ew", pady=(0, 4))
        tk.Label(outer, text="Hạn cookie lấy từ file; hiệu lực phiên được xác nhận khi kiểm tra API."
                 "  •  Cookie tự làm mới qua Chrome SPX riêng.", bg=BG, fg=MUTED,
                 font=("Segoe UI", 8), wraplength=1000).grid(row=6, column=0, sticky="w", pady=(6, 0))
        log_panel = ttk.Frame(outer, padding=12)
        log_panel.grid(row=5, column=0, sticky="nsew")
        log_header = ttk.Frame(log_panel)
        log_header.pack(fill="x", pady=(0, 9))
        ttk.Label(log_header, text="Nhật ký hoạt động", style="Title.TLabel").pack(side="left")
        ttk.Label(log_header, text="Cập nhật trực tiếp", style="Muted.TLabel").pack(side="right")
        log_body = ttk.Frame(log_panel)
        log_body.pack(fill="both", expand=True)
        self.log_text = tk.Text(log_body, height=4, bg="#f5f8f9", fg=INK, relief="flat",
                                font=("Consolas", 10), wrap="word", padx=10, pady=8,
                                state="disabled", highlightthickness=1, highlightbackground="#dee7ea")
        scroll = ttk.Scrollbar(log_body, command=self.log_text.yview)
        self.log_text.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.log_text.pack(fill="both", expand=True)

    def check(self, parent, text, variable):
        widget = ttk.Checkbutton(parent, text=text, variable=variable)
        self.controls.append(widget)
        return widget

    def selection_changed(self):
        count = sum(v.get() for v in self.apis.values())
        self.selection_text.set("Không xuất dữ liệu; vẫn kiểm tra phiên SPX qua API."
                                if self.no_export.get() else f"Đã chọn {count}/{len(self.apis)} API")

    def select_all(self):
        for variable in self.apis.values():
            variable.set(True)

    def start(self):
        if self.worker and self.worker.is_alive():
            return
        try:
            interval = cl.positive_minutes(self.interval.get())
            daily_all_at = cl.parse_daily_time(self.daily_all_at.get())
            refresh = float(self.refresh.get())
            if not math.isfinite(refresh) or refresh < 0:
                raise ValueError("Ngưỡng làm mới phải là số không âm.")
            chosen = ",".join(key for key, variable in self.apis.items() if variable.get())
            intervals = {key: cl.positive_minutes(self.api_intervals[key].get())
                         for key, variable in self.apis.items() if variable.get()}
            if not self.no_export.get() and not chosen:
                raise ValueError("Chọn ít nhất một API hoặc chọn chỉ kiểm tra cookie.")
        except (ValueError, argparse.ArgumentTypeError):
            self.error_text.set("Kiểm tra cấu hình: chu kỳ từ 1 phút, giờ HH:MM hoặc off, ngưỡng làm mới không âm và chọn API.")
            return
        args = argparse.Namespace(**vars(self.defaults))
        args.interval_min = interval
        args.refresh_before_min = refresh
        args.apis = chosen or "all"
        args.api_intervals = intervals
        args.daily_all_at = daily_all_at
        args.no_export = self.no_export.get()
        args.export_hub_zones = self.export_hub_zones.get()
        args.once = self.mode.get() == "once"
        args.start_delayed = not self.immediate.get()
        self.stop_event.clear()
        self.run_now_event.clear()
        args.stop_event = self.stop_event
        args.run_now_event = self.run_now_event
        args.status_callback = lambda phase, details: self.events.put((phase, details))
        self.error_text.set("")
        self.task_due = {}
        self.active_task = None
        self.state_text.set("Đang khởi động")
        self.start_button.configure(state="disabled")
        self.stop_button.configure(state="normal")
        for control in self.controls:
            control.configure(state="disabled")
        def work():
            try:
                code = cl.run_loop(args)
            except Exception as exc:
                self.events.put(("error", str(exc)))
                code = 1
            self.events.put(("done", code))
        self.worker = threading.Thread(target=work, daemon=True)
        self.worker.start()

    def run_now(self):
        if self.phase == "waiting" and not self.stop_event.is_set():
            self.run_now_event.set()
            self.now_button.configure(state="disabled")

    def stop(self):
        self.stop_event.set()
        self.state_text.set("Đang dừng…")
        self.stop_button.configure(state="disabled")
        self.now_button.configure(state="disabled")

    def close(self):
        if self.worker and self.worker.is_alive():
            self.closing = True
            self.stop()
            self.error_text.set("Đang dừng tác vụ và chờ thao tác hiện tại hoàn tất…")
        else:
            cl.LOG_LISTENER = None
            self.root.destroy()

    def open_path(self, path):
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            if not path.exists():
                self.error_text.set("Chưa có log. Bấm Bắt đầu để tạo nhật ký.")
                return
            os.startfile(str(path))
        except OSError as exc:
            self.error_text.set(f"Không mở được {path.name}: {exc}")

    def handle_event(self, phase, data):
        if isinstance(data, dict) and "task_due" in data:
            self.task_due = data["task_due"]
        if phase == "log":
            at_bottom = self.log_text.yview()[1] >= 0.99
            self.log_text.configure(state="normal")
            self.log_text.insert("end", data + "\n")
            if int(self.log_text.index("end-1c").split(".")[0]) > 2500:
                self.log_text.delete("1.0", "250.0")
            if at_bottom:
                self.log_text.see("end")
            self.log_text.configure(state="disabled")
        elif phase == "finished":
            self.active_task = None
            self.last_text.set(f"{data.get('task', 'Lượt')} {data['at']} · " + ("Thành công" if data["ok"] else "Chưa hoàn tất"))
            if not data["ok"]:
                self.error_text.set("Lượt chạy chưa hoàn tất. Xem nhật ký để biết lỗi cookie, mạng hoặc export.")
        elif phase == "error":
            self.error_text.set(data)
        elif phase == "done":
            self.phase = "idle"
            self.due = None
            self.task_due = {}
            self.active_task = None
            self.state_text.set({0: "Hoàn tất", 130: "Đã dừng", 3: "Launcher khác đang chạy"}.get(data, "Cần kiểm tra"))
            if data == 3:
                self.error_text.set("Một launcher khác đang chạy. Dừng cửa sổ đó trước khi bắt đầu tại đây.")
            self.start_button.configure(state="normal")
            self.stop_button.configure(state="disabled")
            self.now_button.configure(state="disabled")
            for control in self.controls:
                control.configure(state="normal")
        else:
            self.phase = phase
            self.due = data.get("due")
            if phase == "task_started":
                self.active_task = data["task"]
            labels = {"waiting": "Đang chờ lịch", "check": "Đang kiểm tra cookie",
                      "refresh": "Đang làm mới cookie", "login": "Cần đăng nhập SPX",
                      "export": "Đang xuất dữ liệu", "task_started": "Đang chạy tác vụ"}
            if not self.stop_event.is_set():
                self.state_text.set(labels.get(phase, phase))
            self.now_button.configure(state="normal" if phase == "waiting" and not self.stop_event.is_set() else "disabled")

    def tick(self):
        for _ in range(250):
            try:
                self.handle_event(*self.events.get_nowait())
            except queue.Empty:
                break
        if self.closing and (not self.worker or not self.worker.is_alive()):
            cl.LOG_LISTENER = None
            self.root.destroy()
            return
        try:
            stat = cl.COOKIE_FILE.stat()
            stamp = (stat.st_mtime_ns, stat.st_size)
        except OSError:
            stamp = None
        if stamp != self.cookie_stamp:
            self.cookie_stamp = stamp
            self.cookies = cl.load_cookies()
        now = time.time()
        active, expired, unknown = cookie_summary(self.cookies, now)
        self.count_text.set(f"{active} / {len(self.cookies)}")
        self.count_detail.set(f"{expired} hết hạn · {unknown} không có hạn cụ thể")
        expiry = cl.session_expiry(self.cookies)
        if not cl.cci.has_session(self.cookies):
            self.session_text.set("Chưa có phiên")
            self.session_detail.set("Cần cookie fms_user_skey")
        elif expiry is None:
            self.session_text.set("Không rõ hạn")
            self.session_detail.set("Cookie phiên không có thời điểm hết hạn")
        else:
            self.session_text.set(duration(expiry - now) if expiry > now else "Đã hết hạn")
            self.session_detail.set("Hết hạn " + cl._dt.datetime.fromtimestamp(expiry).strftime("%d/%m · %H:%M:%S"))
        self.next_text.set(duration(self.due - time.monotonic()) if self.due is not None
                           else "Đang chạy" if self.phase != "idle" else "Chưa đặt lịch")
        for key, variable in self.api_next.items():
            if key == self.active_task or self.active_task == "all":
                variable.set("Đang chạy")
            elif key in self.task_due:
                remaining = self.task_due[key] - time.monotonic()
                variable.set(duration(remaining) if remaining > 0 else "Đến lượt")
            else:
                variable.set("—")
        self.root.after(200, self.tick)


def launch(defaults):
    root = tk.Tk()
    LauncherWindow(root, defaults)
    root.mainloop()
    return 0
