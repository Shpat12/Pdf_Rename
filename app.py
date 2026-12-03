#!/usr/bin/env python3
"""
app.py - Programi me dritare per riemertimin e faturave.

Zgjidh dosjen me fatura -> "Fillo". Per cdo fature krijohet nje KOPJE me emrin
e numrit (p.sh. "NR. 1-2_0274807.pdf") ne dosjen e kopjeve. Origjinalet nuk preken.
Faturat qe s'lexohen me siguri kopjohen te "_REVIEW" per kontroll me sy.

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

APP_NAME = "PDF Rename - Faturat"
SETTINGS = Path.home() / ".pdf_rename_app.json"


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


def open_folder(path: Path):
    path.mkdir(parents=True, exist_ok=True)
    if sys.platform.startswith("win"):
        os.startfile(path)  # noqa: S606
    elif sys.platform == "darwin":
        subprocess.Popen(["open", str(path)])
    else:
        subprocess.Popen(["xdg-open", str(path)])


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title(APP_NAME)
        self.geometry("980x620")
        self.minsize(760, 460)
        self.q: queue.Queue = queue.Queue()
        self.stop_ev = threading.Event()
        self.worker: threading.Thread | None = None
        self.settings = load_settings()
        self._build()
        self.after(100, self._poll)
        self.protocol("WM_DELETE_WINDOW", self._on_close)

    # ------------------------------------------------------------------ UI
    def _build(self):
        pad = {"padx": 8, "pady": 4}
        top = ttk.Frame(self)
        top.pack(fill="x", **pad)
        top.columnconfigure(1, weight=1)

        ttk.Label(top, text="Dosja e faturave:").grid(row=0, column=0, sticky="w")
        self.in_var = tk.StringVar(value=self.settings.get("input", ""))
        ttk.Entry(top, textvariable=self.in_var).grid(row=0, column=1, sticky="ew", padx=6)
        ttk.Button(top, text="Zgjidh...", command=self._pick_in).grid(row=0, column=2)

        ttk.Label(top, text="Dosja e kopjeve:").grid(row=1, column=0, sticky="w", pady=4)
        self.out_var = tk.StringVar(value=self.settings.get("output", ""))
        ttk.Entry(top, textvariable=self.out_var).grid(row=1, column=1, sticky="ew", padx=6)
        ttk.Button(top, text="Zgjidh...", command=self._pick_out).grid(row=1, column=2)

        self.rec_var = tk.BooleanVar(value=self.settings.get("recursive", False))
        ttk.Checkbutton(top, text="Perfshi edhe nendosjet", variable=self.rec_var).grid(
            row=2, column=1, sticky="w", padx=6)

        btns = ttk.Frame(self)
        btns.pack(fill="x", **pad)
        self.start_btn = ttk.Button(btns, text="Fillo", command=self._start)
        self.start_btn.pack(side="left")
        self.stop_btn = ttk.Button(btns, text="Ndalo", command=self._stop, state="disabled")
        self.stop_btn.pack(side="left", padx=6)
        ttk.Button(btns, text="Hap dosjen e kopjeve", command=self._open_out).pack(side="left")
        ttk.Label(btns, text="Origjinalet nuk preken: krijohen vetem kopje.",
                  foreground="#555").pack(side="right")

        self.prog = ttk.Progressbar(self, mode="determinate")
        self.prog.pack(fill="x", **pad)
        self.status = tk.StringVar(value="Zgjidh dosjen me fatura dhe shtyp \"Fillo\".")
        ttk.Label(self, textvariable=self.status).pack(fill="x", padx=8)

        cols = ("file", "number", "new", "status")
        frame = ttk.Frame(self)
        frame.pack(fill="both", expand=True, **pad)
        self.tree = ttk.Treeview(frame, columns=cols, show="headings")
        for c, t, w in zip(cols, ("Skedari", "Numri", "Emri i ri", "Statusi"), (300, 160, 300, 160)):
            self.tree.heading(c, text=t)
            self.tree.column(c, width=w, anchor="w")
        self.tree.tag_configure("REVIEW", background="#fff2cc")
        sb = ttk.Scrollbar(frame, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=sb.set)
        self.tree.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")

    def _pick_in(self):
        d = filedialog.askdirectory(title="Zgjidh dosjen me fatura", initialdir=self.in_var.get() or None)
        if d:
            self.in_var.set(d)
            self.out_var.set(str(Path(d) / "renamed"))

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
            open_folder(p)

    # ------------------------------------------------------------- pune
    def _start(self):
        src = Path(self.in_var.get().strip())
        if not self.in_var.get().strip() or not src.exists():
            messagebox.showwarning(APP_NAME, "Zgjidh nje dosje me fatura qe ekziston.")
            return
        out = self._out_path()
        self.out_var.set(str(out))
        self.settings.update(input=str(src), output=str(out), recursive=self.rec_var.get())
        save_settings(self.settings)

        self.tree.delete(*self.tree.get_children())
        self.prog["value"] = 0
        self.status.set("Duke ngarkuar modelin OCR...")
        self.start_btn["state"] = "disabled"
        self.stop_btn["state"] = "normal"
        self.stop_ev.clear()
        self.worker = threading.Thread(target=self._run, args=(src, out, self.rec_var.get()), daemon=True)
        self.worker.start()

    def _stop(self):
        self.stop_ev.set()
        self.stop_btn["state"] = "disabled"
        self.status.set("Duke ndaluar pas fatures aktuale...")

    def _run(self, src, out, recursive):
        """Thread-i i punes: UI-ja perditesohet vetem nga _poll (tkinter s'eshte thread-safe)."""
        try:
            import pdf_rename as P
            summ = P.process_folder(
                src, out, recursive,
                on_start=lambda n, dev, w, th: self.q.put(("start", n, dev)),
                on_result=lambda row, i, n: self.q.put(("row", row, i, n)),
                should_stop=self.stop_ev.is_set)
            self.q.put(("done", summ))
        except Exception as e:  # noqa: BLE001
            self.q.put(("error", f"{type(e).__name__}: {e}", traceback.format_exc()))

    def _poll(self):
        try:
            while True:
                msg = self.q.get_nowait()
                kind = msg[0]
                if kind == "start":
                    _, n, dev = msg
                    self.prog["maximum"] = n
                    self.status.set(f"{n} fatura | {dev} | duke filluar...")
                elif kind == "row":
                    _, r, i, n = msg
                    num = f"NR. {r.number}" if r.number else (r.error or "-")
                    st = "OK" if r.status == "OK" else "Per kontroll (_REVIEW)"
                    iid = self.tree.insert("", "end", values=(r.file, num, r.new_name, st), tags=(r.status,))
                    self.tree.see(iid)
                    self.prog["value"] = i
                    self.status.set(f"{i} / {n} fatura")
                elif kind == "done":
                    self._finish(msg[1])
                elif kind == "error":
                    self._reset_buttons()
                    self.status.set("Gabim.")
                    messagebox.showerror(APP_NAME, f"{msg[1]}\n\n{msg[2][-1500:]}")
        except queue.Empty:
            pass
        self.after(100, self._poll)

    def _finish(self, s):
        self._reset_buttons()
        if not s.total:
            self.status.set("S'u gjet asnje PDF ne kete dosje.")
            messagebox.showinfo(APP_NAME, "S'u gjet asnje PDF ne kete dosje.")
            return
        done = s.ok + s.review
        speed = f"{s.seconds:.1f} s ({s.seconds / max(done, 1):.2f} s/fature)"
        txt = f"Perfundoi: {s.ok} OK, {s.review} per kontroll | {speed} | {s.device}"
        if s.stopped:
            txt = f"U ndal: {done} nga {s.total} | " + txt
        self.status.set(txt)
        msg = (f"{s.ok} fatura u kopjuan me emrin e numrit.\n"
               f"{s.review} fatura per kontroll me sy (dosja _REVIEW).\n\n"
               f"Kopjet: {s.output}\nKoha: {speed}")
        if messagebox.askyesno(APP_NAME, msg + "\n\nTa hap dosjen e kopjeve?"):
            open_folder(s.output)

    def _reset_buttons(self):
        self.start_btn["state"] = "normal"
        self.stop_btn["state"] = "disabled"

    def _on_close(self):
        if self.worker and self.worker.is_alive():
            if not messagebox.askyesno(APP_NAME, "Puna eshte ende duke vazhduar. Ta mbyll?"):
                return
            self.stop_ev.set()
        self.destroy()


def main():
    App().mainloop()


if __name__ == "__main__":
    import multiprocessing
    multiprocessing.freeze_support()  # e domosdoshme per PdfRename.exe
    main()
