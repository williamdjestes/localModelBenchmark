#!/usr/bin/env python3
"""A small desktop dashboard for the local model benchmark."""

from __future__ import annotations

import json
import os
import queue
import subprocess
import sys
import threading
import tkinter as tk
from pathlib import Path
from tkinter import messagebox, ttk
from typing import Any

import benchmark as runner


COLORS = {
    "bg": "#0b1020",
    "panel": "#121a2d",
    "panel_2": "#18223a",
    "border": "#263451",
    "text": "#edf4ff",
    "muted": "#8e9bb6",
    "cyan": "#61e7e0",
    "blue": "#78a9ff",
    "coral": "#ff8b7b",
    "lime": "#b9ef83",
    "ink": "#07101d",
}


class BenchmarkApp(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.title("Local Model Benchmark | Arena")
        self.geometry("1240x820")
        self.minsize(1000, 680)
        self.configure(bg=COLORS["bg"])

        self.events: queue.Queue[tuple[str, Any]] = queue.Queue()
        self.tasks = runner.load_tasks()
        self.task_vars: dict[str, tk.BooleanVar] = {}
        self.results: list[dict[str, Any]] = []
        self.busy = False
        self.api_var = tk.StringVar(value=runner.DEFAULT_API_BASE)
        self.turns_var = tk.IntVar(value=16)
        self.tokens_var = tk.IntVar(value=2048)
        self.status_var = tk.StringVar(value="READY FOR LIFTOFF")
        self.model_count_var = tk.StringVar(value="0")
        self.model_selection_var = tk.StringVar(value="0 selected")
        self.task_count_var = tk.StringVar(value=str(len(self.tasks)))
        self.pass_count_var = tk.StringVar(value="0 / 0")
        self.current_var = tk.StringVar(value="No run in progress")
        self.detail_var = tk.StringVar(value="Select a result row for details")

        self._configure_styles()
        self._build_layout()
        self.after(100, self._drain_events)
        self._refresh_models()

    def _configure_styles(self) -> None:
        style = ttk.Style(self)
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass
        style.configure("Arena.Horizontal.TProgressbar", troughcolor=COLORS["panel_2"], background=COLORS["cyan"], bordercolor=COLORS["panel_2"], lightcolor=COLORS["cyan"], darkcolor=COLORS["cyan"], thickness=8)
        style.configure("Arena.Treeview", background=COLORS["panel"], fieldbackground=COLORS["panel"], foreground=COLORS["text"], bordercolor=COLORS["border"], rowheight=30, font=("Segoe UI", 9))
        style.configure("Arena.Treeview.Heading", background=COLORS["panel_2"], foreground=COLORS["muted"], bordercolor=COLORS["border"], font=("Segoe UI", 9, "bold"))
        style.map("Arena.Treeview", background=[("selected", "#23415b")], foreground=[("selected", COLORS["text"])])

    def _build_layout(self) -> None:
        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(1, weight=1)

        self._build_header()
        self._build_sidebar()
        self._build_workspace()

    def _build_header(self) -> None:
        header = tk.Frame(self, bg=COLORS["bg"], padx=28, pady=22)
        header.grid(row=0, column=0, columnspan=2, sticky="ew")
        header.grid_columnconfigure(1, weight=1)

        mark = tk.Canvas(header, width=74, height=58, bg=COLORS["bg"], highlightthickness=0)
        mark.grid(row=0, column=0, rowspan=2, padx=(0, 16))
        mark.create_oval(12, 14, 26, 28, fill=COLORS["coral"], outline="")
        mark.create_oval(30, 8, 48, 26, fill=COLORS["cyan"], outline="")
        mark.create_oval(51, 24, 66, 39, fill=COLORS["lime"], outline="")
        mark.create_line(19, 21, 39, 17, 58, 31, fill=COLORS["blue"], width=3, smooth=True)
        mark.create_arc(7, 4, 70, 56, start=205, extent=125, outline=COLORS["border"], width=2, style="arc")

        tk.Label(header, text="LOCAL MODEL / ARENA", bg=COLORS["bg"], fg=COLORS["text"], font=("Segoe UI", 23, "bold")).grid(row=0, column=1, sticky="sw")
        tk.Label(header, text="Context, judgment, evidence. A friendly stress test for models running on your machine.", bg=COLORS["bg"], fg=COLORS["muted"], font=("Segoe UI", 10)).grid(row=1, column=1, sticky="nw", pady=(4, 0))

        self.status_badge = tk.Label(header, textvariable=self.status_var, bg=COLORS["panel_2"], fg=COLORS["cyan"], padx=14, pady=8, font=("Segoe UI", 9, "bold"))
        self.status_badge.grid(row=0, column=2, rowspan=2, sticky="e")

    def _panel(self, parent: tk.Widget, title: str, subtitle: str = "", grid_layout: bool = False) -> tk.Frame:
        panel = tk.Frame(parent, bg=COLORS["panel"], highlightbackground=COLORS["border"], highlightthickness=1, padx=18, pady=16)
        heading = tk.Label(panel, text=title.upper(), bg=COLORS["panel"], fg=COLORS["text"], font=("Segoe UI", 10, "bold"))
        if grid_layout:
            panel.grid_columnconfigure(0, weight=1)
            heading.grid(row=0, column=0, sticky="w")
            tk.Label(panel, text=subtitle, bg=COLORS["panel"], fg=COLORS["muted"], font=("Segoe UI", 8)).grid(row=1, column=0, sticky="w", pady=(3, 10))
        else:
            heading.pack(anchor="w")
            if subtitle:
                tk.Label(panel, text=subtitle, bg=COLORS["panel"], fg=COLORS["muted"], font=("Segoe UI", 8)).pack(anchor="w", pady=(3, 10))
            else:
                tk.Frame(panel, height=10, bg=COLORS["panel"]).pack()
        return panel

    def _build_sidebar(self) -> None:
        sidebar = tk.Frame(self, bg=COLORS["bg"], padx=12, pady=24)
        sidebar.grid(row=1, column=0, sticky="nswe")
        sidebar.grid_propagate(False)
        sidebar.configure(width=350)

        connection = self._panel(sidebar, "LM Studio", "Your local cockpit connection")
        connection.pack(fill="x", pady=(0, 12))
        tk.Label(connection, text="API BASE", bg=COLORS["panel"], fg=COLORS["muted"], font=("Segoe UI", 8, "bold")).pack(anchor="w")
        api_row = tk.Frame(connection, bg=COLORS["panel"])
        api_row.pack(fill="x", pady=(4, 10))
        self.api_entry = tk.Entry(api_row, textvariable=self.api_var, bg=COLORS["panel_2"], fg=COLORS["text"], insertbackground=COLORS["cyan"], relief="flat", font=("Consolas", 9))
        self.api_entry.pack(side="left", fill="x", expand=True, ipady=7, padx=(0, 6))
        self.refresh_button = self._button(api_row, "REFRESH", self._refresh_models, COLORS["blue"], compact=True)
        self.refresh_button.pack(side="right")

        model_row = tk.Frame(connection, bg=COLORS["panel"])
        model_row.pack(fill="x")
        tk.Label(model_row, text="AVAILABLE MODELS", bg=COLORS["panel"], fg=COLORS["muted"], font=("Segoe UI", 8, "bold")).pack(side="left")
        tk.Label(model_row, textvariable=self.model_selection_var, bg=COLORS["panel"], fg=COLORS["cyan"], font=("Segoe UI", 8, "bold")).pack(side="right")
        list_frame = tk.Frame(connection, bg=COLORS["panel_2"])
        list_frame.pack(fill="x", pady=(5, 0))
        self.model_list = tk.Listbox(list_frame, height=5, selectmode=tk.EXTENDED, bg=COLORS["panel_2"], fg=COLORS["text"], selectbackground="#28536a", selectforeground=COLORS["text"], highlightthickness=0, borderwidth=0, activestyle="none", font=("Consolas", 9))
        self.model_list.pack(side="left", fill="both", expand=True, padx=8, pady=7)
        model_scroll = tk.Scrollbar(list_frame, command=self.model_list.yview, bg=COLORS["panel_2"], troughcolor=COLORS["panel_2"], activebackground=COLORS["cyan"], relief="flat")
        model_scroll.pack(side="right", fill="y")
        self.model_list.configure(yscrollcommand=model_scroll.set)
        self.model_list.bind("<<ListboxSelect>>", lambda _event: self._update_model_selection())
        tk.Label(connection, text="Ctrl-click to choose multiple models", bg=COLORS["panel"], fg=COLORS["muted"], font=("Segoe UI", 8)).pack(anchor="w", pady=(4, 0))
        model_select_row = tk.Frame(connection, bg=COLORS["panel"])
        model_select_row.pack(fill="x", pady=(7, 0))
        self._button(model_select_row, "ALL", lambda: self._set_models(True), COLORS["muted"], compact=True).pack(side="left")
        self._button(model_select_row, "NONE", lambda: self._set_models(False), COLORS["muted"], compact=True).pack(side="left", padx=5)

        tasks_panel = self._panel(sidebar, "Missions", "Three projects. Select the contexts to run.")
        tasks_panel.pack(fill="x", pady=(0, 12))
        for task in self.tasks:
            var = tk.BooleanVar(value=True)
            self.task_vars[task["id"]] = var
            row = tk.Frame(tasks_panel, bg=COLORS["panel"])
            row.pack(fill="x", pady=3)
            check = tk.Checkbutton(row, variable=var, bg=COLORS["panel"], activebackground=COLORS["panel"], selectcolor=COLORS["panel_2"], bd=0, highlightthickness=0)
            check.pack(side="left")
            text = tk.Frame(row, bg=COLORS["panel"])
            text.pack(side="left", fill="x", expand=True)
            tk.Label(text, text=task["id"].replace("-", " ").title(), bg=COLORS["panel"], fg=COLORS["text"], font=("Segoe UI", 9, "bold")).pack(anchor="w")
            tk.Label(text, text=task["repo"], bg=COLORS["panel"], fg=COLORS["cyan"], font=("Consolas", 8)).pack(anchor="w")
        select_row = tk.Frame(tasks_panel, bg=COLORS["panel"])
        select_row.pack(fill="x", pady=(9, 0))
        self._button(select_row, "ALL", lambda: self._set_tasks(True), COLORS["muted"], compact=True).pack(side="left")
        self._button(select_row, "NONE", lambda: self._set_tasks(False), COLORS["muted"], compact=True).pack(side="left", padx=5)

        settings = self._panel(sidebar, "Run settings", "16 turns per mission | 2048 output tokens per turn")
        settings.pack(fill="x", pady=(0, 12))
        settings_row = tk.Frame(settings, bg=COLORS["panel"])
        settings_row.pack(fill="x")
        self._setting(settings_row, "MAX TURNS / MISSION", self.turns_var, 1, 50).pack(side="left", fill="x", expand=True, padx=(0, 8))
        self._setting(settings_row, "MAX TOKENS / TURN", self.tokens_var, 256, 8192).pack(side="left", fill="x", expand=True)

        self.prepare_button = self._button(sidebar, "PREPARE COPIES", self._prepare, COLORS["panel_2"], outline=COLORS["blue"])
        self.prepare_button.pack(fill="x", pady=(0, 8))
        self.run_button = self._button(sidebar, "START BENCHMARK", self._start_run, COLORS["cyan"], text_color=COLORS["ink"])
        self.run_button.pack(fill="x")

    def _build_workspace(self) -> None:
        workspace = tk.Frame(self, bg=COLORS["bg"], padx=12, pady=24)
        workspace.grid(row=1, column=1, sticky="nswe")
        workspace.grid_columnconfigure(0, weight=1)
        workspace.grid_rowconfigure(2, weight=1)
        workspace.grid_rowconfigure(3, weight=1)

        metrics = tk.Frame(workspace, bg=COLORS["bg"])
        metrics.grid(row=0, column=0, sticky="ew", pady=(0, 12))
        for column in range(3):
            metrics.grid_columnconfigure(column, weight=1)
        self._metric(metrics, "MODELS", self.model_count_var, COLORS["blue"], 0)
        self._metric(metrics, "MISSIONS", self.task_count_var, COLORS["coral"], 1)
        self._metric(metrics, "PASSED", self.pass_count_var, COLORS["lime"], 2)

        current = tk.Frame(workspace, bg=COLORS["panel"], highlightbackground=COLORS["border"], highlightthickness=1, padx=16, pady=12)
        current.grid(row=1, column=0, sticky="ew", pady=(0, 12))
        current.grid_columnconfigure(0, weight=1)
        tk.Label(current, textvariable=self.current_var, bg=COLORS["panel"], fg=COLORS["text"], font=("Segoe UI", 9, "bold")).grid(row=0, column=0, sticky="w")
        self.progress = ttk.Progressbar(current, style="Arena.Horizontal.TProgressbar", mode="indeterminate", length=180)
        self.progress.grid(row=0, column=1, sticky="e")

        log_panel = self._panel(workspace, "Mission log", "Live telemetry from the benchmark runner", grid_layout=True)
        log_panel.grid(row=2, column=0, sticky="nswe", pady=(0, 12))
        log_panel.grid_rowconfigure(2, weight=1)
        log_panel.grid_columnconfigure(0, weight=1)
        self.log_text = tk.Text(log_panel, height=9, bg=COLORS["ink"], fg=COLORS["muted"], insertbackground=COLORS["cyan"], relief="flat", borderwidth=0, padx=12, pady=10, wrap="word", font=("Consolas", 9), state="disabled")
        self.log_text.grid(row=2, column=0, sticky="nswe")
        self.log_text.tag_configure("good", foreground=COLORS["lime"])
        self.log_text.tag_configure("accent", foreground=COLORS["cyan"])
        self.log_text.tag_configure("warn", foreground=COLORS["coral"])

        result_panel = self._panel(workspace, "Run results", "Select a row to inspect the outcome", grid_layout=True)
        result_panel.grid(row=3, column=0, sticky="nswe")
        result_panel.grid_rowconfigure(2, weight=1)
        result_panel.grid_columnconfigure(0, weight=1)
        self._button(result_panel, "OPEN FOLDER", self.open_results, COLORS["panel_2"], COLORS["cyan"], compact=True, outline=COLORS["border"]).grid(row=0, column=1, sticky="e")
        columns = ("model", "task", "status", "time", "turns", "files")
        self.result_tree = ttk.Treeview(result_panel, columns=columns, show="headings", style="Arena.Treeview", selectmode="browse")
        headings = {"model": "MODEL", "task": "MISSION", "status": "RUBRIC", "time": "TIME", "turns": "TURNS", "files": "CHANGED"}
        widths = {"model": 190, "task": 190, "status": 80, "time": 70, "turns": 70, "files": 75}
        for column in columns:
            self.result_tree.heading(column, text=headings[column])
            self.result_tree.column(column, width=widths[column], anchor="w")
        self.result_tree.grid(row=2, column=0, sticky="nswe")
        result_scroll = ttk.Scrollbar(result_panel, orient="vertical", command=self.result_tree.yview)
        result_scroll.grid(row=2, column=1, sticky="ns")
        self.result_tree.configure(yscrollcommand=result_scroll.set)
        self.result_tree.bind("<<TreeviewSelect>>", self._show_result_detail)

        self.detail_label = tk.Label(result_panel, textvariable=self.detail_var, bg=COLORS["panel"], fg=COLORS["muted"], anchor="w", font=("Consolas", 8))
        self.detail_label.grid(row=3, column=0, columnspan=2, sticky="ew", pady=(9, 0))

    def _metric(self, parent: tk.Frame, label: str, variable: tk.StringVar, color: str, column: int) -> None:
        card = tk.Frame(parent, bg=COLORS["panel"], highlightbackground=COLORS["border"], highlightthickness=1, padx=14, pady=10)
        card.grid(row=0, column=column, sticky="ew", padx=(0 if column == 0 else 6, 6 if column < 2 else 0))
        tk.Label(card, text=label, bg=COLORS["panel"], fg=COLORS["muted"], font=("Segoe UI", 8, "bold")).pack(anchor="w")
        tk.Label(card, textvariable=variable, bg=COLORS["panel"], fg=color, font=("Segoe UI", 18, "bold")).pack(anchor="w", pady=(2, 0))

    def _setting(self, parent: tk.Frame, label: str, variable: tk.IntVar, minimum: int, maximum: int) -> tk.Frame:
        frame = tk.Frame(parent, bg=COLORS["panel"])
        tk.Label(frame, text=label, bg=COLORS["panel"], fg=COLORS["muted"], font=("Segoe UI", 8, "bold")).pack(anchor="w")
        spin = tk.Spinbox(frame, from_=minimum, to=maximum, textvariable=variable, bg=COLORS["panel_2"], fg=COLORS["text"], buttonbackground=COLORS["panel_2"], insertbackground=COLORS["cyan"], relief="flat", highlightthickness=0, font=("Consolas", 10), width=8)
        spin.pack(fill="x", pady=(4, 0), ipady=5)
        return frame

    def _button(self, parent: tk.Widget, text: str, command: Any, color: str, text_color: str | None = None, compact: bool = False, outline: str | None = None) -> tk.Button:
        button = tk.Button(parent, text=text, command=command, bg=color, fg=text_color or COLORS["text"], activebackground=COLORS["cyan"], activeforeground=COLORS["ink"], relief="flat", bd=0, highlightthickness=1 if outline else 0, highlightbackground=outline or color, padx=10 if compact else 14, pady=6 if compact else 10, font=("Segoe UI", 8 if compact else 9, "bold"), cursor="hand2")
        return button

    def _set_tasks(self, value: bool) -> None:
        for variable in self.task_vars.values():
            variable.set(value)

    def _selected_tasks(self) -> list[dict[str, Any]]:
        return [task for task in self.tasks if self.task_vars[task["id"]].get()]

    def _selected_models(self) -> list[str]:
        return [self.model_list.get(index) for index in self.model_list.curselection()]

    def _update_model_selection(self) -> None:
        self.model_selection_var.set(f"{len(self._selected_models())} selected")

    def _set_models(self, value: bool) -> None:
        self.model_list.selection_clear(0, "end")
        if value:
            self.model_list.selection_set(0, "end")
        self._update_model_selection()

    def _refresh_models(self) -> None:
        if self.busy:
            return
        self.refresh_button.configure(state="disabled")
        self._log("Connecting to LM Studio...", "accent")
        threading.Thread(target=self._refresh_models_worker, args=(self.api_var.get().strip(),), daemon=True).start()

    def _refresh_models_worker(self, api_base: str) -> None:
        try:
            models = runner.LMStudioClient(api_base, "unused", 1).models()
            self.events.put(("models", models))
        except runner.BenchmarkError as error:
            self.events.put(("error", str(error)))
        finally:
            self.events.put(("models_done", None))

    def _prepare(self) -> None:
        if self.busy:
            return
        tasks = self._selected_tasks()
        if not tasks:
            messagebox.showinfo("No missions selected", "Select at least one mission first.")
            return
        repos = list(dict.fromkeys(task["repo"] for task in tasks))
        self._set_busy(True, "PREPARING DISPOSABLE COPIES")
        threading.Thread(target=self._prepare_worker, args=(repos,), daemon=True).start()

    def _prepare_worker(self, repos: list[str]) -> None:
        try:
            sources = runner.parse_source_overrides([])
            for repo in repos:
                self.events.put(("log", (f"Copying {repo} into the arena...", "accent")))
                runner.prepare_repositories(sources, [repo])
            self.events.put(("prepare_done", repos))
        except runner.BenchmarkError as error:
            self.events.put(("error", str(error)))
        finally:
            self.events.put(("busy_done", None))

    def _start_run(self) -> None:
        if self.busy:
            return
        models = self._selected_models()
        tasks = self._selected_tasks()
        if not models:
            messagebox.showinfo("No model selected", "Refresh the model list and select at least one model.")
            return
        if not tasks:
            messagebox.showinfo("No missions selected", "Select at least one mission first.")
            return
        self.results.clear()
        for item in self.result_tree.get_children():
            self.result_tree.delete(item)
        self.pass_count_var.set("0 / 0")
        self._set_busy(True, "BENCHMARK IN FLIGHT")
        self.progress.start(12)
        self._log(f"Launching {len(models)} model(s) across {len(tasks)} mission(s).", "accent")
        threading.Thread(target=self._run_worker, args=(models, tasks, self.turns_var.get(), self.tokens_var.get()), daemon=True).start()

    def _run_worker(self, models: list[str], tasks: list[dict[str, Any]], max_turns: int, max_tokens: int) -> None:
        try:
            sources = runner.parse_source_overrides([])
            run_results: list[dict[str, Any]] = []
            for model in models:
                client = runner.LMStudioClient(self.api_var.get().strip(), model, max_tokens)
                for task in tasks:
                    self.events.put(("log", (f"{model} -> {task['id']}", "accent")))
                    runner.prepare_repositories(sources, [task["repo"]])

                    def on_event(event: dict[str, Any], model_name: str = model, task_id: str = task["id"]) -> None:
                        self.events.put(("turn", (model_name, task_id, event)))

                    result = runner.run_task(client, task, runner.WORKSPACE_ROOT / task["repo"], max_turns, on_event=on_event)
                    run_results.append(result)
                    self.events.put(("result", result))
            output = runner.save_results(self.api_var.get().strip(), run_results)
            self.events.put(("run_done", output))
        except (runner.BenchmarkError, OSError, ValueError) as error:
            self.events.put(("error", str(error)))
        finally:
            self.events.put(("busy_done", None))

    def _set_busy(self, busy: bool, status: str = "READY FOR LIFTOFF") -> None:
        self.busy = busy
        self.status_var.set(status)
        state = "disabled" if busy else "normal"
        self.run_button.configure(state=state)
        self.prepare_button.configure(state=state)
        self.refresh_button.configure(state=state)
        if not busy:
            self.progress.stop()

    def _log(self, message: str, tag: str = "") -> None:
        self.log_text.configure(state="normal")
        self.log_text.insert("end", f"[{self._clock()}] {message}\n", tag)
        self.log_text.see("end")
        self.log_text.configure(state="disabled")

    @staticmethod
    def _clock() -> str:
        import datetime

        return datetime.datetime.now().strftime("%H:%M:%S")

    def _drain_events(self) -> None:
        try:
            while True:
                kind, payload = self.events.get_nowait()
                if kind == "models":
                    self.model_list.delete(0, "end")
                    for model in payload:
                        self.model_list.insert("end", model)
                    if payload:
                        self.model_list.selection_set(0)
                    self.model_count_var.set(str(len(payload)))
                    self._update_model_selection()
                    self._log(f"Found {len(payload)} model(s).", "good")
                elif kind == "models_done":
                    self.refresh_button.configure(state="normal")
                elif kind == "log":
                    self._log(payload[0], payload[1])
                elif kind == "turn":
                    model, task, event = payload
                    action = event.get("action") or "invalid JSON"
                    self.current_var.set(f"{model} / {task} / turn {event['turn']}: {action}")
                    self._log(f"{task}: turn {event['turn']} requested {action}")
                elif kind == "result":
                    self.results.append(payload)
                    passed = payload["rubric"]["passed"]
                    status = "PASS" if passed else "MISS"
                    item = self.result_tree.insert("", "end", values=(payload["model"], payload["task_id"], status, f"{payload['elapsed_seconds']}s", payload["turns_used"], len(payload["changed_files"])))
                    if passed:
                        self.result_tree.item(item, tags=("pass",))
                    self.result_tree.tag_configure("pass", foreground=COLORS["lime"])
                    count = len(self.results)
                    passed_count = sum(item["rubric"]["passed"] for item in self.results)
                    self.pass_count_var.set(f"{passed_count} / {count}")
                    self._log(f"{payload['task_id']}: {status} in {payload['elapsed_seconds']}s", "good" if passed else "warn")
                elif kind == "prepare_done":
                    self._log(f"Prepared {len(payload)} disposable project copy/copies.", "good")
                elif kind == "run_done":
                    self.current_var.set(f"Results saved to {payload}")
                    self._log(f"Run complete. Results saved to {payload}", "good")
                elif kind == "error":
                    self._log(payload, "warn")
                    self.status_var.set("CHECK LM STUDIO / SETTINGS")
                elif kind == "busy_done":
                    self._set_busy(False, "READY FOR LIFTOFF")
        except queue.Empty:
            pass
        self.after(100, self._drain_events)

    def _show_result_detail(self, _event: Any = None) -> None:
        selection = self.result_tree.selection()
        if not selection:
            return
        values = self.result_tree.item(selection[0], "values")
        if not values:
            return
        for result in self.results:
            if result["model"] == values[0] and result["task_id"] == values[1]:
                rubric = result["rubric"]
                missing = [term for check in rubric["checks"] for term in check.get("missing_terms", [])]
                detail = f"{values[0]} | {values[1]} | changed: {', '.join(result['changed_files']) or 'none'}"
                if missing:
                    detail += f" | missing rubric terms: {', '.join(missing)}"
                self.detail_var.set(detail)
                break

    def open_results(self) -> None:
        runner.RESULT_ROOT.mkdir(parents=True, exist_ok=True)
        if sys.platform == "win32":
            os.startfile(str(runner.RESULT_ROOT))
        elif sys.platform == "darwin":
            subprocess.Popen(["open", str(runner.RESULT_ROOT)])
        else:
            subprocess.Popen(["xdg-open", str(runner.RESULT_ROOT)])


if __name__ == "__main__":
    app = BenchmarkApp()
    app.mainloop()
