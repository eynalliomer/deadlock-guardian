# Deadlock Guardian

İşletim Sistemleri (BİM 361) dönem projesi. Process'ler kaynak ister, bırakır, bekler. Sistem
**deadlock riskini ölçer**, **deadlock'u tespit eder** ve **kurban process seçerek sistemi kurtarır**.

Gerçek işletim sistemini değil, kontrollü bir **simülasyonu** yönetir. Python standart kütüphanesi dışında
bir şey gerekmez (testler için `pytest`).

## Nasıl kurulur ve çalıştırılır?

Python **yorumlanan** bir dildir, derleme adımı yoktur. Python 3.10 veya üstü gerekir.

```bash
git clone <depo-adresi>
cd deadlock-guardian

python3 -m venv .venv                 # sanal ortam (Windows: py -m venv .venv)
source .venv/bin/activate             # Windows: .venv\Scripts\activate
pip install -r requirements.txt

python -m deadlock_guardian scenarios/deadlock.json    # demo
python -m pytest -q                                    # testler
```

Windows'ta `python3` yerine `py` yazın.

## Görsel arayüz (Tkinter)

Projenin ana klasöründen çalıştırın (Python 3.10+, ek arayüz paketi gerekmez):

```bash
python -m deadlock_guardian.gui scenarios/deadlock.json
```

Dosya belirtmezseniz `scenarios/deadlock.json` açılır. **Senaryo aç…** ile `scenarios/`
altındaki diğer JSON dosyalarını seçebilirsiniz. **Sonraki adım** tek işlem uygular;
**Oynat / Duraklat** seçilen aralıkla otomatik ilerler. **Başa dön** kaynakları, kuyrukları,
olay kaydını ve kurban sayılarını başlangıç durumuna döndürür.

Process ve kaynak tabloları, FIFO kuyrukları, risk seviyesi, bekleme ilişkileri ve olay kaydı
her adımda güncellenir. Deadlock oluşunca otomatik oynatma durur ve CRITICAL durumu görünür
kalır. **Deadlock'u kurtar** mevcut kurtarma fonksiyonunu çağırır; kalan adımlar için yeniden
**Oynat**'a basabilirsiniz. Çok örnekli kaynaklarda bekleme grafındaki döngü tek başına
deadlock anlamına gelmez; tespit sonucu ayrıca gösterilir.

**Sunum modu** canlı bekleme grafını, kaynak doluluk çubuklarını ve olay akışını gösterir.
Grafikte çalışırken yeşil, beklerken amber, deadlock'ta kırmızı, sonlandırılınca sönük gri
ışık nefes alır. Işık ritmi her duruma özeldir; **Işık animasyonu** seçeneğiyle durdurulabilir.
Process'e tıklayınca tuttuğu/beklediği kaynaklar, önceliği ve kurban sayısı görünür.
**Analiz modu** ayrıntılı process, kaynak ve senaryo tablolarını gösterir.

**Kurtarma kararı** tablosu backend'deki `victim_cost` sonucunu ve katkıları gösterir:
`10 × öncelik − 2 × tutulan toplam kaynak adedi + 5 × geçmiş kurban sayısı`.
Yalnızca deadlock'taki process'ler adaydır; en düşük maliyet seçilir, eşitlikte alfabetik
sıra kullanılır. Kurtarma sonrasında karar anındaki puanlar, güncel maliyet ve artan kurban
sayısı ayrı tutulur. Birden fazla kurban gerektiğinde her karar ayrı kaydedilir.

**Geri** ve **adım zaman çizelgesi**, daha önce oynatılan durumları kaynak ve kuyruklarıyla
birlikte geri getirir. Geçmişte yeni bir işlem yaparsanız sonraki geçmiş bu akışla yeniden
oluşur. Klavye: **Space** oynat/duraklat, **sol/sağ ok** adımlar, **F11** tam ekran,
**Esc** tam ekrandan çıkış. Metin alanı ve seçim kontrollerinde kendi klavye davranışı korunur.

VS Code'da proje klasörünü açın, **Terminal → New Terminal** üzerinden yukarıdaki komutu
çalıştırın. Sanal ortam kullanmak için Windows PowerShell'de:

```powershell
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m deadlock_guardian.gui scenarios/deadlock.json
.\.venv\Scripts\python.exe -m pytest -q
```

**Python: Select Interpreter** komutuyla `.venv\Scripts\python.exe` yorumlayıcısını seçin.
GUI testleri Tk ekranı varsa gerçek widget'larla tüm senaryoları oynatır; ekran olmayan
ortamlarda bu testler atlanır, ekrandan bağımsız oynatma testleri çalışmaya devam eder.

## Şu an ne çalışıyor? (Sprint 2)

`python -m deadlock_guardian scenarios/deadlock.json` senaryoyu adım adım çalıştırır. Her adımdan sonra
sistemin durumunu ve risk seviyesini (LOW / MEDIUM / HIGH / CRITICAL) yazar. Deadlock oluşunca bunu tespit
eder, kurban process'i seçip sonlandırır ve sistemi kurtarır. `scenarios/normal.json` deadlock'suz bir akış gösterir.
`python -m pytest -q` tüm modüllerin birim testlerini çalıştırır.

## Modüller

| Modül | Ne yapar? | Sahibi | Durum |
|---|---|---|---|
| `models.py`, `scenario.py` | Ortak veri yapıları, senaryo okuma | Ömer Faruk Eynallı | ✅ |
| `simulation.py` | request / release / bekleme kuyruğu / terminate | Ömer Faruk Eynallı | ✅ |
| `detection.py` | Bekleme grafı, döngü, deadlock tespiti | Selma Süeda Özçallı | ✅ |
| `risk.py` | Banker's Algorithm, risk seviyeleri | Meri Lara Elesho | ✅ |
| `recovery.py`, `printer.py`, `demo.py` | Kurban seçimi, kurtarma, ekran çıktısı, demo | Efe Yılmaz | ✅ |

Her üyenin kendi dalı vardır: `eynalliomer-simulasyon`, `selmaozc-tespit`, `laraelesho-risk`, `bahadir-e-kurtarma-demo`.

Ayrıntılar: [Görev dağılımı](docs/GOREV_DAGILIMI.md) · [Mimari ve arayüzler](docs/MIMARI.md) ·
[Git çalışma düzeni](docs/GIT_CALISMA_DUZENI.md)

## Klasör yapısı

```
deadlock_guardian/   kaynak kod (her modül ayrı dosya)
tests/               pytest testleri (her modülün kendi test dosyası)
scenarios/           JSON senaryolar (normal.json, deadlock.json)
docs/                görev dağılımı, mimari, git çalışma düzeni
```

## Kaynak

Silberschatz, Galvin, Gagne: *Operating System Concepts*, Bölüm 8 (Deadlocks).
