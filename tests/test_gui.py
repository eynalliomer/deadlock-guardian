"""Oynatma mantığı ekransız; widget ve zamanlayıcı testleri Tk varsa çalışır."""

import json
from copy import deepcopy
from pathlib import Path
import time
import tkinter as tk
from unittest.mock import Mock

import pytest

from deadlock_guardian import gui
from deadlock_guardian.detection import find_deadlocked, wait_for_graph
from deadlock_guardian.gui_graph import BREATH_STYLES
from deadlock_guardian.gui_metrics import decision_reason, recovery_metrics
from deadlock_guardian.models import TERMINATED, WAITING
from deadlock_guardian.risk import risk_level


SCENARIOS = sorted((Path(__file__).resolve().parents[1] / "scenarios").glob("*.json"))
EXPECTED = {
    "bankers": ([], "HIGH", []),
    "cift_deadlock": (["P1", "P2", "P3", "P4"], "CRITICAL", ["P1", "P4"]),
    "cok_ornekli": ([], "LOW", []),
    "deadlock": (["P1", "P2"], "CRITICAL", ["P1"]),
    "guvensiz": (["P1", "P2"], "CRITICAL", ["P1"]),
    "kuyruk": ([], "LOW", []),
    "normal": ([], "LOW", []),
    "uclu_deadlock": (["P1", "P2", "P3"], "CRITICAL", ["P2"]),
    "zincir": (["P1", "P2", "P3"], "CRITICAL", ["P1"]),
}


def scenario(name):
    return next(path for path in SCENARIOS if path.stem == name)


def play_to_end(player):
    while not player.finished:
        player.next_step()


@pytest.mark.parametrize("path", SCENARIOS, ids=lambda p: p.stem)
def test_player_tum_senaryolari_oynatir_ve_kurtarir(path):
    player = gui.ScenarioPlayer(path)
    play_to_end(player)
    deadlocked, level, victims = EXPECTED[path.stem]
    assert find_deadlocked(player.system) == deadlocked
    assert risk_level(player.system, deadlocked)[0] == level
    assert player.recover() == victims
    assert find_deadlocked(player.system) == []
    for name in victims:
        assert player.system.processes[name].state == TERMINATED
        assert player.system.processes[name].victim_count == 1
    previous_log = list(player.system.log)
    assert player.next_step() is None
    assert player.system.log == previous_log


def test_player_bir_adim_ilerler_ve_reset_temiz_sistem_kurar():
    player = gui.ScenarioPlayer(scenario("deadlock"))
    assert player.step_index == 0
    assert player.system.log == []
    assert player.next_step() == ("P1", "request", "R1", 1)
    assert player.step_index == 1
    assert player.system.processes["P1"].held == {"R1": 1}
    play_to_end(player)
    player.recover()
    previous_system = player.system
    player.reset()
    assert player.system is not previous_system
    assert player.step_index == 0
    assert player.system.log == []
    assert all(not p.held and not p.waiting_for and p.victim_count == 0
               for p in player.system.processes.values())
    play_to_end(player)
    assert find_deadlocked(player.system) == ["P1", "P2"]


def test_player_ekip_fonksiyonlarini_cagirir(monkeypatch):
    player = gui.ScenarioPlayer(scenario("normal"))
    request = Mock(wraps=player.simulation.request)
    release = Mock(wraps=player.simulation.release)
    recovery = Mock(wraps=gui.recover)
    monkeypatch.setattr(player.simulation, "request", request)
    monkeypatch.setattr(player.simulation, "release", release)
    monkeypatch.setattr(gui, "recover", recovery)
    play_to_end(player)
    request.assert_any_call("P1", "R1", 1)
    release.assert_any_call("P1", "R1", 1)
    assert request.call_count == release.call_count == 4
    player.recover()
    recovery.assert_called_once()
    assert recovery.call_args.args == (player.simulation,)
    assert callable(recovery.call_args.kwargs["on_victim"])


@pytest.fixture(scope="module")
def tk_root():
    try:
        root = tk.Tk()
    except tk.TclError as exc:
        pytest.skip(f"Tk ekranı yok; oynatma mantığı testleri ekransız çalışır: {exc}")
    root.withdraw()
    yield root
    root.destroy()


