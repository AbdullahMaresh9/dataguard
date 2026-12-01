"""Phase 0 spike: peak memory of a FULL (non-read-only) openpyxl load, for comparison."""
import resource, sys, time, openpyxl
t = time.perf_counter()
wb = openpyxl.load_workbook(sys.argv[1])
print(f"openpyxl full load: {time.perf_counter()-t:.2f}s peakRSS={resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1024:.0f}MB")
