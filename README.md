# Log Clustering – order-aware, incremental

Groups log files that show the **same behaviour**, day by day, without re-processing earlier days, and reports any **log line never seen before**.

- **Incremental:** each day only the new files are processed and compared with the clusters stored from earlier days.
- **Order-aware:** two runs with the same lines in a different order, or with lines repeated more often, are treated as different behaviours.
- **Error lines are not missed:** every file is also checked for new or unusual lines, even when it joins a known cluster.
- **Small:** all state is one SQLite file (about 1 MB per 1,000 files). Old log files are not needed afterwards.

Based on **LogCluster** (Lin et al., *Log Clustering based Problem Identification for Online Service Systems*, ICSE 2016), extended with an order check and a line check.

---

## Quick start

```bash
# Day 1 – builds the knowledge base (settings are fixed from here on)
python main.py add logs/day1/ --seq-eps 0.015

# Look at the clusters and give each one a short note (optional)
python main.py status
python main.py label 1 "Normal run of test A"

# Every following day – only the new files are processed
python main.py add logs/day2/
python main.py alerts          # new / unusual lines, per file
```

---

## Commands

| Command | What it does |
|---|---|
| `python main.py add DIR [DIR ...]` | Process a batch (one day). The first `add` builds the knowledge base. |
| `python main.py status` | Clusters, notes and the history of every batch. |
| `python main.py alerts [--batch N]` | Reported lines per file (default: last batch). |
| `python main.py label ID "NOTE"` | Attach a note to a cluster, e.g. what it means or the known fix. |
| `python main.py export [-o FILE]` | Write all clusters to JSON (also written after every `add`). |
| `python main.py validate DIR [DIR ...]` | Check that day-by-day gives the same result as processing everything at once. |


---

## How it works

For every batch of files:

1. **Normalise** each line: timestamps, uptimes, PIDs, hex values, IPs and paths are masked, so two runs differing only in these values look identical.
2. **Stage 1 – which lines occur?** Each file becomes a weighted set of lines (rare lines weigh more). Files are grouped by cosine similarity with hierarchical clustering (threshold `theta`).
3. **Stage 2 – in which order?** Inside each group, files are compared line by line in order (longest common subsequence). Files that differ too much (`seq_eps`) are split off. Repeated lines count.
4. **Match with the knowledge base.** Each group's most typical file (its *representative*) is compared with the stored representatives:
   - **recurrent** – matches a known cluster; the files join it and its note is shown
   - **new** – no match; a new cluster is created. Open its representative to see what it is.
5. **Line check** (from day 2 on), for every file:
   - **NEW** – a line never seen in any earlier file
   - **UNUSUAL** – a line seen before, but never in this file's cluster, that matches an alert keyword (`error`, `fail`, `panic`, …)
   - lines matching a keyword are marked **`!`**

Earlier days are never processed again; only the stored representatives and line counts are used.

---

## Reading the output

```
  cluster  status    files     cos    seq alerts  representative  [note]
        1  recurrent    50   0.000  0.002      5  FULL_d2_017.log [Normal run of test A]
        6  new          20   0.000  0.000      0  K_d2_016.log

  Lines never seen before (new) / unusual for their cluster: 3 distinct, in 5 file(s)
    kind     files  clusters   line
  ! new          1  1          ... ext4-fs error (device sda2): detected aborted journal
```

| Column | Meaning |
|---|---|
| `status` | `recurrent` = known behaviour, `new` = behaviour not seen before |
| `cos`, `seq` | distance of the cluster's representative to the matched known cluster (0 for new clusters) |
| `alerts` | number of files in the cluster with reported lines |
| `kind` | `new` or `unusual` (see "How it works") |
| `!` | the line matches an alert keyword |

Every day, look at: **1)** `new` clusters (open their representative), **2)** lines marked `!`.

---

## Settings

Set at the **first `add` only**; they are stored in the knowledge base and reused every day.

| Option | Default | Meaning |
|---|---|---|
| `--seq-eps` | 0.30 | Max order difference within a cluster. `0.30` ≈ at least 70 % of lines shared in the same order. **For long logs use a small value** (e.g. `0.015`, see below). |
| `--theta` | 0.5 | Max difference in which lines occur (cosine distance). |
| `--min-df` | 2 | Lines occurring in fewer files are ignored for similarity. |
| `--contrast` | off | The paper's extra weight for lines not seen on day 1. Use only with a large, known-good first day. |
| `--no-order` | off | Ignore order (the paper's original method). |

Alert keywords and the maximum number of reported lines per file are in `lcdiff/config.py` (`alert_keywords`, `max_alert_lines`). Change them **before** the first `add`.


### Changing settings later

Delete the knowledge base and start again from day 1:

```bash
rm -rf knowledge_base
```

---

## The knowledge base

One SQLite file: `knowledge_base/knowledge_base.db`

| Table | Contents |
|---|---|
| `meta` | settings, number of files seen |
| `events` | every distinct normalised line (as a hash) and how many files contain it |
| `clusters` | per cluster: representative path, its lines in order (compressed), note |
| `files` | every file: its cluster and distances to the representative |
| `cluster_events` | which lines have been seen in which cluster |
| `alerts` | every reported line, per file and day |
| `batches` | statistics per day |

Examples:

```bash
sqlite3 knowledge_base/knowledge_base.db "SELECT cluster_id, rep_path, note FROM clusters;"
sqlite3 knowledge_base/knowledge_base.db "SELECT batch_id, path FROM alerts WHERE line LIKE '%panic%';"
```

The representative's **original** file is not copied, only its normalised lines. Keep the representative files if it is required to read the raw lines later.

---

## Limitations

- Clusters are never merged or split after they are created.
- A cluster's representative is chosen when the cluster is created and never changes.
- Lines that already occurred on day 1 are known for their cluster, including error lines.
- A known line occurring more often than usual is not reported by the line check (large changes still show up as a different cluster).
- With a small first day, normal but not-yet-seen lines are reported as NEW during the first days.
- One batch should stay below about 15,000 files (memory).

---