@pytest.fixture
def app(monkeypatch, tk_root):
    root = tk.Toplevel(tk_root)
    root.withdraw()
    errors = []
    monkeypatch.setattr(tk_root, "report_callback_exception", lambda *args: errors.append(args))
    monkeypatch.setattr(gui.messagebox, "showerror", Mock())
    application = gui.GuardianApp(root, gui.ScenarioPlayer(scenario("deadlock")))
    yield application
    try:
        if root.winfo_exists():
            application.close()
    except tk.TclError:
        pass
    assert errors == [], f"Tk callback hatası: {errors}"


@pytest.mark.parametrize("path", SCENARIOS, ids=lambda p: p.stem)
def test_gui_tum_senaryolari_widgetlarla_oynatir(app, path):
    app.load_path(path)
    while not app.player.finished:
        app.step_button.invoke()
        app.root.update()
    deadlocked, level, victims = EXPECTED[path.stem]
    assert app.risk_label.cget("text") == f"Risk: {level}"
    assert app.progress_text.get() == f"Adım: {len(app.player.steps)} / {len(app.player.steps)}"
    assert len(app.process_table.get_children()) == len(app.player.system.processes)
    assert len(app.resource_table.get_children()) == len(app.player.system.resources)
    assert app.step_button.instate(["disabled"])
    assert app.play_button.instate(["disabled"])
    assert app.recover_button.instate(["!disabled"]) == bool(deadlocked)
    if victims:
        assert "CRITICAL" in app.risk_label.cget("text")
        app.recover_button.invoke()
        assert find_deadlocked(app.player.system) == []
        assert app.recover_button.instate(["disabled"])
        assert all(name in app.status_text.get() for name in victims)
    gui.messagebox.showerror.assert_not_called()


@pytest.mark.parametrize("path", SCENARIOS, ids=lambda p: p.stem)
def test_gui_otomatik_oynatma_deadlockta_durur_ve_devam_eder(app, path):
    app.load_path(path)
    app.interval.set("1")
    app.play_button.invoke()
    deadline = time.monotonic() + 3
    while app.playing or not app.player.finished:
        assert time.monotonic() < deadline, "Oynatma zamanında tamamlanmadı"
        app.root.update()
        if find_deadlocked(app.player.system):
            assert not app.playing
            assert app._after_id is None
            assert app.risk_label.cget("text") == "Risk: CRITICAL"
            app.recover_button.invoke()
            if not app.player.finished:
                app.play_button.invoke()
        time.sleep(0.002)
    if find_deadlocked(app.player.system):
        app.recover_button.invoke()
    assert app._after_id is None
    assert find_deadlocked(app.player.system) == []
    gui.messagebox.showerror.assert_not_called()


def test_gui_bekleme_iliskileri_kuyruk_ve_olaylari_gosterir(app):
    for _ in range(3):
        app.step_button.invoke()
    assert app.player.system.processes["P1"].state == WAITING
    assert "P1 → P2" in app.graph_text.get("1.0", "end")
    assert "P1 REQUEST R2 x1 -> WAITING" in app.log_text.get("1.0", "end")
    resource_rows = [app.resource_table.item(item, "values")
                     for item in app.resource_table.get_children()]
    assert any(row[0] == "R2" and row[3] == "P1" for row in resource_rows)


def test_gui_duraklat_reset_ve_senaryo_degistirme_zamanlayiciyi_iptal_eder(app):
    app.toggle_play()
    timer = app._after_id
    assert timer is not None
    app.toggle_play()
    assert not app.playing and app._after_id is None
    assert timer not in app.root.tk.call("after", "info")
    index = app.player.step_index
    app.root.update()
    assert app.player.step_index == index
    app.toggle_play()
    app.reset_button.invoke()
    assert app.player.step_index == 0
    assert not app.playing and app._after_id is None
    assert app.player.system.log == []
    app.toggle_play()
    timer = app._after_id
    app.load_path(scenario("normal"))
    app.root.update()
    assert app.player.path == scenario("normal")
    assert app.player.step_index == 0
    assert not app.playing and app._after_id is None
    assert timer not in app.root.tk.call("after", "info")


def test_gui_kapatma_zamanlayiciyi_iptal_eder(app):
    app.toggle_play()
    timer = app._after_id
    app.close()
    assert app._after_id is None
    assert timer not in app.root.tk.call("after", "info")


