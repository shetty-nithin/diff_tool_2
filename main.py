"""
Order-aware LogCluster: cluster log files day by day.

Commands
--------
  python main.py add DIR [DIR ...]          ingest a batch (first one builds the knowledge base)
  python main.py status                     clusters, notes and batch history
  python main.py alerts [--batch N]         new / unusual lines per file (default: last batch)
  python main.py label ID "NOTE"            attach a note / mitigation to a cluster
  python main.py export [-o FILE]           write clusters as JSON
  python main.py diff A.log B.log           side-by-side HTML diff of two files
  python main.py validate DIR [DIR ...]     compare day-by-day result with a one-shot run

Shorthand: python main.py A.log B.log -> diff        python main.py DIR -> add
Options:   --kb DIR (default knowledge_base)  --workers N  --ext .log,.txt
First add: --theta 0.5  --seq-eps 0.30  --min-df 2  --contrast  --no-order
"""

import argparse
import os
import sys
import time

from lcdiff.loader import default_workers

GREEN, YELLOW, RED, RESET = "\033[92m", "\033[93m", "\033[91m", "\033[0m"


def collect(targets, exts):
    out = []
    for t in targets:
        if os.path.isdir(t):
            out.extend(os.path.join(t, f) for f in sorted(os.listdir(t))
                       if f.lower().endswith(exts) and os.path.isfile(os.path.join(t, f)))
        elif os.path.isfile(t):
            out.append(t)
        else:
            sys.exit(f"[ERROR] Not found: {t}")
    return out


def fmt(x):
    return "   -  " if x is None else f"{x:6.3f}"


# ---------------------------------------------------------------------------------
def cmd_add(args):
    from lcdiff.logcluster import LogCluster
    files = collect(args.targets, args.ext)
    if not files:
        sys.exit("[ERROR] No input files found.")
    overrides = {"theta": args.theta, "seq_eps": args.seq_eps, "min_df": args.min_df,
                 "contrast": True if args.contrast else (False if args.no_contrast else None),
                 "order_aware": False if args.no_order else None}
    lc = LogCluster(args.kb, args.workers, overrides)
    rep = lc.add_batch(files, ", ".join(args.targets))
    if rep:
        lc.export(args.output)
        print("\n" + GREEN + f" Batch {rep['batch_id']} - {rep['phase']} phase ".center(70, "-") + RESET)
        print(f"  files {rep['n_files']} | content clusters {rep['n_content_clusters']} | "
              f"ordered clusters {rep['n_batch_clusters']} | recurrent {rep['n_recurrent']} | "
              f"new {rep['n_new']} | diffs {rep['n_diffs']} | {rep['seconds']}s\n")
        print(f"  {'cluster':>7}  {'status':<9} {'files':>5}  {'cos':>6} {'seq':>6} {'alerts':>6}  "
              f"representative  [note]")
        for c in rep["clusters"]:
            col = YELLOW if c["status"] == "new" else ""
            note = f"  [{c['note']}]" if c["note"] else ""
            al = c["alert_files"] if rep["phase"] == "production" else "-"
            print(f"  {col}{c['cluster_id']:>7}  {c['status']:<9} {c['size']:>5}  "
                  f"{fmt(c['cos_dist'])} {fmt(c['seq_dist'])} {al:>6}  "
                  f"{os.path.basename(c['representative'])}{note}{RESET}")
        if rep["lines"]:
            shown = rep["lines"][:args.top]
            print(f"\n  {RED}Lines never seen before (new) / unusual for their cluster: "
                  f"{len(rep['lines'])} distinct, in {rep['n_alert_files']} file(s){RESET}")
            print(f"  {'':1} {'kind':<8} {'files':>5}  {'clusters':<10} line")
            for a in shown:
                mark = RED + "!" if a["keyword"] else " "
                cl = ",".join(map(str, a["clusters"]))
                print(f"  {mark} {a['kind']:<8} {a['files']:>5}  {cl:<10} {a['line'][:110]}{RESET}")
            if len(rep["lines"]) > len(shown):
                print(f"    ... {len(rep['lines']) - len(shown)} more")
            print("  (! = matches alert keywords)   per file: python main.py alerts")
        n_new = rep["n_new"]
        if rep["phase"] == "production" and n_new:
            print(f"\n  {YELLOW}{n_new} new cluster(s): examine their representative files, "
                  f"then record what you found with `label`.{RESET}")
        print(f"\n  Clusters JSON: {args.output}\n")
    lc.close()


