"""
make_synthetic.py
=================
Generates test logs in "families". Every file of a family is a noisy copy of the family's
base sequence: volatile tokens (time, pid, address) change, up to 6% of lines are deleted,
up to 6% of lines are inserted from the family's pool of 40 OPTIONAL messages (like real
logs, where some normal messages appear in some runs only), and 30% of files have a
5-line block moved.

Family names:
  A      a normal family (one capital letter = its own base sequence)
  As     same EVENTS as A, ORDER changed (the two halves of the body swapped)
  Ar     same EVENTS as A, a 100-line block REPEATED 3 extra times (a loop running longer)

  python tools/make_synthetic.py --out inputs/day1 --families A,B,C --per 40
"""

import argparse
import os
import random

VOCAB = ("init probe link reset retry sync ack frame vital route switch track signal "
         "brake door cab radio zone lease token heartbeat ready").split()   # no alert keywords


def family_base(name, n_lines=250):
    r = random.Random(f"family-{name[0]}")
    boot = [f"kernel: boot stage {i} ok" for i in range(15)]             # shared by all
    body = [f"{name[0].lower()}_mod{r.randint(1, 40)}: {' '.join(r.choices(VOCAB, k=4))} "
            f"code={r.randint(100, 999)}" for _ in range(n_lines)]
    if name.endswith("s"):
        half = len(body) // 2
        body = body[half:] + body[:half]
    elif name.endswith("r"):
        body = body[:100] * 4 + body[100:]
    return boot + body


def optional_pool(name, n=40):
    r = random.Random(f"optional-{name[0]}")
    return [f"{name[0].lower()}_info: {' '.join(r.choices(VOCAB, k=3))} code={r.randint(100, 999)}"
            for _ in range(n)]


def noisy_copy(base, r, name):
    lines = list(base)
    pool = optional_pool(name)
    for _ in range(int(len(lines) * r.uniform(0.0, 0.06))):
        lines.pop(r.randrange(len(lines)))
    for _ in range(int(len(lines) * r.uniform(0.0, 0.06))):
        lines.insert(r.randrange(len(lines)), r.choice(pool))
    if r.random() < 0.3:
        i = r.randrange(len(lines) - 10)
        block = lines[i:i + 5]
        del lines[i:i + 5]
        j = r.randrange(len(lines))
        lines[j:j] = block
    out, t = [], r.uniform(0, 5)
    for ln in lines:
        t += r.uniform(0.001, 0.2)
        out.append(f"[{t:12.6f}] pid={r.randint(100, 9999)} addr=0x{r.getrandbits(32):08x} {ln}")
    return out


def generate(out_dir, families, per, seed):
    os.makedirs(out_dir, exist_ok=True)
    r = random.Random(seed)
    n = 0
    for fam in families:
        base = family_base(fam)
        for k in range(per):
            with open(os.path.join(out_dir, f"{fam}_{seed}_{k:03d}.log"), "w") as f:
                f.write("\n".join(noisy_copy(base, r, fam)) + "\n")
            n += 1
    return n


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--families", default="A,B,C,D,E")
    ap.add_argument("--per", type=int, default=40)
    ap.add_argument("--seed", type=int, default=1)
    a = ap.parse_args()
    n = generate(a.out, [f for f in a.families.split(",") if f], a.per, a.seed)
    print(f"wrote {n} files to {a.out}")


if __name__ == "__main__":
    main()