def test_gui_dosya_secme_ve_iptal(app, monkeypatch):
    choose = Mock(return_value=str(scenario("normal")))
    monkeypatch.setattr(gui.filedialog, "askopenfilename", choose)
    app.open_scenario()
    assert app.player.path == scenario("normal")
    current = app.player
    choose.return_value = ""
    app.open_scenario()
    assert app.player is current


@pytest.mark.parametrize("contents", ["{", "{}", '{"resources": {}, "processes": {}, "steps": [[]]}'])
def test_gui_gecersiz_dosya_mevcut_senaryoyu_korur(app, tmp_path, contents):
    path = tmp_path / "bozuk.json"
    path.write_text(contents, encoding="utf-8")
    app.toggle_play()
    current = app.player
    app.load_path(path)
    assert app.player is current
    assert not app.playing and app._after_id is None
    assert "Senaryo açılamadı" in app.status_text.get()
    gui.messagebox.showerror.assert_called_once()


def test_gui_gecersiz_adim_oynatmayi_durdurur_ve_reset_duzeltir(app, tmp_path):
    path = tmp_path / "gecersiz_adet.json"
    path.write_text(json.dumps({
        "resources": {"R1": 1}, "processes": {"P1": {}},
        "steps": [["P1", "request", "R1", 2]],
    }), encoding="utf-8")
    app.load_path(path)
    app.toggle_play()
    assert app.failed and not app.playing
    assert app.player.step_index == 0
    assert app._after_id is None
    assert app.step_button.instate(["disabled"])
    assert app.play_button.instate(["disabled"])
    gui.messagebox.showerror.assert_called_once()
    app.reset_button.invoke()
    assert not app.failed
    assert app.step_button.instate(["!disabled"])


def test_gui_bos_senaryo_tamamlanmis_gorunur(app, tmp_path):
    path = tmp_path / "bos.json"
    path.write_text('{"resources": {}, "processes": {}, "steps": []}', encoding="utf-8")
    app.load_path(path)
    assert app.player.finished
    assert app.progress_text.get() == "Adım: 0 / 0"
    assert app.risk_label.cget("text") == "Risk: LOW"
    assert app.play_button.instate(["disabled"])
    assert app.step_button.instate(["disabled"])


def test_main_eksik_dosyada_anlasilir_hata_verir(tmp_path, capsys):
    assert gui.main([str(tmp_path / "yok.json")]) == 1
    assert "Senaryo açılamadı" in capsys.readouterr().err


def test_main_ekran_yoksa_anlasilir_hata_verir(monkeypatch, capsys):
    monkeypatch.setattr(gui.tk, "Tk", Mock(side_effect=tk.TclError("no display")))
    assert gui.main([str(scenario("normal"))]) == 1
    assert "Tkinter başlatılamadı" in capsys.readouterr().err


def test_main_varsayilan_senaryo_ile_baslar(monkeypatch):
    root = Mock()
    application = Mock()
    monkeypatch.setattr(gui.tk, "Tk", Mock(return_value=root))
    monkeypatch.setattr(gui, "GuardianApp", application)
    assert gui.main([]) == 0
    assert application.call_args.args[1].path == Path("scenarios/deadlock.json")
    root.mainloop.assert_called_once_with()


def test_gecmis_kuyruklari_kurban_sayisini_ve_karar_oncesini_korur():
    player = gui.ScenarioPlayer(scenario("deadlock"))
    play_to_end(player)
    assert player.recover() == ["P1"]
    decision = player.last_recovery[0]
    assert decision["before"]["cost"] == 8
    assert decision["after"]["cost"] == 15
    assert decision["before"]["victim_count"] == 0
    assert decision["after"]["victim_count"] == 1
    assert player.previous()
    assert find_deadlocked(player.system) == ["P1", "P2"]
    assert player.system.processes["P1"].victim_count == 0
    assert player.system.queues == {"R1": ["P2"], "R2": ["P1"]}
    assert player.last_recovery == []
    player.seek(5)
    assert player.system.processes["P1"].victim_count == 1
    player.seek(3)
    assert player.system.queues["R2"] == ["P1"]
    player.system.queues["R2"].clear()
    player.seek(3)
    assert player.system.queues["R2"] == ["P1"]
    player.reset()
    assert player.history == ["Başlangıç"] and player.last_recovery == []


