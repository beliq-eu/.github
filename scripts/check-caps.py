#!/usr/bin/env python3
"""Checks the size and complexity caps against cap-values.json, the one source of their values.

Two modes.

`values <repo>...` reads each repo's root config files as text and never runs them, because
they import packages the guard does not install:

- In an ESLint config (eslint.config.js, .mjs, .cjs, .ts, .mts or .cts), every occurrence of a
  cap rule must be at `error` with the value in cap-values.json. The one exception is
  `max-lines-per-function` turned off, which is how a config spares its test files. A config
  that names one cap rule must set all of them. `max-lines` is required only in a repo with no
  file-size-baseline.json, because a repo with one checks file length with its own script.
- In ruff's settings (pyproject.toml's `tool.ruff`, ruff.toml or .ruff.toml), a config that
  selects one cap code or sets one cap limit must select all three codes, set the three limits
  to the values in cap-values.json, and ignore none of the codes, in `ignore` or in
  `per-file-ignores`.
- In scripts/check-file-size.mjs, where a repo has one, `CAP` must equal `fileSizeCap`.

ESLint and ruff each read only one config file, so where a repo's root holds more than one
config for the same tool and one of them sets caps, every one of them must.

A repo with no cap in any of these files passes: the list of repos that must carry caps would
name private repos, so it is not kept here. Deleting every cap from a config therefore passes,
and shows in the pull request's diff.

`exceptions <base> <head>` reads what a pull request adds and fails on a new exception to a
cap, unless the pull request body has a `Cap-Exception: <reason>` line. A new exception is:

- an `eslint-disable` comment or an inline `/* eslint ... */` config that names a cap rule,
  or an `eslint-disable` that names no rule and so turns every rule off;
- a noqa comment, ruff's or flake8's file-wide one included, that names a cap code or names
  no code at all;
- one more block in a root ESLint config that turns `max-lines-per-function` off;
- a higher count for a file and cap rule in eslint-suppressions.json;
- a file new to file-size-baseline.json. A recorded file whose record rises is not an
  exception: the record shows the growth in the diff, where the pull request says why.

A renamed file keeps the comments and entries of its old path. Within one file, an added
comment is matched by a removed one of the same kind, and on a line that starts a function or
class, by one on the same function or class, so an edited line keeps its comment. An ESLint
comment above a function names no function, so one removed and another added in the same file
match. A comment that moves from one line to a whole file counts as new. ruff's
`per-file-ignores` takes no cap code at all: the values mode refuses it.

A Cap-Exception line inside an HTML comment or a fenced code block does not count, so a pull
request template can show it.

Usage: check-caps.py values <repo>...
       check-caps.py exceptions <base> <head>
The pull request body comes from the PR_BODY environment variable.
Exit codes: 0 clean, 1 findings, 2 the check itself could not run.
"""

import json
import os
import re
import subprocess
import sys
import tomllib
from collections import Counter
from pathlib import Path

VALUES = json.loads((Path(__file__).resolve().parent.parent / 'cap-values.json').read_text())
ESLINT_RULES = VALUES['eslint']
RUFF_CODES = VALUES['ruff']['codes']
RUFF_LIMITS = {table: VALUES['ruff'][table] for table in ('mccabe', 'pylint')}

# ESLint's own search order. Any of these in a repo's root is a config ESLint may read.
ESLINT_CONFIGS = ('eslint.config.js', 'eslint.config.mjs', 'eslint.config.cjs',
                  'eslint.config.ts', 'eslint.config.mts', 'eslint.config.cts')
RUFF_CONFIGS = ('.ruff.toml', 'ruff.toml', 'pyproject.toml')
OFF_ALLOWED = 'max-lines-per-function'
OFF_VALUES = ('off', 0, ['off'], [0])
ERROR_LEVELS = ('error', 2)
# A repo with this file measures file length with its own script, not with ESLint.
FILE_SIZE_BASELINE = 'file-size-baseline.json'
FILE_SIZE_SCRIPT = 'scripts/check-file-size.mjs'
ESLINT_SUPPRESSIONS = 'eslint-suppressions.json'

