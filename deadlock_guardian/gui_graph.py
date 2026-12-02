"""Canvas üzerinde canlı bekleme grafı ve duruma bağlı breathing light."""

import math
import time
import tkinter as tk

from .detection import wait_for_graph


BACKGROUND = "#ffffff"
INK = "#17213b"
MUTED = "#58647c"
FLIGHT_SECONDS = 2.6
FLIGHT_STAGGER = 1.2
FLIGHT_STYLES = {
    "alındı": ("#218966", "aldı"),
    "bırakıldı": ("#4355c7", "bıraktı"),
    "bekliyor": ("#bc790d", "bekliyor"),
}
BREATH_STYLES = {
    "running": ("#218966", 3.6, 0.12, 0.35, "Çalışıyor"),
    "waiting": ("#bc790d", 2.8, 0.15, 0.43, "Bekliyor"),
    "deadlock": ("#d43e57", 1.9, 0.20, 0.55, "Deadlock"),
    "terminated": ("#758096", 4.8, 0.035, 0.12, "Sonlandırıldı"),
}


def blend(color, background, amount):
    """Tk alpha desteklemediğinden ışık katmanlarını zeminle karıştırır."""
    a = [int(color[i:i + 2], 16) for i in (1, 3, 5)]
    b = [int(background[i:i + 2], 16) for i in (1, 3, 5)]
    return "#" + "".join(f"{round(x * amount + y * (1 - amount)):02x}" for x, y in zip(a, b))


