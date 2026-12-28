#!/usr/bin/env python3
"""Fails when a pull request puts a package version younger than MIN_AGE_HOURS into a lockfile.

Every yarn 1 lockfile the repository tracks at <head> is compared with the same path at <base>,
and with GUARD_NPM_LOCKFILES=true every npm lockfile too. Each `name@version` that the head
lockfile holds and the base one does not, dependencies of dependencies included, is looked up on
npm, and its publish time must be at least MIN_AGE_HOURS old.

Why the lockfile and not the manifest: Renovate can choose a version that is old enough, and the
package manager it runs then locks versions of its own choice for everything below it. yarn 1 has
no publish-date cutoff and takes the newest version inside each range. npm has one, which Renovate
sets, but a security update skips that age, and Renovate retries without the cutoff when the
existing lockfile already holds a younger version
(https://docs.renovatebot.com/key-concepts/minimum-release-age/).

Only added versions are read. A version already on the base was checked by the pull request that
added it, and reading every entry costs too much: one packument can weigh over 30 MB.

Not read: a local path in a yarn.lock, and the repository's own packages in an npm lockfile. An entry
from anywhere else that is not the npm registry has no age to read: in a yarn.lock it is named in the
output, in an npm lockfile it is a finding, a local tarball included. So is an npm lockfile entry whose
registry tarball is not that package at that version. An npm lockfile that is there while
GUARD_NPM_LOCKFILES is off is named in the output too.

Usage: check-lockfile-age.py <base> <head>
Exit codes: 0 clean, 1 findings, 2 the check itself could not run.
The output names packages, versions and lockfile paths, which the pull request already shows.
"""

import http.client
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

# Aikido Safe Chain refuses a tarball younger than this on the machines that install these
# lockfiles, so an install there fails on a version this check would let through.
MIN_AGE_HOURS = 72

# The packument of a busy package is tens of megabytes.
REGISTRY_TIMEOUT_SECONDS = 60
# Waits before the second and the third attempt. A registry that fails all three makes the
# check exit 2, never pass.
RETRY_DELAYS_SECONDS = (2, 5)
REGISTRY_WORKERS = 8

NPM_REGISTRY = os.environ.get('GUARD_NPM_REGISTRY', 'https://registry.npmjs.org')
REGISTRY_HOSTS = {'registry.yarnpkg.com', 'registry.npmjs.org'}

READ_NPM_LOCKFILES = os.environ.get('GUARD_NPM_LOCKFILES') == 'true'
# npm installs from npm-shrinkwrap.json when both are there.
NPM_LOCKFILES = {'package-lock.json', 'npm-shrinkwrap.json'}

SKIP_DIR = re.compile(r'(^|/)(vendor|node_modules)/')
YARN1_HEADER = '# yarn lockfile v1'
LOCAL_SPEC = ('file:', 'link:')


class CheckError(Exception):
    """The check could not run."""


class NoPackagesMap(CheckError):
    """The file is no npm lockfile this check reads."""


def git(*args):
    result = subprocess.run(['git', *args], capture_output=True)
    if result.returncode != 0:
        raise CheckError(f"git {' '.join(args)}: {result.stderr.decode(errors='replace').strip()}")
    return result.stdout


def is_npm(path):
    return path.rsplit('/', 1)[-1] in NPM_LOCKFILES


def lockfile_paths(ref):
    return [p for p in git('ls-tree', '-r', '-z', '--name-only', ref).decode().split('\0')
            if (p.rsplit('/', 1)[-1] == 'yarn.lock' or is_npm(p)) and not SKIP_DIR.search(p)]


def split_descriptor(descriptor):
    """('name', 'range') from `name@range`; a scoped name keeps its leading @."""
    at = descriptor.find('@', 1)
    return (descriptor, '') if at < 0 else (descriptor[:at], descriptor[at + 1:])