RULE_NAMES = '|'.join(re.escape(r) for r in sorted(ESLINT_RULES, key=len, reverse=True))
# A cap rule as an object key: quoted, or bare for the one name without a dash.
RULE_KEY = re.compile(rf'''(?<![\w$.\-/@])(?:(["'])({RULE_NAMES})\1|(complexity))\s*:''')
CAP_CONST = re.compile(r'\bexport\s+const\s+CAP\s*=\s*([^;\n]+)')

JS_EXTENSIONS = ('.js', '.mjs', '.cjs', '.jsx', '.ts', '.mts', '.cts', '.tsx', '.vue', '.svelte',
                 '.astro')
PY_EXTENSIONS = ('.py', '.pyi')
ESLINT_DISABLE = re.compile(r'eslint-disable(?:-next-line|-line)?(?![\w-])(.*)')
ESLINT_INLINE = re.compile(r'/\*\s*eslint\s+(.*?)(?:\*/|$)')
NOQA = re.compile(r'#\s*(?:(?:ruff|flake8)\s*:\s*)?noqa\b(?:\s*:\s*([A-Za-z0-9, ]+))?', re.I)
SKIP_DIR = re.compile(r'(^|/)(vendor|node_modules)/')

TRAILER = re.compile(r'^[ \t]*(?:[-*][ \t]+)?cap-exception:(.*)$', re.I | re.M)
HIDDEN = re.compile(r'<!--.*?(?:-->|\Z)|^[ \t]*(```|~~~).*?(?:^[ \t]*\1|\Z)', re.S | re.M)


class CheckError(Exception):
    """The check could not run."""


class Unreadable(Exception):
    """A value in a config is not a literal this check can read."""


# --- Reading a JavaScript config as text -------------------------------------------------

def strip_comments(text):
    """The text with every comment blanked to spaces, newlines kept, so offsets still hold."""
    out = list(text)
    i, n = 0, len(text)
    while i < n:
        c = text[i]
        if c in '"\'`':
            i += 1
            while i < n and text[i] != c:
                i += 2 if text[i] == '\\' else 1
            i += 1
        elif text.startswith('//', i):
            while i < n and text[i] != '\n':
                out[i] = ' '
                i += 1
        elif text.startswith('/*', i):
            end = text.find('*/', i + 2)
            end = n if end < 0 else end + 2
            for j in range(i, end):
                if out[j] != '\n':
                    out[j] = ' '
            i = end
        else:
            i += 1
    return ''.join(out)


class Literal:
    """Reads one JavaScript literal: a string, number, boolean, null, array or plain object."""

    NUMBER = re.compile(r'-?\d+(?:\.\d+)?')
    IDENT = re.compile(r'[A-Za-z_$][\w$]*')

    def __init__(self, text, pos):
        self.text, self.pos = text, pos

    def skip(self):
        while self.pos < len(self.text) and self.text[self.pos].isspace():
            self.pos += 1

    def peek(self):
        self.skip()
        return self.text[self.pos] if self.pos < len(self.text) else ''

    def expect(self, char):
        if self.peek() != char:
            raise Unreadable(f'expected {char!r}')
        self.pos += 1

    def value(self):
        c = self.peek()
        if c in '"\'':
            return self.string()
        if c == '[':
            return self.sequence('[', ']', self.value)
        if c == '{':
            return dict(self.sequence('{', '}', self.member))
        number = self.NUMBER.match(self.text, self.pos)
        if number:
            self.pos = number.end()
            return float(number.group()) if '.' in number.group() else int(number.group())
        word = self.IDENT.match(self.text, self.pos)
        if word and word.group() in ('true', 'false', 'null'):
            self.pos = word.end()
            return {'true': True, 'false': False, 'null': None}[word.group()]
        raise Unreadable('not a literal')

    def string(self):
        quote = self.text[self.pos]
        end = self.pos + 1
        while end < len(self.text) and self.text[end] != quote:
            end += 2 if self.text[end] == '\\' else 1
        raw = self.text[self.pos + 1:end]
        self.pos = end + 1
        if '\\' in raw:
            raise Unreadable('an escape inside a string')
        return raw

    def member(self):
        if self.peek() in '"\'':
            key = self.string()
        else:
            word = self.IDENT.match(self.text, self.pos)
            if not word:
                raise Unreadable('not a plain object key')
            key = word.group()
            self.pos = word.end()
        self.expect(':')
        return key, self.value()

    def sequence(self, open_, close, item):
        self.expect(open_)
        items = []
        while self.peek() != close:
            items.append(item())
            if self.peek() == ',':
                self.pos += 1
            elif self.peek() != close:
                raise Unreadable(f'expected "," or {close!r}')
        self.pos += 1
        return items


