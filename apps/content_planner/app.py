"""Windows Tkinter dashboard for Content Planner."""
from __future__ import annotations

import tkinter as tk
from tkinter import ttk, messagebox

from .config import database_path, get_groq_key, save_groq_key
from .downloader import valid_url
from .groq_client import GroqTranscriber
from .store import Store
from .worker import ProcessingWorker

BG = "#101722"
PANEL = "#192536"
TEXT = "#e8eef7"
MUTED = "#9ba9bb"
ACCENT = "#f39b37"


class ContentPlannerApp:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.root.title("Content Planner")
        self.root.geometry("1040x680")
        self.root.minsize(820, 540)
        self.root.configure(bg=BG)
        self.store = Store(database_path())
        self.worker = ProcessingWorker(self.store)
        self.worker.start()
        self.refresh_after = None
        self._build()
        self._refresh()
        self.root.protocol("WM_DELETE_WINDOW", self.close)

    def _build(self):
        style = ttk.Style()
        style.theme_use("clam")
        style.configure(".", background=BG, foreground=TEXT, fieldbackground=PANEL)
        style.configure("TFrame", background=BG)
        style.configure("Panel.TFrame", background=PANEL)
        style.configure("TLabel", background=BG, foreground=TEXT, font=("Segoe UI", 10))
        style.configure("Muted.TLabel", background=BG, foreground=MUTED)
        style.configure("Title.TLabel", background=BG, foreground=TEXT,
                        font=("Segoe UI Semibold", 22))
        style.configure("TButton", background="#263b53", foreground=TEXT,
                        padding=(12, 8), borderwidth=0)
        style.map("TButton", background=[("active", "#35516f")])
        style.configure("Accent.TButton", background=ACCENT, foreground="#171717")
        style.configure("Treeview", background=PANEL, fieldbackground=PANEL,
                        foreground=TEXT, rowheight=30, borderwidth=0)
        style.configure("Treeview.Heading", background="#24364b", foreground=TEXT,
                        font=("Segoe UI Semibold", 9))
        style.map("Treeview", background=[("selected", "#35516f")])

        outer = ttk.Frame(self.root, padding=22)
        outer.pack(fill="both", expand=True)
        header = ttk.Frame(outer)
        header.pack(fill="x", pady=(0, 18))
        ttk.Label(header, text="CONTENT PLANNER", style="Title.TLabel").pack(anchor="w")
        ttk.Label(header, text="YouTube audio intake  /  Groq transcription  /  ChatGPT via MCP",
                  style="Muted.TLabel").pack(anchor="w", pady=(4, 0))

        key_panel = ttk.Frame(outer, style="Panel.TFrame", padding=14)
        key_panel.pack(fill="x", pady=(0, 14))
        ttk.Label(key_panel, text="GROQ API KEY", background=PANEL,
                  foreground=TEXT).pack(anchor="w")
        key_row = ttk.Frame(key_panel, style="Panel.TFrame")
        key_row.pack(fill="x", pady=(7, 0))
        self.key_var = tk.StringVar()
        self.key_entry = ttk.Entry(key_row, textvariable=self.key_var, show="•")
        self.key_entry.pack(side="left", fill="x", expand=True, padx=(0, 10))
        ttk.Button(key_row, text="Save & Verify", command=self._save_key,
                   style="Accent.TButton").pack(side="left")
        self.key_status = ttk.Label(
            key_panel,
            text=("A Groq key is saved in the Windows credential vault."
                  if get_groq_key() else "Add your Groq key to enable queued transcription."),
            background=PANEL,
            foreground="#8ed6a8" if get_groq_key() else MUTED,
        )
        self.key_status.pack(anchor="w", pady=(7, 0))

        input_panel = ttk.Frame(outer, style="Panel.TFrame", padding=14)
        input_panel.pack(fill="x", pady=(0, 14))
        ttk.Label(input_panel, text="ADD YOUTUBE SOURCE", background=PANEL,
                  foreground=TEXT).pack(anchor="w")
        row = ttk.Frame(input_panel, style="Panel.TFrame")
        row.pack(fill="x", pady=(7, 0))
        self.url_var = tk.StringVar()
        self.url_entry = ttk.Entry(row, textvariable=self.url_var)
        self.url_entry.pack(side="left", fill="x", expand=True, padx=(0, 10))
        self.url_entry.bind("<Return>", lambda _event: self._add_url())
        ttk.Button(row, text="Add to Queue", command=self._add_url,
                   style="Accent.TButton").pack(side="left")

        jobs_header = ttk.Frame(outer)
        jobs_header.pack(fill="x", pady=(4, 8))
        ttk.Label(jobs_header, text="PROCESSING QUEUE",
                  font=("Segoe UI Semibold", 12)).pack(side="left")
        self.status_var = tk.StringVar(value="Waiting for jobs")
        ttk.Label(jobs_header, textvariable=self.status_var,
                  style="Muted.TLabel").pack(side="right")

        columns = ("status", "progress", "url", "created")
        self.tree = ttk.Treeview(outer, columns=columns, show="headings")
        for key, title, width in (
            ("status", "STATUS", 130), ("progress", "PROGRESS", 90),
            ("url", "YOUTUBE SOURCE", 570), ("created", "CREATED", 170),
        ):
            self.tree.heading(key, text=title)
            self.tree.column(key, width=width, anchor="w")
        self.tree.pack(fill="both", expand=True)
        footer = ttk.Frame(outer)
        footer.pack(fill="x", pady=(12, 0))
        ttk.Label(footer, text="MCP server: python -m content_planner.mcp_server",
                  style="Muted.TLabel").pack(side="left")
        ttk.Button(footer, text="Refresh", command=self._refresh).pack(side="right")

    def _save_key(self):
        key = self.key_var.get().strip()
        if not key:
            messagebox.showwarning("Groq API", "Enter your Groq API key first.")
            return
        try:
            GroqTranscriber().verify_key(key)
            save_groq_key(key)
        except Exception as exc:
            messagebox.showerror("Groq API", str(exc))
            return
        self.key_var.set("")
        self.key_status.configure(
            text="Groq key verified and saved in the Windows credential vault.",
            foreground="#8ed6a8",
        )
        messagebox.showinfo("Groq API", "Groq API key verified and saved securely.")

    def _add_url(self):
        url = self.url_var.get().strip()
        if not valid_url(url):
            messagebox.showwarning("YouTube URL", "Enter a valid YouTube video URL.")
            return
        job = self.store.enqueue(url)
        self.url_var.set("")
        self._refresh()
        self.status_var.set(f"Queued job {job['id'][:8]}")

    def _refresh(self):
        if self.refresh_after is not None:
            self.root.after_cancel(self.refresh_after)
            self.refresh_after = None
        for item in self.tree.get_children():
            self.tree.delete(item)
        jobs = self.store.list_jobs(100)
        for job in jobs:
            created = (job.get("created_at") or "").replace("T", " ")[:19]
            self.tree.insert("", "end", iid=job["id"], values=(
                job["status"], f"{job['progress']:.0f}%", job["url"], created
            ))
        queued = sum(job["status"] == "queued" for job in jobs)
        active = sum(job["status"] in ("downloading", "transcribing") for job in jobs)
        done = sum(job["status"] == "completed" for job in jobs)
        self.status_var.set(f"{queued} queued  ·  {active} active  ·  {done} completed")
        self.refresh_after = self.root.after(1500, self._refresh)

    def close(self):
        if self.refresh_after is not None:
            self.root.after_cancel(self.refresh_after)
        self.worker.stop()
        self.root.destroy()


def main():
    root = tk.Tk()
    ContentPlannerApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