def foreign_source(resolved):
    """Where a tarball comes from, or None for the npm registry.

    An entry with no `resolved`, which a hand or bot edit can leave, installs from the registry."""
    if not resolved:
        return None
    host = urllib.parse.urlsplit(resolved).hostname
    return None if host in REGISTRY_HOSTS else host or resolved


def yarn_entries(text):
    """{(name, version, foreign source)} for the entries a yarn 1 lockfile pins, local paths left out."""
    found = set()
    for block in re.split(r'\n\s*\n', text):
        lines = [line for line in block.splitlines() if line]
        if not lines:
            continue
        first_key = lines[0].rstrip(':').split(', ')[0].strip('"')
        name, spec = split_descriptor(first_key)
        if spec.startswith('npm:'):
            name, _ = split_descriptor(spec[len('npm:'):])
        fields = {}
        for line in lines[1:]:
            match = re.match(r'^  (version|resolved) "?([^"]*)"?$', line)
            if match:
                fields[match.group(1)] = match.group(2)
        if 'version' not in fields or spec.startswith(LOCAL_SPEC):
            continue
        found.add((name, fields['version'], foreign_source(fields.get('resolved'))))
    return found


def npm_source(name, version, resolved):
    """`resolved` when it is anything but the registry's tarball of name@version, else None.

    npm installs what `resolved` names, so the age of name@version says nothing about another one."""
    tarball = f"/{name}/-/{name.rsplit('/', 1)[-1]}-{version.split('+', 1)[0]}.tgz"
    expected = {f'https://{host}{tarball}' for host in REGISTRY_HOSTS}
    return None if not resolved or resolved in expected else resolved


def npm_entries(text, where):
    """{(name, version, foreign source)} for the entries an npm lockfile pins.

    `packages` is keyed by install path: '' and the paths outside node_modules are the
    repository's own packages, and a `link` entry points at one of those. An `inBundle` entry is
    read like any other: npm downloads one that its parent's tarball does not hold."""
    try:
        packages = json.loads(text)['packages']
    except (ValueError, KeyError, TypeError) as err:
        raise NoPackagesMap(f'{where}: not an npm lockfile with a `packages` map (lockfileVersion 2 or 3)') from err
    found = set()
    for path, entry in packages.items():
        if 'node_modules/' not in path or entry.get('link'):
            continue
        name, version = entry.get('name') or path.rsplit('node_modules/', 1)[1], entry.get('version', '')
        found.add((name, version, npm_source(name, version, entry.get('resolved'))))
    return found


def read_lockfile(ref, path):
    """The entries at ref:path, an empty set if the path is absent, or None if a yarn.lock is not yarn 1."""
    result = subprocess.run(['git', 'cat-file', '-e', f'{ref}:{path}'], capture_output=True)
    if result.returncode != 0:
        return set()
    text = git('show', f'{ref}:{path}').decode('utf-8')
    if is_npm(path):
        return npm_entries(text, f'{ref}:{path}')
    if YARN1_HEADER not in text.split('\n\n', 1)[0]:
        return None
    return yarn_entries(text)


def fetch_json(url):
    """The decoded body, or None for a 404."""
    request = urllib.request.Request(url, headers={'Accept': 'application/json', 'User-Agent': 'beliq-eu-guard'})
    error = None
    for delay in (0, *RETRY_DELAYS_SECONDS):
        time.sleep(delay)
        try:
            with urllib.request.urlopen(request, timeout=REGISTRY_TIMEOUT_SECONDS) as response:
                return json.load(response)
        except urllib.error.HTTPError as err:
            if err.code == 404:
                return None
            error = f'HTTP {err.code}'
            if err.code < 500 and err.code != 429:
                break
        # OSError covers URLError, a timeout and a reset connection; HTTPException a body cut short.
        except (OSError, http.client.HTTPException, ValueError) as err:
            error = str(err) or type(err).__name__
    raise CheckError(f'{url}: {error}')