def same(a, b):
    """Equal as JSON, so 1 and true, or 25 and 25.0, differ."""
    return json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True)


def line_of(text, pos):
    return text.count('\n', 0, pos) + 1


def eslint_findings(path, has_baseline):
    """(findings, capped) for one ESLint config."""
    text = strip_comments(path.read_text())
    findings, named, at_cap, wrong = [], set(), set(), set()
    for match in RULE_KEY.finditer(text):
        rule = match.group(2) or match.group(3)
        where = f'{path}:{line_of(text, match.start())}'
        named.add(rule)
        try:
            value = Literal(text, match.end()).value()
        except Unreadable as err:
            findings.append(f'{where}: {rule}: cannot read the value as a literal ({err})')
            wrong.add(rule)
            continue
        if rule == OFF_ALLOWED and any(same(value, off) for off in OFF_VALUES):
            continue
        cap = ESLINT_RULES[rule]
        if isinstance(value, list) and len(value) == 2 and value[0] in ERROR_LEVELS and same(value[1], cap):
            at_cap.add(rule)
        else:
            wrong.add(rule)
            findings.append(f'{where}: {rule} is {json.dumps(value)}, the cap is {json.dumps(["error", cap])}')
    if named:
        for rule, cap in ESLINT_RULES.items():
            if rule not in at_cap and rule not in wrong and not (rule == 'max-lines' and has_baseline):
                findings.append(f'{path}: sets caps but not {rule} at {json.dumps(["error", cap])}')
    return findings, bool(named)


# --- ruff ----------------------------------------------------------------------------------

def covers(selector, code):
    return selector == 'ALL' or code.startswith(selector)


def ruff_settings(path):
    """ruff's settings in one file, or None when the file holds none."""
    with path.open('rb') as handle:
        data = tomllib.load(handle)
    if path.name == 'pyproject.toml':
        return data.get('tool', {}).get('ruff')
    return data


def ruff_tables(settings):
    """The settings table and its `lint` table: ruff still reads lint settings at the top."""
    lint = settings.get('lint', {})
    return [settings, lint] if isinstance(lint, dict) else [settings]


def ruff_capped(settings):
    tables = ruff_tables(settings)
    selected = [s for t in tables for key in ('select', 'extend-select') for s in t.get(key, [])]
    if any(covers(s, c) for s in selected for c in RUFF_CODES):
        return True
    return any(key in t.get(table, {}) for t in tables for table, limits in RUFF_LIMITS.items()
               for key in limits)


def ruff_ignores_per_file(settings):
    """Each (glob, selector) pair in per-file-ignores that covers a cap code."""
    pairs = set()
    for table in ruff_tables(settings):
        for key in ('per-file-ignores', 'extend-per-file-ignores'):
            for glob, selectors in table.get(key, {}).items():
                pairs.update((glob, s) for s in selectors if any(covers(s, c) for c in RUFF_CODES))
    return pairs


