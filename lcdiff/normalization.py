"""
normalization.py
================
Raw log line -> log event (template) by masking volatile tokens.
This is the "log parsing / abstraction" step of LogCluster (paper Sec 2.1, 3.2).
Patterns are compiled once at import time.
"""

import re
import sys

_RULES = [
    (re.compile(r'\x1B(?:[@-Z\\-_]|\[[0-?]*[ -/]*[@-~])'), ''),                      # ANSI codes
    (re.compile(r'<\d+>\d+'), '<PRI>'),                                               # syslog priority
    (re.compile(r'\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}(?:\+\d{2}:\d{2})?'), '<TS>'),
    (re.compile(r'\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}'), '<TS>'),
    (re.compile(r'\d{4}/\d{2}/\d{2} \d{2}:\d{2}:\d{2}'), '<TS>'),                    # 2021/01/18 09:02:27
    (re.compile(r'\[\s*\d+\.\d+\s*\]'), '[<TIME>]'),                                  # kernel uptime
    (re.compile(r'(?<=\s)\d+\.\d{6}\]'), '<TIME>]'),                                  # uptime without '['
    (re.compile(r"'\d+-\d+'"), "'<ID>'"),                                             # thread ids '7197-7197'
    (re.compile(r'0x[0-9a-fA-F]+'), '<HEX>'),
    (re.compile(r'\b(?:\d{1,3}\.){3}\d{1,3}(?:/\d{1,2})?\b'), '<IP>'),
    (re.compile(r'/(?:[\w.-]+/)+[\w.-]*'), '<PATH>'),
    (re.compile(r'\[[0-9a-fA-F]{4}:[0-9a-fA-F]{4}\]'), '[<HWID>]'),
    (re.compile(r'\b\d{2}:\d{2}\b'), '<ID>'),
    (re.compile(r'\b(pid|tid|thread|handle)[:=]?\s*\d+\b', re.IGNORECASE), r'\1:<ID>'),
    (re.compile(r'\[\d+\]'), '[<ID>]'),
    (re.compile(r'^\s*\d+\.\s*(?:comment|step)?[:\s]*', re.IGNORECASE), ''),          # step numbers
    (re.compile(r'\s+'), ' '),
]


def normalize_line(line: str) -> str:
    for pattern, repl in _RULES:
        line = pattern.sub(repl, line)
    return line.strip().lower()


def read_lines(path, keep_original=False):
    """Non-empty normalised lines of a file (and the aligned originals if asked)."""
    orig, norm = [], []
    with open(path, "r", encoding="utf-8", errors="ignore") as f:
        for raw in f:
            raw = raw.rstrip("\r\n")
            n = normalize_line(raw)
            if n:
                norm.append(sys.intern(n))
                if keep_original:
                    orig.append(raw)
    return (orig, norm) if keep_original else norm
