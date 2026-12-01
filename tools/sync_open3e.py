"""
   Copyright 2026 MyHomeMyData

   Licensed under the Apache License, Version 2.0 (the "License");
   you may not use this file except in compliance with the License.
   You may obtain a copy of the License at

       http://www.apache.org/licenses/LICENSE-2.0

   Unless required by applicable law or agreed to in writing, software
   distributed under the License is distributed on an "AS IS" BASIS,
   WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
   See the License for the specific language governing permissions and
   limitations under the License.
"""

#
# Take over codecs, data points and enums from open3e (https://github.com/open3e/open3e)
#
# open3e is a package, so modules are imported as open3e.Open3E...
# E3onCAN uses the files as plain modules, so these imports are adapted.
#
# Usage:
#   python3 tools/sync_open3e.py              update files from branch develop
#   python3 tools/sync_open3e.py -b master    update files from branch master
#   python3 tools/sync_open3e.py --check      only compare, exit code 1 if files differ
#

import argparse
import difflib
import re
import sys
import urllib.request
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
URL = 'https://raw.githubusercontent.com/open3e/open3e/{branch}/{path}'

TEST_HEADER = '# Adapted from open3e, tests/test_codecs.py (Apache-2.0): https://github.com/open3e/open3e\n'


def replace(text, old, new, fname):
    if not old in text:
        sys.exit(f'ERROR: "{old.strip()}" not found in {fname}. Please check changes in open3e and adapt this script.')
    return text.replace(old, new)


def adapt_imports(text):
    # open3e.Open3Ecodecs => Open3Ecodecs, etc.
    return re.sub(r'\bopen3e\.(Open3E\w+)', r'\1', text)


def adapt_codecs(text, fname):
    text = adapt_imports(text)
    # used by E3onCAN only
    if not re.search(r'^import json$', text, re.M):
        text = replace(text, 'import datetime\n', 'import datetime\nimport json\n', fname)
    if not re.search(r'^flag_dev = ', text, re.M):
        text = replace(text, 'flag_binary = False\n', 'flag_binary = False\nflag_dev = "vcal"\n', fname)
    return text


def adapt_datapoints(text, fname):
    text = adapt_imports(text)
    return replace(text, 'from Open3Ecodecs import *\n', 'import Open3Ecodecs\nfrom Open3Ecodecs import *\n', fname)


def adapt_test_codecs(text, fname):
    return TEST_HEADER + adapt_imports(text)


# local file: (path in open3e, adaption)
FILES = {
    'Open3Ecodecs.py':             ('src/open3e/Open3Ecodecs.py', adapt_codecs),
    'Open3Edatapoints.py':         ('src/open3e/Open3Edatapoints.py', adapt_datapoints),
    'Open3EdatapointsVariants.py': ('src/open3e/Open3EdatapointsVariants.py', lambda text, fname: adapt_imports(text)),
    'Open3Eenums.py':              ('src/open3e/Open3Eenums.py', lambda text, fname: adapt_imports(text)),
    'Open3Edatapoints.md':         ('src/open3e/Open3Edatapoints.md', lambda text, fname: text),
    'tests/test_codecs.py':        ('tests/test_codecs.py', adapt_test_codecs),
}


def download(branch, path):
    with urllib.request.urlopen(URL.format(branch=branch, path=path), timeout=30) as response:
        return response.read().decode('utf-8')


def version(text):
    match = re.search(r'"Version"\s*:\s*"(\d+)"', text)
    return match[1] if match else None


parser = argparse.ArgumentParser(description='Take over codecs, data points and enums from open3e')
parser.add_argument('-b', '--branch', type=str, default='develop', help='branch of open3e, default: develop')
parser.add_argument('--check', action='store_true', help='only compare files, exit code 1 if files differ')
args = parser.parse_args()

changed = []
for fname, (path, adapt) in FILES.items():
    new = adapt(download(args.branch, path), fname)
    local = REPO / fname
    old = local.read_text(encoding='utf-8') if local.exists() else ''
    if new == old:
        print(f'unchanged  {fname}')
        continue
    changed.append(fname)
    diff = list(difflib.unified_diff(old.splitlines(), new.splitlines(), lineterm='', n=0))
    lines = sum(1 for line in diff if line[:1] in '+-' and line[:3] not in ['+++', '---'])
    info = f'{version(old)} => {version(new)}' if version(new) and version(old) != version(new) else ''
    print(f'changed    {fname}: {lines} lines {info}')
    if not args.check:
        local.write_text(new, encoding='utf-8', newline='')

if not changed:
    print(f'\nAll files are up to date with open3e branch {args.branch}.')
elif args.check:
    print(f'\n{len(changed)} file(s) differ from open3e branch {args.branch}.')
    sys.exit(1)
else:
    print(f'\n{len(changed)} file(s) updated from open3e branch {args.branch}. Please run the tests, check the diff and update version and changelog.')