def ruff_findings(path, settings):
    tables = ruff_tables(settings)
    findings = []
    selected = [s for t in tables for key in ('select', 'extend-select') for s in t.get(key, [])]
    ignored = [s for t in tables for key in ('ignore', 'extend-ignore') for s in t.get(key, [])]
    for code in RUFF_CODES:
        if not any(covers(s, code) for s in selected):
            findings.append(f'{path}: sets caps but does not select {code}')
        for selector in ignored:
            if covers(selector, code):
                findings.append(f'{path}: ignores {code} through "{selector}"')
    for glob, selector in sorted(ruff_ignores_per_file(settings)):
        findings.append(f'{path}: per-file-ignores "{glob}" ignores a cap code through "{selector}"')
    for table, limits in RUFF_LIMITS.items():
        for key, expected in limits.items():
            found = [t[table][key] for t in tables if key in t.get(table, {})]
            if not found:
                findings.append(f'{path}: sets caps but not {table}.{key} = {expected}')
            findings.extend(f'{path}: {table}.{key} is {json.dumps(v)}, the cap is {expected}'
                            for v in found if not same(v, expected))
    return findings


def ruff_file(path, settings):
    if not ruff_capped(settings):
        return [], False
    return ruff_findings(path, settings), True


# --- values mode ---------------------------------------------------------------------------

def one_tool(configs, read):
    """Findings for one tool's root configs: each capped one checked, all capped if one is."""
    findings, capped, uncapped = [], [], []
    for path in configs:
        file_findings, is_capped = read(path)
        findings.extend(file_findings)
        (capped if is_capped else uncapped).append(path)
    if capped:
        findings.extend(f'{path}: sets no caps, but {capped[0].name} beside it does, and the tool '
                        'reads only one of them' for path in uncapped)
    return findings, len(configs)


def repo_findings(repo):
    """(findings, number of files read) for one repository."""
    has_baseline = (repo / FILE_SIZE_BASELINE).is_file()
    eslint = [repo / n for n in ESLINT_CONFIGS if (repo / n).is_file()]
    findings, read = one_tool(eslint, lambda p: eslint_findings(p, has_baseline))

    ruff = []
    for path in (repo / n for n in RUFF_CONFIGS if (repo / n).is_file()):
        try:
            settings = ruff_settings(path)
        except (tomllib.TOMLDecodeError, UnicodeDecodeError) as err:
            findings.append(f'{path}: cannot read as TOML ({err})')
            continue
        if settings is not None:
            ruff.append((path, settings))
    more, count = one_tool([p for p, _ in ruff], lambda p: ruff_file(p, dict(ruff)[p]))
    findings += more
    read += count

    script = repo / FILE_SIZE_SCRIPT
    if script.is_file():
        read += 1
        text = strip_comments(script.read_text())
        match = CAP_CONST.search(text)
        if not match:
            findings.append(f'{script}: no `export const CAP = <number>` to read')
        elif match.group(1).strip() != str(VALUES['fileSizeCap']):
            findings.append(f'{script}:{line_of(text, match.start())}: CAP is {match.group(1).strip()}, '
                            f'the cap is {VALUES["fileSizeCap"]}')
    return findings, read


def values_mode(repos):
    failed = 0
    for name in repos:
        repo = Path(name)
        if not repo.is_dir():
            raise CheckError(f'{name} is not a directory')
        findings, read = repo_findings(repo)
        for finding in findings:
            print(finding, file=sys.stderr)
        failed += bool(findings)
        print(f'check-caps: {name}: {read} config files read, {len(findings)} findings')
    if failed:
        print('Set each cap to its value in cap-values.json in beliq-eu/.github. A function or file '
              'that cannot meet a cap gets an exception the pull request names in a Cap-Exception line, '
              'never a raised value.', file=sys.stderr)
    return 1 if failed else 0


# --- exceptions mode -----------------------------------------------------------------------

def git(*args):
    result = subprocess.run(['git', '-c', 'core.quotePath=false', *args], capture_output=True)
    if result.returncode != 0:
        raise CheckError(f"git {' '.join(args)}: {result.stderr.decode(errors='replace').strip()}")
    return result.stdout.decode(errors='replace')


