#!/usr/bin/env python3
"""
app.py - PDF Rename: programi me dritare (dizajn modern, CustomTkinter).

Zgjidh dosjen me fatura -> "Fillo". Per cdo fature krijohet nje KOPJE me emrin
e numrit (p.sh. "NR. 1-2/0274807" -> "0274807.pdf"). Origjinalet nuk preken kurre.
Faturat qe s'lexohen me siguri kopjohen me emrin e vjeter + "_Per_Kontroll".

    python app.py            (ose PdfRename.exe pas build_exe.bat)
"""
from __future__ import annotations

import json
import os
import queue
import subprocess
import sys
import threading
import traceback
from pathlib import Path

# PdfRename.exe (pa konsole): stdout/stderr jane None -> printimet e librarive do rrezoheshin.
if sys.stdout is None:
    sys.stdout = open(os.devnull, "w")
if sys.stderr is None:
    sys.stderr = open(os.devnull, "w")

import tkinter as tk  # noqa: E402
from tkinter import filedialog, messagebox, ttk  # noqa: E402

import customtkinter as ctk  # noqa: E402

try:  # Terheqja e dosjeve mbi dritare (drag & drop). Pa te, programi punon njesoj.
    from tkinterdnd2 import DND_FILES, TkinterDnD  # noqa: E402
    _DND_BASES = (TkinterDnD.DnDWrapper,)
except Exception:  # noqa: BLE001
    TkinterDnD = DND_FILES = None
    _DND_BASES = ()

APP_NAME = "PDF Rename"
APP_VERSION = "1.0"
AUTHOR = "Shpat Abazi"
SETTINGS = Path.home() / ".pdf_rename_app.json"

# Ngjyrat (e celet, e erret)
ACCENT = ("#2563eb", "#3b82f6")
ACCENT_HOVER = ("#1d4ed8", "#2563eb")
GREEN = ("#15803d", "#4ade80")
AMBER = ("#b45309", "#fbbf24")
MUTED = ("#64748b", "#94a3b8")
CARD = ("#ffffff", "#1e293b")
BG = ("#f1f5f9", "#0f172a")
TABLE = {  # ttk.Treeview s'ka tema -> ngjyrat sipas modit
    "Light": dict(bg="#ffffff", fg="#0f172a", head_bg="#e2e8f0", head_fg="#334155",
                  sel="#bfdbfe", review="#fef3c7", ok="#ffffff"),
    "Dark": dict(bg="#1e293b", fg="#e2e8f0", head_bg="#334155", head_fg="#e2e8f0",
                 sel="#1d4ed8", review="#422006", ok="#1e293b"),
}


def load_settings() -> dict:
    try:
        return json.loads(SETTINGS.read_text(encoding="utf-8"))
    except Exception:
        return {}


def save_settings(d: dict):
    try:
        SETTINGS.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
    except Exception:
        pass


def open_path(path: Path):
    if sys.platform.startswith("win"):
        os.startfile(path)  # noqa: S606
    elif sys.platform == "darwin":
        subprocess.Popen(["open", str(path)])
    else:
        subprocess.Popen(["xdg-open", str(path)])


class StatCard(ctk.CTkFrame):
    def __init__(self, master, title, color=None):
        super().__init__(master, fg_color=CARD, corner_radius=14)
        top = ctk.CTkFrame(self, fg_color="transparent")
        top.pack(fill="x", padx=18, pady=(14, 0))
        self.value = ctk.CTkLabel(top, text="-", font=ctk.CTkFont(size=28, weight="bold"),
                                  text_color=color or ("#0f172a", "#f8fafc"))
        self.value.pack(side="left")
        # Rresht i vogel djathtas (p.sh. estimatori i kohes se mbetur)
        self.note = ctk.CTkLabel(top, text="", text_color=MUTED, font=ctk.CTkFont(size=12))
        self.note.pack(side="right", anchor="s", pady=(0, 6))
        ctk.CTkLabel(self, text=title, text_color=MUTED,
                     font=ctk.CTkFont(size=13)).pack(anchor="w", padx=18, pady=(0, 14))

    def set(self, v, note=None):
        self.value.configure(text=str(v))
        if note is not None:
            self.note.configure(text=note)


