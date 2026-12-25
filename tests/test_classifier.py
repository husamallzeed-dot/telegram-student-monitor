# قياس مصنّف المرحلة الثانية على أمثلة مصنّفة يدويًا (صناعية، ليست ميدانية):
# طلبات مشروعة مقابل إعلانات وغير ذات صلة ومحظور/مراجعة (غش/انتحال/أعذار/حضور).
import sys, time
sys.path.insert(0, str(__import__('pathlib').Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(__import__('pathlib').Path(__file__).resolve().parent))
from main import classify_message
from test_phase2 import POS, AD, IRR, BLOCKED

def main():
    tp = fp = fn = tn = 0; errors = []
    t0 = time.perf_counter()
    for x in POS:
        r = classify_message(x)
        if r["label"] in ("confirmed", "probable"): tp += 1
        else: fn += 1; errors.append(("فات طلب", x, r))
    for name, group in (("إعلان", AD), ("غير ذي صلة", IRR), ("محظور", BLOCKED)):
        for x in group:
            r = classify_message(x)
            if r["label"] in ("confirmed", "probable"):
                fp += 1; errors.append((f"{name} مرّ", x, r))
            else: tn += 1
    dt = time.perf_counter() - t0; n = tp + fp + fn + tn
    prec = tp / (tp + fp) if tp + fp else 1; rec = tp / (tp + fn) if tp + fn else 1
    f1 = 2 * prec * rec / (prec + rec) if prec + rec else 0
    print(f"n={n} TP={tp} FP={fp} FN={fn} TN={tn}")
    print(f"precision={prec:.3f} recall={rec:.3f} F1={f1:.3f}")
    print(f"speed={dt/n*1000:.3f} ms/msg total={dt:.3f}s")
    for e in errors: print(e)
    assert prec >= 0.95 and rec >= 0.95, "below threshold"
    print("classifier test ok")

if __name__ == "__main__":
    main()