def file_at(ref, path):
    """A file's text at a commit, or None where it does not exist there."""
    result = subprocess.run(['git', 'show', f'{ref}:{path}'], capture_output=True)
    return result.stdout.decode(errors='replace') if result.returncode == 0 else None


def comment_suppression(path, line):
    """What a source line's comment turns off, as (tool, scope, rule or code...), or None.

    The scope is part of the answer, so a comment that moves from one line to a whole file
    counts as a new exception."""
    if path.endswith(JS_EXTENSIONS):
        disable = ESLINT_DISABLE.search(line)
        if disable:
            scope = 'line' if disable.group(0).startswith(('eslint-disable-line', 'eslint-disable-next-line')) \
                else 'file'
            listed = disable.group(1).split('*/')[0].split('--')[0]
            names = [n.strip() for n in listed.split(',') if n.strip()]
            if not names:
                return ('eslint', scope, 'every rule')
        else:
            inline = ESLINT_INLINE.search(line)
            if not inline:
                return None
            scope = 'file'
            names = re.findall(rf'''["']?({RULE_NAMES})["']?\s*:''', inline.group(1))
        hit = tuple(sorted({n for n in names if n in ESLINT_RULES}))
        return ('eslint', scope, *hit) if hit else None
    if path.endswith(PY_EXTENSIONS):
        noqa = NOQA.search(line)
        if not noqa:
            return None
        scope = 'file' if re.match(r'#\s*(ruff|flake8)', noqa.group(0), re.I) else 'line'
        if not noqa.group(1):
            return ('ruff', scope, 'every rule')
        codes = [c.upper() for c in re.split(r'[,\s]+', noqa.group(1)) if c]
        hit = tuple(sorted({c for c in RUFF_CODES for s in codes if covers(s, c)}))
        return ('ruff', scope, *hit) if hit else None
    return None


HUNK = re.compile(r'@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@')


def diff_lines(base, head):
    """(path, line number, '+' or '-', text) for every changed line of a source file."""
    names = git('diff', '--name-only', '--no-renames', '-z', base, head).split('\0')
    for path in names:
        if not path or SKIP_DIR.search(path) or not path.endswith(JS_EXTENSIONS + PY_EXTENSIONS):
            continue
        out = git('diff', '-U0', '--no-renames', '--no-color', '--no-ext-diff', base, head, '--',
                  f':(literal){path}')
        old = new = old_left = new_left = 0
        for line in out.split('\n'):
            if old_left or new_left:
                if line.startswith('-'):
                    yield path, old, '-', line[1:]
                    old, old_left = old + 1, old_left - 1
                elif line.startswith('+'):
                    yield path, new, '+', line[1:]
                    new, new_left = new + 1, new_left - 1
                continue
            hunk = HUNK.match(line)
            if hunk:
                old, new = int(hunk.group(1)), int(hunk.group(3))
                old_left = int(hunk.group(2) or 1)
                new_left = int(hunk.group(4) or 1)


def renames(base, head):
    """Each renamed file's new path mapped to its old one, as git finds them."""
    fields = git('diff', '--name-status', '-M', '-z', base, head).split('\0')
    moved, i = {}, 0
    while i < len(fields) and fields[i]:
        if fields[i].startswith('R'):
            moved[fields[i + 2]] = fields[i + 1]
            i += 3
        else:
            i += 2
    return moved


OWNER = re.compile(r'^\s*(?:export\s+)?(?:async\s+)?(?:def|class|function\*?)\s+([\w$]+)')


def comment_exceptions(base, head, moved):
    """Comments that turn a cap off, added and not matched by one removed from the same file
    and, where the line names it, the same function or class."""
    added, removed, where = Counter(), Counter(), {}
    for path, number, sign, text in diff_lines(base, head):
        kind = comment_suppression(path, text)
        if kind:
            owner = OWNER.match(text)
            key = (moved.get(path, path) if sign == '+' else path, owner and owner.group(1), kind)
            (added if sign == '+' else removed)[key] += 1
            if sign == '+':
                where.setdefault(key, []).append(f'{path}:{number}')
    found = []
    for key, count in (added - removed).items():
        tool, scope, *names = key[2]
        found.extend(f'{place}: a comment that turns off {", ".join(names)} for a {scope}'
                     for place in where[key][-count:])
    return found


