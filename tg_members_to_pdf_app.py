"""
Telegram Members → PDF / CSV / Excel  |  GUI-приложение (3-tab layout)
"""

import asyncio
import os
import subprocess
import threading
import tkinter as tk
from tkinter import ttk, messagebox, filedialog

from telethon import TelegramClient

from tg_settings import (load_settings, save_settings,
                          get_accounts, save_account, delete_account, session_path,
                          ensure_sessions_dir, _make_key,
                          get_group_configs, save_group_config, delete_group_config)
from tg_telegram import (fetch_members, fetch_preview, find_group, get_me,
                          download_avatars, check_auth,
                          APP_VERSION, BUILD)
from tg_export import (export_pdf, export_csv, export_excel,
                        sanitize, FIELD_LABELS)

# ── цвета ─────────────────────────────────────────────────────────────────────
BG          = "#1e1e2e"
SURFACE     = "#2a2a3e"
SURFACE2    = "#35354f"
ACCENT      = "#7c6af7"
ACCENT_HOV  = "#6a58e0"
ACCENT_DIS  = "#3d3660"
SUCCESS     = "#4caf7d"
SUCCESS_HOV = "#3d9966"
TEXT        = "#cdd6f4"
SUBTEXT     = "#a6adc8"
BORDER      = "#45475a"
RED         = "#e06c75"
RED_HOV     = "#c05060"
RED_DIS     = "#6a2030"
YELLOW      = "#f9e2af"

FILTER_LABELS = {
    "no_bots":       "Исключить ботов",
    "only_username": "Только с @username",
    "only_phone":    "Только с телефоном",
    "only_admins":   "Только администраторы",
    "no_scam":       "Исключить скам/фейк",
    "active_only":   "Только писавшие в чат",
}

# ── виджеты ───────────────────────────────────────────────────────────────────

def lbl_btn(parent, text, bg, hover, dis, cmd, fs=13, **kw):
    b = tk.Label(parent, text=text, bg=bg, fg="white",
                 font=("SF Pro Text", fs, "bold"),
                 cursor="hand2", pady=10, **kw)
    b._bg = bg; b._hov = hover; b._dis = dis; b._on = True
    b.bind("<Button-1>", lambda e: cmd() if b._on else None)
    b.bind("<Enter>",    lambda e: b.config(bg=hover) if b._on else None)
    b.bind("<Leave>",    lambda e: b.config(bg=b._bg)  if b._on else None)
    return b

def btn_state(b, enabled):
    b._on = enabled
    b.config(bg=b._bg if enabled else b._dis,
             fg="white" if enabled else "#888899",
             cursor="hand2" if enabled else "arrow")

def section_label(parent, text):
    tk.Label(parent, text=text, bg=BG, fg=SUBTEXT,
             font=("SF Pro Text", 10)).pack(anchor="w", pady=(10, 2))

def card(parent):
    f = tk.Frame(parent, bg=SURFACE, highlightthickness=1,
                 highlightbackground=BORDER)
    f.pack(fill="x", pady=(0, 4))
    return f

def card_inner(card_frame):
    f = tk.Frame(card_frame, bg=SURFACE)
    f.pack(fill="x", padx=12, pady=8)
    return f


# ── приложение ────────────────────────────────────────────────────────────────

