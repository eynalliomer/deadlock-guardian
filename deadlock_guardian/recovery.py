from .detection import find_deadlocked

PRIORITY_WEIGHT = 10
HELD_WEIGHT = -2
VICTIM_COUNT_WEIGHT = 5


def victim_cost(process):
    """Bir process'in feda edilme maliyetini hesaplar."""
    toplam = sum(process.held.values())
    return (process.priority * PRIORITY_WEIGHT + HELD_WEIGHT * toplam
            + VICTIM_COUNT_WEIGHT * process.victim_count)


def choose_victim(system, deadlocked):
    
    if not deadlocked:
        raise ValueError("deadlock listesi bos")

    en_iyi = None
    en_dusuk = None

    for ad in sorted(deadlocked):  # alfabetik bak: eşitlikte ilk gelen kalır
        maliyet = victim_cost(system.processes[ad])
        if en_dusuk is None or maliyet < en_dusuk:
            en_dusuk = maliyet
            en_iyi = ad

    return en_iyi


def recover(sim, on_victim=None):
    """Kurtarır; on_victim(system, ad) karar anını değişiklikten önce izleyebilir."""
   
    kurbanlar = []

    while True:
        deadlock = find_deadlocked(sim.system)
        if not deadlock:
            return kurbanlar

        kurban = choose_victim(sim.system, deadlock)
        if on_victim is not None:
            on_victim(sim.system, kurban)
        sim.system.processes[kurban].victim_count += 1
        sim.terminate(kurban)
        kurbanlar.append(kurban)