def json_at(ref, path):
    text = file_at(ref, path)
    if text is None:
        return {}
    try:
        return json.loads(text)
    except json.JSONDecodeError as err:
        raise CheckError(f'{path} at {ref} is not JSON: {err}') from err


def count_exceptions(base, head, moved):
    """A higher suppression count for a file and cap rule, and a file new to the file-length
    records. A renamed file keeps the entries of its old path."""
    found = []
    old, new = json_at(base, ESLINT_SUPPRESSIONS), json_at(head, ESLINT_SUPPRESSIONS)
    for file, rules in new.items():
        before = old.get(moved.get(file, file), {})
        for rule in ESLINT_RULES:
            count, was = rules.get(rule, {}).get('count', 0), before.get(rule, {}).get('count', 0)
            if count > was:
                found.append(f'{ESLINT_SUPPRESSIONS}: {file} {rule} count {was} -> {count}')
    old, new = json_at(base, FILE_SIZE_BASELINE), json_at(head, FILE_SIZE_BASELINE)
    found.extend(f'{FILE_SIZE_BASELINE}: {file} is new, at {lines} lines'
                 for file, lines in new.items() if moved.get(file, file) not in old)
    return found


def off_blocks(text):
    """How often a config turns the function-length cap off."""
    text = strip_comments(text)
    count = 0
    for match in RULE_KEY.finditer(text):
        if (match.group(2) or match.group(3)) != OFF_ALLOWED:
            continue
        try:
            value = Literal(text, match.end()).value()
        except Unreadable:
            continue
        count += any(same(value, off) for off in OFF_VALUES)
    return count


def config_exceptions(base, head):
    """A new block in a root ESLint config that turns the function-length cap off."""
    found = []
    for name in ESLINT_CONFIGS:
        before, after = (off_blocks(file_at(ref, name) or '') for ref in (base, head))
        if after > before:
            found.append(f'{name}: {OFF_ALLOWED} turned off in {after} blocks, {before} before')
    return found


def reasons(body):
    visible = HIDDEN.sub('', body or '')
    return [m.group(1).strip().strip('`').strip() for m in TRAILER.finditer(visible)]


def exceptions_mode(base, head):
    moved = renames(base, head)
    found = (comment_exceptions(base, head, moved) + count_exceptions(base, head, moved)
             + config_exceptions(base, head))
    summary = f'check-caps: {len(found)} new exceptions to a cap'
    if not found:
        print(summary)
        return 0
    given = [r for r in reasons(os.environ.get('PR_BODY', '')) if r]
    for line in found:
        print(line, file=sys.stdout if given else sys.stderr)
    if given:
        for reason in given:
            print(f'Cap-Exception: {reason}')
        print(summary)
        return 0
    print('Split the function or file instead, or add a "Cap-Exception: <why this one cannot meet the cap>" '
          'line to the pull request body.', file=sys.stderr)
    print('A re-run of this job reads the pull request body as it was when the run started. After editing it, '
          'push a commit or close and reopen the pull request, unless the calling workflow also runs on `edited`.',
          file=sys.stderr)
    print(summary)
    return 1


def main(argv):
    if len(argv) >= 3 and argv[1] == 'values':
        return values_mode(argv[2:])
    if len(argv) == 4 and argv[1] == 'exceptions':
        return exceptions_mode(argv[2], argv[3])
    print('usage: check-caps.py values <repo>... | check-caps.py exceptions <base> <head>', file=sys.stderr)
    return 2


try:
    sys.exit(main(sys.argv))
except CheckError as err:
    print(f'check-caps: {err}', file=sys.stderr)
    sys.exit(2)