def cmd_status(args):
    from lcdiff.logcluster import LogCluster
    lc = LogCluster(args.kb, 1)
    s = lc.summary()
    lc.close()
    c = s["config"]
    print(f"\ntheta={c['theta']}  contrast={c['contrast']}  order_aware={c['order_aware']}  "
          f"seq_eps={c['seq_eps']}  files seen={s['n_files_seen']}")
    print("\nBatches")
    print(f"  {'id':>3} {'phase':<13} {'files':>6} {'content':>7} {'ordered':>7} "
          f"{'recur':>5} {'new':>4} {'alerts':>6} {'diffs':>6} {'secs':>7}  source")
    for b in s["batches"]:
        print(f"  {b['batch_id']:>3} {b['phase']:<13} {b['n_files'] or 0:>6} "
              f"{b['n_content_clusters'] or 0:>7} {b['n_batch_clusters'] or 0:>7} "
              f"{b['n_recurrent'] or 0:>5} {b['n_new'] or 0:>4} {b['n_alert_files'] or 0:>6} "
              f"{b['n_diffs'] or 0:>6} {b['seconds'] or 0:>7.2f}  {b['source']}")
    print("\nKnowledge base")
    print(f"  {'id':>4} {'size':>6} {'born':>5}  {'representative':<30} note")
    for cid, cl in s["clusters"].items():
        print(f"  {cid:>4} {cl['size']:>6} {cl['created_batch']:>5}  "
              f"{os.path.basename(cl['representative']):<30} {cl['note']}")
    print()


def cmd_alerts(args):
    import re
    from lcdiff.logcluster import LogCluster
    lc = LogCluster(args.kb, 1)
    batch_id, rows = lc.alerts(args.batch)
    rx = re.compile(lc.cfg.alert_keywords, re.IGNORECASE)
    lc.close()
    if batch_id is None:
        print("No batches yet.")
        return
    if not rows:
        print(f"Batch {batch_id}: no new or unusual lines.")
        return
    print(f"\nBatch {batch_id}: new / unusual lines per file  (! = matches alert keywords)")
    current = None
    for path, cid, kind, line in rows:
        if path != current:
            print(f"\n  {os.path.basename(path)}   (cluster {cid})")
            current = path
        mark = RED + "!" if rx.search(line) else " "
        print(f"    {mark} {kind:<8} {line}{RESET}")
    print()


def cmd_label(args):
    from lcdiff.logcluster import LogCluster
    lc = LogCluster(args.kb, 1)
    ok = lc.label(args.cluster_id, args.note)
    lc.close()
    print(f"Cluster {args.cluster_id}: note saved." if ok else f"[ERROR] No cluster {args.cluster_id}.")


def cmd_export(args):
    from lcdiff.logcluster import LogCluster
    lc = LogCluster(args.kb, 1)
    lc.export(args.output)
    lc.close()
    print(f"Written: {args.output}")


def cmd_diff(args):
    from lcdiff.html_renderer import render_diff_to_html
    from lcdiff.normalization import read_lines
    from lcdiff.patience import diff_lines, display_ops
    from lcdiff.sequence import seq_distance

    a, b = args.a, args.b
    for f in (a, b):
        if not os.path.isfile(f):
            sys.exit(f"[ERROR] File not found: {f}")
    os.makedirs(args.out_dir, exist_ok=True)
    stem = f"{os.path.splitext(os.path.basename(a))[0]}_vs_{os.path.splitext(os.path.basename(b))[0]}"
    out = os.path.join(args.out_dir, stem + ".html")
    t0 = time.perf_counter()
    oa, na = read_lines(a, keep_original=True)
    ob, nb = read_lines(b, keep_original=True)
    res = diff_lines(na, nb)
    vec = res.vector()
    render_diff_to_html(display_ops(res, oa, ob), a, b, out,
                        {"deleted": len(res.deleted), "inserted": len(res.inserted),
                         "moved": len(res.moves), "distance": vec.overall_distance})
    print("\n" + GREEN + " Diff generated ".center(50, "-"))
    for k, v in [("File A", a), ("File B", b), ("Deleted", len(res.deleted)),
                 ("Inserted", len(res.inserted)), ("Moved", len(res.moves)),
                 ("Similarity", f"{vec.similarity_ratio:.4f}"),
                 ("Seq distance", f"{seq_distance(na, nb):.4f}  (exact LCS, used for clustering)"),
                 ("NED", f"{vec.overall_distance:.4f}"), ("Output", out),
                 ("Time", f"{time.perf_counter() - t0:.4f}s")]:
        print(f"{k:14}: {v}")
    print("-" * 50 + RESET + "\n")


