"""Tkinter ile senaryoları adım adım gösterir; algoritmalar ilgili modüllerdedir.

Çalıştırma: python -m deadlock_guardian.gui scenarios/deadlock.json
"""

import argparse
from copy import deepcopy
from pathlib import Path
import sys
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from .detection import find_deadlocked, wait_for_graph
from .recovery import recover
from .risk import risk_level
from .scenario import load_scenario
from .simulation import Simulation


SCENARIO_ERRORS = (OSError, ValueError, KeyError, TypeError, IndexError, AttributeError)
RISK_COLORS = {
    "LOW": "#167044", "MEDIUM": "#8a5900",
    "HIGH": "#b64a0a", "CRITICAL": "#b42332",
}


class ScenarioPlayer:
    """Ekrandan bağımsız oynatma durumu; sistem değişikliklerini Simulation yapar."""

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

    def reset(self):
        self.simulation = Simulation(deepcopy(self._initial_system))
        self.step_index = 0

    def next_step(self):
        """Bir adım uygular; sona gelindiyse None döndürür."""
        if self.finished:
            return None
        process, action, resource, amount = self.steps[self.step_index]
        if action == "request":
            self.simulation.request(process, resource, amount)
        else:
            self.simulation.release(process, resource, amount)
        self.step_index += 1
        return process, action, resource, amount

    def recover(self):
        return recover(self.simulation)


def _amounts(values):
    return ", ".join(f"{name} ×{amount}" for name, amount in values.items()) or "—"