def test_gecmisten_yeni_dal_sonraki_durumlari_yeniden_olusturur():
    player = gui.ScenarioPlayer(scenario("deadlock"))
    play_to_end(player)
    player.recover()
    player.seek(2)
    player.next_step()
    assert len(player.history) == 4
    assert player.history_index == 3
    with pytest.raises(ValueError):
        player.seek(5)
    player.seek(0)
    assert not player.previous()


def test_cift_deadlockta_her_kararin_adaylari_ayri_kaydedilir():
    player = gui.ScenarioPlayer(scenario("cift_deadlock"))
    play_to_end(player)
    assert player.recover() == ["P1", "P4"]
    first, second = player.last_recovery
    assert [r["name"] for r in first["metrics"]["rows"] if r["eligible"]] == ["P1", "P2", "P3", "P4"]
    assert [r["name"] for r in second["metrics"]["rows"] if r["eligible"]] == ["P3", "P4"]
    assert all(d["before"]["victim_count"] == 0 and d["after"]["victim_count"] == 1
               for d in player.last_recovery)
    length = len(player.history)
    assert player.recover() == []
    assert len(player.history) == length


def test_metrikler_adetleri_sayar_backend_maliyetiyle_ayni_ve_salt_okunur():
    from deadlock_guardian.models import System
    from deadlock_guardian.simulation import Simulation
    system = System.create({"R1": 3, "R2": 2}, ["P1", "P2"])
    system.processes["P1"].priority = 2
    system.processes["P1"].victim_count = 2
    sim = Simulation(system)
    sim.request("P1", "R1", 2)
    sim.request("P1", "R2", 1)
    original = deepcopy(system)
    metrics = recovery_metrics(system)
    row = metrics["rows"][0]
    assert row["held_total"] == 3
    assert (row["priority_part"], row["held_part"], row["history_part"], row["cost"]) == (20, -6, 10, 24)
    assert metrics["candidate"] is None
    assert system == original


@pytest.mark.parametrize("path", SCENARIOS, ids=lambda p: p.stem)
def test_canli_grafik_ve_kurtarma_tablosu_gercek_backend_ile_eslesir(app, path):
    app.load_path(path)
    while not app.player.finished:
        app.next_step()
        expected_edges = {(p, holder) for p, holders in wait_for_graph(app.player.system).items()
                          for holder in holders}
        assert set(app.graph.edges) == expected_edges
        metrics = recovery_metrics(app.player.system)
        for row in metrics["rows"]:
            values = app.recovery_table.item("metric:" + row["name"], "values")
            assert int(values[4]) == row["cost"]
            assert values[1] == f"{row['priority']}  ({row['priority_part']:+d})"
            assert values[2] == f"{row['held_total']}  ({row['held_part']:+d})"
            assert values[3] == f"{row['victim_count']}  ({row['history_part']:+d})"
            assert ("candidate" in app.recovery_table.item("metric:" + row["name"], "tags")) == (row["name"] == metrics["candidate"])
        assert app.recovery_reason_text.get() == decision_reason(metrics)
        for name, node in app.graph.nodes.items():
            assert (node["status"] == "deadlock") == (name in find_deadlocked(app.player.system))


@pytest.mark.parametrize("state", ["running", "waiting", "deadlock", "terminated"])
def test_breathing_isigi_dort_durumda_renk_ve_boyut_degistirir(app, state):
    if state != "running":
        for _ in range(3 if state == "waiting" else 4):
            app.next_step()
    if state == "terminated":
        app.recover()
    node = app.graph.nodes["P1"]
    assert node["status"] == state
    color, period, *_ = BREATH_STYLES[state]
    baseline = period * 1_000_000
    app.graph.paint(baseline)
    low = app.graph.coords(node["halos"][0])
    low_color = app.graph.itemcget(node["halos"][0], "fill")
    app.graph.paint(baseline + period / 2)
    high = app.graph.coords(node["halos"][0])
    assert high[2] - high[0] > low[2] - low[0]
    assert app.graph.itemcget(node["halos"][0], "fill") != low_color
    assert app.graph.itemcget(node["face"], "outline") == color


def test_animasyon_durdurulabilir_ve_yenilemede_dugumler_yeniden_yaratilmaz(app):
    nodes = {name: list(node["items"]) for name, node in app.graph.nodes.items()}
    timer = app.graph._after_id
    app.graph.set_motion(False)
    assert app.graph._after_id is None
    assert timer not in app.root.tk.call("after", "info")
    app.next_step()
    app.graph._layout()
    assert {name: node["items"] for name, node in app.graph.nodes.items()} == nodes
    app.graph.set_motion(True)
    timer = app.graph._after_id
    assert timer is not None
    app.close()
    assert timer not in app.root.tk.call("after", "info")