class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title(f"Telegram → PDF  v{APP_VERSION}")
        self.configure(bg=BG)
        self.resizable(True, True)

        ensure_sessions_dir()

        self._output_path        = None
        self._exported_files     = []
        self._stop_event         = threading.Event()
        self._last_members       = []
        self._last_title         = ""
        self._current_account_key = None   # ключ выбранного аккаунта

        s = load_settings()
        # Мигрируем старые ключи если ещё есть
        if "profiles" in s and "accounts" not in s:
            from tg_settings import get_accounts as _ga
            s["accounts"] = _ga(s)
        # Убираем устаревшие ключи верхнего уровня
        for _old in ("api_id", "api_hash", "profiles"):
            s.pop(_old, None)
        self._settings  = s
        self._save_dir  = s.get("save_dir", os.path.expanduser("~"))

        self._fvars  = {k: tk.BooleanVar(value=s.get("fields", {}).get(
                            k, k in ("name", "username", "phone")))
                        for k in FIELD_LABELS}
        self._filters = {k: tk.BooleanVar(value=s.get("filters", {}).get(k, False))
                         for k in FILTER_LABELS}

        self._export_formats = {
            "PDF":   tk.BooleanVar(value=s.get("fmt_pdf",   True)),
            "CSV":   tk.BooleanVar(value=s.get("fmt_csv",   False)),
            "Excel": tk.BooleanVar(value=s.get("fmt_excel", False)),
        }
        self._pdf_page    = tk.StringVar(value=s.get("pdf_page",   "A4"))
        self._pdf_orient  = tk.StringVar(value=s.get("pdf_orient", "portrait"))
        self._pdf_fsize   = tk.IntVar(value=s.get("pdf_fsize",  8))
        self._inc_avatars = tk.BooleanVar(value=s.get("inc_avatars", False))

        self._sv_group = tk.StringVar(value=s.get("group", ""))

        self._build()
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self.update_idletasks()
        sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
        win_w = max(self.winfo_reqwidth(), 720)
        win_h = min(self.winfo_reqheight() + 20, sh - 80)
        self.geometry(f"{win_w}x{win_h}+{max(0,(sw-win_w)//2)}+{max(0,(sh-win_h)//2)}")
        # Восстанавливаем последний аккаунт
        last_key = s.get("last_account_key")
        if last_key and last_key in get_accounts(s):
            self.after(200, lambda: self._select_account(last_key, auto=True))
        else:
            self.after(200, self._check_auth)

    def _on_close(self):
        # Сохраняем только нужные ключи — не тащим старые api_id/api_hash/profiles
        data = {
            "accounts":         self._settings.get("accounts", {}),
            "group_configs":    self._settings.get("group_configs", {}),
            "last_account_key": self._current_account_key or "",
            "group":      self._sv_group.get(),
            "save_dir":   self._save_dir,
            "fields":     {k: v.get() for k, v in self._fvars.items()},
            "filters":    {k: v.get() for k, v in self._filters.items()},
            "fmt_pdf":    self._export_formats["PDF"].get(),
            "fmt_csv":    self._export_formats["CSV"].get(),
            "fmt_excel":  self._export_formats["Excel"].get(),
            "pdf_page":   self._pdf_page.get(),
            "pdf_orient": self._pdf_orient.get(),
            "pdf_fsize":  self._pdf_fsize.get(),
            "inc_avatars": self._inc_avatars.get(),
        }
        save_settings(data)
        self.destroy()

    # ── UI ────────────────────────────────────────────────────────────────────

    def _build(self):
        nb_style = ttk.Style(self)
        nb_style.theme_use("default")
        nb_style.configure("App.TNotebook",
            background=BG, borderwidth=0, tabmargins=[0, 0, 0, 0])
        nb_style.configure("App.TNotebook.Tab",
            background=SURFACE2, foreground=SUBTEXT,
            font=("SF Pro Text", 12, "bold"),
            padding=[20, 8], borderwidth=0)
        nb_style.map("App.TNotebook.Tab",
            background=[("selected", ACCENT)],
            foreground=[("selected", "white")])

        outer = tk.Frame(self, bg=BG)
        outer.pack(fill="both", expand=True)

        hdr = tk.Frame(outer, bg=BG)
        hdr.pack(fill="x", padx=20, pady=(14, 6))
        tk.Label(hdr, text="Telegram → PDF / CSV / Excel",
                 bg=BG, fg=TEXT, font=("SF Pro Display", 20, "bold")).pack(side="left")
        tk.Label(hdr, text=f"v{APP_VERSION} (build {BUILD})",
                 bg=BG, fg="#444466", font=("SF Mono", 10)).pack(side="left", padx=(12, 0), anchor="s", pady=(0, 4))

        self._nb = ttk.Notebook(outer, style="App.TNotebook")
        self._nb.pack(fill="both", expand=True, padx=12, pady=(0, 12))

        t1 = tk.Frame(self._nb, bg=BG)
        self._nb.add(t1, text="  Авторизация  ")
        self._build_tab_auth(t1)

        t2 = tk.Frame(self._nb, bg=BG)
        self._nb.add(t2, text="  Данные  ")
        self._build_tab_data(t2)

        t3 = tk.Frame(self._nb, bg=BG)
        self._nb.add(t3, text="  Экспорт  ")
        self._build_tab_export(t3)

    # ── Вкладка 1: Авторизация ────────────────────────────────────────────────

    def _build_tab_auth(self, parent):
        outer = tk.Frame(parent, bg=BG)
        outer.pack(fill="both", expand=True, padx=20, pady=12)

        # ── Двухколоночный layout ─────────────────────────────────────────
        cols = tk.Frame(outer, bg=BG)
        cols.pack(fill="both", expand=True)
        cols.columnconfigure(0, weight=1)
        cols.columnconfigure(1, weight=2)

        left  = tk.Frame(cols, bg=BG)
        right = tk.Frame(cols, bg=BG)
        left.grid(row=0, column=0, sticky="nsew", padx=(0, 12))
        right.grid(row=0, column=1, sticky="nsew")

        # ── ЛЕВАЯ: список аккаунтов ───────────────────────────────────────
        section_label(left, "Аккаунты")

        acc_list_card = tk.Frame(left, bg=SURFACE, highlightthickness=1,
                                 highlightbackground=BORDER)
        acc_list_card.pack(fill="both", expand=True)

        self._acc_listbox = tk.Listbox(
            acc_list_card, bg=SURFACE, fg=TEXT, selectbackground=ACCENT,
            selectforeground="white", font=("SF Pro Text", 12),
            bd=0, highlightthickness=0, activestyle="none", height=8)
        self._acc_listbox.pack(fill="both", expand=True, padx=0, pady=0)
        self._acc_listbox.bind("<<ListboxSelect>>", self._on_account_select)

        acc_btns = tk.Frame(left, bg=BG)
        acc_btns.pack(fill="x", pady=(6, 0))
        lbl_btn(acc_btns, "+ Добавить аккаунт", SUCCESS, SUCCESS_HOV, ACCENT_DIS,
                self._open_login_dialog, fs=11, padx=10).pack(fill="x", pady=(0, 4))
        self._del_acc_btn = lbl_btn(acc_btns, "✕ Удалить аккаунт", RED, RED_HOV,
                                     RED_DIS, self._delete_current_account, fs=11, padx=10)
        self._del_acc_btn.pack(fill="x")

        # ── ПРАВАЯ: статус выбранного аккаунта ───────────────────────────
        section_label(right, "Текущий аккаунт")

        status_card = tk.Frame(right, bg=SURFACE, highlightthickness=1,
                               highlightbackground=BORDER)
        status_card.pack(fill="x")
        status_inner = tk.Frame(status_card, bg=SURFACE)
        status_inner.pack(fill="x", padx=14, pady=12)

        self._account_var = tk.StringVar(value="● Выберите аккаунт слева")
        self._acc_lbl = tk.Label(status_inner, textvariable=self._account_var,
                                  bg=SURFACE, fg=SUBTEXT,
                                  font=("SF Pro Text", 12, "bold"), wraplength=320,
                                  justify="left")
        self._acc_lbl.pack(anchor="w")

        btn_row = tk.Frame(status_inner, bg=SURFACE)
        btn_row.pack(fill="x", pady=(10, 0))

        self._check_btn = lbl_btn(btn_row, "Проверить подключение",
                                   ACCENT, ACCENT_HOV, ACCENT_DIS,
                                   self._check_auth_manual, fs=11, padx=14)
        self._check_btn.pack(side="left")

        self._logout_btn = lbl_btn(btn_row, "Выйти из аккаунта",
                                    RED, RED_HOV, RED_DIS,
                                    self._logout, fs=11, padx=14)
        self._logout_btn.pack(side="left", padx=(10, 0))
        self._logout_btn.pack_forget()

        # Подсказка
        tk.Frame(right, bg=BG, height=8).pack()
        hint_card = tk.Frame(right, bg=SURFACE, highlightthickness=1,
                             highlightbackground=BORDER)
        hint_card.pack(fill="x")
        hint_inner = tk.Frame(hint_card, bg=SURFACE)
        hint_inner.pack(fill="x", padx=12, pady=10)
        tk.Label(hint_inner,
                 text="ℹ  Каждый аккаунт хранит свою сессию отдельно.\n"
                      "Сессии сохраняются в ~/Documents/TelegramToPDF/sessions/\n"
                      "При переключении аккаунта сессия проверяется автоматически.",
                 bg=SURFACE, fg="#6e6e99", font=("SF Pro Text", 9),
                 justify="left").pack(anchor="w")

        hint_row2 = tk.Frame(hint_inner, bg=SURFACE)
        hint_row2.pack(anchor="w", pady=(8, 0))
        tk.Label(hint_row2, text="Получить API ID и Hash: ",
                 bg=SURFACE, fg=TEXT, font=("SF Pro Text", 10)).pack(side="left")
        link = tk.Label(hint_row2, text="my.telegram.org → API development tools",
                        bg=SURFACE, fg=ACCENT, font=("SF Pro Text", 10, "bold"),
                        cursor="hand2")
        link.pack(side="left")
        link.bind("<Button-1>", lambda e: __import__("subprocess").call(
            ["open", "https://my.telegram.org/apps"]))
        link.bind("<Enter>", lambda e: link.config(fg=ACCENT_HOV))
        link.bind("<Leave>", lambda e: link.config(fg=ACCENT))

        self._refresh_accounts()

    # ── Вкладка 2: Данные ─────────────────────────────────────────────────────

    def _build_tab_data(self, parent):
        inner = tk.Frame(parent, bg=BG)
        inner.pack(fill="both", expand=True, padx=20, pady=12)

        cols = tk.Frame(inner, bg=BG)
        cols.pack(fill="both", expand=True)
        cols.columnconfigure(0, weight=1)
        cols.columnconfigure(1, weight=1)

        left  = tk.Frame(cols, bg=BG)
        right = tk.Frame(cols, bg=BG)
        left.grid(row=0, column=0, sticky="nsew", padx=(0, 10))
        right.grid(row=0, column=1, sticky="nsew", padx=(10, 0))

        # ── ЛЕВАЯ: группа + конфигурации ──────────────────────────────────

        section_label(left, "Группа для сбора")
        grp_card = card(left)
        grp_inner = card_inner(grp_card)
        _, self._e_group = self._entry(grp_inner, "Группа",
            hint="@username, t.me/… или часть названия",
            sv=self._sv_group)

        # Сохранённые конфигурации групп
        section_label(left, "Сохранённые конфигурации групп")
        gc_card = card(left)
        gc_inner = card_inner(gc_card)

        tk.Label(gc_inner,
                 text="Конфигурация сохраняет группу + выбранные поля + фильтры.\n"
                      "Загрузив конфигурацию, все настройки заполнятся автоматически.",
                 bg=SURFACE, fg="#6e6e99", font=("SF Pro Text", 9),
                 justify="left").pack(anchor="w", pady=(0, 6))

        gc_sel_row = tk.Frame(gc_inner, bg=SURFACE)
        gc_sel_row.pack(fill="x", pady=(0, 4))
        tk.Label(gc_sel_row, text="Конфигурация:", bg=SURFACE, fg=SUBTEXT,
                 font=("SF Pro Text", 11)).pack(side="left")
        self._gc_var = tk.StringVar(value="")
        self._gc_cb = ttk.Combobox(gc_sel_row, textvariable=self._gc_var,
                                    font=("SF Pro Text", 11), state="readonly", width=18)
        self._gc_cb.pack(side="left", padx=(8, 0))
        self._gc_cb.bind("<<ComboboxSelected>>", self._load_group_config)

        gc_btn_row = tk.Frame(gc_inner, bg=SURFACE)
        gc_btn_row.pack(fill="x", pady=(4, 0))
        lbl_btn(gc_btn_row, "💾 Сохранить конфигурацию", ACCENT, ACCENT_HOV, ACCENT_DIS,
                self._save_group_config, fs=10, padx=10).pack(side="left")
        lbl_btn(gc_btn_row, "✕ Удалить", RED, RED_HOV, RED_DIS,
                self._delete_group_config, fs=10, padx=10).pack(side="left", padx=(8, 0))
        self._refresh_group_configs()

        # ── ПРАВАЯ: поля + фильтры ────────────────────────────────────────

        section_label(right, "Данные для выгрузки")
        fc = card(right)
        fi = card_inner(fc)
        for i, (k, lbl) in enumerate(FIELD_LABELS.items()):
            tk.Checkbutton(fi, text=lbl, variable=self._fvars[k],
                bg=SURFACE, activebackground=SURFACE, selectcolor=SURFACE2,
                fg=TEXT, activeforeground=TEXT, font=("SF Pro Text", 11),
                cursor="hand2", highlightthickness=0, bd=0,
            ).grid(row=i // 2, column=i % 2, sticky="w", padx=8, pady=2)

        section_label(right, "Фильтры участников")
        flc = card(right)
        fli = card_inner(flc)
        for i, (k, lbl) in enumerate(FILTER_LABELS.items()):
            tk.Checkbutton(fli, text=lbl, variable=self._filters[k],
                bg=SURFACE, activebackground=SURFACE, selectcolor=SURFACE2,
                fg=TEXT, activeforeground=TEXT, font=("SF Pro Text", 11),
                cursor="hand2", highlightthickness=0, bd=0,
            ).grid(row=i // 2, column=i % 2, sticky="w", padx=8, pady=2)

        tk.Label(right,
                 text="ℹ  «Количество сообщений» читает всю историю чата.\n"
                      "Для больших групп это может занять несколько минут.",
                 bg=BG, fg="#555577", font=("SF Pro Text", 9),
                 justify="left", wraplength=280).pack(anchor="w", pady=(6, 0))

    # ── Вкладка 3: Экспорт ────────────────────────────────────────────────────

    def _build_tab_export(self, parent):
        s = self._settings
        inner = tk.Frame(parent, bg=BG)
        inner.pack(fill="both", expand=True, padx=20, pady=12)

        cols = tk.Frame(inner, bg=BG)
        cols.pack(fill="both", expand=True)
        cols.columnconfigure(0, weight=1)
        cols.columnconfigure(1, weight=1)

        left  = tk.Frame(cols, bg=BG)
        right = tk.Frame(cols, bg=BG)
        left.grid(row=0, column=0, sticky="nsew", padx=(0, 10))
        right.grid(row=0, column=1, sticky="nsew", padx=(10, 0))

        # ── Левый: папка, формат, кнопки ──────────────────────────────────

        section_label(left, "Папка сохранения")
        path_card = card(left)
        path_inner = card_inner(path_card)
        path_row = tk.Frame(path_inner, bg=SURFACE)
        path_row.pack(fill="x")
        self._path_lbl = tk.Label(path_row, text=self._save_dir,
            bg=SURFACE2, fg=TEXT, font=("SF Mono", 10), anchor="w", padx=8,
            highlightthickness=1, highlightbackground=BORDER)
        self._path_lbl.pack(side="left", fill="x", expand=True, ipady=6)
        lbl_btn(path_row, "Выбрать…", ACCENT, ACCENT_HOV, ACCENT_DIS,
                self._browse, fs=11, padx=10).pack(side="left", padx=(8, 0))

        section_label(left, "Формат экспорта")
        exp_card = card(left)
        exp_inner = card_inner(exp_card)
        for i, (fmt, var) in enumerate(self._export_formats.items()):
            tk.Checkbutton(exp_inner, text=fmt, variable=var,
                bg=SURFACE, activebackground=SURFACE, selectcolor=SURFACE2,
                fg=TEXT, activeforeground=TEXT, font=("SF Pro Text", 12),
                cursor="hand2", highlightthickness=0, bd=0,
            ).grid(row=0, column=i, sticky="w", padx=14, pady=4)

        tk.Frame(left, bg=BG, height=4).pack()
        self._run_btn = lbl_btn(left, "▶  Выгрузить участников",
                                ACCENT, ACCENT_HOV, ACCENT_DIS, self._start)
        self._run_btn.pack(fill="x", pady=(0, 4))

        self._preview_btn = lbl_btn(left, "👁  Предпросмотр (первые 20)",
                                    SURFACE2, "#45475a", ACCENT_DIS,
                                    self._start_preview, fs=12)
        self._preview_btn.pack(fill="x", pady=(0, 4))

        self._stop_btn = lbl_btn(left, "■  Остановить", RED, RED_HOV,
                                  RED_DIS, self._stop_export, fs=12)

        pb_style = ttk.Style(self)
        pb_style.configure("TProgressbar",
            troughcolor=SURFACE, background=ACCENT, thickness=6)
        self._pb_var = tk.IntVar(value=0)
        self._pb = ttk.Progressbar(left, mode="determinate",
                                    variable=self._pb_var, maximum=100)
        self._pb.pack(fill="x", pady=(8, 2))
        self._pb_lbl_var = tk.StringVar(value="")
        tk.Label(left, textvariable=self._pb_lbl_var,
                 bg=BG, fg=SUBTEXT, font=("SF Pro Text", 10)).pack(anchor="w")

        self._status_var = tk.StringVar(value="")
        tk.Label(left, textvariable=self._status_var, bg=BG, fg=SUCCESS,
                 font=("SF Pro Text", 12, "bold"), wraplength=300,
                 justify="left").pack(anchor="w", pady=(4, 0))

        self._open_btn = lbl_btn(left, "✓  Открыть файл",
                                 SUCCESS, SUCCESS_HOV, SUCCESS, self._open_first)
        self._open_folder_btn = lbl_btn(left, "📁  Открыть папку",
                                        ACCENT, ACCENT_HOV, ACCENT_DIS, self._open_folder)

        # ── Правый: настройки PDF + журнал ────────────────────────────────

        section_label(right, "Настройки PDF")
        pdf_card = card(right)
        pdf_inner = card_inner(pdf_card)

        tk.Label(pdf_inner, text="Страница:", bg=SURFACE, fg=SUBTEXT,
                 font=("SF Pro Text", 10)).grid(row=0, column=0, sticky="w", padx=4, pady=3)
        for i, fmt in enumerate(["A4", "Letter"]):
            tk.Radiobutton(pdf_inner, text=fmt, variable=self._pdf_page, value=fmt,
                bg=SURFACE, activebackground=SURFACE, selectcolor=SURFACE2,
                fg=TEXT, font=("SF Pro Text", 11), cursor="hand2",
                highlightthickness=0,
            ).grid(row=0, column=i + 1, sticky="w", padx=6)

        tk.Label(pdf_inner, text="Ориентация:", bg=SURFACE, fg=SUBTEXT,
                 font=("SF Pro Text", 10)).grid(row=1, column=0, sticky="w", padx=4, pady=3)
        for i, (lbl, val) in enumerate([("Книжная", "portrait"), ("Альбомная", "landscape")]):
            tk.Radiobutton(pdf_inner, text=lbl, variable=self._pdf_orient, value=val,
                bg=SURFACE, activebackground=SURFACE, selectcolor=SURFACE2,
                fg=TEXT, font=("SF Pro Text", 11), cursor="hand2",
                highlightthickness=0,
            ).grid(row=1, column=i + 1, sticky="w", padx=6)

        tk.Label(pdf_inner, text="Шрифт (пт):", bg=SURFACE, fg=SUBTEXT,
                 font=("SF Pro Text", 10)).grid(row=2, column=0, sticky="w", padx=4, pady=3)
        fsize_row = tk.Frame(pdf_inner, bg=SURFACE)
        fsize_row.grid(row=2, column=1, columnspan=3, sticky="w")
        tk.Scale(fsize_row, from_=6, to=14, orient="horizontal",
                 variable=self._pdf_fsize, bg=SURFACE, fg=TEXT,
                 highlightthickness=0, troughcolor=SURFACE2,
                 activebackground=ACCENT, length=120).pack(side="left")
        tk.Label(fsize_row, textvariable=self._pdf_fsize, bg=SURFACE,
                 fg=TEXT, font=("SF Mono", 11), width=2).pack(side="left", padx=4)

        tk.Checkbutton(pdf_inner, text="Аватарки в PDF (медленно)",
            variable=self._inc_avatars,
            bg=SURFACE, activebackground=SURFACE, selectcolor=SURFACE2,
            fg=TEXT, font=("SF Pro Text", 11), cursor="hand2",
            highlightthickness=0, bd=0,
        ).grid(row=3, column=0, columnspan=4, sticky="w", padx=4, pady=6)

        # Журнал
        section_label(right, "Журнал")
        log_hdr = tk.Frame(right, bg=BG)
        log_hdr.pack(fill="x")
        scroll_btns = tk.Frame(log_hdr, bg=BG)
        scroll_btns.pack(side="right")
        for sym, delta in [("▲", -5), ("▼", 5)]:
            b = tk.Label(scroll_btns, text=sym, bg=BG, fg=SUBTEXT,
                         font=("SF Pro Text", 11), cursor="hand2", padx=6)
            b.pack(side="left")
            b.bind("<Button-1>", lambda e, d=delta: self._log.yview_scroll(d, "units"))
            b.bind("<Enter>", lambda e, w=b: w.config(fg=TEXT))
            b.bind("<Leave>", lambda e, w=b: w.config(fg=SUBTEXT))

        log_card = tk.Frame(right, bg=SURFACE, highlightthickness=1,
                            highlightbackground=BORDER)
        log_card.pack(fill="both", expand=True)
        self._log = tk.Text(log_card, bg=SURFACE, fg=TEXT,
                            font=("SF Mono", 10), bd=0, state="disabled",
                            wrap="word", padx=8, pady=6, height=14,
                            insertbackground=TEXT)
        lsb = ttk.Scrollbar(log_card, orient="vertical", command=self._log.yview)
        self._log.config(yscrollcommand=lsb.set)
        lsb.pack(side="right", fill="y")
        self._log.pack(fill="both", expand=True)

        def _on_mousewheel(e):
            self._log.yview_scroll(int(-1 * (e.delta / 60)), "units")
        self._log.bind("<MouseWheel>", _on_mousewheel)
        self._log.bind("<Button-4>", lambda e: self._log.yview_scroll(-3, "units"))
        self._log.bind("<Button-5>", lambda e: self._log.yview_scroll(3, "units"))

    # ── поле ввода ────────────────────────────────────────────────────────────

    def _entry(self, parent, label, hint="", prefill="", password=False, sv=None):
        frame = tk.Frame(parent, bg=SURFACE)
        frame.pack(fill="x", pady=4)

        top = tk.Frame(frame, bg=SURFACE)
        top.pack(fill="x")
        tk.Label(top, text=label, bg=SURFACE, fg=SUBTEXT,
                 font=("SF Pro Text", 10)).pack(side="left")
        if hint:
            tk.Label(top, text=hint, bg=SURFACE, fg="#555577",
                     font=("SF Pro Text", 9)).pack(side="left", padx=(6, 0))

        if sv is None:
            sv = tk.StringVar(value=prefill)
        else:
            if not sv.get() and prefill:
                sv.set(prefill)

        row = tk.Frame(frame, bg=SURFACE2, highlightthickness=1,
                       highlightbackground=BORDER)
        row.pack(fill="x", pady=(3, 0))

        e = tk.Entry(row, textvariable=sv, bg=SURFACE2, fg=TEXT,
                     insertbackground=TEXT, font=("SF Mono", 12),
                     bd=0, relief="flat", highlightthickness=0,
                     show="•" if (password and sv.get()) else "")
        e.pack(side="left", fill="x", expand=True, ipady=7, padx=(8, 0))

        if password:
            e.bind("<FocusIn>", lambda ev: e.config(show="•"), add="+")

        e.bind("<FocusIn>",  lambda ev: row.config(highlightbackground=ACCENT))
        e.bind("<FocusOut>", lambda ev: row.config(highlightbackground=BORDER))

        clear_lbl = tk.Label(row, text="×", bg=SURFACE2, fg=SUBTEXT,
                             font=("SF Pro Text", 15, "bold"),
                             cursor="hand2", padx=6)
        clear_lbl.pack(side="right")

        def do_clear(ev=None):
            sv.set("")
            if password:
                e.config(show="")
            e.focus_set()

        clear_lbl.bind("<Button-1>", do_clear)
        clear_lbl.bind("<Enter>", lambda ev: clear_lbl.config(fg=RED))
        clear_lbl.bind("<Leave>", lambda ev: clear_lbl.config(fg=SUBTEXT))

        paste_lbl = tk.Label(row, text="Вставить", bg=SURFACE2, fg=ACCENT,
                             font=("SF Pro Text", 10, "bold"),
                             cursor="hand2", padx=10)
        paste_lbl.pack(side="right", padx=(0, 2))

        def do_paste(ev=None):
            try:
                text = self.clipboard_get()
            except tk.TclError:
                return
            e.focus_set()
            if password:
                e.config(show="•")
            try:
                if e.selection_present():
                    e.delete("sel.first", "sel.last")
            except Exception:
                pass
            pos = e.index("insert")
            current = sv.get()
            sv.set(current[:pos] + text + current[pos:])
            e.icursor(pos + len(text))

        paste_lbl.bind("<Button-1>", do_paste)
        paste_lbl.bind("<Enter>", lambda ev: paste_lbl.config(fg=ACCENT_HOV))
        paste_lbl.bind("<Leave>", lambda ev: paste_lbl.config(fg=ACCENT))

        return sv, e

    # ── лог ───────────────────────────────────────────────────────────────────

    def log(self, msg):
        def _do():
            self._log.config(state="normal")
            at_bottom = self._log.yview()[1] >= 0.95
            self._log.insert("end", msg + "\n")
            if at_bottom:
                self._log.see("end")
            self._log.config(state="disabled")
        self.after(0, _do)

    # ── Аккаунты ──────────────────────────────────────────────────────────────

    def _refresh_accounts(self):
        accounts = get_accounts(self._settings)
        self._acc_listbox.delete(0, "end")
        self._acc_keys = []   # параллельный список ключей
        for key, acc in accounts.items():
            display = acc.get("display_name") or key
            self._acc_listbox.insert("end", f"  {display}")
            self._acc_keys.append(key)
        # Восстанавливаем выделение текущего
        if self._current_account_key and self._current_account_key in self._acc_keys:
            idx = self._acc_keys.index(self._current_account_key)
            self._acc_listbox.selection_set(idx)
            self._acc_listbox.activate(idx)

    def _on_account_select(self, event=None):
        sel = self._acc_listbox.curselection()
        if not sel:
            return
        key = self._acc_keys[sel[0]]
        if key == self._current_account_key:
            return
        self._select_account(key, auto=False)

    def _select_account(self, key: str, auto: bool = False):
        accounts = get_accounts(self._settings)
        acc = accounts.get(key)
        if not acc:
            return
        self._current_account_key = key
        # Обновляем выделение в списке
        if key in self._acc_keys:
            idx = self._acc_keys.index(key)
            self._acc_listbox.selection_clear(0, "end")
            self._acc_listbox.selection_set(idx)
        self._set_auth_checking()
        api_id   = acc.get("api_id", "")
        api_hash = acc.get("api_hash", "")
        sess     = session_path(acc.get("session_key", key))
        def run():
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
            try:
                name = loop.run_until_complete(check_auth(sess, int(api_id), api_hash))
                # Обновляем display_name если изменился
                self._settings = save_account(self._settings, key, api_id, api_hash, name)
                self.after(0, lambda: (self._set_auth_ok(name), self._refresh_accounts()))
            except Exception as e:
                err = str(e)
                self.after(0, lambda: self._set_auth_error(err))
            finally:
                loop.close()
        threading.Thread(target=run, daemon=True).start()

    def _delete_current_account(self):
        key = self._current_account_key
        if not key:
            messagebox.showinfo("Удаление", "Сначала выберите аккаунт из списка.")
            return
        accounts = get_accounts(self._settings)
        name = accounts.get(key, {}).get("display_name", key)
        if not messagebox.askyesno("Удалить аккаунт",
                                   f"Удалить аккаунт «{name}»?\n"
                                   "Файл сессии также будет удалён."):
            return
        self._settings = delete_account(self._settings, key)
        # Перечитываем с диска — гарантируем актуальность
        self._settings = load_settings()
        self._current_account_key = None
        self._refresh_accounts()
        self._set_auth_no_account()

    # ── Конфигурации групп ────────────────────────────────────────────────────

    def _refresh_group_configs(self):
        configs = get_group_configs(self._settings)
        self._gc_cb["values"] = list(configs.keys())

    def _load_group_config(self, event=None):
        name = self._gc_var.get()
        cfg = get_group_configs(self._settings).get(name, {})
        self._sv_group.set(cfg.get("group", ""))
        fields  = cfg.get("fields",  {})
        filters = cfg.get("filters", {})
        for k, v in self._fvars.items():
            v.set(fields.get(k, k in ("name", "username", "phone")))
        for k, v in self._filters.items():
            v.set(filters.get(k, False))

    def _save_group_config(self):
        group = self._sv_group.get().strip()
        if not group:
            messagebox.showwarning("Нет группы", "Введите название или @username группы.")
            return
        name = self._gc_var.get().strip()
        if not name:
            win = tk.Toplevel(self)
            win.title("Имя конфигурации")
            win.configure(bg=BG)
            win.geometry("360x160")
            win.grab_set()
            tk.Label(win, text="Введите имя конфигурации:", bg=BG, fg=TEXT,
                     font=("SF Pro Text", 12)).pack(pady=(20, 6), padx=20, anchor="w")
            name_var = tk.StringVar(value=group)
            e = tk.Entry(win, textvariable=name_var, bg=SURFACE2, fg=TEXT,
                         font=("SF Mono", 12), bd=0, insertbackground=TEXT,
                         highlightthickness=1, highlightbackground=BORDER)
            e.pack(fill="x", padx=20, ipady=7)
            e.focus_set()
            e.select_range(0, "end")
            def do_save():
                n = name_var.get().strip()
                if not n:
                    return
                win.destroy()
                self._do_save_group_config(n, group)
            e.bind("<Return>", lambda ev: do_save())
            lbl_btn(win, "Сохранить", ACCENT, ACCENT_HOV, ACCENT_DIS,
                    do_save, fs=11).pack(fill="x", padx=20, pady=(10, 0))
        else:
            self._do_save_group_config(name, group)

    def _do_save_group_config(self, name, group):
        fields  = {k: v.get() for k, v in self._fvars.items()}
        filters = {k: v.get() for k, v in self._filters.items()}
        self._settings = save_group_config(self._settings, name, group, fields, filters)
        self._refresh_group_configs()
        self._gc_var.set(name)

    def _delete_group_config(self):
        name = self._gc_var.get()
        if not name:
            messagebox.showinfo("Удаление", "Сначала выберите конфигурацию из списка.")
            return
        if messagebox.askyesno("Удалить", f"Удалить конфигурацию «{name}»?"):
            self._settings = delete_group_config(self._settings, name)
            self._refresh_group_configs()
            self._gc_var.set("")

    # ── авторизация ───────────────────────────────────────────────────────────

    def _check_auth(self):
        if not self._current_account_key:
            self._set_auth_no_account()
            return
        self._select_account(self._current_account_key, auto=True)

    def _check_auth_manual(self):
        if not self._current_account_key:
            messagebox.showinfo("Нет аккаунта", "Сначала выберите или добавьте аккаунт.")
            return
        self._select_account(self._current_account_key, auto=False)

    def _set_auth_no_account(self):
        self._account_var.set("● Выберите аккаунт или нажмите «+ Добавить аккаунт»")
        self._acc_lbl.config(fg=SUBTEXT)
        self._logout_btn.pack_forget()

    def _set_auth_no_session(self):
        self._account_var.set("● Нет активной сессии — нажмите «+ Добавить аккаунт»")
        self._acc_lbl.config(fg=YELLOW)
        self._logout_btn.pack_forget()

    def _set_auth_checking(self):
        self._account_var.set("● Проверяю…")
        self._acc_lbl.config(fg=SUBTEXT)
        self._logout_btn.pack_forget()

    def _set_auth_ok(self, name):
        self._account_var.set(f"● Авторизован: {name}")
        self._acc_lbl.config(fg=SUCCESS)
        self._logout_btn.pack(side="left", padx=(10, 0))

    def _set_auth_error(self, err):
        el = err.lower()
        if "not_authorized" in el or "eof" in el:
            msg = "● Сессия недействительна — войдите снова через «+ Добавить аккаунт»"
            self._acc_lbl.config(fg=YELLOW)
        elif "api_id" in el or "api_hash" in el or "401" in err or "apiidinvalid" in el:
            msg = "● Неверный API ID или API Hash"
            self._acc_lbl.config(fg=RED)
        elif "flood" in el:
            msg = "● Слишком много попыток — подождите немного"
            self._acc_lbl.config(fg=RED)
        else:
            msg = f"● Ошибка: {err[:80]}"
            self._acc_lbl.config(fg=RED)
        self._account_var.set(msg)
        self._logout_btn.pack_forget()

    def _logout(self):
        key = self._current_account_key
        if not key:
            return
        accounts = get_accounts(self._settings)
        acc = accounts.get(key, {})
        sess_file = session_path(acc.get("session_key", key)) + ".session"
        if os.path.exists(sess_file):
            os.remove(sess_file)
        self._set_auth_no_session()

    # ── диалог входа ──────────────────────────────────────────────────────────

    def _simple_entry(self, parent, label, password=False):
        """Поле с кнопкой «Вставить» для диалоговых окон."""
        tk.Label(parent, text=label, bg=BG, fg=SUBTEXT,
                 font=("SF Pro Text", 10)).pack(anchor="w", pady=(8, 0))
        sv = tk.StringVar()
        row = tk.Frame(parent, bg=SURFACE2, highlightthickness=1,
                       highlightbackground=BORDER)
        row.pack(fill="x", pady=(3, 0))
        e = tk.Entry(row, textvariable=sv, bg=SURFACE2, fg=TEXT,
                     insertbackground=TEXT, font=("SF Mono", 12),
                     bd=0, relief="flat", highlightthickness=0,
                     show="•" if password else "")
        e.pack(side="left", fill="x", expand=True, ipady=8, padx=(10, 0))
        e.bind("<FocusIn>",  lambda ev: row.config(highlightbackground=ACCENT))
        e.bind("<FocusOut>", lambda ev: row.config(highlightbackground=BORDER))
        paste_lbl = tk.Label(row, text="Вставить", bg=SURFACE2, fg=ACCENT,
                             font=("SF Pro Text", 10, "bold"), cursor="hand2", padx=10)
        paste_lbl.pack(side="right", padx=(0, 2))
        def do_paste(ev=None):
            try:
                text = parent.winfo_toplevel().clipboard_get()
            except tk.TclError:
                return
            e.focus_set()
            if password:
                e.config(show="•")
            try:
                e.delete("sel.first", "sel.last")
            except Exception:
                pass
            pos = e.index("insert")
            cur = sv.get()
            sv.set(cur[:pos] + text + cur[pos:])
            e.icursor(pos + len(text))
        paste_lbl.bind("<Button-1>", do_paste)
        paste_lbl.bind("<Enter>", lambda ev: paste_lbl.config(fg=ACCENT_HOV))
        paste_lbl.bind("<Leave>", lambda ev: paste_lbl.config(fg=ACCENT))
        return sv, e

    def _open_login_dialog(self):
        import queue as _queue

        creds_win = tk.Toplevel(self)
        creds_win.title("Добавить аккаунт")
        creds_win.configure(bg=BG)
        creds_win.resizable(False, False)
        creds_win.update_idletasks()
        creds_win.grab_set()
        creds_win.focus_force()

        tk.Label(creds_win, text="Добавить аккаунт Telegram", bg=BG, fg=TEXT,
                 font=("SF Pro Display", 16, "bold")).pack(pady=(20, 4), padx=20, anchor="w")
        tk.Label(creds_win, text="Введите данные API для нового аккаунта",
                 bg=BG, fg=SUBTEXT, font=("SF Pro Text", 10)).pack(padx=20, anchor="w")

        creds_inner = tk.Frame(creds_win, bg=BG)
        creds_inner.pack(fill="x", padx=20, pady=(4, 0))

        sv_id,   e_id   = self._simple_entry(creds_inner, "API ID")
        sv_hash, e_hash = self._simple_entry(creds_inner, "API Hash", password=True)
        e_id.focus_set()

        hint_row = tk.Frame(creds_inner, bg=BG)
        hint_row.pack(anchor="w", pady=(6, 0))
        tk.Label(hint_row, text="Получить: ", bg=BG, fg=SUBTEXT,
                 font=("SF Pro Text", 9)).pack(side="left")
        lnk = tk.Label(hint_row, text="my.telegram.org → API development tools",
                       bg=BG, fg=ACCENT, font=("SF Pro Text", 9, "bold"), cursor="hand2")
        lnk.pack(side="left")
        lnk.bind("<Button-1>", lambda e: __import__("subprocess").call(
            ["open", "https://my.telegram.org/apps"]))

        creds_err = tk.Label(creds_inner, text="", bg=BG, fg=RED,
                             font=("SF Pro Text", 10), wraplength=360)
        creds_err.pack(anchor="w", pady=(6, 0))

        creds_btn_row = tk.Frame(creds_inner, bg=BG)
        creds_btn_row.pack(fill="x", pady=(10, 20))

        def _on_creds_next():
            api_id_str   = sv_id.get().strip()
            api_hash_str = sv_hash.get().strip()
            if not api_id_str or not api_hash_str:
                creds_err.config(text="Заполните оба поля.")
                return
            try:
                api_id_int = int(api_id_str)
            except ValueError:
                creds_err.config(text="API ID должен быть числом.")
                return
            # Сначала открываем новое окно, потом закрываем текущее —
            # иначе grab теряется на macOS и поля в новом окне не принимают ввод
            self._open_auth_flow(api_id_int, api_hash_str)
            creds_win.destroy()

        e_id.bind("<Return>",   lambda ev: e_hash.focus_set())
        e_hash.bind("<Return>", lambda ev: _on_creds_next())
        lbl_btn(creds_btn_row, "Далее →", ACCENT, ACCENT_HOV, ACCENT_DIS,
                _on_creds_next, fs=12, padx=20).pack(side="right")

    def _open_auth_flow(self, api_id_int: int, api_hash: str):
        import queue as _queue

        # Временный ключ сессии — будет переименован после получения имени
        import time
        tmp_key  = f"tmp_{int(time.time())}"
        sess     = session_path(tmp_key)

        win = tk.Toplevel(self)
        win.title("Вход в Telegram")
        win.configure(bg=BG)
        win.resizable(False, False)
        # grab_set после update_idletasks — иначе на macOS поля не получают ввод
        win.update_idletasks()
        win.grab_set()
        win.focus_force()

        tk.Label(win, text="Вход в Telegram", bg=BG, fg=TEXT,
                 font=("SF Pro Display", 16, "bold")).pack(pady=(20, 4), padx=20, anchor="w")
        self._login_subtitle = tk.Label(win,
                 text="Введите номер телефона в международном формате",
                 bg=BG, fg=SUBTEXT, font=("SF Pro Text", 10))
        self._login_subtitle.pack(padx=20, anchor="w")

        inner = tk.Frame(win, bg=BG)
        inner.pack(fill="x", padx=20, pady=(16, 0))

        # ── Шаг 1: телефон ────────────────────────────────────────────────
        phone_block = tk.Frame(inner, bg=BG)
        phone_block.pack(fill="x")
        tk.Label(phone_block, text="Телефон", bg=BG, fg=SUBTEXT,
                 font=("SF Pro Text", 10)).pack(anchor="w")
        phone_var = tk.StringVar(value="+")
        phone_row = tk.Frame(phone_block, bg=SURFACE2, highlightthickness=1, highlightbackground=BORDER)
        phone_row.pack(fill="x", pady=(3, 0))
        phone_entry = tk.Entry(phone_row, textvariable=phone_var, bg=SURFACE2, fg=TEXT,
                               font=("SF Mono", 13), bd=0, insertbackground=TEXT,
                               highlightthickness=0)
        phone_entry.pack(fill="x", ipady=8, padx=10)
        phone_entry.focus_set()
        phone_entry.icursor("end")

        status_var = tk.StringVar(value="")
        status_lbl = tk.Label(inner, textvariable=status_var, bg=BG, fg=RED,
                              font=("SF Pro Text", 10), wraplength=360, justify="left")
        status_lbl.pack(anchor="w", pady=(6, 0))

        action_frame = tk.Frame(inner, bg=BG)
        action_frame.pack(fill="x", pady=(10, 20))

        # Очередь: ("code", val) | ("resend", None) | ("back", None) | ("2fa", val)
        reply_q = _queue.Queue()
        state = {"phase": "phone", "resend_count": 0}

        def set_status(msg, color=RED):
            status_var.set(msg)
            status_lbl.config(fg=color)

        def _resize():
            win.update_idletasks()
            win.geometry("")

        def next_btn_cmd():
            if state["phase"] == "phone":
                _submit_phone()
            elif state["phase"] == "code":
                val = state["code_var"].get().strip()
                if not val:
                    set_status("Введите код из Telegram.")
                    return
                _set_loading(True)
                reply_q.put(("code", val))
            elif state["phase"] == "2fa":
                val = state["fa_var"].get()
                if not val:
                    set_status("Введите пароль 2FA.")
                    return
                _set_loading(True)
                reply_q.put(("2fa", val))

        next_btn = lbl_btn(action_frame, "Далее →", ACCENT, ACCENT_HOV, ACCENT_DIS,
                           next_btn_cmd, fs=12, padx=20)
        next_btn.pack(side="right")

        # Кнопки навигации (появляются на нужных шагах)
        back_btn   = lbl_btn(action_frame, "← Изменить номер", SURFACE2, "#45475a",
                             ACCENT_DIS, lambda: reply_q.put(("back", None)), fs=10, padx=12)
        resend_btn = lbl_btn(action_frame, "Отправить ещё раз", SURFACE2, "#45475a",
                             ACCENT_DIS, lambda: reply_q.put(("resend", None)), fs=10, padx=12)

        def _set_loading(on):
            btn_state(next_btn, not on)
            if on:
                next_btn.config(text="Загружаю…")

        def _submit_phone():
            phone = phone_var.get().strip()
            if not phone or phone == "+":
                set_status("Введите номер телефона.")
                return
            _set_loading(True)
            set_status("")
            state["resend_count"] = 0
            threading.Thread(target=_auth_worker, args=(phone,), daemon=True).start()

        def _show_phone_step():
            """Возврат к вводу номера (скрываем всё лишнее)."""
            state["phase"] = "phone"
            for blk in ("code_block", "fa_block"):
                if blk in state:
                    state[blk].pack_forget()
            phone_block.pack(fill="x", before=status_lbl)
            phone_entry.config(state="normal")
            phone_entry.focus_set()
            back_btn.pack_forget()
            resend_btn.pack_forget()
            next_btn.config(text="Далее →")
            self._login_subtitle.config(text="Введите номер телефона в международном формате")
            set_status("", SUBTEXT)
            _set_loading(False)
            _resize()

        def _show_code_step():
            state["phase"] = "code"
            phone_block.pack_forget()
            self._login_subtitle.config(text="Код отправлен в Telegram")

            if "code_block" not in state:
                code_block = tk.Frame(inner, bg=BG)
                tk.Label(code_block, text="Код из Telegram", bg=BG, fg=SUBTEXT,
                         font=("SF Pro Text", 10)).pack(anchor="w")
                code_row = tk.Frame(code_block, bg=SURFACE2, highlightthickness=1,
                                    highlightbackground=BORDER)
                code_row.pack(fill="x", pady=(3, 0))
                cv = tk.StringVar()
                state["code_var"] = cv
                ce = tk.Entry(code_row, textvariable=cv, bg=SURFACE2, fg=TEXT,
                              font=("SF Mono", 18, "bold"), bd=0, insertbackground=TEXT,
                              highlightthickness=0, justify="center")
                ce.pack(fill="x", ipady=10, padx=10)
                ce.bind("<Return>", lambda e: next_btn_cmd())
                state["code_entry"] = ce
                state["code_block"] = code_block
            else:
                state["code_var"].set("")

            state["code_block"].pack(fill="x", before=status_lbl)
            state["code_entry"].focus_set()

            # Кнопки навигации для шага кода
            back_btn.pack(side="left", padx=(0, 6))
            resend_btn.pack(side="left")
            next_btn.config(text="Войти →")
            set_status("Введите код и нажмите «Войти →».", SUBTEXT)
            _set_loading(False)
            _resize()

        def _show_2fa_step():
            state["phase"] = "2fa"
            if "code_block" in state:
                state["code_block"].pack_forget()
            back_btn.pack_forget()
            resend_btn.pack_forget()
            self._login_subtitle.config(text="Требуется пароль двухфакторной аутентификации")

            if "fa_block" not in state:
                fa_block = tk.Frame(inner, bg=BG)
                tk.Label(fa_block, text="Пароль 2FA", bg=BG, fg=SUBTEXT,
                         font=("SF Pro Text", 10)).pack(anchor="w")
                fa_row = tk.Frame(fa_block, bg=SURFACE2, highlightthickness=1,
                                  highlightbackground=BORDER)
                fa_row.pack(fill="x", pady=(3, 0))
                fv = tk.StringVar()
                state["fa_var"] = fv
                fe = tk.Entry(fa_row, textvariable=fv, bg=SURFACE2, fg=TEXT,
                              font=("SF Mono", 13), bd=0, insertbackground=TEXT,
                              highlightthickness=0, show="•")
                fe.pack(fill="x", ipady=10, padx=10)
                fe.bind("<Return>", lambda e: next_btn_cmd())
                state["fa_entry"] = fe
                state["fa_block"] = fa_block
            else:
                state["fa_var"].set("")

            state["fa_block"].pack(fill="x", before=status_lbl)
            state["fa_entry"].focus_set()
            next_btn.config(text="Подтвердить →")
            set_status("Введите пароль 2FA и нажмите «Подтвердить →».", SUBTEXT)
            _set_loading(False)
            _resize()

        def _finish(name, final_sess):
            win.destroy()
            # Сохраняем аккаунт: ключ = имя пользователя или временный
            import re
            key = re.sub(r"[^\w\-]", "_", name)[:40] or tmp_key
            # Если сессия под tmp_key — переименовываем файл
            old_f = final_sess + ".session"
            new_f = session_path(key) + ".session"
            if old_f != new_f and os.path.exists(old_f):
                try:
                    os.rename(old_f, new_f)
                except Exception:
                    key = tmp_key  # оставляем tmp ключ если не удалось
            self._settings = save_account(
                self._settings, key, str(api_id_int), api_hash, name)
            self._current_account_key = key
            self._refresh_accounts()
            self._set_auth_ok(name)

        def _tg_error(e) -> str:
            """Переводим типичные ошибки Telethon на русский."""
            name = type(e).__name__
            msg  = str(e)
            if "PhoneCodeInvalid"    in name: return "Неверный код. Попробуйте ещё раз."
            if "PhoneCodeExpired"    in name: return "Код устарел. Нажмите «Отправить ещё раз»."
            if "PhoneNumberInvalid"  in name: return "Неверный номер телефона."
            if "PhoneNumberBanned"   in name: return "Этот номер заблокирован в Telegram."
            if "PasswordHashInvalid" in name: return "Неверный пароль 2FA."
            if "FloodWait"           in name:
                import re
                sec = re.search(r"(\d+)", msg)
                return f"Слишком много попыток. Подождите {sec.group(1)} сек." if sec else "Слишком много попыток. Подождите немного."
            if "ApiId"               in name: return "Неверный API ID или API Hash."
            if "ResendCodeRequest"   in name: return "Исчерпаны все способы отправки кода. Нажмите «← Изменить номер» и попробуйте снова."
            if "network"             in msg.lower() or "connect" in msg.lower():
                                               return "Нет соединения с Telegram. Проверьте интернет."
            return f"Ошибка: {msg}"

        # ── Единый фоновый поток ──────────────────────────────────────────
        def _auth_worker(phone):
            from telethon import TelegramClient
            from telethon.errors import (SessionPasswordNeededError,
                                          PhoneCodeInvalidError,
                                          PhoneCodeExpiredError,
                                          FloodWaitError)
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)

            async def _run():
                client = TelegramClient(sess, api_id_int, api_hash)
                await client.connect()
                try:
                    current_phone = phone

                    # ── Шаг 1: получаем код ──────────────────────────────
                    r = await client.send_code_request(current_phone)
                    ph_hash = r.phone_code_hash
                    self.after(0, _show_code_step)

                    # ── Шаг 2: ждём код / resend / back ──────────────────
                    while True:
                        kind, value = await loop.run_in_executor(None, reply_q.get)

                        if kind == "back":
                            self.after(0, _show_phone_step)
                            return

                        if kind == "resend":
                            state["resend_count"] += 1
                            if state["resend_count"] >= 2:
                                self.after(0, lambda: (
                                    _show_phone_step(),
                                    set_status("Код не приходит? Проверьте правильность номера.", YELLOW),
                                ))
                                return
                            try:
                                r2 = await client.send_code_request(current_phone)
                                ph_hash = r2.phone_code_hash
                                self.after(0, lambda: (
                                    set_status("Новый код отправлен.", SUBTEXT),
                                    state["code_var"].set(""),
                                    state["code_entry"].focus_set(),
                                    _set_loading(False),
                                ))
                            except Exception as re_err:
                                re_msg = _tg_error(re_err)
                                self.after(0, lambda m=re_msg: (
                                    set_status(m, RED),
                                    _set_loading(False),
                                ))
                            continue

                        if kind != "code" or not value:
                            self.after(0, lambda: _set_loading(False))
                            continue

                        try:
                            await client.sign_in(phone=current_phone, code=value,
                                                 phone_code_hash=ph_hash)
                            break  # успех

                        except SessionPasswordNeededError:
                            self.after(0, _show_2fa_step)
                            while True:
                                kind2, pwd = await loop.run_in_executor(None, reply_q.get)
                                if kind2 != "2fa" or not pwd:
                                    self.after(0, lambda: _set_loading(False))
                                    continue
                                try:
                                    await client.sign_in(password=pwd)
                                    break
                                except Exception as e2:
                                    # захватываем строку сразу, не объект
                                    msg2 = _tg_error(e2)
                                    self.after(0, lambda m=msg2: (
                                        set_status(m, RED),
                                        _set_loading(False),
                                    ))
                            break

                        except Exception as ce:
                            # захватываем строку сразу — иначе лямбда замкнёт
                            # уже изменившийся ce из следующей итерации
                            ce_msg = _tg_error(ce)
                            self.after(0, lambda m=ce_msg: (
                                set_status(m, RED),
                                _set_loading(False),
                            ))

                    me = await client.get_me()
                    result_name = ((me.first_name or "") +
                                   (" " + me.last_name if me.last_name else "")).strip()
                    if me.username:
                        result_name += f" (@{me.username})"
                    self.after(0, lambda n=result_name: _finish(n, sess))

                except Exception as e:
                    e_msg = _tg_error(e)
                    self.after(0, lambda m=e_msg: (set_status(m, RED),
                                                   _set_loading(False)))
                finally:
                    await client.disconnect()

            try:
                loop.run_until_complete(_run())
            finally:
                loop.close()

        phone_entry.bind("<Return>", lambda e: _submit_phone())

    # ── путь ──────────────────────────────────────────────────────────────────

    def _browse(self):
        d = filedialog.askdirectory(initialdir=self._save_dir,
                                    title="Выберите папку сохранения")
        if d:
            self._save_dir = d
            self._path_lbl.config(text=d)

    # ── прогресс ──────────────────────────────────────────────────────────────

    def _progress_cb(self, current, total):
        if total:
            pct = int(current / total * 100)
            self.after(0, lambda: self._pb_var.set(pct))
            self.after(0, lambda: self._pb_lbl_var.set(f"{current} / {total}  ({pct}%)"))

    def _stop_export(self):
        self._stop_event.set()
        self.log("Остановка…")

    # ── запуск ────────────────────────────────────────────────────────────────

    def _get_current_account_creds(self):
        """Возвращает (api_id_str, api_hash, sess_path) или None."""
        key = self._current_account_key
        if not key:
            return None
        acc = get_accounts(self._settings).get(key)
        if not acc:
            return None
        return acc.get("api_id", ""), acc.get("api_hash", ""), \
               session_path(acc.get("session_key", key))

    def _start(self):
        creds = self._get_current_account_creds()
        group = self._sv_group.get().strip()
        if not creds:
            messagebox.showwarning("Нет аккаунта",
                "Выберите аккаунт на вкладке «Авторизация» или добавьте новый.")
            return
        api_id, api_hash, sess = creds
        if not group:
            messagebox.showwarning("Нет группы",
                "Укажите группу на вкладке «Данные».")
            return
        fields = [k for k, v in self._fvars.items() if v.get()]
        if not fields:
            messagebox.showwarning("Нет полей",
                "Выберите хотя бы одно поле на вкладке «Данные».")
            return
        if not any(v.get() for v in self._export_formats.values()):
            messagebox.showwarning("Нет формата", "Выберите хотя бы один формат экспорта.")
            return

        self._stop_event.clear()
        self._pb_var.set(0)
        self._pb_lbl_var.set("")
        btn_state(self._run_btn, False)
        self._open_btn.pack_forget()
        self._open_folder_btn.pack_forget()
        self._stop_btn.pack(fill="x", pady=(0, 4))
        self._output_path    = None
        self._exported_files = []
        self._status_var.set("")

        filters = {k: v.get() for k, v in self._filters.items()}
        filters["count_msgs"] = self._fvars.get("msg_count", tk.BooleanVar()).get()

        threading.Thread(
            target=self._run_async,
            args=(api_id, api_hash, sess, group, fields, filters),
            daemon=True,
        ).start()

    def _run_async(self, api_id, api_hash, sess, group, fields, filters):
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        try:
            loop.run_until_complete(
                self._export(api_id, api_hash, sess, group, fields, filters))
        except Exception as exc:
            self.log(f"ОШИБКА: {exc}")
            self.after(0, lambda: (
                self._status_var.set(f"Ошибка: {exc}"),
                messagebox.showerror("Ошибка", str(exc))
            ))
        finally:
            loop.close()
            self.after(0, self._done)

    async def _export(self, api_id, api_hash, sess, group, fields, filters):
        client = TelegramClient(sess, int(api_id), api_hash)
        await client.connect()
        if not await client.is_user_authorized():
            await client.disconnect()
            raise ValueError("Нет авторизации. Добавьте аккаунт на вкладке «Авторизация».")
        try:
            if (not group.startswith("@") and "t.me" not in group
                    and not group.lstrip("-").isdigit()):
                self.log(f"Ищу группу: «{group}»…")
                matches = await find_group(client, group)
                if not matches:
                    raise ValueError(f"Группа «{group}» не найдена.")
                if len(matches) > 1:
                    entity = await self._pick(matches)
                    if entity is None:
                        raise ValueError("Выбор отменён.")
                else:
                    entity = matches[0]
            else:
                entity = await client.get_entity(group)

            self.log(f"Группа: {entity.title}")
            title, members = await fetch_members(
                client, entity, self.log, filters,
                self._stop_event, self._progress_cb)

            if not members:
                raise ValueError("Участники не найдены или нет доступа.")

            self._last_members = members
            self._last_title   = title

            avatar_dir = None
            if self._inc_avatars.get():
                avatar_dir = os.path.join(os.path.expanduser("~"),
                                          f".tg_avatars_{sanitize(title)}")
                self.log("Скачиваю аватарки…")
                user_objs = [m["_user_obj"] for m in members if "_user_obj" in m]
                await download_avatars(client, user_objs, avatar_dir, self.log,
                    progress_cb=lambda c, t: self._progress_cb(c, t))

            try:
                me = await get_me(client)
                self.after(0, lambda: self._set_auth_ok(me))
            except Exception:
                pass
        finally:
            await client.disconnect()

        self.log(f"Итого: {len(members)}. Генерирую файлы…")
        from datetime import datetime
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        base = os.path.join(self._save_dir, sanitize(title) + f"_members_{ts}")
        exported = []

        if self._export_formats["PDF"].get():
            out = base + ".pdf"
            export_pdf(members, title, out, fields,
                       font_size=self._pdf_fsize.get(),
                       page_format=self._pdf_page.get(),
                       orientation=self._pdf_orient.get(),
                       avatar_dir=avatar_dir)
            exported.append(out)
            self.log(f"PDF: {out}")

        if self._export_formats["CSV"].get():
            out = base + ".csv"
            export_csv(members, out, fields)
            exported.append(out)
            self.log(f"CSV: {out}")

        if self._export_formats["Excel"].get():
            out = base + ".xlsx"
            export_excel(members, out, fields)
            exported.append(out)
            self.log(f"Excel: {out}")

        self._exported_files = exported
        if not exported:
            raise ValueError("Не выбран ни один формат экспорта.")

    async def _pick(self, matches):
        fut = asyncio.get_event_loop().create_future()
        self.after(0, lambda: self._pick_dialog(matches, fut))
        return await fut

    def _pick_dialog(self, matches, fut):
        win = tk.Toplevel(self)
        win.title("Выберите группу")
        win.configure(bg=BG)
        win.geometry("420x300")
        win.grab_set()
        tk.Label(win, text="Найдено несколько групп:", bg=BG, fg=TEXT,
                 font=("SF Pro Text", 13)).pack(pady=(16, 8))
        lb = tk.Listbox(win, bg=SURFACE, fg=TEXT, selectbackground=ACCENT,
                        font=("SF Pro Text", 12), bd=0, highlightthickness=0)
        for e in matches:
            lb.insert("end", e.title)
        lb.pack(fill="both", expand=True, padx=16, pady=8)
        lb.select_set(0)
        def ok():
            idx = lb.curselection()
            win.destroy()
            fut.set_result(matches[idx[0]] if idx else None)
        lbl_btn(win, "Выбрать", ACCENT, ACCENT_HOV, ACCENT_DIS, ok).pack(
            fill="x", padx=16, pady=(0, 16))

    def _done(self):
        self._pb_var.set(100)
        self._pb_lbl_var.set("")
        btn_state(self._run_btn, True)
        self._stop_btn.pack_forget()
        files = self._exported_files
        if files:
            kb_total = sum(os.path.getsize(f) for f in files if os.path.exists(f)) // 1024
            self._status_var.set(f"✓  Готово!  {len(files)} файл(а)  {kb_total} КБ")
            self._output_path = files[0]
            self._open_btn.pack(fill="x", pady=(8, 0))
            if len(files) > 1:
                self._open_folder_btn.pack(fill="x", pady=(4, 0))

    def _open_first(self):
        if self._output_path and os.path.exists(self._output_path):
            subprocess.call(["open", self._output_path])

    def _open_folder(self):
        subprocess.call(["open", self._save_dir])

    # ── предпросмотр ──────────────────────────────────────────────────────────

    def _start_preview(self):
        creds = self._get_current_account_creds()
        group = self._sv_group.get().strip()
        if not creds:
            messagebox.showwarning("Нет аккаунта",
                "Выберите аккаунт на вкладке «Авторизация».")
            return
        if not group:
            messagebox.showwarning("Нет группы",
                "Укажите группу на вкладке «Данные».")
            return
        api_id, api_hash, sess = creds

        btn_state(self._preview_btn, False)
        self._preview_btn.config(text="⏳  Загружаю…")

        def run():
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
            try:
                async def _fetch():
                    client = TelegramClient(sess, int(api_id), api_hash)
                    await client.connect()
                    if not await client.is_user_authorized():
                        await client.disconnect()
                        raise ValueError("Нет авторизации. Добавьте аккаунт на вкладке «Авторизация».")
                    try:
                        if (not group.startswith("@") and "t.me" not in group
                                and not group.lstrip("-").isdigit()):
                            matches = await find_group(client, group)
                            if not matches:
                                raise ValueError(f"Группа «{group}» не найдена.")
                            entity = matches[0]
                        else:
                            entity = await client.get_entity(group)
                        return await fetch_preview(client, entity, limit=20)
                    finally:
                        await client.disconnect()
                title, members = loop.run_until_complete(_fetch())
                self.after(0, lambda: self._open_preview_window(title, members, preview=True))
            except Exception as exc:
                self.after(0, lambda: messagebox.showerror("Ошибка предпросмотра", str(exc)))
            finally:
                loop.close()
                self.after(0, self._reset_preview_btn)

        threading.Thread(target=run, daemon=True).start()

    def _reset_preview_btn(self):
        self._preview_btn.config(text="👁  Предпросмотр (первые 20)")
        btn_state(self._preview_btn, True)

    def _show_preview(self):
        if not self._last_members:
            return
        self._open_preview_window(self._last_title, self._last_members, preview=False)

    def _open_preview_window(self, title, members, preview=False):
        fields = [k for k, v in self._fvars.items() if v.get()]

        win = tk.Toplevel(self)
        suffix = "  (первые 20)" if preview else ""
        win.title(f"Предпросмотр — {title}{suffix}")
        win.configure(bg=BG)
        win.geometry("960x600")

        hdr = tk.Frame(win, bg=BG)
        hdr.pack(fill="x", padx=12, pady=(10, 4))
        tk.Label(hdr, text=f"{title}{suffix}",
                 bg=BG, fg=TEXT, font=("SF Pro Text", 13, "bold")).pack(side="left")
        tk.Label(hdr, text=f"  {len(members)} записей",
                 bg=BG, fg=SUBTEXT, font=("SF Pro Text", 11)).pack(side="left")

        sf = tk.Frame(win, bg=BG)
        sf.pack(fill="x", padx=12, pady=(0, 6))
        tk.Label(sf, text="Поиск:", bg=BG, fg=SUBTEXT,
                 font=("SF Pro Text", 11)).pack(side="left")
        search_var = tk.StringVar()
        tk.Entry(sf, textvariable=search_var, bg=SURFACE2, fg=TEXT,
                 font=("SF Mono", 12), bd=0, insertbackground=TEXT,
                 highlightthickness=1, highlightbackground=BORDER,
                 highlightcolor=ACCENT).pack(side="left", fill="x",
                 expand=True, padx=(8, 0), ipady=5)

        cols = ["#"] + [FIELD_LABELS.get(f, f) for f in fields]
        tree = ttk.Treeview(win, columns=cols, show="headings", height=25)

        tree_style = ttk.Style(win)
        tree_style.configure("Treeview", background=SURFACE, foreground=TEXT,
                        fieldbackground=SURFACE, rowheight=24,
                        font=("SF Pro Text", 11))
        tree_style.configure("Treeview.Heading", background=SURFACE2,
                        foreground=TEXT, font=("SF Pro Text", 11, "bold"))
        tree_style.map("Treeview", background=[("selected", ACCENT)])

        for col in cols:
            tree.heading(col, text=col, anchor="w")
            tree.column(col, width=55 if col == "#" else 130, anchor="w")

        def _cell(m, f):
            if f == "name":
                return ((m.get("first_name", "")) + " " + (m.get("last_name", ""))).strip() or "—"
            if f == "username":
                return ("@" + m["username"]) if m.get("username") else "—"
            return str(m.get(f) or "—")

        def populate(filter_text=""):
            for row in tree.get_children():
                tree.delete(row)
            ft = filter_text.lower()
            for i, m in enumerate(members, 1):
                vals = [str(i)] + [_cell(m, f) for f in fields]
                if not ft or any(ft in v.lower() for v in vals):
                    tree.insert("", "end", values=vals)

        populate()
        search_var.trace_add("write", lambda *a: populate(search_var.get()))

        vsb = ttk.Scrollbar(win, orient="vertical", command=tree.yview)
        tree.configure(yscrollcommand=vsb.set)
        vsb.pack(side="right", fill="y", padx=(0, 8))
        tree.pack(fill="both", expand=True, padx=12, pady=(0, 8))


if __name__ == "__main__":
    app = App()
    app.mainloop()