def publish_times(name):
    """{version: publish time} for one package, or None if npm does not know it."""
    doc = fetch_json(f"{NPM_REGISTRY}/{urllib.parse.quote(name, safe='@')}")
    if doc is None:
        return None
    return {version: datetime.fromisoformat(stamp.replace('Z', '+00:00'))
            for version, stamp in (doc.get('time') or {}).items()
            # An unpublished package keeps an `unpublished` object here.
            if version not in ('created', 'modified') and isinstance(stamp, str)}


def added_entries(base_ref, head_ref):
    """{(name, version, foreign source): the first lockfile that adds it, by whether it is npm's}"""
    added = {}
    for path in lockfile_paths(head_ref):
        if is_npm(path) and not READ_NPM_LOCKFILES:
            print(f'{path}: npm lockfile, not read; `npm-lockfiles: true` in the guard caller turns that on')
            continue
        if is_npm(path) and not git('diff', '--name-only', base_ref, head_ref, '--', f':(top,literal){path}'):
            continue
        head = read_lockfile(head_ref, path)
        if head is None:
            print(f'{path}: not a yarn 1 lockfile, not read')
            continue
        try:
            base = read_lockfile(base_ref, path) or set()
        except NoPackagesMap:
            base = set()  # the pull request that repairs or upgrades the file: every entry is new
        for entry in head - base:
            added.setdefault((*entry, is_npm(path)), path)
    return added


def main(argv):
    if len(argv) != 3:
        print('usage: check-lockfile-age.py <base> <head>', file=sys.stderr)
        return 2
    added = added_entries(argv[1], argv[2])
    failures = []
    to_check = {}
    for (name, version, source, npm), path in sorted(added.items(), key=lambda item: (item[1], item[0][:2])):
        if source is None:
            to_check.setdefault((name, version), path)
            continue
        host = foreign_source(source) if npm else source
        line = f'{path}: {name}@{version} comes from {host}, not from npm; its age is not checked'
        if not npm:
            print(line)
        elif host is None:
            failures.append(f'{path}: {name}@{version} installs {source}, which is not its tarball on npm')
        else:
            failures.append(line)
    names = sorted({name for name, _ in to_check})
    with ThreadPoolExecutor(max_workers=REGISTRY_WORKERS) as pool:
        times = dict(zip(names, pool.map(publish_times, names)))

    now = datetime.now(timezone.utc)
    min_age = timedelta(hours=MIN_AGE_HOURS)
    clears = []
    for (name, version), path in sorted(to_check.items()):
        package_times = times[name]
        if package_times is None:
            failures.append(f'{path}: {name} does not exist on npm (read without a token)')
            continue
        published = package_times.get(version)
        if published is None:
            failures.append(f'{path}: npm gives no publish time for {name}@{version}')
            continue
        if now - published >= min_age:
            continue
        old_enough = published + min_age
        clears.append(old_enough)
        failures.append(
            f'{path}: {name}@{version} was published {published:%Y-%m-%d %H:%M} UTC, '
            f'{(now - published).total_seconds() / 3600:.0f} hours ago; it is {MIN_AGE_HOURS} hours old '
            f'at {old_enough:%Y-%m-%d %H:%M} UTC')

    for failure in failures:
        print(failure, file=sys.stderr)
    if clears and len(clears) == len(failures):
        print(f'Every version is {MIN_AGE_HOURS} hours old at {max(clears):%Y-%m-%d %H:%M} UTC. A re-run of this '
              'job after that time passes. Where the repository calls lockfile-age-rerun.yml on a schedule, that '
              're-run happens once a day without anyone pushing. To pass sooner, lock an older version.',
              file=sys.stderr)
    print(f'check-lockfile-age: {len({key[:2] for key in added})} added versions, {len(to_check)} read from npm, {len(failures)} findings')
    return 1 if failures else 0


if __name__ == '__main__':
    try:
        sys.exit(main(sys.argv))
    except CheckError as err:
        print(f'check-lockfile-age: {err}', file=sys.stderr)
        sys.exit(2)
