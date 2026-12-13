"""
lcdiff - order-aware LogCluster for log files.

Stage 1 (Lin et al., ICSE 2016): which events occur?   -> weighted cosine, complete linkage
Stage 2 (extension)            : in which order?        -> exact LCS sequence distance
Line check (extension)         : anything never seen?   -> new / unusual lines per file
"""
__version__ = "5.0.0"