def cmd_validate(args):
    from lcdiff.validate import run_validation
    r = run_validation(collect(args.targets, args.ext), args.kb, args.workers, args.truth)
    print("\n" + GREEN + " Validation ".center(56, "-"))
    for k, v in r.items():
        print(f"{k:30}: {v}")
    print("-" * 56 + RESET + "\n")


# ---------------------------------------------------------------------------------
def build_parser():
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--kb", default="knowledge_base", help="knowledge base directory")
    common.add_argument("--workers", type=int, default=default_workers(), help="parallel processes")
    common.add_argument("--ext", default=".log", help="comma-separated file extensions")
    common.add_argument("-o", "--output", default=os.path.join("outputs", "clusters.json"))

    p = argparse.ArgumentParser(description="Order-aware LogCluster for log files")
    sub = p.add_subparsers(dest="cmd", required=True)

    a = sub.add_parser("add", parents=[common], help="ingest a batch")
    a.add_argument("targets", nargs="+")
    a.add_argument("--theta", type=float, help="first add only: cosine threshold (0.5)")
    a.add_argument("--seq-eps", type=float, help="first add only: order threshold (0.30)")
    a.add_argument("--min-df", type=int, help="first add only: ignore events in fewer files (2)")
    a.add_argument("--contrast", action="store_true",
                   help="first add only: paper's contrast weight (needs a known-good first batch)")
    a.add_argument("--no-contrast", action="store_true", help=argparse.SUPPRESS)   # old flag
    a.add_argument("--top", type=int, default=15, help="new/unusual lines shown (15)")
    a.add_argument("--no-order", action="store_true", help="first add only: paper exactly")

    sub.add_parser("status", parents=[common], help="show clusters and batches")
    sub.add_parser("export", parents=[common], help="write clusters JSON")
    al = sub.add_parser("alerts", parents=[common], help="new / unusual lines per file")
    al.add_argument("--batch", type=int, help="batch id (default: last)")
    lb = sub.add_parser("label", parents=[common], help="attach a note to a cluster")
    lb.add_argument("cluster_id", type=int)
    lb.add_argument("note")

    d = sub.add_parser("diff", parents=[common], help="HTML diff of two files")
    d.add_argument("a")
    d.add_argument("b")
    d.add_argument("--out-dir", default="outputs")

    v = sub.add_parser("validate", parents=[common], help="day-by-day vs one-shot")
    v.add_argument("targets", nargs="+")
    v.add_argument("--truth", help="regex on file name, group 1 = true class")
    return p


def main():
    argv = sys.argv[1:]
    commands = {"add", "status", "export", "alerts", "label", "diff", "validate", "-h", "--help"}
    if argv and argv[0] not in commands:                       # shorthand forms
        if len(argv) >= 2 and os.path.isfile(argv[0]) and os.path.isfile(argv[1]):
            argv = ["diff"] + argv
        elif os.path.isdir(argv[0]):
            argv = ["add"] + argv
    if not argv:
        print(__doc__)
        return
    args = build_parser().parse_args(argv)
    args.ext = tuple(e.strip().lower() for e in args.ext.split(",") if e.strip())
    {"add": cmd_add, "status": cmd_status, "alerts": cmd_alerts, "label": cmd_label,
     "export": cmd_export,
     "diff": cmd_diff, "validate": cmd_validate}[args.cmd](args)


if __name__ == "__main__":
    main()
