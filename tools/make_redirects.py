#!/usr/bin/env python3
"""Small pages at the old addresses that forward to the clean ones (links shared before December 2026).

    python3 tools/make_redirects.py site
"""
import sys
from pathlib import Path

OLD = {
    'immersive.html': '/',
    'immersive-en.html': '/en/',
    'immersive-pcs.html': '/pl-cz-sk/',
    'immersive-pcs-en.html': '/en/pl-cz-sk/',
}

PAGE = '''<!DOCTYPE html>
<html><head><meta charset="utf-8"><title>SNOWBUDDY</title>
<link rel="canonical" href="https://snowbuddy.eu{to}"><meta name="robots" content="noindex">
<meta http-equiv="refresh" content="0;url={to}">
<script>location.replace('{to}'+location.search+location.hash)</script>
</head><body><a href="{to}">snowbuddy.eu{to}</a></body></html>
'''

if __name__ == '__main__':
    site = Path(sys.argv[1])
    for old, to in OLD.items():
        (site / old).write_text(PAGE.format(to=to), encoding='utf-8')
    print(f'make_redirects: {len(OLD)} old addresses forward to the clean ones')
