// Runs check-tag-version.mjs as a subprocess against throwaway files shaped like the
// manifests and changelogs of the repos that call tag-version.yml.
// Run: node --test scripts/check-tag-version.test.mjs

import { spawnSync } from 'node:child_process'
import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { dirname, join } from 'node:path'
import { after, test } from 'node:test'
import assert from 'node:assert/strict'

const SCRIPT = new URL('./check-tag-version.mjs', import.meta.url).pathname
const work = mkdtempSync(join(tmpdir(), 'tag-version-test-'))
after(() => rmSync(work, { recursive: true, force: true }))

let count = 0
// files: { path: content } in a new directory; returns run(tag, changelog, ...manifests).
function repo(files) {
  const dir = join(work, String(count++))
  for (const [path, content] of Object.entries(files)) {
    mkdirSync(dirname(join(dir, path)), { recursive: true })
    writeFileSync(join(dir, path), content)
  }
  return (...args) => {
    const run = spawnSync(process.execPath, [SCRIPT, ...args], { cwd: dir, encoding: 'utf8' })
    return { status: run.status, out: run.stdout + run.stderr }
  }
}

const changelog = (heading) => `# Changelog\n\nSome intro text.\n\n## ${heading}\n\n- A change.\n\n## 0.0.1\n`
const WP_PLUGIN = `<?php\n/**\n * Plugin Name:          beliq\n * Version:              0.2.5\n */\n\n$version = 'Version: 9.9.9';\n`

test('a composer.json and a dated heading that match the tag pass', () => {
  const run = repo({ 'composer.json': '{"name": "x/y", "version": "0.2.16"}', 'CHANGELOG.md': changelog('0.2.16 (2026-12-17)') })
  const res = run('v0.2.16', 'CHANGELOG.md', 'composer.json')
  assert.equal(res.status, 0, res.out)
  assert.match(res.out, /0 disagreements/)
})

test('a manifest one version behind the tag fails and names both versions', () => {
  const run = repo({ 'composer.json': '{"version": "0.2.16"}', 'CHANGELOG.md': changelog('0.2.17 (2026-12-24)') })
  const res = run('v0.2.17', 'CHANGELOG.md', 'composer.json')
  assert.equal(res.status, 1)
  assert.match(res.out, /::error file=composer\.json::composer\.json holds version 0\.2\.16; tag v0\.2\.17 names 0\.2\.17/)
  assert.doesNotMatch(res.out, /file=CHANGELOG\.md/)
})

test('a changelog that still starts with Unreleased fails', () => {
  const run = repo({ 'package.json': '{"version": "1.0.7"}', 'CHANGELOG.md': changelog('Unreleased') })
  const res = run('v1.0.7', 'CHANGELOG.md', 'package.json')
  assert.equal(res.status, 1)
  assert.match(res.out, /CHANGELOG\.md starts with "## Unreleased"; tag v1\.0\.7 names 1\.0\.7/)
})

test('a changelog whose top heading is an older version fails', () => {
  const run = repo({ 'package.json': '{"version": "1.0.7"}', 'CHANGELOG.md': changelog('1.0.6 - 2026-12-04') })
  assert.equal(run('v1.0.7', 'CHANGELOG.md', 'package.json').status, 1)
})

test('a tag without the v and a bracketed heading pass', () => {
  const run = repo({ 'package.json': '{"version": "1.0.7"}', 'CHANGELOG.md': changelog('[1.0.7] - 2026-12-24') })
  assert.equal(run('1.0.7', 'CHANGELOG.md', 'package.json').status, 0)
})

test('a version that only starts like the tag does not match it', () => {
  const run = repo({ 'package.json': '{"version": "1.0.70"}', 'CHANGELOG.md': changelog('1.0.70') })
  assert.equal(run('v1.0.7', 'CHANGELOG.md', 'package.json').status, 1)
})

test('a WordPress plugin header and readme.txt are each checked', () => {
  const files = { 'woocommerce-beliq.php': WP_PLUGIN, 'readme.txt': '=== beliq ===\nStable tag: 0.2.4\n', 'CHANGELOG.md': changelog('0.2.5 (2026-12-08)') }
  const res = repo(files)('v0.2.5', 'CHANGELOG.md', 'woocommerce-beliq.php', 'readme.txt')
  assert.equal(res.status, 1)
  assert.match(res.out, /readme\.txt holds version 0\.2\.4/)
  assert.doesNotMatch(res.out, /woocommerce-beliq\.php holds/)
})

test("a Make app's base.json is read from its User-Agent", () => {
  const base = JSON.stringify({ baseUrl: 'https://api.beliq.eu', headers: { 'User-Agent': 'make-beliq/0.3.1' } })
  const run = repo({ 'app/base.json': base, 'CHANGELOG.md': changelog('0.3.1') })
  assert.equal(run('v0.3.1', 'CHANGELOG.md', 'app/base.json').status, 0)
  assert.equal(run('v0.3.2', 'CHANGELOG.md', 'app/base.json').status, 1)
})

test('a manifest with no version fails', () => {
  const run = repo({ 'package.json': '{"name": "x"}', 'CHANGELOG.md': changelog('1.0.0') })
  const res = run('v1.0.0', 'CHANGELOG.md', 'package.json')
  assert.equal(res.status, 1)
  assert.match(res.out, /package\.json holds no version/)
})

test('a changelog with no ## heading fails', () => {
  const run = repo({ 'package.json': '{"version": "1.0.0"}', 'CHANGELOG.md': '# Changelog\n\nNothing yet.\n' })
  assert.match(run('v1.0.0', 'CHANGELOG.md', 'package.json').out, /has no "## " heading/)
})

test('a file of unknown kind, a missing file and a missing argument stop the check', () => {
  const run = repo({ 'version.txt': '1.0.0\n', 'CHANGELOG.md': changelog('1.0.0') })
  assert.equal(run('v1.0.0', 'CHANGELOG.md', 'version.txt').status, 2)
  assert.equal(run('v1.0.0', 'CHANGELOG.md', 'package.json').status, 2)
  assert.equal(run('v1.0.0', 'CHANGELOG.md').status, 2)
})
