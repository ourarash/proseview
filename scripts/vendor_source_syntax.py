#!/usr/bin/env python3
"""Refresh the pinned, local Markdown syntax parser. Never run at app startup.

Only Lezer's parser and tree/highlight utilities are shipped, without CodeMirror
or an editor framework. Run this script when deliberately updating the pins.
"""
from __future__ import annotations

import gzip
import re
import urllib.request
from pathlib import Path

VENDOR = Path(__file__).resolve().parents[1] / 'proseview/templates/vendor'
MODULES = {
    '/@lezer/common@1.5.7/es2022/common.mjs': 'source-common-1.5.7.mjs',
    '/@lezer/highlight@1.2.5/X-ZEBsZXplci9jb21tb25AMS41Ljc/es2022/highlight.mjs': 'source-highlight-1.2.5.mjs',
    '/@lezer/markdown@1.8.3/X-ZEBsZXplci9jb21tb25AMS41LjcsQGxlemVyL2hpZ2hsaWdodEAxLjIuNQ/es2022/markdown.mjs': 'source-markdown-1.8.3.mjs',
}
IMPORT = re.compile(r'''(\bfrom\s*|\bimport\s*)(['"])([^'"]+)\2''')


def fetch(url: str) -> str:
    with urllib.request.urlopen(url, timeout=30) as response:
        return response.read().decode('utf-8')


def main() -> None:
    total = compressed = 0
    for remote, name in MODULES.items():
        source = fetch('https://esm.sh' + remote)

        def local(match: re.Match[str]) -> str:
            prefix, quote, spec = match.groups()
            # Fail closed if an update introduces another dependency.
            return f'{prefix}{quote}./{MODULES[spec]}{quote}'

        source = IMPORT.sub(local, source)
        source = re.sub(r'^\s*//[#@]\s*sourceMappingURL=.*$', '', source, flags=re.M)
        data = source.encode('utf-8')
        (VENDOR / name).write_bytes(data)
        total += len(data)
        compressed += len(gzip.compress(data))
    notices = []
    for package, version in [('common', '1.5.7'), ('highlight', '1.2.5'), ('markdown', '1.8.3')]:
        notices.append(f'@lezer/{package}@{version}\n' + fetch(
            f'https://cdn.jsdelivr.net/npm/@lezer/{package}@{version}/LICENSE'))
    (VENDOR / 'source-syntax-LICENSE.txt').write_text('\n\n'.join(notices), encoding='utf-8')
    print(f'Vendored {len(MODULES)} syntax modules: {total:,} bytes, {compressed:,} gzip bytes')


if __name__ == '__main__':
    main()
