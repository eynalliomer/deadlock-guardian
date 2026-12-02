"""Sunum arayüzü: python -m deadlock_guardian.gui scenarios/deadlock.json"""

import argparse
from copy import deepcopy
from pathlib import Path
import sys
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from .detection import find_deadlocked, wait_for_graph
from .gui_graph import WaitForGraph
from .gui_metrics import decision_reason, recovery_metrics
from .recovery import HELD_WEIGHT, PRIORITY_WEIGHT, VICTIM_COUNT_WEIGHT, recover
from .risk import risk_level
from .scenario import load_scenario
from .simulation import Simulation

SCENARIO_ERRORS = (OSError, ValueError, KeyError, TypeError, IndexError, AttributeError)
BG, PANEL, INK, MUTED = "#f4f6fb", "#ffffff", "#17213b", "#58647c"
ACCENT = "#4355c7"
RISK_COLORS = {"LOW": "#167044", "MEDIUM": "#8a5900", "HIGH": "#b64a0a", "CRITICAL": "#b42332"}


class ScenarioPlayer:
    """Backend'i çağırır; oynatılmış durumların bağımsız kopyalarını tutar."""

    def __init__(self, path):
        self.path = Path(path)
        self._initial_system, self.steps = load_scenario(self.path)
        self.reset()

    @property
    def system(self):
        return self.simulation.system

    @property
    def finished(self):
        return self.step_index >= len(self.steps)

    @property
    def history(self):
        return [item["label"] for item in self._history]

    def reset(self):
        self.simulation = Simulation(deepcopy(self._initial_system))
        self.step_index = 0
        self.last_recovery = []
        self._history = []
        self.history_index = -1
        self._remember("Başlangıç")

    def _remember(self, label):
        self._history = self._history[:self.history_index + 1]
        self._history.append(deepcopy({"system": self.system, "step": self.step_index,
                                      "recovery": self.last_recovery, "label": label}))
        self.history_index = len(self._history) - 1

    def seek(self, index):
        if not isinstance(index, int) or not 0 <= index < len(self._history):
            raise ValueError("Geçersiz geçmiş adımı")
        snapshot = deepcopy(self._history[index])
        self.simulation = Simulation(snapshot["system"])
        self.step_index = snapshot["step"]
        self.last_recovery = snapshot["recovery"]
        self.history_index = index

    def previous(self):
        if not self.history_index:
            return False
        self.seek(self.history_index - 1)
        return True

    def next_step(self):
        if self.finished:
            return None
        process, action, resource, amount = self.steps[self.step_index]
        if action == "request":
            self.simulation.request(process, resource, amount)
        else:
            self.simulation.release(process, resource, amount)
        self.step_index += 1
        self._remember(f"{process} {action} {resource} ×{amount}")
        return process, action, resource, amount

    def recover(self):
        decisions = []

        def record(system, victim):
            metrics = recovery_metrics(system)
            decisions.append(deepcopy({"victim": victim, "metrics": metrics,
                "before": next(row for row in metrics["rows"] if row["name"] == victim)}))

        victims = recover(self.simulation, on_victim=record)
        if victims:
            after = recovery_metrics(self.system)
            for decision in decisions:
                decision["after"] = next(row for row in after["rows"] if row["name"] == decision["victim"])
            self.last_recovery = decisions
            self._remember("Kurtarma: " + ", ".join(victims))
        return victims


def _amounts(values):
    return ", ".join(f"{name} ×{amount}" for name, amount in values.items()) or "—"


def _term(value, contribution):
    return f"{value}  ({contribution:+d})"