def fmt_time(sec: float) -> str:
    """12 s / 1:05 min / 1:02:30 h"""
    sec = max(0, int(round(sec)))
    if sec < 60:
        return f"{sec} s"
    m, s = divmod(sec, 60)
    if m < 60:
        return f"{m}:{s:02d} min"
    h, m = divmod(m, 60)
    return f"{h}:{m:02d}:{s:02d} h"


class App(ctk.CTk, *_DND_BASES):
    def __init__(self):
        self.settings = load_settings()
        ctk.set_appearance_mode(self.settings.get("theme", "Light"))
        ctk.set_default_color_theme("blue")
        super().__init__(fg_color=BG)
        self.title(f"{APP_NAME} - Faturat")
        self.geometry("1100x760")
        self.minsize(900, 600)
        self.q: queue.Queue = queue.Queue()
        self.stop_ev = threading.Event()
        self.worker: threading.Thread | None = None
        self.rows: list = []          # te gjitha rreshtat (per filtrin)
        self.iid_row: dict = {}       # rreshti i tabeles -> Row
        self.summary = None
        self.last_speed = None
        self._build()
        self._style_table()
        self._setup_dnd()
        self.after(100, self._poll)
        self.protocol("WM_DELETE_WINDOW", self._on_close)

    # ================================================================ UI
    def _build(self):
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(4, weight=1)
        f_title = ctk.CTkFont(size=24, weight="bold")
        f_h = ctk.CTkFont(size=15, weight="bold")

        # --- koka
        head = ctk.CTkFrame(self, fg_color="transparent")
        head.grid(row=0, column=0, sticky="ew", padx=24, pady=(20, 8))
        head.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(head, text="PDF Rename", font=f_title).grid(row=0, column=0, sticky="w")
        ctk.CTkLabel(head, text="Lexon numrin e faturës dhe krijon kopje me emrin Number.pdf  (p.sh. NR. 1-2/0274807 -> 0274807.pdf)",
                     text_color=MUTED).grid(row=1, column=0, sticky="w")
        self.theme_sw = ctk.CTkSwitch(head, text="Tema e errët", command=self._toggle_theme)
        if ctk.get_appearance_mode() == "Dark":
            self.theme_sw.select()
        self.theme_sw.grid(row=0, column=1, rowspan=2, sticky="e")

        # --- karta e dosjeve
        card = ctk.CTkFrame(self, fg_color=CARD, corner_radius=14)
        card.grid(row=1, column=0, sticky="ew", padx=24, pady=8)
        card.grid_columnconfigure(1, weight=1)
        ctk.CTkLabel(card, text="Dosjet", font=f_h).grid(row=0, column=0, sticky="w",
                                                         padx=18, pady=(14, 6))
        self.in_var = tk.StringVar(value=self.settings.get("input", ""))
        self.out_var = tk.StringVar(value=self.settings.get("output", ""))
        self.dnd_hint = ctk.CTkLabel(card, text="", text_color=MUTED)
        self.dnd_hint.grid(row=0, column=1, columnspan=2, sticky="e", padx=18, pady=(14, 6))
        self.entries = {}
        for r, (key, lbl, var, cmd) in enumerate([("in", "Faturat", self.in_var, self._pick_in),
                                                  ("out", "Kopjet", self.out_var, self._pick_out)], start=1):
            ctk.CTkLabel(card, text=lbl, width=70, anchor="w").grid(row=r, column=0, padx=(18, 6), pady=5)
            e = ctk.CTkEntry(card, textvariable=var, height=36, corner_radius=10,
                             placeholder_text="Zgjidh dosjen...")
            e.grid(row=r, column=1, sticky="ew", pady=5)
            self.entries[key] = e
            ctk.CTkButton(card, text="Zgjidh...", width=110, height=36, corner_radius=10,
                          fg_color=("#e2e8f0", "#334155"), hover_color=("#cbd5e1", "#475569"),
                          text_color=("#0f172a", "#f8fafc"), command=cmd).grid(row=r, column=2,
                                                                               padx=18, pady=5)
        self.rec_var = tk.BooleanVar(value=self.settings.get("recursive", False))
        bottom = ctk.CTkFrame(card, fg_color="transparent")
        bottom.grid(row=3, column=0, columnspan=3, sticky="ew", padx=18, pady=(6, 14))
        ctk.CTkCheckBox(bottom, text="Përfshi edhe nëndosjet", variable=self.rec_var,
                        corner_radius=6).pack(side="left")
        ctk.CTkLabel(bottom, text="Origjinalet nuk preken: krijohen vetëm kopje.",
                     text_color=MUTED).pack(side="left", padx=18)
        self.stop_btn = ctk.CTkButton(bottom, text="Ndalo", width=110, height=42, corner_radius=10,
                                      fg_color="transparent", border_width=2,
                                      border_color=("#cbd5e1", "#475569"),
                                      text_color=("#0f172a", "#f8fafc"), hover_color=("#f1f5f9", "#334155"),
                                      state="disabled", command=self._stop)
        self.stop_btn.pack(side="right")
        self.start_btn = ctk.CTkButton(bottom, text="Fillo", width=160, height=42, corner_radius=10,
                                       font=ctk.CTkFont(size=15, weight="bold"),
                                       fg_color=ACCENT, hover_color=ACCENT_HOVER, command=self._start)
        self.start_btn.pack(side="right", padx=10)

        # --- statistikat
        stats = ctk.CTkFrame(self, fg_color="transparent")
        stats.grid(row=2, column=0, sticky="ew", padx=24, pady=8)
        for i in range(4):
            stats.grid_columnconfigure(i, weight=1, uniform="s")
        self.st_total = StatCard(stats, "Fatura")
        self.st_ok = StatCard(stats, "OK", GREEN)
        self.st_rev = StatCard(stats, "Për kontroll", AMBER)
        self.st_speed = StatCard(stats, "Sekonda / faturë")
        for i, c in enumerate((self.st_total, self.st_ok, self.st_rev, self.st_speed)):
            c.grid(row=0, column=i, sticky="ew", padx=(0 if i == 0 else 6, 0 if i == 3 else 6))

        # --- progresi
        prog = ctk.CTkFrame(self, fg_color="transparent")
        prog.grid(row=3, column=0, sticky="ew", padx=24, pady=(8, 4))
        prog.grid_columnconfigure(0, weight=1)
        self.prog = ctk.CTkProgressBar(prog, height=10, corner_radius=5, progress_color=ACCENT)
        self.prog.set(0)
        self.prog.grid(row=0, column=0, sticky="ew")
        self.status = ctk.CTkLabel(prog, text="Zgjidh dosjen me fatura dhe shtyp \"Fillo\".",
                                   text_color=MUTED, anchor="w")
        self.status.grid(row=1, column=0, sticky="ew", pady=(4, 0))

        # --- tabela
        tcard = ctk.CTkFrame(self, fg_color=CARD, corner_radius=14)
        tcard.grid(row=4, column=0, sticky="nsew", padx=24, pady=8)
        tcard.grid_columnconfigure(0, weight=1)
        tcard.grid_rowconfigure(1, weight=1)
        th = ctk.CTkFrame(tcard, fg_color="transparent")
        th.grid(row=0, column=0, columnspan=2, sticky="ew", padx=18, pady=(14, 8))
        ctk.CTkLabel(th, text="Rezultatet", font=f_h).pack(side="left")
        ctk.CTkLabel(th, text="Kliko dy herë: hap PDF-në", text_color=MUTED).pack(side="left", padx=12)
        self.filter = ctk.CTkSegmentedButton(th, values=["Të gjitha", "OK", "Për kontroll"],
                                             fg_color=("#e2e8f0", "#334155"),
                                             selected_color=("#bfdbfe", "#1d4ed8"),
                                             selected_hover_color=("#93c5fd", "#1e40af"),
                                             unselected_color=("#e2e8f0", "#334155"),
                                             unselected_hover_color=("#cbd5e1", "#475569"),
                                             text_color=("#0f172a", "#f8fafc"),
                                             command=lambda _v: self._refilter())
        self.filter.set("Të gjitha")
        self.filter.pack(side="right")

        cols = ("file", "number", "new", "status", "reason")
        self.tree = ttk.Treeview(tcard, columns=cols, show="headings", style="App.Treeview")
        for c, t, w in zip(cols, ("Skedari origjinal", "Numri", "Kopja", "Statusi", "Arsyeja"),
                           (170, 140, 250, 125, 300)):
            self.tree.heading(c, text=t, anchor="w")
            self.tree.column(c, width=w, minwidth=60, anchor="w", stretch=c in ("new", "reason"))
        self.tree.grid(row=1, column=0, sticky="nsew", padx=(18, 0), pady=(0, 18))
        sb = ctk.CTkScrollbar(tcard, command=self.tree.yview)
        sb.grid(row=1, column=1, sticky="ns", padx=(4, 10), pady=(0, 18))
        self.tree.configure(yscrollcommand=sb.set)
        self.tree.bind("<Double-1>", self._open_row)

        # --- fundi
        foot = ctk.CTkFrame(self, fg_color="transparent")
        foot.grid(row=5, column=0, sticky="ew", padx=24, pady=(0, 18))
        sec = dict(height=36, corner_radius=10, fg_color=("#e2e8f0", "#334155"),
                   hover_color=("#cbd5e1", "#475569"), text_color=("#0f172a", "#f8fafc"))
        ctk.CTkButton(foot, text="Hap dosjen e kopjeve", command=self._open_out, **sec).pack(side="left")
        ctk.CTkButton(foot, text="Hap raportin (CSV)", command=self._open_report, **sec).pack(side="left",
                                                                                            padx=10)
        ctk.CTkLabel(foot, text=f"Krijuar nga {AUTHOR} · v{APP_VERSION}", text_color=MUTED,
                     font=ctk.CTkFont(size=12, weight="bold")).pack(side="right")
        ctk.CTkLabel(foot, text="OCR: PP-OCRv6 small · OpenVINO (CPU) · pa internet  ·",
                     text_color=MUTED).pack(side="right", padx=(0, 6))

    def _style_table(self):
        c = TABLE[ctk.get_appearance_mode()]
        st = ttk.Style(self)
        st.theme_use("clam")
        st.configure("App.Treeview", background=c["bg"], fieldbackground=c["bg"], foreground=c["fg"],
                     rowheight=30, borderwidth=0, font=("Segoe UI", 10))
        st.configure("App.Treeview.Heading", background=c["head_bg"], foreground=c["head_fg"],
                     relief="flat", padding=(8, 6), font=("Segoe UI", 10, "bold"))
        st.map("App.Treeview", background=[("selected", c["sel"])], foreground=[("selected", c["fg"])])
        st.map("App.Treeview.Heading", background=[("active", c["head_bg"])])
        st.layout("App.Treeview", [("App.Treeview.treearea", {"sticky": "nswe"})])
        self.tree.tag_configure("REVIEW", background=c["review"])
        self.tree.tag_configure("OK", background=c["ok"])

    def _toggle_theme(self):
        mode = "Dark" if self.theme_sw.get() else "Light"
        ctk.set_appearance_mode(mode)
        self.settings["theme"] = mode
        save_settings(self.settings)
        self._style_table()

    # ============================================================ veprime
    def _pick_in(self):
        d = filedialog.askdirectory(title="Zgjidh dosjen me fatura", initialdir=self.in_var.get() or None)
        if d:
            self._set_input(Path(d))

    def _set_input(self, p: Path):
        """Dosja me fatura (ose nje PDF e vetme); dosja e kopjeve: <dosja>/renamed."""
        self.in_var.set(str(p))
        self.out_var.set(str((p if p.is_dir() else p.parent) / "renamed"))

    # ---------------------------------------------------- terheqja (drag & drop)
    def _setup_dnd(self):
        """Terhiq nje dosje: mbi "Faturat" (ose kudo ne dritare) -> dosja me fatura;
        mbi "Kopjet" -> dosja e kopjeve."""
        if TkinterDnD is None:
            return
        try:
            self.TkdndVersion = TkinterDnD._require(self)
        except Exception:  # noqa: BLE001  (tkdnd s'u ngarkua -> pa terheqje)
            return
        targets = [(self, "in")]
        for key, e in self.entries.items():
            targets += [(e, key), (e._entry, key)]  # korniza + fusha e brendshme e tekstit
        for w, key in targets:
            w.drop_target_register(DND_FILES)
            w.dnd_bind("<<Drop>>", lambda ev, k=key: self._on_drop(ev, k))
            if w is not self:
                w.dnd_bind("<<DropEnter>>", lambda ev, k=key: self._dnd_glow(k, True, ev))
                w.dnd_bind("<<DropLeave>>", lambda ev, k=key: self._dnd_glow(k, False, ev))
        for e in self.entries.values():
            e.configure(placeholder_text="Zgjidh ose tërhiq dosjen këtu...")
        self.dnd_hint.configure(text="Mund ta tërheqësh dosjen me fatura direkt mbi dritare")

    def _dnd_glow(self, key, on, ev=None):
        self.entries[key].configure(border_color=ACCENT if on else ctk.ThemeManager.theme["CTkEntry"]["border_color"])
        return ev.action if ev is not None else None

    def _on_drop(self, ev, key):
        for k in self.entries:
            self._dnd_glow(k, False)
        paths = [Path(x) for x in self.tk.splitlist(ev.data) if x]
        if not paths:
            return ev.action
        p = paths[0]
        if key == "out":
            self.out_var.set(str(p if p.is_dir() else p.parent))
            self.status.configure(text=f"Dosja e kopjeve: {self.out_var.get()}")
        elif p.is_dir() or p.suffix.lower() == ".pdf":
            self._set_input(p)
            more = f"  (u mor vetëm i pari nga {len(paths)})" if len(paths) > 1 else ""
            self.status.configure(text=f"Faturat: {p}{more}  ·  shtyp \"Fillo\".")
        else:
            messagebox.showinfo(APP_NAME, "Tërhiq një dosje me fatura (ose një PDF).")
        return ev.action

    def _pick_out(self):
        d = filedialog.askdirectory(title="Zgjidh dosjen e kopjeve", initialdir=self.out_var.get() or None)
        if d:
            self.out_var.set(d)

    def _out_path(self) -> Path | None:
        if self.out_var.get().strip():
            return Path(self.out_var.get().strip())
        if self.in_var.get().strip():
            return Path(self.in_var.get().strip()) / "renamed"
        return None

    def _open_out(self):
        p = self._out_path()
        if p:
            p.mkdir(parents=True, exist_ok=True)
            open_path(p)

    def _open_report(self):
        p = self._out_path()
        if p and (p / "raporti.csv").exists():
            open_path(p / "raporti.csv")
        else:
            messagebox.showinfo(APP_NAME, "Raporti krijohet pasi të përpunohen faturat.")

    def _open_row(self, _e=None):
        sel = self.tree.selection()
        out = self._out_path()
        if not sel or not out:
            return
        r = self.iid_row.get(sel[0])
        if r is None:
            return
        p = out / self._copy_name(r)
        if p.exists():
            open_path(p)
        else:
            messagebox.showinfo(APP_NAME, f"Kopja nuk gjendet më:\n{p}")

    @staticmethod
    def _copy_name(r) -> str:
        """Emri i kopjes; kur kopja ekzistonte nga nje ekzekutim i meparshem, emri i pritur."""
        if r.new_name != "(ekziston)":
            return r.new_name
        import pdf_rename as P
        return P.to_filename(r.number) if r.status == "OK" else P.review_name(Path(r.file))

    def _start(self):
        src = Path(self.in_var.get().strip())
        if not self.in_var.get().strip() or not src.exists():
            messagebox.showwarning(APP_NAME, "Zgjidh një dosje me fatura që ekziston.")
            return
        out = self._out_path()
        self.out_var.set(str(out))
        self.settings.update(input=str(src), output=str(out), recursive=self.rec_var.get())
        save_settings(self.settings)

        self.tree.delete(*self.tree.get_children())
        self.rows.clear()
        self.iid_row.clear()
        self.last_speed = None
        for c in (self.st_total, self.st_ok, self.st_rev, self.st_speed):
            c.set("-", note="")
        self.prog.set(0)
        self.status.configure(text="Duke ngarkuar modelin OCR...")
        self.start_btn.configure(state="disabled")
        self.stop_btn.configure(state="normal")
        self.stop_ev.clear()
        self.worker = threading.Thread(target=self._run, args=(src, out, self.rec_var.get()), daemon=True)
        self.worker.start()

    def _stop(self):
        self.stop_ev.set()
        self.stop_btn.configure(state="disabled")
        self.status.configure(text="Duke ndaluar pas faturës aktuale...")

    def _run(self, src, out, recursive):
        """Thread-i i punes: UI-ja perditesohet vetem nga _poll (tkinter s'eshte thread-safe)."""
        import time
        try:
            import pdf_rename as P
            t0 = [None]

            def on_result(row, i, n):
                if t0[0] is None:
                    t0[0] = time.perf_counter()
                el = time.perf_counter() - t0[0]
                self.q.put(("row", row, i, n, el / (i - 1) if i > 1 else None))

            summ = P.process_folder(src, out, recursive,
                                    on_start=lambda n, dev, w, th: self.q.put(("start", n, dev)),
                                    on_result=on_result, should_stop=self.stop_ev.is_set)
            self.q.put(("done", summ))
        except ValueError as e:
            self.q.put(("error", str(e), ""))
        except Exception as e:  # noqa: BLE001
            self.q.put(("error", f"{type(e).__name__}: {e}", traceback.format_exc()))

    def _visible(self, status):
        f = self.filter.get()
        return f == "Të gjitha" or (f == "OK") == (status == "OK")

    def _insert(self, r):
        if not r.number:
            num = "-"
        elif r.status == "OK" or getattr(r, "duplicate", False):
            num = f"NR. {r.number}"
        else:  # u gjet, por s'eshte i sigurt
            num = f"NR. {r.number} ?"
        reason = "" if r.status == "OK" else (r.error or "numri nuk u gjet")
        st = "✔  OK" if r.status == "OK" else "⚠  Për kontroll"
        new = r.new_name if r.new_name != "(ekziston)" else f"{self._copy_name(r)}  (ekzistonte)"
        iid = self.tree.insert("", "end", values=(r.file, num, new, st, reason), tags=(r.status,))
        self.iid_row[iid] = r
        return iid

    def _refilter(self):
        self.tree.delete(*self.tree.get_children())
        self.iid_row.clear()
        for r in self.rows:
            if self._visible(r.status):
                self._insert(r)

    def _poll(self):
        try:
            while True:
                msg = self.q.get_nowait()
                kind = msg[0]
                if kind == "start":
                    _, n, dev = msg
                    self.n_total = n
                    self.st_total.set(n)
                    self.st_ok.set(0)
                    self.st_rev.set(0)
                    self.status.configure(text=f"{n} fatura  ·  {dev}  ·  duke filluar...")
                    self.st_speed.set("-", note="duke llogaritur...")
                elif kind == "row":
                    _, r, i, n, speed = msg
                    self.rows.append(r)
                    if self._visible(r.status):
                        self.tree.see(self._insert(r))
                    ok = sum(x.status == "OK" for x in self.rows)
                    self.st_ok.set(ok)
                    self.st_rev.set(len(self.rows) - ok)
                    if speed is not None:
                        self.last_speed = speed
                        left = (n - i) * speed
                        self.st_speed.set(f"{speed:.2f}",
                                          note=f"mbeten ≈ {fmt_time(left)}" if i < n else "")
                    self.prog.set(i / n)
                    self.status.configure(text=f"{i} / {n} fatura")
                elif kind == "done":
                    self._finish(msg[1])
                elif kind == "error":
                    self._reset_buttons()
                    self.status.configure(text="Gabim: " + msg[1])
                    self.st_speed.set("-", note="")
                    messagebox.showerror(APP_NAME, f"{msg[1]}\n\n{msg[2][-1500:]}".strip())
        except queue.Empty:
            pass
        self.after(100, self._poll)

    def _finish(self, s):
        self._reset_buttons()
        if not s.total:
            self.status.configure(text="S'u gjet asnjë PDF në këtë dosje.")
            messagebox.showinfo(APP_NAME, "S'u gjet asnjë PDF në këtë dosje.")
            return
        done = s.ok + s.review
        self.prog.set(done / s.total)
        # Shpejtesia pa ngarkimin e modelit (nese ka >1 fature), ndryshe koha totale / fature.
        speed = self.last_speed if self.last_speed is not None else s.seconds / max(done, 1)
        self.st_speed.set(f"{speed:.2f}" if done else "-", note=f"gjithsej {fmt_time(s.seconds)}")
        dup = f" (nga këto {s.duplicates} me numër të përsëritur)" if s.duplicates else ""
        txt = (f"Përfundoi: {s.ok} OK, {s.review} për kontroll{dup}  ·  {s.seconds:.1f} s gjithsej  ·  "
               f"{s.device}")
        if s.stopped:
            txt = f"U ndal pas {done} nga {s.total} faturave.  " + txt
        self.status.configure(text=txt)

    def _reset_buttons(self):
        self.start_btn.configure(state="normal")
        self.stop_btn.configure(state="disabled")

    def _on_close(self):
        if self.worker and self.worker.is_alive():
            if not messagebox.askyesno(APP_NAME, "Puna është ende duke vazhduar. Ta mbyll?"):
                return
            self.stop_ev.set()
        self.destroy()


def main():
    App().mainloop()


if __name__ == "__main__":
    import multiprocessing
    multiprocessing.freeze_support()  # e domosdoshme per PdfRename.exe
    main()