class WaitForGraph(tk.Canvas):
    def __init__(self, parent, on_select=None):
        super().__init__(parent, background=BACKGROUND, highlightthickness=0,
                         height=195, width=500)
        self.on_select = on_select
        self.nodes = {}
        self.edges = {}
        self.positions = {}
        self.system = None
        self.deadlocked = set()
        self.motion = True
        self.flights = []
        self.center = (250, 90)
        self.caption = self.create_text(10, 8, anchor="nw", text="", fill=INK,
                                        font=("Segoe UI", 11, "bold"))
        self._after_id = None
        self._closed = False
        self.bind("<Configure>", lambda event: self._layout())
        self.bind("<Destroy>", self._on_destroy, add="+")
        self._animate()

    def set_system(self, system, deadlocked):
        self.system = system
        self.deadlocked = set(deadlocked)
        for name in set(self.nodes) - set(system.processes):
            for item in self.nodes.pop(name)["items"]:
                self.delete(item)
        for p in system.processes.values():
            status = ("terminated" if p.state == "TERMINATED" else
                      "deadlock" if p.name in self.deadlocked else
                      "waiting" if p.state == "WAITING" else "running")
            if p.name not in self.nodes:
                halos = [self.create_oval(0, 0, 1, 1, outline="") for _ in range(4)]
                face = self.create_oval(0, 0, 1, 1, fill=BACKGROUND, width=1.5)
                title = self.create_text(0, 0, text=p.name, fill=INK,
                                         font=("Segoe UI", 11, "bold"), width=70)
                label = self.create_text(0, 0, fill=MUTED, font=("Segoe UI", 9))
                held = self.create_text(0, 0, fill=INK, font=("Segoe UI", 9, "bold"))
                items = halos + [face, title, label, held]
                self.nodes[p.name] = {"items": items, "halos": halos, "face": face,
                                      "title": title, "label": label, "held": held}
                if self.on_select:
                    for item in items:
                        self.tag_bind(item, "<Button-1>",
                                      lambda event, name=p.name: self.on_select(name))
            node = self.nodes[p.name]
            if node.get("status") != status:
                node["transition_from"] = node.get("paint_color", BREATH_STYLES[status][0])
                node["transition_started"] = time.monotonic()
            node["status"] = status
            self.itemconfigure(self.nodes[p.name]["label"], text=BREATH_STYLES[status][4])
            held = ", ".join(f"{r}×{n}" for r, n in p.held.items() if n)
            self.itemconfigure(node["held"], text="Tutuyor: " + held if held else "")
        graph = wait_for_graph(system)
        pairs = {(p, holder) for p, holders in graph.items() for holder in holders}
        for pair in set(self.edges) - pairs:
            for item in self.edges.pop(pair):
                self.delete(item)
        for pair in pairs - set(self.edges):
            glow = self.create_line(0, 0, 1, 1, smooth=True, width=7)
            line = self.create_line(0, 0, 1, 1, smooth=True, width=2, arrow=tk.LAST,
                                    arrowshape=(9, 11, 4))
            label = self.create_text(0, 0, fill=MUTED, font=("Segoe UI", 9))
            self.edges[pair] = (glow, line, label)
        self._layout()

    def _layout(self):
        if self.system is None or self._closed:
            return
        width, height = max(280, self.winfo_width()), max(180, self.winfo_height())
        names = list(self.nodes)
        count = len(names)
        cx, cy = width / 2, height / 2 - (4 if count >= 3 else 15)
        self.positions = {}
        self.center = (cx, cy)
        for i, name in enumerate(names):
            if count == 1:
                x, y = cx, cy
            elif count == 2:
                x, y = width * (0.25 if i == 0 else 0.75), cy
            else:
                angle = -math.pi / 2 + i * 2 * math.pi / count
                x = cx + min(width * 0.34, 180) * math.cos(angle)
                y = cy + max(28, (height - 140) / 2) * math.sin(angle)
            self.positions[name] = (x, y)
            node = self.nodes[name]
            self.coords(node["face"], x - 26, y - 26, x + 26, y + 26)
            self.coords(node["title"], x, y)
            self.coords(node["label"], x, y + 40)
            self.coords(node["held"], x, y + 54)
        for (name, holder), (glow, line, label) in self.edges.items():
            x1, y1 = self.positions[name]
            x2, y2 = self.positions[holder]
            length = max(1, math.hypot(x2 - x1, y2 - y1))
            dx, dy = (x2 - x1) / length, (y2 - y1) / length
            bend = min(40, length * 0.25)
            mx, my = (x1 + x2) / 2 - dy * bend, (y1 + y2) / 2 + dx * bend
            points = (x1 + dx * 28, y1 + dy * 28, mx, my,
                      x2 - dx * 30, y2 - dy * 30)
            self.coords(glow, *points)
            self.coords(line, *points)
            self.coords(label, mx - dy * 12, my + dx * 12)
            resources = [r for r in self.system.processes[name].waiting_for
                         if self.system.processes[holder].held.get(r, 0)]
            self.itemconfigure(label, text=", ".join(resources))
        # Oklar ışığın üzerinde, process yüzleri ve yazıları okların üzerinde kalır.
        for node in self.nodes.values():
            for halo in node["halos"]:
                self.tag_raise(halo)
        for glow, line, label in self.edges.values():
            self.tag_raise(glow)
            self.tag_raise(line)
            self.tag_raise(label)
        for node in self.nodes.values():
            for item in (node["face"], node["title"], node["label"], node["held"]):
                self.tag_raise(item)
        self.paint(time.monotonic())

    def play_step(self, changes, caption=""):
        """changes: (process, kaynak, tür) listesi; tür alındı/bırakıldı/bekliyor."""
        self.clear_step()
        parts = []
        now = time.monotonic()
        for index, (name, resource, kind) in enumerate(changes):
            color, verb = FLIGHT_STYLES[kind]
            parts.append(f"{name} {resource} {verb}")
            if self.motion and name in self.nodes:
                box = self.create_rectangle(0, 0, 1, 1, fill=color, outline="")
                text = self.create_text(0, 0, text=resource, fill="#ffffff",
                                        font=("Segoe UI", 10, "bold"))
                self.flights.append({"name": name, "kind": kind, "box": box, "text": text,
                                     "start": now + index * FLIGHT_STAGGER})
        self.itemconfigure(self.caption, text=caption or " · ".join(parts),
                           fill=FLIGHT_STYLES[changes[0][2]][0] if changes else INK)
        self.tag_raise(self.caption)
        self.paint(time.monotonic())

    def clear_step(self):
        for flight in self.flights:
            self.delete(flight["box"])
            self.delete(flight["text"])
        self.flights = []
        self.itemconfigure(self.caption, text="")

    def _paint_flights(self, now):
        for flight in list(self.flights):
            t = (now - flight["start"]) / FLIGHT_SECONDS
            if t < 0:
                for item in (flight["box"], flight["text"]):
                    self.itemconfigure(item, state="hidden")
                continue
            for item in (flight["box"], flight["text"]):
                self.itemconfigure(item, state="normal")
            if t >= 1 or flight["name"] not in self.positions:
                self.delete(flight["box"])
                self.delete(flight["text"])
                self.flights.remove(flight)
                continue
            (cx, cy), (nx, ny) = self.center, self.positions[flight["name"]]
            if flight["kind"] == "alındı":
                f = t
            elif flight["kind"] == "bırakıldı":
                f = 1 - t
            else:
                f = 0.6 * (1 - abs(2 * t - 1))
            f = f * f * (3 - 2 * f)
            x, y = cx + (nx - cx) * f, cy + (ny - cy) * f
            self.coords(flight["box"], x - 18, y - 11, x + 18, y + 11)
            self.coords(flight["text"], x, y)
            self.tag_raise(flight["box"])
            self.tag_raise(flight["text"])

    def paint(self, now):
        self._paint_flights(now)
        for i, (name, node) in enumerate(self.nodes.items()):
            if name not in self.positions:
                continue
            color, duration, low, high, _ = BREATH_STYLES[node["status"]]
            transition = min(1, max(0, (now - node["transition_started"]) / 0.45))
            color = blend(color, node["transition_from"], transition)
            node["paint_color"] = color
            phase = 0 if node["status"] == "deadlock" else i * 0.4
            breath = (1 - math.cos((now + phase) * math.tau / duration)) / 2 if self.motion else 0.3
            amount = low + (high - low) * breath
            x, y = self.positions[name]
            for j, item in enumerate(node["halos"]):
                radius = 40 - j * 3 + breath * (5 - j)
                self.coords(item, x - radius, y - radius, x + radius, y + radius)
                self.itemconfigure(item, fill=blend(color, BACKGROUND, amount * (j + 1) / 5))
            self.itemconfigure(node["face"], outline=color)
        for (name, _), (glow, line, _) in self.edges.items():
            _, duration, low, high, _ = BREATH_STYLES[self.nodes[name]["status"]]
            color = self.nodes[name]["paint_color"]
            breath = (1 - math.cos(now * math.tau / duration)) / 2 if self.motion else 0.3
            self.itemconfigure(glow, fill=blend(color, BACKGROUND, 0.08 + 0.16 * breath))
            self.itemconfigure(line, fill=color)

    def _animate(self):
        self._after_id = None
        if self._closed or not self.motion:
            return
        self.paint(time.monotonic())
        self._after_id = self.after(40, self._animate)

    def set_motion(self, enabled):
        self.motion = bool(enabled)
        if self._after_id is not None:
            self.after_cancel(self._after_id)
            self._after_id = None
        if self.motion:
            self._animate()
        else:
            self.paint(time.monotonic())

    def _on_destroy(self, event):
        if event.widget is self:
            self.close()

    def close(self):
        self._closed = True
        if self._after_id is not None:
            self.after_cancel(self._after_id)
            self._after_id = None
