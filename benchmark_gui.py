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
from tkinter import filedialog, messagebox, ttk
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
        self.quality_history: list[dict[str, Any]] = []
        self.speed_history: list[dict[str, Any]] = []
        self.loaded_history_files: set[Path] = set()
        self.displayed_history_files: set[Path] = set()
        self.row_details: dict[str, tuple[str, dict[str, Any]]] = {}
        self.table_records: list[tuple[str, dict[str, Any]]] = []
        self.model_filter_vars: dict[str, tk.BooleanVar] = {}
        self.total_time_filter_var = tk.BooleanVar(value=True)
        self.busy = False
        self.api_var = tk.StringVar(value=runner.DEFAULT_API_BASE)
        self.turns_var = tk.IntVar(value=16)
        self.tokens_var = tk.IntVar(value=2048)
        self.speed_repo_var = tk.StringVar(value="openrepairhub")
        self.status_var = tk.StringVar(value="READY FOR LIFTOFF")
        self.model_count_var = tk.StringVar(value="0")
        self.model_selection_var = tk.StringVar(value="0 selected")
        self.task_count_var = tk.StringVar(value=str(len(self.tasks)))
        self.pass_count_var = tk.StringVar(value="0 / 0")
        self.current_var = tk.StringVar(value="No run in progress")
        self.detail_var = tk.StringVar(value="Select a result row for details")
        self.response_stream_key: str | None = None

        self._configure_styles()
        self._build_layout()
        self._draw_chart()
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
        sidebar_shell = tk.Frame(self, bg=COLORS["bg"], padx=12, pady=0, width=350)
        sidebar_shell.grid(row=1, column=0, sticky="nswe")
        sidebar_shell.grid_propagate(False)
        sidebar_shell.grid_rowconfigure(0, weight=1)
        sidebar_shell.grid_columnconfigure(0, weight=1)

        sidebar_canvas = tk.Canvas(sidebar_shell, bg=COLORS["bg"], highlightthickness=0, bd=0)
        sidebar_canvas.grid(row=0, column=0, sticky="nswe")
        sidebar_scroll = ttk.Scrollbar(sidebar_shell, orient="vertical", command=sidebar_canvas.yview)
        sidebar_scroll.grid(row=0, column=1, sticky="ns")
        sidebar_canvas.configure(yscrollcommand=sidebar_scroll.set)

        sidebar = tk.Frame(sidebar_canvas, bg=COLORS["bg"], padx=0, pady=24)
        sidebar_window = sidebar_canvas.create_window((0, 0), window=sidebar, anchor="nw")

        def resize_sidebar(event: tk.Event) -> None:
            sidebar_canvas.itemconfigure(sidebar_window, width=event.width)

        def update_sidebar_scrollregion(_event: tk.Event) -> None:
            sidebar_canvas.configure(scrollregion=sidebar_canvas.bbox("all"))

        def enable_sidebar_wheel(_event: tk.Event) -> None:
            sidebar_canvas.bind_all("<MouseWheel>", lambda event: sidebar_canvas.yview_scroll(-int(event.delta / 120), "units"))

        def disable_sidebar_wheel(_event: tk.Event) -> None:
            sidebar_canvas.unbind_all("<MouseWheel>")

        sidebar_canvas.bind("<Configure>", resize_sidebar)
        sidebar.bind("<Configure>", update_sidebar_scrollregion)
        sidebar_canvas.bind("<Enter>", enable_sidebar_wheel)
        sidebar_canvas.bind("<Leave>", disable_sidebar_wheel)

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
        tk.Label(settings, text="REPO CONTEXT FOR QUICK TEST", bg=COLORS["panel"], fg=COLORS["muted"], font=("Segoe UI", 8, "bold")).pack(anchor="w", pady=(11, 4))
        self.speed_repo_combo = ttk.Combobox(settings, textvariable=self.speed_repo_var, values=["openrepairhub", "quantumFirmware", "stellarLasers"], state="readonly", font=("Consolas", 9))
        self.speed_repo_combo.pack(fill="x")
        tk.Label(settings, text="Copied and prepared before timing starts", bg=COLORS["panel"], fg=COLORS["muted"], font=("Segoe UI", 8)).pack(anchor="w", pady=(3, 0))

        self.prepare_button = self._button(sidebar, "PREPARE COPIES", self._prepare, COLORS["panel_2"], outline=COLORS["blue"])
        self.prepare_button.pack(fill="x", pady=(0, 8))
        self.run_button = self._button(sidebar, "START BENCHMARK", self._start_run, COLORS["cyan"], text_color=COLORS["ink"])
        self.run_button.pack(fill="x")
        self.speed_button = self._button(sidebar, "QUICK SPEED TEST", self._start_speed_test, COLORS["coral"], text_color=COLORS["ink"])
        self.speed_button.pack(fill="x", pady=(8, 0))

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

        telemetry = tk.PanedWindow(workspace, orient="horizontal", bg=COLORS["border"], bd=0, sashwidth=5, relief="flat")
        telemetry.grid(row=2, column=0, sticky="nswe", pady=(0, 12))
        log_panel = self._panel(telemetry, "Mission log", "Actions and run status", grid_layout=True)
        telemetry.add(log_panel, stretch="always", minsize=240)
        response_panel = self._panel(telemetry, "Live response feed", "Raw model replies, newest at bottom", grid_layout=True)
        telemetry.add(response_panel, stretch="always", minsize=300)
        log_panel.grid_rowconfigure(2, weight=1)
        log_panel.grid_columnconfigure(0, weight=1)
        self.log_text = tk.Text(log_panel, height=9, bg=COLORS["ink"], fg=COLORS["muted"], insertbackground=COLORS["cyan"], relief="flat", borderwidth=0, padx=12, pady=10, wrap="word", font=("Consolas", 9), state="disabled")
        self.log_text.grid(row=2, column=0, sticky="nswe")
        self.log_text.tag_configure("good", foreground=COLORS["lime"])
        self.log_text.tag_configure("accent", foreground=COLORS["cyan"])
        self.log_text.tag_configure("warn", foreground=COLORS["coral"])
        response_panel.grid_rowconfigure(2, weight=1)
        response_panel.grid_columnconfigure(0, weight=1)
        self.response_text = tk.Text(response_panel, height=9, bg=COLORS["ink"], fg=COLORS["text"], insertbackground=COLORS["cyan"], relief="flat", borderwidth=0, padx=12, pady=10, wrap="word", font=("Consolas", 9), state="disabled")
        self.response_text.grid(row=2, column=0, sticky="nswe")
        self.response_text.tag_configure("header", foreground=COLORS["cyan"], font=("Consolas", 9, "bold"))
        self.response_text.tag_configure("speed", foreground=COLORS["coral"], font=("Consolas", 9, "bold"))

        results_tabs = ttk.Notebook(workspace)
        results_tabs.grid(row=3, column=0, sticky="nswe")
        result_tab = tk.Frame(results_tabs, bg=COLORS["bg"])
        result_tab.grid_rowconfigure(0, weight=1)
        result_tab.grid_columnconfigure(0, weight=1)
        chart_tab = tk.Frame(results_tabs, bg=COLORS["bg"])
        chart_tab.grid_rowconfigure(2, weight=1)
        chart_tab.grid_columnconfigure(0, weight=1)
        results_tabs.add(result_tab, text="RESULTS TABLE")
        results_tabs.add(chart_tab, text="COMPARE MODELS")

        result_panel = self._panel(result_tab, "Run results", "Select a row to inspect the outcome", grid_layout=True)
        result_panel.grid(row=0, column=0, sticky="nswe")
        result_panel.grid_rowconfigure(2, weight=1)
        result_panel.grid_columnconfigure(0, weight=1)
        self._button(result_panel, "LOAD DATA", self.load_data, COLORS["panel_2"], COLORS["cyan"], compact=True, outline=COLORS["border"]).grid(row=0, column=1, sticky="e")
        self._button(result_panel, "OPEN FOLDER", self.open_results, COLORS["panel_2"], COLORS["cyan"], compact=True, outline=COLORS["border"]).grid(row=0, column=2, sticky="e", padx=(6, 0))
        columns = ("model", "task", "status", "time", "turns", "prompt", "generation", "detail")
        self.result_tree = ttk.Treeview(result_panel, columns=columns, show="headings", style="Arena.Treeview", selectmode="browse")
        headings = {"model": "MODEL", "task": "MISSION", "status": "TYPE", "time": "TIME", "turns": "TOKENS / TURNS", "prompt": "PROMPT TOK/S", "generation": "GEN TOK/S", "detail": "DETAIL"}
        widths = {"model": 160, "task": 175, "status": 70, "time": 65, "turns": 95, "prompt": 85, "generation": 80, "detail": 100}
        for column in columns:
            self.result_tree.heading(column, text=headings[column])
            self.result_tree.column(column, width=widths[column], anchor="w")
        self.result_tree.grid(row=2, column=0, sticky="nswe")
        result_scroll = ttk.Scrollbar(result_panel, orient="vertical", command=self.result_tree.yview)
        result_scroll.grid(row=2, column=1, sticky="ns")
        self.result_tree.configure(yscrollcommand=result_scroll.set)
        self.result_tree.bind("<<TreeviewSelect>>", self._show_result_detail)

        self.detail_label = tk.Label(result_panel, textvariable=self.detail_var, bg=COLORS["panel"], fg=COLORS["muted"], anchor="w", font=("Consolas", 8))
        self.detail_label.grid(row=3, column=0, columnspan=3, sticky="ew", pady=(9, 0))

        filter_view = tk.Frame(chart_tab, bg=COLORS["panel"], highlightbackground=COLORS["border"], highlightthickness=1, height=100)
        filter_view.grid(row=0, column=0, sticky="ew", pady=(0, 8))
        filter_view.grid_propagate(False)
        filter_view.grid_rowconfigure(0, weight=1)
        filter_view.grid_columnconfigure(0, weight=1)
        self.filter_canvas = tk.Canvas(filter_view, bg=COLORS["panel"], highlightthickness=0, bd=0, height=78)
        self.filter_canvas.grid(row=0, column=0, sticky="ew")
        filter_scroll = ttk.Scrollbar(filter_view, orient="horizontal", command=self.filter_canvas.xview)
        filter_scroll.grid(row=1, column=0, sticky="ew")
        self.filter_canvas.configure(xscrollcommand=filter_scroll.set)
        filter_content = tk.Frame(self.filter_canvas, bg=COLORS["panel"], padx=12, pady=7)
        self.filter_canvas.create_window((0, 0), window=filter_content, anchor="nw")
        filter_content.bind("<Configure>", lambda _event: self.filter_canvas.configure(scrollregion=self.filter_canvas.bbox("all")))
        filter_heading = tk.Frame(filter_content, bg=COLORS["panel"])
        filter_heading.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 4))
        tk.Label(filter_heading, text="FILTERS", bg=COLORS["panel"], fg=COLORS["text"], font=("Segoe UI", 9, "bold")).pack(side="left")
        tk.Label(filter_heading, text="Scroll horizontally for all models", bg=COLORS["panel"], fg=COLORS["muted"], font=("Segoe UI", 8)).pack(side="left", padx=(10, 0))
        self._time_filter_check = tk.Checkbutton(filter_heading, text="Total processing time bars", variable=self.total_time_filter_var, command=self._draw_chart, bg=COLORS["panel"], fg=COLORS["coral"], activebackground=COLORS["panel"], activeforeground=COLORS["coral"], selectcolor=COLORS["panel_2"], bd=0, highlightthickness=0, font=("Segoe UI", 8, "bold"))
        self._time_filter_check.pack(side="right", padx=(10, 0))
        self._button(filter_heading, "ALL MODELS", lambda: self._set_filter_group(self.model_filter_vars, True), COLORS["panel_2"], COLORS["cyan"], compact=True, outline=COLORS["border"]).pack(side="right", padx=(5, 0))
        self._button(filter_heading, "NONE", lambda: self._set_filter_group(self.model_filter_vars, False), COLORS["panel_2"], COLORS["muted"], compact=True, outline=COLORS["border"]).pack(side="right")
        tk.Label(filter_content, text="MODELS", bg=COLORS["panel"], fg=COLORS["cyan"], font=("Segoe UI", 8, "bold")).grid(row=1, column=0, sticky="nw", padx=(0, 8))
        self.model_filter_frame = tk.Frame(filter_content, bg=COLORS["panel"])
        self.model_filter_frame.grid(row=1, column=1, sticky="w")
        self._refresh_filter_controls()

        chart_toolbar = tk.Frame(chart_tab, bg=COLORS["bg"], padx=4, pady=8)
        chart_toolbar.grid(row=1, column=0, sticky="ew")
        chart_toolbar.grid_columnconfigure(1, weight=1)
        tk.Label(chart_toolbar, text="COMPARE", bg=COLORS["bg"], fg=COLORS["text"], font=("Segoe UI", 10, "bold")).grid(row=0, column=0, sticky="w")
        self.chart_metric_var = tk.StringVar(value="Quick throughput (prompt + generation)")
        self.chart_metric_combo = ttk.Combobox(chart_toolbar, textvariable=self.chart_metric_var, state="readonly", values=["Quick throughput (prompt + generation)", "Quick latency (sec)", "Quality pass rate", "Quality generation tok/s", "Quality latency (sec)"], width=32, font=("Segoe UI", 9))
        self.chart_metric_combo.grid(row=0, column=2, sticky="e")
        self.chart_metric_combo.bind("<<ComboboxSelected>>", lambda _event: self._draw_chart())
        self.chart_canvas = tk.Canvas(chart_tab, bg=COLORS["ink"], highlightbackground=COLORS["border"], highlightthickness=1, bd=0)
        self.chart_canvas.grid(row=2, column=0, sticky="nswe", padx=4, pady=(0, 4))
        chart_scroll = ttk.Scrollbar(chart_tab, orient="horizontal", command=self.chart_canvas.xview)
        chart_scroll.grid(row=3, column=0, sticky="ew", padx=4)
        self.chart_canvas.configure(xscrollcommand=chart_scroll.set)
        self.chart_canvas.bind("<Configure>", lambda _event: self._draw_chart())
        self._draw_chart()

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
        self._clear_response_feed()
        self._update_pass_metric()
        self._set_busy(True, "BENCHMARK IN FLIGHT")
        self.progress.start(12)
        self._log(f"Launching {len(models)} model(s) across {len(tasks)} mission(s).", "accent")
        threading.Thread(target=self._run_worker, args=(models, tasks, self.turns_var.get(), self.tokens_var.get(), self.api_var.get().strip()), daemon=True).start()

    def _start_speed_test(self) -> None:
        if self.busy:
            return
        models = self._selected_models()
        if not models:
            messagebox.showinfo("No model selected", "Refresh the model list and select at least one model.")
            return
        self._clear_response_feed()
        self._set_busy(True, "QUICK SPEED TEST IN FLIGHT")
        self.progress.start(12)
        self._log(f"Speed test: {len(models)} selected model(s), 3 context sizes each.", "accent")
        self._log(f"Repository-scale context: {self.speed_repo_var.get()} (copy and warm-up are not timed).", "accent")
        threading.Thread(target=self._speed_worker, args=(models, self.speed_repo_var.get(), self.api_var.get().strip()), daemon=True).start()

    def _run_worker(self, models: list[str], tasks: list[dict[str, Any]], max_turns: int, max_tokens: int, api_base: str) -> None:
        try:
            sources = runner.parse_source_overrides([])
            run_results: list[dict[str, Any]] = []
            for model in models:
                client = runner.LMStudioClient(api_base, model, max_tokens)
                for task in tasks:
                    self.events.put(("log", (f"{model} -> {task['id']}", "accent")))
                    runner.prepare_repositories(sources, [task["repo"]])

                    def on_event(event: dict[str, Any], model_name: str = model, task_id: str = task["id"]) -> None:
                        self.events.put(("turn", (model_name, task_id, event)))

                    def on_delta(delta: str, model_name: str = model, task_id: str = task["id"]) -> None:
                        self.events.put(("delta", (model_name, task_id, delta)))

                    result = runner.run_task(client, task, runner.WORKSPACE_ROOT / task["repo"], max_turns, on_event=on_event, on_delta=on_delta)
                    run_results.append(result)
                    self.events.put(("result", result))
            output = runner.save_results(api_base, run_results)
            self.events.put(("run_done", output))
        except (runner.BenchmarkError, OSError, ValueError) as error:
            self.events.put(("error", str(error)))
        finally:
            self.events.put(("busy_done", None))

    def _speed_worker(self, models: list[str], repo_name: str, api_base: str) -> None:
        try:
            speed_results: list[dict[str, Any]] = []
            sources = runner.parse_source_overrides([])
            runner.prepare_repositories(sources, [repo_name])
            workspace = runner.WORKSPACE_ROOT / repo_name
            probe = runner.LMStudioClient(api_base, models[0], 128)
            context_length, context_meta = probe.shared_context_length(models)
            self.events.put(("log", (f"Shared context target: {context_length:,} tokens ({context_meta['source']}).", "accent")))
            self.events.put(("log", (f"Building text-only context from {repo_name}...", "accent")))
            repository_char_budget = max(1_000, int((context_length - 1_024) * 2.5))
            repository_context = runner.build_repository_context(workspace, max_chars=repository_char_budget)
            self.events.put(("log", (f"Repository context ready: {len(repository_context):,} characters (~{len(repository_context) // 4:,} tokens).", "good")))
            for model in models:
                self.events.put(("log", (f"Speed testing {model}...", "accent")))
                client = runner.LMStudioClient(api_base, model, 128)

                def on_event(event: dict[str, Any], model_name: str = model) -> None:
                    if event.get("type") == "speed_delta":
                        self.events.put(("speed_delta", (model_name, event)))
                    else:
                        self.events.put(("speed_turn", (model_name, event)))

                result = runner.run_speed_test(client, repository_context, repo_name, context_length=context_length, on_event=on_event)
                speed_results.append(result)
                self.events.put(("speed_result", result))
            output = runner.save_speed_results(api_base, speed_results)
            self.events.put(("speed_done", output))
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
        self.speed_button.configure(state=state)
        self.speed_repo_combo.configure(state="disabled" if busy else "readonly")
        self.refresh_button.configure(state=state)
        if not busy:
            self.progress.stop()

    def _log(self, message: str, tag: str = "") -> None:
        self.log_text.configure(state="normal")
        self.log_text.insert("end", f"[{self._clock()}] {message}\n", tag)
        self.log_text.see("end")
        self.log_text.configure(state="disabled")

    def _clear_response_feed(self) -> None:
        self.response_stream_key = None
        self.response_text.configure(state="normal")
        self.response_text.delete("1.0", "end")
        self.response_text.configure(state="disabled")

    def _feed_response(self, header: str, content: str, tag: str = "") -> None:
        self.response_text.configure(state="normal")
        self.response_text.insert("end", f"{header}\n", tag or "header")
        self.response_text.insert("end", content.strip() + "\n\n")
        line_count = int(self.response_text.index("end-1c").split(".")[0])
        if line_count > 1200:
            self.response_text.delete("1.0", "200.0")
        self.response_text.see("end")
        self.response_text.configure(state="disabled")

    def _append_stream(self, key: str, header: str, delta: str, tag: str = "") -> None:
        self.response_text.configure(state="normal")
        if key != self.response_stream_key:
            if self.response_stream_key is not None:
                self.response_text.insert("end", "\n\n")
            self.response_text.insert("end", header + "\n", tag or "header")
            self.response_stream_key = key
        self.response_text.insert("end", delta)
        line_count = int(self.response_text.index("end-1c").split(".")[0])
        if line_count > 1200:
            self.response_text.delete("1.0", "200.0")
        self.response_text.see("end")
        self.response_text.configure(state="disabled")

    def load_data(self) -> None:
        runner.RESULT_ROOT.mkdir(parents=True, exist_ok=True)
        paths = filedialog.askopenfilenames(
            parent=self,
            title="Load benchmark result files",
            initialdir=str(runner.RESULT_ROOT),
            filetypes=[("Benchmark JSON", "benchmark_*.json speed_*.json"), ("JSON files", "*.json"), ("All files", "*.*")],
        )
        if not paths:
            return
        loaded_count = 0
        displayed_count = 0
        for raw_path in paths:
            path = Path(raw_path).resolve()
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError) as error:
                self._log(f"Could not load {path.name}: {error}", "warn")
                continue
            if path not in self.loaded_history_files:
                self.quality_history.extend(data.get("results", []))
                self.speed_history.extend(data.get("speed_tests", []))
                self.loaded_history_files.add(path)
                loaded_count += 1
            if path not in self.displayed_history_files:
                for result in data.get("results", []):
                    self._insert_quality_row(result)
                for result in data.get("speed_tests", []):
                    self._insert_speed_rows(result)
                self.displayed_history_files.add(path)
                displayed_count += 1
        self._update_pass_metric()
        self._draw_chart()
        self._log(f"Loaded {loaded_count} new file(s); displayed {displayed_count} file(s).", "good")

    def _insert_quality_row(self, payload: dict[str, Any]) -> None:
        self.table_records.append(("quality", payload))
        self._refresh_filter_controls()
        self._rebuild_results_table()

    def _insert_speed_rows(self, payload: dict[str, Any]) -> None:
        for test in payload.get("tests", []):
            self.table_records.append(("speed", {"model": payload.get("model", "unknown"), "warmup_elapsed_seconds": payload.get("warmup_elapsed_seconds", "n/a"), **test}))
        self._refresh_filter_controls()
        self._rebuild_results_table()

    def _refresh_filter_controls(self) -> None:
        if not hasattr(self, "model_filter_frame"):
            return
        models = sorted({payload.get("model", "unknown") for _, payload in self.table_records} | {result.get("model", "unknown") for result in self.quality_history} | {result.get("model", "unknown") for result in self.speed_history})
        old_models = {name: variable.get() for name, variable in self.model_filter_vars.items()}
        for child in self.model_filter_frame.winfo_children():
            child.destroy()
        self.model_filter_vars = {}
        if not models:
            tk.Label(self.model_filter_frame, text="No model data loaded", bg=COLORS["panel"], fg=COLORS["muted"], font=("Segoe UI", 8)).grid(row=0, column=0, sticky="w")
        for model in models:
            variable = tk.BooleanVar(value=old_models.get(model, True))
            self.model_filter_vars[model] = variable
            label = model if len(model) <= 24 else "..." + model[-21:]
            index = len(self.model_filter_vars) - 1
            tk.Checkbutton(self.model_filter_frame, text=label, variable=variable, command=self._apply_filters, bg=COLORS["panel"], fg=COLORS["text"], activebackground=COLORS["panel"], activeforeground=COLORS["text"], selectcolor=COLORS["panel_2"], bd=0, highlightthickness=0, font=("Consolas", 8)).grid(row=0, column=index, sticky="w", padx=(0, 12))

    def _model_visible(self, model: str) -> bool:
        variable = self.model_filter_vars.get(model)
        return variable is None or variable.get()

    def _row_is_visible(self, kind: str, payload: dict[str, Any]) -> bool:
        return self._model_visible(payload.get("model", "unknown"))

    def _apply_filters(self) -> None:
        self._rebuild_results_table()
        self._draw_chart()

    def _set_filter_group(self, variables: dict[str, tk.BooleanVar], value: bool) -> None:
        for variable in variables.values():
            variable.set(value)
        self._apply_filters()

    def _rebuild_results_table(self) -> None:
        if not hasattr(self, "result_tree"):
            return
        for item in self.result_tree.get_children():
            self.result_tree.delete(item)
        self.row_details.clear()
        for kind, payload in self.table_records:
            if not self._row_is_visible(kind, payload):
                continue
            if kind == "quality":
                self._render_quality_row(payload)
            else:
                self._render_speed_row(payload)

    def _render_quality_row(self, payload: dict[str, Any]) -> None:
        passed = payload.get("rubric", {}).get("passed", False)
        status = "PASS" if passed else "MISS"
        speed = payload.get("speed", {})
        item = self.result_tree.insert("", "end", values=(payload.get("model", "unknown"), payload.get("task_id", "quality"), "QUALITY", f"{payload.get('elapsed_seconds', 0)}s", payload.get("turns_used", "n/a"), "n/a", speed.get("completion_tokens_per_second", "n/a"), f"{status} / {len(payload.get('changed_files', []))} files"))
        self.row_details[item] = ("quality", payload)
        if passed:
            self.result_tree.item(item, tags=("pass",))
        self.result_tree.tag_configure("pass", foreground=COLORS["lime"])

    def _render_speed_row(self, payload: dict[str, Any]) -> None:
        prompt_speed = payload.get("prompt_tokens_per_second")
        generation_speed = payload.get("generation_tokens_per_second", payload.get("completion_tokens_per_second", "n/a"))
        item = self.result_tree.insert("", "end", values=(payload.get("model", "unknown"), f"quick / {payload.get('label', payload.get('id', 'context'))}", "SPEED", f"{payload.get('elapsed_seconds', 0)}s", payload.get("completion_tokens", "n/a"), prompt_speed if prompt_speed is not None else "n/a", generation_speed, f"{payload.get('context_tokens_estimate', 'n/a')} ctx tok"))
        self.row_details[item] = ("speed", payload)

    def _update_pass_metric(self) -> None:
        count = len(self.quality_history)
        passed_count = sum(item.get("rubric", {}).get("passed", False) for item in self.quality_history)
        self.pass_count_var.set(f"{passed_count} / {count}")

    def _draw_chart(self) -> None:
        if not hasattr(self, "chart_canvas"):
            return
        metric = self.chart_metric_var.get()
        samples: dict[str, dict[str, list[float]]] = {}
        paired_samples: dict[str, dict[str, dict[str, list[float]]]] = {}
        quick = metric.startswith("Quick")
        if metric == "Quick throughput (prompt + generation)":
            for result in self.speed_history:
                if not self._model_visible(result.get("model", "unknown")):
                    continue
                for test in result.get("tests", []):
                    model = result.get("model", "unknown")
                    group = test.get("label", test.get("id", "context"))
                    pair = paired_samples.setdefault(group, {}).setdefault(model, {"prompt": [], "generation": [], "time": []})
                    prompt = test.get("prompt_tokens_per_second")
                    generation = test.get("generation_tokens_per_second", test.get("completion_tokens_per_second"))
                    elapsed = test.get("elapsed_seconds")
                    if prompt is not None:
                        pair["prompt"].append(float(prompt))
                    if generation is not None:
                        pair["generation"].append(float(generation))
                    if elapsed is not None:
                        pair["time"].append(float(elapsed))
        elif metric == "Quality pass rate":
            for result in self.quality_history:
                if not self._model_visible(result.get("model", "unknown")):
                    continue
                samples.setdefault("Quality tasks", {}).setdefault(result.get("model", "unknown"), []).append(100.0 if result.get("rubric", {}).get("passed") else 0.0)
        elif metric == "Quality generation tok/s":
            for result in self.quality_history:
                if not self._model_visible(result.get("model", "unknown")):
                    continue
                speed = result.get("speed", {})
                value = speed.get("completion_tokens_per_second")
                if value is not None:
                    samples.setdefault("Quality tasks", {}).setdefault(result.get("model", "unknown"), []).append(float(value))
        elif metric == "Quality latency (sec)":
            for result in self.quality_history:
                if not self._model_visible(result.get("model", "unknown")):
                    continue
                if result.get("elapsed_seconds") is not None:
                    samples.setdefault("Quality tasks", {}).setdefault(result.get("model", "unknown"), []).append(float(result["elapsed_seconds"]))
        elif metric == "Quick latency (sec)":
            for result in self.speed_history:
                if not self._model_visible(result.get("model", "unknown")):
                    continue
                for test in result.get("tests", []):
                    value = test.get("elapsed_seconds")
                    if value is not None:
                        samples.setdefault(test.get("label", test.get("id", "context")), {}).setdefault(result.get("model", "unknown"), []).append(float(value))

        self.chart_canvas.delete("all")
        viewport_width = max(self.chart_canvas.winfo_width(), 520)
        chart_models = {model for group in (paired_samples if metric == "Quick throughput (prompt + generation)" else samples).values() for model in group}
        width = max(viewport_width, 320 + len(chart_models) * 90 if chart_models else viewport_width)
        height = max(self.chart_canvas.winfo_height(), 250)
        higher_is_better = "latency" not in metric.lower()
        direction = "higher is better" if higher_is_better else "lower is better"
        if metric == "Quick throughput (prompt + generation)" and self.total_time_filter_var.get():
            direction = "throughput higher; total time lower"
        chart_title = metric
        if metric == "Quick throughput (prompt + generation)" and self.total_time_filter_var.get():
            chart_title += " + total processing time"
        self.chart_canvas.create_text(18, 18, anchor="w", text=f"{chart_title}  |  {direction}", fill=COLORS["text"], font=("Segoe UI", 11, "bold"))
        self.chart_canvas.create_text(width - 20, 18, anchor="e", text="session + saved results", fill=COLORS["muted"], font=("Segoe UI", 8))
        if metric == "Quick throughput (prompt + generation)":
            if not paired_samples:
                self.chart_canvas.create_text(width / 2, height / 2, text="Run a quick speed test to populate the comparison chart", fill=COLORS["muted"], font=("Segoe UI", 10))
                self.chart_canvas.configure(scrollregion=(0, 0, width, height))
                return
            self._draw_throughput_chart(paired_samples, width, height)
            return
        if not samples:
            self.chart_canvas.create_text(width / 2, height / 2, text="Run a benchmark to populate the comparison chart", fill=COLORS["muted"], font=("Segoe UI", 10))
            self.chart_canvas.configure(scrollregion=(0, 0, width, height))
            return

        averages: dict[str, dict[str, float]] = {
            group: {model: sum(values) / len(values) for model, values in models.items() if values}
            for group, models in samples.items()
        }
        averages = {group: models for group, models in averages.items() if models}
        if not averages:
            self.chart_canvas.configure(scrollregion=(0, 0, width, height))
            return
        models = sorted({model for group in averages.values() for model in group})
        maximum = max(value for group in averages.values() for value in group.values()) or 1.0
        left = 55
        right = 22
        top = 62
        bottom = 58
        plot_width = max(160, width - left - right)
        plot_height = max(100, height - top - bottom)
        palette = [COLORS["cyan"], COLORS["blue"], COLORS["coral"], COLORS["lime"], "#c69cff", "#f6c85f"]
        legend_x = left
        for model_index, model in enumerate(models):
            color = palette[model_index % len(palette)]
            label = model if len(model) <= 22 else "..." + model[-19:]
            self.chart_canvas.create_rectangle(legend_x, 37, legend_x + 10, 47, fill=color, outline="")
            self.chart_canvas.create_text(legend_x + 15, 42, anchor="w", text=label, fill=COLORS["muted"], font=("Consolas", 8))
            legend_x += max(90, len(label) * 7 + 34)

        for fraction in (0, 0.25, 0.5, 0.75, 1):
            y = top + plot_height - plot_height * fraction
            self.chart_canvas.create_line(left, y, width - right, y, fill="#20304a", width=1)
            suffix = "%" if metric == "Quality pass rate" else ""
            self.chart_canvas.create_text(left - 8, y, anchor="e", text=f"{maximum * fraction:.0f}{suffix}", fill=COLORS["muted"], font=("Consolas", 8))

        group_width = plot_width / max(1, len(averages))
        bar_width = min(28, max(8, group_width / max(1, len(models) + 1)))
        for group_index, (group, model_values) in enumerate(averages.items()):
            group_center = left + group_width * group_index + group_width / 2
            for model_index, model in enumerate(models):
                if model not in model_values:
                    continue
                value = model_values[model]
                x = group_center + (model_index - (len(models) - 1) / 2) * bar_width
                y = top + plot_height - plot_height * value / maximum
                self.chart_canvas.create_rectangle(x - bar_width / 2 + 1, y, x + bar_width / 2 - 1, top + plot_height, fill=palette[model_index % len(palette)], outline="")
                self.chart_canvas.create_text(x, y - 5, anchor="s", text=f"{value:.0f}", fill=COLORS["text"], font=("Segoe UI", 8, "bold"))
            label = group.replace("Repository context (", "repo: ").replace(")", "") if quick else group
            if len(label) > 18:
                label = label[:16] + "..."
            self.chart_canvas.create_text(group_center, top + plot_height + 12, text=label, fill=COLORS["muted"], font=("Consolas", 8), angle=0)
        self.chart_canvas.configure(scrollregion=(0, 0, width, height))

    def _draw_throughput_chart(self, samples: dict[str, dict[str, dict[str, list[float]]]], width: int, height: int) -> None:
        models = sorted({model for group in samples.values() for model in group})
        groups = list(samples)
        averages = {
            group: {
                model: {
                    kind: (sum(values) / len(values)) if values else None
                    for kind, values in pair.items()
                }
                for model, pair in model_values.items()
            }
            for group, model_values in samples.items()
        }
        include_time = self.total_time_filter_var.get()
        throughput_values = [pair[kind] for group in averages.values() for pair in group.values() for kind in ("prompt", "generation") if pair.get(kind) is not None]
        time_values = [pair["time"] for group in averages.values() for pair in group.values() if pair.get("time") is not None]
        if not throughput_values and not (include_time and time_values):
            return
        maximum = max(throughput_values) if throughput_values else 1.0
        time_maximum = max(time_values) if time_values else 1.0
        left, right, top, bottom = 55, 22, 62, 58
        plot_width = max(160, width - left - right)
        plot_height = max(100, height - top - bottom)
        palette = [COLORS["cyan"], COLORS["blue"], COLORS["coral"], COLORS["lime"], "#c69cff", "#f6c85f"]

        legend_x = left
        for model_index, model in enumerate(models):
            color = palette[model_index % len(palette)]
            label = model if len(model) <= 19 else "..." + model[-16:]
            self.chart_canvas.create_rectangle(legend_x, 37, legend_x + 10, 47, fill=color, outline="")
            self.chart_canvas.create_text(legend_x + 15, 42, anchor="w", text=label, fill=COLORS["muted"], font=("Consolas", 8))
            legend_x += max(85, len(label) * 7 + 30)
        self.chart_canvas.create_rectangle(legend_x, 37, legend_x + 10, 47, fill=COLORS["panel_2"], outline=COLORS["muted"], stipple="gray50")
        self.chart_canvas.create_text(legend_x + 15, 42, anchor="w", text="prompt read", fill=COLORS["muted"], font=("Consolas", 8))
        legend_x += 85
        self.chart_canvas.create_rectangle(legend_x, 37, legend_x + 10, 47, fill=COLORS["panel_2"], outline=COLORS["muted"])
        self.chart_canvas.create_text(legend_x + 15, 42, anchor="w", text="generation", fill=COLORS["muted"], font=("Consolas", 8))
        if include_time:
            legend_x += 85
            self.chart_canvas.create_rectangle(legend_x, 37, legend_x + 10, 47, fill=COLORS["panel_2"], outline=COLORS["muted"], stipple="gray25")
            self.chart_canvas.create_text(legend_x + 15, 42, anchor="w", text="total time", fill=COLORS["muted"], font=("Consolas", 8))

        for fraction in (0, 0.25, 0.5, 0.75, 1):
            y = top + plot_height - plot_height * fraction
            self.chart_canvas.create_line(left, y, width - right, y, fill="#20304a", width=1)
            self.chart_canvas.create_text(left - 8, y, anchor="e", text=f"{maximum * fraction:.0f}", fill=COLORS["muted"], font=("Consolas", 8))
            if include_time:
                self.chart_canvas.create_text(width - right + 8, y, anchor="w", text=f"{time_maximum * fraction:.2f}s", fill=COLORS["muted"], font=("Consolas", 8))
        self.chart_canvas.create_text(left, top - 7, anchor="w", text="tok/s", fill=COLORS["muted"], font=("Consolas", 8))
        if include_time:
            self.chart_canvas.create_text(width - right, top - 7, anchor="e", text="seconds", fill=COLORS["muted"], font=("Consolas", 8))

        group_width = plot_width / max(1, len(groups))
        kinds = ["prompt", "generation"] + (["time"] if include_time else [])
        bar_count = max(1, len(models) * len(kinds))
        bar_width = min(24, max(6, group_width / (bar_count + 1)))
        for group_index, group in enumerate(groups):
            center = left + group_width * group_index + group_width / 2
            for kind_index, kind in enumerate(kinds):
                for model_index, model in enumerate(models):
                    pair = averages[group].get(model, {})
                    value = pair.get(kind)
                    if value is None:
                        continue
                    bar_index = kind_index * len(models) + model_index
                    x = center + (bar_index - (bar_count - 1) / 2) * bar_width
                    scale_maximum = time_maximum if kind == "time" else maximum
                    y = top + plot_height - plot_height * value / scale_maximum
                    options = {"fill": palette[model_index % len(palette)], "outline": ""}
                    if kind == "prompt":
                        options["stipple"] = "gray50"
                    elif kind == "time":
                        options["stipple"] = "gray25"
                        options["outline"] = COLORS["muted"]
                    self.chart_canvas.create_rectangle(x - bar_width / 2 + 1, y, x + bar_width / 2 - 1, top + plot_height, **options)
                    label = f"{value:.2f}s" if kind == "time" else f"{value:.0f}"
                    self.chart_canvas.create_text(x, y - 5, anchor="s", text=label, fill=COLORS["text"], font=("Segoe UI", 7, "bold"))
            label = group.replace("Repository context (", "repo: ").replace(")", "")
            if len(label) > 18:
                label = label[:16] + "..."
            self.chart_canvas.create_text(center, top + plot_height + 12, text=label, fill=COLORS["muted"], font=("Consolas", 8))
        self.chart_canvas.configure(scrollregion=(0, 0, width, height))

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
                elif kind == "delta":
                    model, task, delta = payload
                    self._append_stream(f"{model}|{task}", f"{model}  |  {task}  |  live output", delta)
                elif kind == "turn":
                    model, task, event = payload
                    action = event.get("action") or "invalid JSON"
                    self.current_var.set(f"{model} / {task} / turn {event['turn']}: {action}")
                    self._log(f"{task}: turn {event['turn']} requested {action}")
                    if not event.get("streamed"):
                        self._feed_response(f"{model}  |  {task}  |  turn {event['turn']}  |  {action}", event.get("content", ""))
                elif kind == "result":
                    self.results.append(payload)
                    self.quality_history.append(payload)
                    self._insert_quality_row(payload)
                    passed = payload["rubric"]["passed"]
                    status = "PASS" if passed else "MISS"
                    self._update_pass_metric()
                    self._log(f"{payload['task_id']}: {status} in {payload['elapsed_seconds']}s", "good" if passed else "warn")
                    self._draw_chart()
                elif kind == "speed_turn":
                    model, event = payload
                    test = event["test"]
                    self.current_var.set(f"{model} / quick speed / {test['label']}")
                    prompt_rate = test["prompt_tokens_per_second"] if test["prompt_tokens_per_second"] is not None else "n/a"
                    self._log(f"{model}: {test['label']} {test['elapsed_seconds']}s | prompt {prompt_rate} tok/s | generation {test['generation_tokens_per_second']} tok/s", "accent")
                    if not event.get("streamed"):
                        self._feed_response(f"{model}  |  QUICK SPEED  |  {test['label']}", event.get("content", ""), "speed")
                elif kind == "speed_delta":
                    model, event = payload
                    self._append_stream(f"{model}|speed|{event['test_id']}", f"{model}  |  QUICK SPEED  |  {event['test_id']}  |  live output", event.get("content", ""), "speed")
                elif kind == "speed_result":
                    self.speed_history.append(payload)
                    self._insert_speed_rows(payload)
                    self._log(f"{payload['model']}: speed test complete; warm-up took {payload['warmup_elapsed_seconds']}s and was excluded.", "good")
                    self._draw_chart()
                elif kind == "prepare_done":
                    self._log(f"Prepared {len(payload)} disposable project copy/copies.", "good")
                elif kind == "run_done":
                    result_path = Path(payload).resolve()
                    self.loaded_history_files.add(result_path)
                    self.displayed_history_files.add(result_path)
                    self.current_var.set(f"Results saved to {payload}")
                    self._log(f"Run complete. Results saved to {payload}", "good")
                elif kind == "speed_done":
                    result_path = Path(payload).resolve()
                    self.loaded_history_files.add(result_path)
                    self.displayed_history_files.add(result_path)
                    self.current_var.set(f"Speed results saved to {payload}")
                    self._log(f"Speed test complete. Results saved to {payload}", "good")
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
        record = self.row_details.get(selection[0])
        if not record:
            return
        kind, result = record
        if kind == "speed":
            prompt_rate = result.get("prompt_tokens_per_second")
            prompt_text = f"{prompt_rate} prompt tok/s" if prompt_rate is not None else "prompt tok/s unavailable"
            self.detail_var.set(f"{result['model']} | {result['label']} | context: {result['context_tokens_estimate']} tokens | {prompt_text} | {result['generation_tokens_per_second']} gen tok/s | override: {result.get('context_length_requested') or 'none'} | warm-up excluded: {result['warmup_elapsed_seconds']}s")
            return
        rubric = result["rubric"]
        missing = [term for check in rubric["checks"] for term in check.get("missing_terms", [])]
        detail = f"{result.get('model', 'unknown')} | {result.get('task_id', 'quality')} | changed: {', '.join(result.get('changed_files', [])) or 'none'} | {result.get('started_at', 'time unavailable')} -> {result.get('finished_at', 'time unavailable')}"
        if missing:
            detail += f" | missing rubric terms: {', '.join(missing)}"
        self.detail_var.set(detail)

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