class GuardianApp:
    def __init__(self, root, player):
        self.root = root
        self.player = player
        self.playing = False
        self.failed = False
        self._after_id = None

        root.title("Deadlock Guardian")
        root.geometry("1120x780")
        root.minsize(960, 680)
        root.protocol("WM_DELETE_WINDOW", self.close)

        body = ttk.Frame(root, padding=16)
        body.pack(fill="both", expand=True)
        body.columnconfigure(0, weight=1)
        body.rowconfigure(4, weight=1)
        body.rowconfigure(5, weight=1)

        header = ttk.Frame(body)
        header.grid(row=0, column=0, sticky="ew", pady=(0, 12))
        header.columnconfigure(0, weight=1)
        ttk.Label(header, text="Deadlock Guardian", font=("Segoe UI", 22, "bold")).grid(
            row=0, column=0, sticky="w")
        self.scenario_text = tk.StringVar(root)
        ttk.Label(header, textvariable=self.scenario_text).grid(row=1, column=0, sticky="w")
        ttk.Button(header, text="Senaryo aç…", command=self.open_scenario).grid(
            row=0, column=1, rowspan=2, padx=(12, 0))

        controls = ttk.Frame(body)
        controls.grid(row=1, column=0, sticky="ew", pady=(0, 12))
        self.step_button = ttk.Button(controls, text="Sonraki adım", command=self.next_step)
        self.play_button = ttk.Button(controls, text="Oynat", command=self.toggle_play)
        self.reset_button = ttk.Button(controls, text="Başa dön", command=self.reset)
        self.recover_button = ttk.Button(controls, text="Deadlock'u kurtar", command=self.recover)
        for column, button in enumerate((self.step_button, self.play_button,
                                         self.reset_button, self.recover_button)):
            button.grid(row=0, column=column, padx=(0, 8))
        ttk.Label(controls, text="Adım aralığı (ms):").grid(row=0, column=4, padx=(12, 4))
        self.interval = tk.StringVar(root, value="1000")
        ttk.Combobox(controls, textvariable=self.interval, values=(500, 1000, 1500, 2000),
                     width=6, state="readonly").grid(row=0, column=5)

        analysis = ttk.LabelFrame(body, text="Sistem analizi", padding=10)
        analysis.grid(row=2, column=0, sticky="ew", pady=(0, 8))
        self.risk_label = ttk.Label(analysis, font=("Segoe UI", 14, "bold"))
        self.risk_label.pack(anchor="w")
        self.reason_text = tk.StringVar(root)
        ttk.Label(analysis, textvariable=self.reason_text, wraplength=900).pack(anchor="w")
        self.deadlock_text = tk.StringVar(root)
        ttk.Label(analysis, textvariable=self.deadlock_text, wraplength=900).pack(anchor="w")

        progress = ttk.Frame(body)
        progress.grid(row=3, column=0, sticky="ew", pady=(0, 8))
        progress.columnconfigure(1, weight=1)
        self.progress_text = tk.StringVar(root)
        ttk.Label(progress, textvariable=self.progress_text).grid(row=0, column=0, padx=(0, 12))
        self.progress_bar = ttk.Progressbar(progress, mode="determinate")
        self.progress_bar.grid(row=0, column=1, sticky="ew")
        self.next_text = tk.StringVar(root)
        ttk.Label(progress, textvariable=self.next_text).grid(
            row=1, column=0, columnspan=2, sticky="w", pady=(4, 0))

        tables = ttk.Panedwindow(body, orient="horizontal")
        tables.grid(row=4, column=0, sticky="nsew", pady=(0, 10))
        processes = ttk.LabelFrame(tables, text="Process'ler", padding=6)
        resources = ttk.LabelFrame(tables, text="Kaynaklar", padding=6)
        tables.add(processes, weight=3)
        tables.add(resources, weight=2)
        self.process_table = self._table(processes, (
            ("name", "Process", 65), ("state", "Durum", 105),
            ("held", "Tuttuğu", 125), ("waiting", "Beklediği", 125),
            ("priority", "Öncelik", 60), ("victims", "Kurban sayısı", 85),
        ))
        for state, color in (("RUNNING", "#167044"), ("WAITING", "#8a5900"),
                             ("TERMINATED", "#777777")):
            self.process_table.tag_configure(state, foreground=color)
        self.resource_table = self._table(resources, (
            ("name", "Kaynak", 65), ("total", "Toplam", 65),
            ("free", "Boş", 50), ("queue", "Bekleme sırası (FIFO)", 180),
        ))

        notebook = ttk.Notebook(body)
        notebook.grid(row=5, column=0, sticky="nsew")
        self.graph_text = self._text_tab(notebook, "Bekleme ilişkileri")
        self.log_text = self._text_tab(notebook, "Olay kaydı")
        steps_frame = ttk.Frame(notebook, padding=6)
        notebook.add(steps_frame, text="Senaryo adımları")
        self.steps_table = self._table(steps_frame, (
            ("number", "#", 45), ("process", "Process", 100),
            ("action", "İşlem", 100), ("resource", "Kaynak", 100),
            ("amount", "Adet", 65), ("status", "Adım durumu", 160),
        ))
        self.status_text = tk.StringVar(root, value="Hazır. Sonraki adım veya Oynat ile başlayın.")
        ttk.Label(body, textvariable=self.status_text, wraplength=1000).grid(
            row=6, column=0, sticky="w", pady=(10, 0))
        self.refresh()

    @staticmethod
    def _table(parent, columns):
        parent.columnconfigure(0, weight=1)
        parent.rowconfigure(0, weight=1)
        table = ttk.Treeview(parent, columns=[c[0] for c in columns], show="headings", height=6)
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
    def _text_tab(notebook, title):
        frame = ttk.Frame(notebook, padding=6)
        notebook.add(frame, text=title)
        frame.columnconfigure(0, weight=1)
        frame.rowconfigure(0, weight=1)
        text = tk.Text(frame, height=7, wrap="word", state="disabled", font=("Consolas", 11))
        scrollbar = ttk.Scrollbar(frame, command=text.yview)
        text.configure(yscrollcommand=scrollbar.set)
        text.grid(row=0, column=0, sticky="nsew")
        scrollbar.grid(row=0, column=1, sticky="ns")
        return text

    @staticmethod
    def _set_text(widget, value):
        widget.configure(state="normal")
        widget.delete("1.0", "end")
        widget.insert("1.0", value)
        widget.configure(state="disabled")

    def refresh(self):
        player, system = self.player, self.player.system
        deadlocked = find_deadlocked(system)
        level, reason = risk_level(system, deadlocked)
        self.scenario_text.set(
            f"{player.path.name}  ·  {len(system.processes)} process  ·  {len(system.resources)} kaynak")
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
            for item in table.get_children():
                table.delete(item)
        for p in system.processes.values():
            self.process_table.insert("", "end", values=(
                p.name, p.state, _amounts(p.held), _amounts(p.waiting_for),
                p.priority, p.victim_count), tags=(p.state,))
        for r in system.resources.values():
            self.resource_table.insert("", "end", values=(
                r.name, r.total, system.available(r.name),
                " → ".join(system.queues[r.name]) or "—"))
        for i, (p, action, resource, amount) in enumerate(player.steps):
            state = "Oynatıldı" if i < player.step_index else "Bekliyor"
            if i == player.step_index:
                state = "Sıradaki"
            self.steps_table.insert("", "end", iid=str(i), values=(
                i + 1, p, action, resource, amount, state))
        if not player.finished:
            self.steps_table.selection_set(str(player.step_index))
            self.steps_table.see(str(player.step_index))

        graph = wait_for_graph(system)
        relations = [f"{p} → {', '.join(holders)}" if holders else f"{p}: beklemiyor"
                     for p, holders in graph.items()]
        self._set_text(self.graph_text,
                       "Ok yönü: bekleyen → kaynağı tutan process.\n"
                       "Çok örnekli kaynaklarda döngü tek başına deadlock demek değildir.\n\n"
                       + ("\n".join(relations) or "Aktif process yok."))
        self._set_text(self.log_text, "\n".join(system.log) or "Henüz olay yok.")
        self.log_text.see("end")
        self._update_controls()

    def _update_controls(self):
        can_step = not self.player.finished and not self.failed
        self.step_button.configure(state="normal" if can_step and not self.playing else "disabled")
        self.play_button.configure(text="Duraklat" if self.playing else "Oynat",
                                   state="normal" if self.playing or can_step else "disabled")
        self.recover_button.configure(
            state="normal" if find_deadlocked(self.player.system) and not self.failed else "disabled")

    def pause(self):
        self.playing = False
        if self._after_id is not None:
            self.root.after_cancel(self._after_id)
            self._after_id = None
        self._update_controls()

    def next_step(self):
        if self.failed or self.player.finished:
            return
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
            self.status_text.set("Deadlock tespit edildi. Durumu inceleyip Deadlock'u kurtar'a basın.")
        elif self.player.finished:
            self.pause()
            self.status_text.set("Senaryo tamamlandı. Başa dönerek yeniden oynatabilirsiniz.")
        self.refresh()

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
        self.status_text.set("Senaryo başlangıç durumuna döndü.")
        self.refresh()

    def recover(self):
        self.pause()
        victims = self.player.recover()
        self.status_text.set("Kurtarma: " + (", ".join(victims) + " sonlandırıldı."
                                           if victims else "Deadlock yok."))
        self.refresh()

    def open_scenario(self):
        self.pause()
        path = filedialog.askopenfilename(
            parent=self.root, title="Senaryo seç", initialdir=str(self.player.path.resolve().parent),
            filetypes=[("JSON senaryoları", "*.json"), ("Tüm dosyalar", "*.*")])
        if path:
            self.load_path(path)

    def load_path(self, path):
        self.pause()
        try:
            player = ScenarioPlayer(path)
        except SCENARIO_ERRORS as exc:
            self.status_text.set(f"Senaryo açılamadı: {exc}")
            messagebox.showerror("Senaryo açılamadı", str(exc), parent=self.root)
            return
        self.player = player
        self.failed = False
        self.status_text.set("Senaryo yüklendi. Sonraki adım veya Oynat ile başlayın.")
        self.refresh()

    def close(self):
        self.pause()
        self.root.destroy()


def main(argv=None):
    parser = argparse.ArgumentParser(description="Deadlock Guardian Tkinter senaryo arayüzü")
    parser.add_argument("scenario", nargs="?", default="scenarios/deadlock.json",
                        help="Oynatılacak JSON senaryosu (varsayılan: scenarios/deadlock.json)")
    args = parser.parse_args(argv)
    try:
        player = ScenarioPlayer(args.scenario)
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
