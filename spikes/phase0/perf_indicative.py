"""Phase 0 spike: INDICATIVE read-performance numbers (not reference hardware).

Generates an N-row x 10-column XLSX (Arabic names + IDs) and measures:
  1. openpyxl read_only streaming iteration
  2. lxml iterparse over the raw sheet XML (shared strings resolved)
  3. RapidFuzz cdist on a sample of names (blocking-free worst case on a sample)
Peak RSS is measured per approach in a fresh subprocess.
"""
import os
import random
import resource
import subprocess
import sys
import time

N = int(sys.argv[2]) if len(sys.argv) > 2 else 100_000
PATH = f"out/perf_{N}.xlsx"


def gen():
    import xlsxwriter
    random.seed(7)
    first = ["محمد", "أحمد", "علي", "إبراهيم", "عبد الله", "خالد", "سالم", "فاطمة", "عائشة", "مريم"]
    wb = xlsxwriter.Workbook(PATH, {"constant_memory": True})
    ws = wb.add_worksheet("data")
    ws.write_row(0, 0, ["id", "name", "phone", "dept", "amount", "c6", "c7", "c8", "c9", "c10"])
    for r in range(1, N + 1):
        name = " ".join(random.choice(first) for _ in range(4))
        ws.write_row(r, 0, [f"{r:08d}", name, f"07{random.randint(10**7, 10**8-1)}", f"D{r%20}",
                            random.random() * 1000, r, r * 2, "x", "y", "z"])
    wb.close()


def run_openpyxl():
    import openpyxl
    wb = openpyxl.load_workbook(PATH, read_only=True)
    n = 0
    for row in wb["data"].iter_rows(values_only=True):
        n += 1
    return n


def run_lxml():
    import zipfile
    from lxml import etree
    ns = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
    z = zipfile.ZipFile(PATH)
    sst = [si.findtext(f"{ns}t") for si in etree.fromstring(z.read("xl/sharedStrings.xml")).iter(f"{ns}si")] \
        if "xl/sharedStrings.xml" in z.namelist() else []
    n = 0
    with z.open("xl/worksheets/sheet1.xml") as f:
        for _, row in etree.iterparse(f, tag=f"{ns}row"):
            vals = []
            for c in row:
                v = c.findtext(f"{ns}v")
                vals.append(sst[int(v)] if c.get("t") == "s" and v is not None else v)
            n += 1
            row.clear()
            while row.getprevious() is not None:
                del row.getparent()[0]
    return n


def run_rapidfuzz():
    import openpyxl
    from rapidfuzz import fuzz, process
    wb = openpyxl.load_workbook(PATH, read_only=True)
    names = [r[1] for i, r in enumerate(wb["data"].iter_rows(min_row=2, values_only=True)) if i < 5000]
    t = time.perf_counter()
    m = process.cdist(names, names, scorer=fuzz.token_sort_ratio, workers=-1, dtype="uint8")
    return f"cdist {len(names)}x{len(names)} = {m.size:,} pairs in {time.perf_counter()-t:.2f}s"


if __name__ == "__main__":
    mode = sys.argv[1]
    if mode == "all":
        if not os.path.exists(PATH):
            t = time.perf_counter(); gen()
            print(f"generated {PATH} ({os.path.getsize(PATH)/1e6:.1f} MB) in {time.perf_counter()-t:.1f}s")
        for m in ["openpyxl", "lxml", "rapidfuzz"]:
            out = subprocess.run([sys.executable, __file__, m, str(N)], capture_output=True, text=True)
            print(out.stdout.strip() or out.stderr.strip()[-400:])
    else:
        t = time.perf_counter()
        res = {"openpyxl": run_openpyxl, "lxml": run_lxml, "rapidfuzz": run_rapidfuzz}[mode]()
        rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024
        print(f"{mode:10} result={res} total={time.perf_counter()-t:.2f}s peakRSS={rss:.0f}MB")