def test_geri_ve_zaman_cizelgesi_kurtarma_metriklerini_de_geri_alir(app):
    while not app.player.finished:
        app.next_step()
    app.recover_button.invoke()
    assert "Kurban sayısı 0 → 1" in app.recovery_history_text.get()
    assert int(app.recovery_table.item("metric:P1", "values")[4]) == 15
    app.previous_button.invoke()
    assert app.risk_label.cget("text") == "Risk: CRITICAL"
    assert app.recovery_history_text.get() == ""
    assert int(app.recovery_table.item("metric:P1", "values")[4]) == 8
    app.timeline.set(5)
    assert app.player.history_index == 5
    assert "Kurban sayısı 0 → 1" in app.recovery_history_text.get()
    app.reset_button.invoke()
    assert app.previous_button.instate(["disabled"])
    assert app.timeline.instate(["disabled"])


def test_process_ayrintisi_senaryo_degisiminde_temizlenir(app):
    app.select_process("P1")
    app.next_step()
    assert "R1 ×1" in app.node_detail_text.get()
    app.load_path(scenario("normal"))
    assert app.selected_process is None
    assert "Ayrıntı için" in app.node_detail_text.get()
    assert len(app.views.tabs()) == 2
    app.views.select(1)
    app.root.update()
    assert app.views.index("current") == 1


def test_analize_uygun_olmayan_dosya_mevcut_senaryoyu_korur(app, tmp_path):
    path = tmp_path / "bozuk_tip.json"
    path.write_text('{"resources":{"R1":"bir"},"processes":{"P1":{}},"steps":[]}', encoding="utf-8")
    current = app.player
    app.load_path(path)
    assert app.player is current
    gui.messagebox.showerror.assert_called_once()


def test_grafik_oklari_isik_katmanlarinin_uzerinde_gorunur(app):
    for _ in range(4):
        app.next_step()
    order = list(app.graph.find_all())
    for glow, line, label in app.graph.edges.values():
        assert app.graph.itemcget(line, "arrow") == "last"
        assert order.index(glow) < order.index(line)
        for node in app.graph.nodes.values():
            assert max(order.index(halo) for halo in node["halos"]) < order.index(line)
            assert order.index(line) < order.index(node["face"])


def test_kurtarma_gecmisi_normal_pencere_boyutunda_kirpilmadan_gorunur(app):
    app.root.geometry("1200x789")
    app.root.deiconify()
    for _ in range(4):
        app.next_step()
    app.recover()
    app.root.update()
    label = app.recovery_history_label
    assert label.winfo_ismapped()
    assert label.winfo_rooty() + label.winfo_height() <= app.root.winfo_rooty() + app.root.winfo_height()
    assert app.recovery_table.winfo_height() >= 85


def test_adim_animasyonu_alma_bekleme_ve_birakmayi_gosterir(app):
    app.next_step()  # P1 request R1 -> alındı
    assert "P1 R1 aldı" in app.graph.itemcget(app.graph.caption, "text")
    assert [f["kind"] for f in app.graph.flights] == ["alındı"]
    app.next_step()  # P2 request R2 -> alındı
    app.next_step()  # P1 request R2 -> bekliyor
    assert "P1 R2 bekliyor" in app.graph.itemcget(app.graph.caption, "text")
    assert [f["kind"] for f in app.graph.flights] == ["bekliyor"]
    app.next_step()  # P2 request R1 -> deadlock
    app.recover()
    caption = app.graph.itemcget(app.graph.caption, "text")
    assert caption.startswith("Kurtarma:")
    kinds = {f["kind"] for f in app.graph.flights}
    assert "bırakıldı" in kinds


def test_adim_animasyonu_zamanla_biter_ve_geri_gidince_temizlenir(app):
    app.next_step()
    flight = app.graph.flights[0]
    app.graph.paint(flight["start"] + 0.5)
    assert app.graph.flights
    app.graph.paint(flight["start"] + 5)
    assert app.graph.flights == []
    app.next_step()
    app.previous()
    assert app.graph.flights == []
    assert app.graph.itemcget(app.graph.caption, "text") == ""