class GuardianApp:
    def __init__(self, root, player):
        self.root, self.player = root, player
        self.playing = self.failed = False
        self._after_id = None
        self._timeline_sync = False
        self.selected_process = None
        self.resource_cards = {}
        self._configure_style()
        root.title("Deadlock Guardian")
        root.geometry(f"{min(1200, root.winfo_screenwidth() - 60)}x{min(900, root.winfo_screenheight() - 75)}")
        root.minsize(1000, 710)
        root.configure(background=BG)
        root.protocol("WM_DELETE_WINDOW", self.close)
        root.bind("<F11>", self.toggle_fullscreen)
        root.bind("<Escape>", lambda event: root.attributes("-fullscreen", False))
        root.bind("<Left>", self._key_previous)
        root.bind("<Right>", self._key_next)
        root.bind("<space>", self._key_play)
        body = ttk.Frame(root, padding=14, style="Guardian.TFrame")
        body.pack(fill="both", expand=True)
        body.columnconfigure(0, weight=1)
        body.rowconfigure(3, weight=3)
        body.rowconfigure(4, weight=0)
        self._header(body)
        self._controls(body)
        self._risk_panel(body)
        self._views(body)
        self._metrics_panel(body)
        self._timeline(body)
        self.status_text = tk.StringVar(root, value="Hazır · Space: oynat/duraklat · Sol/sağ: adım · F11: tam ekran")
        ttk.Label(body, textvariable=self.status_text, style="Muted.TLabel", wraplength=1100).grid(row=6, column=0, sticky="w", pady=(4, 0))
        self.refresh()

    def _configure_style(self):
        style = ttk.Style(self.root)
        style.theme_use("clam")
        style.configure("Guardian.TFrame", background=BG)
        style.configure("Card.TFrame", background=PANEL, bordercolor="#dee4ee",
                        lightcolor="#dee4ee", darkcolor="#dee4ee")
        for name, bg, color, font in (
            ("Title", BG, INK, ("Segoe UI", 20, "bold")), ("Muted", BG, MUTED, ("Segoe UI", 9)),
            ("Card", PANEL, INK, ("Segoe UI", 10)), ("CardMuted", PANEL, MUTED, ("Segoe UI", 9)),
            ("Heading", PANEL, INK, ("Segoe UI", 10, "bold"))):
            style.configure(name + ".TLabel", background=bg, foreground=color, font=font)
        style.configure("TButton", font=("Segoe UI", 9), padding=(10, 5), background=PANEL,
                        foreground=INK, bordercolor="#dee4ee", lightcolor=PANEL,
                        darkcolor=PANEL, relief="flat")
        style.map("TButton", background=[("disabled", BG), ("active", "#e9edff")],
                  foreground=[("disabled", "#929bad")])
        style.configure("Accent.TButton", background="#e9edff", foreground=ACCENT,
                        lightcolor="#e9edff", darkcolor="#e9edff")
        style.configure("TNotebook", background=BG, borderwidth=0)
        style.configure("TNotebook.Tab", background=BG, foreground=MUTED, padding=(12, 5))
        style.map("TNotebook.Tab", background=[("selected", PANEL)], foreground=[("selected", ACCENT)])
        style.configure("Guardian.TCheckbutton", background=BG, foreground=MUTED, font=("Segoe UI", 9))
        style.configure("Guardian.Treeview", background=PANEL, fieldbackground=PANEL,
                        foreground=INK, font=("Segoe UI", 9), rowheight=27)
        style.configure("Guardian.Treeview.Heading", background=BG, foreground=MUTED,
                        font=("Segoe UI", 9, "bold"), padding=(4, 5))
        style.map("Guardian.Treeview", background=[("selected", "#e9edff")], foreground=[("selected", INK)])
        style.configure("Guardian.Horizontal.TProgressbar", background=ACCENT, troughcolor=BG, thickness=4)

    @staticmethod
    def _panel(parent):
        return ttk.Frame(parent, padding=9, style="Card.TFrame", relief="solid", borderwidth=1)

    def _header(self, body):
        header = ttk.Frame(body, style="Guardian.TFrame")
        header.grid(row=0, column=0, sticky="ew", pady=(0, 8))
        header.columnconfigure(0, weight=1)
        ttk.Label(header, text="Deadlock Guardian", style="Title.TLabel").grid(row=0, column=0, sticky="w")
        self.scenario_text = tk.StringVar(self.root)
        ttk.Label(header, textvariable=self.scenario_text, style="Muted.TLabel").grid(row=1, column=0, sticky="w")
        self.open_button = ttk.Button(header, text="Senaryo aç…", command=self.open_scenario)
        self.open_button.grid(row=0, column=1, rowspan=2, padx=(8, 0))
        ttk.Button(header, text="Tam ekran · F11", command=self.toggle_fullscreen).grid(row=0, column=2, rowspan=2, padx=(8, 0))

    def _controls(self, body):
        controls = ttk.Frame(body, style="Guardian.TFrame")
        controls.grid(row=1, column=0, sticky="ew", pady=(0, 8))
        self.previous_button = ttk.Button(controls, text="Geri", command=self.previous)
        self.play_button = ttk.Button(controls, text="Oynat", command=self.toggle_play)
        self.step_button = ttk.Button(controls, text="Sonraki adım", command=self.next_step)
        self.reset_button = ttk.Button(controls, text="Başa dön", command=self.reset)
        self.recover_button = ttk.Button(controls, text="Deadlock'u kurtar", command=self.recover, style="Accent.TButton")
        for column, button in enumerate((self.previous_button, self.play_button, self.step_button, self.reset_button, self.recover_button)):
            button.grid(row=0, column=column, padx=(0, 7))
        ttk.Label(controls, text="Aralık (ms):", style="Muted.TLabel").grid(row=0, column=5, padx=(10, 4))
        self.interval = tk.StringVar(self.root, value="3500")
        ttk.Combobox(controls, textvariable=self.interval, values=(2000, 3000, 3500, 5000), width=5, state="readonly").grid(row=0, column=6)
        self.motion = tk.BooleanVar(self.root, value=True)
        ttk.Checkbutton(controls, text="Işık animasyonu", variable=self.motion,
            command=lambda: self.graph.set_motion(self.motion.get()), style="Guardian.TCheckbutton").grid(row=0, column=7, padx=(12, 0))

    def _risk_panel(self, body):
        panel = self._panel(body)
        panel.grid(row=2, column=0, sticky="ew", pady=(0, 8))
        panel.columnconfigure(0, weight=1)
        self.risk_label = ttk.Label(panel, font=("Segoe UI", 13, "bold"), style="Card.TLabel")
        self.risk_label.grid(row=0, column=0, sticky="w")
        self.progress_text = tk.StringVar(self.root)
        ttk.Label(panel, textvariable=self.progress_text, style="CardMuted.TLabel").grid(row=0, column=1, sticky="e")
        self.reason_text, self.deadlock_text = tk.StringVar(self.root), tk.StringVar(self.root)
        ttk.Label(panel, textvariable=self.reason_text, style="Card.TLabel", wraplength=850).grid(row=1, column=0, sticky="w")
        ttk.Label(panel, textvariable=self.deadlock_text, style="CardMuted.TLabel").grid(row=1, column=1, sticky="e", padx=(8, 0))
        self.progress_bar = ttk.Progressbar(panel, mode="determinate", style="Guardian.Horizontal.TProgressbar")
        self.progress_bar.grid(row=2, column=0, columnspan=2, sticky="ew", pady=(5, 0))

    def _views(self, body):
        self.views = ttk.Notebook(body)
        self.views.grid(row=3, column=0, sticky="nsew", pady=(0, 8))
        presentation = ttk.Frame(self.views, padding=8, style="Guardian.TFrame")
        self.views.add(presentation, text="Sunum modu")
        presentation.columnconfigure(0, weight=3)
        presentation.columnconfigure(1, weight=2)
        presentation.rowconfigure(0, weight=1)
        panel = self._panel(presentation)
        panel.grid(row=0, column=0, sticky="nsew", padx=(0, 8))
        panel.columnconfigure(0, weight=1)
        panel.rowconfigure(1, weight=1)
        ttk.Label(panel, text="Canlı bekleme grafı", style="Heading.TLabel").grid(row=0, column=0, sticky="w")
        self.graph = WaitForGraph(panel, on_select=self.select_process)
        self.graph.grid(row=1, column=0, sticky="nsew")
        self.node_detail_text = tk.StringVar(self.root, value="Ok: bekleyen → kaynağı tutan. Ayrıntı için process'e tıklayın.")
        ttk.Label(panel, textvariable=self.node_detail_text, wraplength=620, style="CardMuted.TLabel").grid(row=2, column=0, sticky="w")
        side = ttk.Frame(presentation, style="Guardian.TFrame")
        side.grid(row=0, column=1, sticky="nsew")
        side.columnconfigure(0, weight=1)
        side.rowconfigure(0, weight=1)
        events = self._panel(side)
        events.grid(row=0, column=0, sticky="nsew", pady=(0, 8))
        events.columnconfigure(0, weight=1)
        events.rowconfigure(1, weight=1)
        ttk.Label(events, text="Olay akışı", style="Heading.TLabel").grid(row=0, column=0, sticky="w")
        self.log_text = self._text(events, row=1, height=4)
        self.cards_frame = self._panel(side)
        self.cards_frame.grid(row=1, column=0, sticky="ew")
        self.cards_frame.columnconfigure(0, weight=1)
        self.cards_frame.columnconfigure(1, weight=1)
        ttk.Label(self.cards_frame, text="Kaynak kullanımı · FIFO", style="Heading.TLabel").grid(row=0, column=0, columnspan=2, sticky="w", pady=(0, 3))
        detail = ttk.Frame(self.views, padding=8, style="Guardian.TFrame")
        self.views.add(detail, text="Analiz modu")
        detail.columnconfigure(0, weight=3)
        detail.columnconfigure(1, weight=2)
        detail.rowconfigure(0, weight=1)
        processes, resources = self._panel(detail), self._panel(detail)
        processes.grid(row=0, column=0, sticky="nsew", padx=(0, 8))
        resources.grid(row=0, column=1, sticky="nsew")
        self.process_table = self._table(processes, (
            ("name", "Process", 65), ("state", "Durum", 100), ("held", "Tuttuğu", 110),
            ("waiting", "Beklediği", 110), ("priority", "Öncelik", 55), ("victims", "Kurban", 55)), height=3)
        self.resource_table = self._table(resources, (("name", "Kaynak", 60), ("total", "Toplam", 55),
            ("free", "Boş", 45), ("queue", "Bekleme sırası", 140)), height=3)
        for state, color in (("RUNNING", "#167044"), ("WAITING", "#8a5900"), ("TERMINATED", MUTED)):
            self.process_table.tag_configure(state, foreground=color)
        details = ttk.Notebook(detail)
        details.grid(row=1, column=0, columnspan=2, sticky="nsew", pady=(8, 0))
        self.graph_text = self._text_tab(details, "Bekleme ilişkileri", height=3)
        steps_frame = ttk.Frame(details, padding=4, style="Card.TFrame")
        details.add(steps_frame, text="Senaryo adımları")
        self.steps_table = self._table(steps_frame, (("number", "#", 40), ("process", "Process", 70),
            ("action", "İşlem", 90), ("resource", "Kaynak", 80), ("amount", "Adet", 55),
            ("status", "Adım durumu", 120)), height=3)

    def _metrics_panel(self, body):
        panel = self._panel(body)
        panel.grid(row=4, column=0, sticky="nsew", pady=(0, 8))
        panel.columnconfigure(0, weight=1)
        panel.rowconfigure(2, weight=1, minsize=105)
        heading = ttk.Frame(panel, style="Card.TFrame")
        heading.grid(row=0, column=0, sticky="ew")
        heading.columnconfigure(0, weight=1)
        ttk.Label(heading, text="Kurtarma kararı nasıl veriliyor?", style="Heading.TLabel").grid(row=0, column=0, sticky="w")
        self.candidate_text = tk.StringVar(self.root)
        ttk.Label(heading, textvariable=self.candidate_text, foreground=ACCENT, style="Card.TLabel").grid(row=0, column=1, sticky="e")
        self.formula_text = (f"Maliyet = {PRIORITY_WEIGHT} × öncelik − {abs(HELD_WEIGHT)} × "
                             f"tutulan toplam adet + {VICTIM_COUNT_WEIGHT} × kurban sayısı")
        ttk.Label(panel, text=self.formula_text, style="CardMuted.TLabel").grid(row=1, column=0, sticky="w", pady=(3, 5))
        frame = ttk.Frame(panel, style="Card.TFrame")
        frame.grid(row=2, column=0, sticky="nsew")
        self.recovery_table = self._table(frame, (("name", "Process", 70),
            ("priority", f"Öncelik (×{PRIORITY_WEIGHT})", 140), ("held", f"Tutulan adet (×{HELD_WEIGHT})", 160),
            ("victims", f"Kurban sayısı (×{VICTIM_COUNT_WEIGHT})", 160), ("cost", "Maliyet", 90),
            ("choice", "Seçim durumu", 160)), height=2)
        self.recovery_table.tag_configure("candidate", background="#e9edff", foreground=ACCENT)
        self.recovery_table.tag_configure("terminated", foreground=MUTED)
        self.recovery_reason_text, self.recovery_history_text = tk.StringVar(self.root), tk.StringVar(self.root)
        ttk.Label(panel, textvariable=self.recovery_reason_text, style="CardMuted.TLabel", wraplength=1100).grid(row=3, column=0, sticky="w", pady=(5, 0))
        self.recovery_history_label = ttk.Label(panel, textvariable=self.recovery_history_text,
                                                style="Card.TLabel", wraplength=1100)
        self.recovery_history_label.grid(row=4, column=0, sticky="w")

    def _timeline(self, body):
        panel = ttk.Frame(body, style="Guardian.TFrame")
        panel.grid(row=5, column=0, sticky="ew")
        panel.columnconfigure(1, weight=1)
        ttk.Label(panel, text="Adım zaman çizelgesi", style="Muted.TLabel").grid(row=0, column=0, padx=(0, 10))
        self.timeline = ttk.Scale(panel, from_=0, to=1, command=self._seek_timeline)
        self.timeline.grid(row=0, column=1, sticky="ew")
        self.history_text = tk.StringVar(self.root)
        ttk.Label(panel, textvariable=self.history_text, style="Muted.TLabel").grid(row=0, column=2, padx=(10, 0))
        self.next_text = tk.StringVar(self.root)
        ttk.Label(panel, textvariable=self.next_text, style="Muted.TLabel").grid(row=1, column=0, columnspan=3, sticky="w")

    @staticmethod
    def _table(parent, columns, height=4):
        parent.columnconfigure(0, weight=1)
        parent.rowconfigure(0, weight=1)
        table = ttk.Treeview(parent, columns=[c[0] for c in columns], show="headings", height=height, style="Guardian.Treeview")
        for name, title, width in columns:
            table.heading(name, text=title)
            table.column(name, width=width, minwidth=45)
        vertical = ttk.Scrollbar(parent, orient="vertical", command=table.yview)
        horizontal = ttk.Scrollbar(parent, orient="horizontal", command=table.xview)
        table.configure(yscrollcommand=vertical.set, xscrollcommand=horizontal.set)
        table.grid(row=0, column=0, sticky="nsew")
        vertical.grid(row=0, column=1, sticky="ns")
        horizontal.grid(row=1, column=0, sticky="ew")
        return table

    @staticmethod
    def _text(parent, row=0, height=4):
        text = tk.Text(parent, height=height, wrap="word", state="disabled", background=PANEL,
                       foreground=INK, relief="flat", font=("Consolas", 9), borderwidth=0)
        scrollbar = ttk.Scrollbar(parent, command=text.yview)
        text.configure(yscrollcommand=scrollbar.set)
        text.grid(row=row, column=0, sticky="nsew", pady=(4, 0))
        scrollbar.grid(row=row, column=1, sticky="ns")
        return text

    @classmethod
    def _text_tab(cls, notebook, title, height=4):
        frame = ttk.Frame(notebook, padding=4, style="Card.TFrame")
        notebook.add(frame, text=title)
        frame.columnconfigure(0, weight=1)
        frame.rowconfigure(0, weight=1)
        return cls._text(frame, height=height)

    @staticmethod
    def _set_text(widget, value):
        widget.configure(state="normal")
        widget.delete("1.0", "end")
        widget.insert("1.0", value)
        widget.configure(state="disabled")

    @staticmethod
    def _clear(table):
        for item in table.get_children():
            table.delete(item)

    def _refresh_resources(self):
        system = self.player.system
        if set(self.resource_cards) != set(system.resources):
            for frame, *_ in self.resource_cards.values():
                frame.destroy()
            self.resource_cards = {}
            for i, name in enumerate(system.resources):
                frame = ttk.Frame(self.cards_frame, style="Card.TFrame")
                frame.grid(row=i // 2 + 1, column=i % 2, sticky="ew", padx=(0, 8), pady=3)
                title, info = tk.StringVar(self.root), tk.StringVar(self.root)
                ttk.Label(frame, textvariable=title, style="Card.TLabel").pack(anchor="w")
                bar = ttk.Progressbar(frame, mode="determinate", style="Guardian.Horizontal.TProgressbar")
                bar.pack(fill="x", pady=3)
                ttk.Label(frame, textvariable=info, style="CardMuted.TLabel", wraplength=210).pack(anchor="w")
                self.resource_cards[name] = (frame, title, info, bar)
        for resource in system.resources.values():
            _, title, info, bar = self.resource_cards[resource.name]
            used = resource.total - system.available(resource.name)
            holders = ", ".join(p.name for p in system.processes.values() if p.held.get(resource.name)) or "Yok"
            queue = " → ".join(system.queues[resource.name]) or "Boş"
            title.set(f"{resource.name} · {used}/{resource.total} kullanılıyor")
            info.set(f"Sahip: {holders} · Sıra: {queue}")
            bar.configure(maximum=max(1, resource.total), value=used)

    def _refresh_metrics(self):
        metrics = recovery_metrics(self.player.system)
        self._clear(self.recovery_table)
        self.candidate_text.set(f"Kurban adayı: {metrics['candidate']}" if metrics["candidate"] else
                                "Kurtarma tamamlandı" if self.player.last_recovery else "Seçim bekleniyor")
        for row in metrics["rows"]:
            candidate = row["name"] == metrics["candidate"]
            label = ("Seçilecek kurban" if candidate else "Sonlandırıldı" if row["terminated"] else
                     "Deadlock'ta" if row["eligible"] else "Aday değil")
            tag = "candidate" if candidate else "terminated" if row["terminated"] else ""
            self.recovery_table.insert("", "end", iid="metric:" + row["name"], values=(row["name"],
                _term(row["priority"], row["priority_part"]), _term(row["held_total"], row["held_part"]),
                _term(row["victim_count"], row["history_part"]), row["cost"], label), tags=(tag,))
        self.recovery_reason_text.set(decision_reason(metrics))
        history = []
        for decision in self.player.last_recovery:
            before, after = decision["before"], decision["after"]
            scores = ", ".join(f"{r['name']}={r['cost']}" for r in decision["metrics"]["rows"] if r["eligible"])
            history.append(f"Son karar: {decision['victim']} ({scores}). Kurban sayısı "
                f"{before['victim_count']} → {after['victim_count']}; maliyet {before['cost']} → {after['cost']}. "
                + decision_reason(decision["metrics"]))
        self.recovery_history_text.set("\n".join(history))

    @staticmethod
    def _held_now(system):
        return {name: dict(p.held) for name, p in system.processes.items()}

    def _animate_changes(self, before, requester=None, resource=None, caption=""):
        """Önceki ve sonraki tutulan kaynakları karşılaştırıp uçan çipleri başlatır."""
        system = self.player.system
        changes = []
        for name, p in system.processes.items():
            old = before.get(name, {})
            for r in set(old) | set(p.held):
                if p.held.get(r, 0) > old.get(r, 0):
                    changes.append((name, r, "alındı"))
                elif p.held.get(r, 0) < old.get(r, 0):
                    changes.append((name, r, "bırakıldı"))
        if requester in system.processes and resource in system.processes[requester].waiting_for:
            changes.append((requester, resource, "bekliyor"))
        if changes:
            self.graph.play_step(changes, caption)
        else:
            self.graph.clear_step()

    def refresh(self):
        player, system = self.player, self.player.system
        deadlocked = find_deadlocked(system)
        level, reason = risk_level(system, deadlocked)
        self.scenario_text.set(f"{player.path.name} · {len(system.processes)} process · {len(system.resources)} kaynak · {len(player.steps)} adım")
        self.root.title(f"Deadlock Guardian — {player.path.name}")
        self.risk_label.configure(text=f"Risk: {level}", foreground=RISK_COLORS[level])
        self.reason_text.set(reason)
        self.deadlock_text.set("Deadlock: " + (", ".join(deadlocked) or "Yok"))
        self.progress_text.set(f"Adım: {player.step_index} / {len(player.steps)}")
        self.progress_bar.configure(maximum=max(1, len(player.steps)), value=player.step_index)
        if player.finished:
            self.next_text.set("Senaryonun tüm adımları oynatıldı.")
        else:
            p, action, resource, amount = player.steps[player.step_index]
            self.next_text.set(f"Sıradaki: {p} {action} {resource} ×{amount}")
        for table in (self.process_table, self.resource_table, self.steps_table):
            self._clear(table)
        for p in system.processes.values():
            self.process_table.insert("", "end", values=(p.name, p.state, _amounts(p.held),
                _amounts(p.waiting_for), p.priority, p.victim_count), tags=(p.state,))
        for r in system.resources.values():
            self.resource_table.insert("", "end", values=(r.name, r.total, system.available(r.name), " → ".join(system.queues[r.name]) or "—"))
        for i, (p, action, resource, amount) in enumerate(player.steps):
            state = "Oynatıldı" if i < player.step_index else "Sıradaki" if i == player.step_index else "Bekliyor"
            self.steps_table.insert("", "end", iid=str(i), values=(i + 1, p, action, resource, amount, state))
        if not player.finished:
            self.steps_table.selection_set(str(player.step_index))
            self.steps_table.see(str(player.step_index))
        graph = wait_for_graph(system)
        relations = [f"{p} → {', '.join(holders)}" if holders else f"{p}: beklemiyor" for p, holders in graph.items()]
        self._set_text(self.graph_text, "Çok örnekli kaynaklarda döngü tek başına deadlock değildir.\n" + ("\n".join(relations) or "Aktif process yok."))
        self._set_text(self.log_text, "\n".join(system.log) or "Henüz olay yok.")
        self.log_text.see("end")
        self.graph.set_system(system, deadlocked)
        if self.selected_process in system.processes:
            self.select_process(self.selected_process)
        self._refresh_resources()
        self._refresh_metrics()
        self._timeline_sync = True
        self.timeline.configure(to=max(1, len(player.history) - 1))
        self.timeline.set(player.history_index)
        self.timeline.state(["disabled"] if len(player.history) == 1 else ["!disabled"])
        self._timeline_sync = False
        self.history_text.set(f"{player.history_index + 1}/{len(player.history)} · {player.history[player.history_index]}")
        self._update_controls()

    def select_process(self, name):
        p = self.player.system.processes[name]
        self.selected_process = name
        self.node_detail_text.set(f"{name} · Tuttuğu: {_amounts(p.held)} · Beklediği: {_amounts(p.waiting_for)} · Öncelik: {p.priority} · Kurban: {p.victim_count}")

    def _update_controls(self):
        can_step = not self.player.finished and not self.failed
        self.step_button.configure(state="normal" if can_step and not self.playing else "disabled")
        self.play_button.configure(text="Duraklat" if self.playing else "Oynat", state="normal" if self.playing or can_step else "disabled")
        self.previous_button.configure(state="normal" if self.player.history_index else "disabled")
        self.recover_button.configure(state="normal" if find_deadlocked(self.player.system) and not self.failed else "disabled")

    def pause(self):
        self.playing = False
        if self._after_id is not None:
            self.root.after_cancel(self._after_id)
            self._after_id = None
        self._update_controls()

    def next_step(self):
        if self.failed or self.player.finished:
            return
        before = self._held_now(self.player.system)
        try:
            step = self.player.next_step()
        except SCENARIO_ERRORS as exc:
            self.failed = True
            self.pause()
            self.status_text.set(f"Adım uygulanamadı: {exc}. Başa dönün veya başka senaryo açın.")
            messagebox.showerror("Senaryo adımı hatalı", str(exc), parent=self.root)
            return
        p, action, resource, amount = step
        self.status_text.set(f"Uygulandı: {p} {action} {resource} ×{amount}")
        if find_deadlocked(self.player.system):
            self.pause()
            self.status_text.set("Deadlock tespit edildi. Karar tablosunu inceleyip Deadlock'u kurtar'a basın.")
        elif self.player.finished:
            self.pause()
            self.status_text.set("Senaryo tamamlandı. Geçmişten durumları karşılaştırabilir veya başa dönebilirsiniz.")
        self.refresh()
        self._animate_changes(before, p, resource)

    def previous(self):
        self.pause()
        if self.player.previous():
            self.failed = False
            self.status_text.set("Önceki duruma dönüldü. Yeni işlem sonraki geçmişi yeniden oluşturur.")
            self.refresh()
            self.graph.clear_step()

    def _seek_timeline(self, value):
        if self._timeline_sync:
            return
        index = min(len(self.player.history) - 1, max(0, round(float(value))))
        self.pause()
        self.player.seek(index)
        self.failed = False
        self.refresh()
        self.graph.clear_step()

    def toggle_play(self):
        if self.playing:
            self.pause()
        elif not self.failed and not self.player.finished:
            self.playing = True
            self._tick()

    def _tick(self):
        self._after_id = None
        self.next_step()
        if self.playing:
            self._after_id = self.root.after(int(self.interval.get()), self._tick)

    def reset(self):
        self.pause()
        self.player.reset()
        self.failed = False
        self.selected_process = None
        self.node_detail_text.set("Ok: bekleyen → kaynağı tutan. Ayrıntı için process'e tıklayın.")
        self.status_text.set("Senaryo başlangıç durumuna döndü.")
        self.refresh()
        self.graph.clear_step()

    def recover(self):
        self.pause()
        before = self._held_now(self.player.system)
        victims = self.player.recover()
        self.status_text.set("Kurtarma: " + (", ".join(victims) + " sonlandırıldı." if victims else "Deadlock yok."))
        self.refresh()
        self._animate_changes(before, caption="Kurtarma: " + ", ".join(victims) + " sonlandırıldı, kaynaklar bırakıldı" if victims else "")

    def open_scenario(self):
        self.pause()
        path = filedialog.askopenfilename(parent=self.root, title="Senaryo seç", initialdir=str(self.player.path.resolve().parent),
            filetypes=[("JSON senaryoları", "*.json"), ("Tüm dosyalar", "*.*")])
        if path:
            self.load_path(path)

    def load_path(self, path):
        self.pause()
        try:
            player = ScenarioPlayer(path)
            risk_level(player.system, find_deadlocked(player.system))
            recovery_metrics(player.system)
        except SCENARIO_ERRORS as exc:
            self.status_text.set(f"Senaryo açılamadı: {exc}")
            messagebox.showerror("Senaryo açılamadı", str(exc), parent=self.root)
            return
        self.player = player
        self.failed = False
        self.selected_process = None
        self.node_detail_text.set("Ok: bekleyen → kaynağı tutan. Ayrıntı için process'e tıklayın.")
        self.status_text.set("Senaryo yüklendi. Sonraki adım veya Oynat ile başlayın.")
        self.refresh()
        self.graph.clear_step()

    def toggle_fullscreen(self, event=None):
        self.root.attributes("-fullscreen", not self.root.attributes("-fullscreen"))
        return "break"

    def _shortcut_allowed(self):
        widget = self.root.focus_get()
        return widget is None or widget.winfo_class() not in ("TCombobox", "TScale", "Text", "TEntry", "TButton", "TCheckbutton")

    def _key_previous(self, event):
        if self._shortcut_allowed():
            self.previous()
            return "break"

    def _key_next(self, event):
        if self._shortcut_allowed():
            self.pause()
            self.next_step()
            return "break"

    def _key_play(self, event):
        if self._shortcut_allowed():
            self.toggle_play()
            return "break"

    def close(self):
        self.pause()
        self.graph.close()
        self.root.destroy()


def main(argv=None):
    parser = argparse.ArgumentParser(description="Deadlock Guardian Tkinter senaryo arayüzü")
    parser.add_argument("scenario", nargs="?", default="scenarios/deadlock.json", help="JSON senaryosu")
    args = parser.parse_args(argv)
    try:
        player = ScenarioPlayer(args.scenario)
        risk_level(player.system, find_deadlocked(player.system))
        recovery_metrics(player.system)
    except SCENARIO_ERRORS as exc:
        print(f"Senaryo açılamadı: {exc}", file=sys.stderr)
        return 1
    try:
        root = tk.Tk()
    except tk.TclError as exc:
        print(f"Tkinter başlatılamadı: {exc}", file=sys.stderr)
        return 1
    GuardianApp(root, player)
    root.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
