#!/usr/bin/env node
// Fails when a pushed tag does not name the version that each manifest holds and that the
// changelog's first `## ` heading names. A release whose files disagree with its tag would
// otherwise reach a store under one version and be listed under another.
//
// A tag `v1.2.3` or `1.2.3` names version 1.2.3. A heading names the version it starts with:
// `## 1.2.3`, `## 1.2.3 (2026-12-17)`, `## 1.2.3 - 2026-12-17` and `## [1.2.3]` all name 1.2.3,
// and `## Unreleased` names none.
//
// Usage: node scripts/check-tag-version.mjs <tag> <changelog> <manifest> [<manifest> ...]
// Exit codes: 0 all agree, 1 a file disagrees or holds no version, 2 the check could not run.

import { readFileSync } from 'node:fs'
import { basename } from 'node:path'

// The User-Agent of a Make app's base.json is `<app>/<version>`.
const PRODUCT_VERSION = /^[^/\s]+\/(\S+)$/

/** The version a manifest holds, read by the file's kind, or undefined when it holds none. */
export function manifestVersion(file, text) {
  const name = basename(file)
  if (name === 'package.json' || name === 'composer.json') return stringOrUndefined(JSON.parse(text).version)
  if (name === 'base.json') return PRODUCT_VERSION.exec(JSON.parse(text).headers?.['User-Agent'] ?? '')?.[1]
  if (name === 'readme.txt') return /^Stable tag:[ \t]*(\S+)/im.exec(text)?.[1]
  if (name.endsWith('.php')) return /^[ \t/*#@]*Version:[ \t]*(\S+)/im.exec(text)?.[1]
  throw new Error(
    `${file}: no known way to read its version. Known: package.json, composer.json, base.json, readme.txt, a .php plugin file`
  )
}

/** The changelog's first `## ` heading, and the version it starts with. */
export function changelogVersion(text) {
  const heading = /^## +(.+?)[ \t]*$/m.exec(text)?.[1]
  const first = heading?.split(/\s+/)[0].replace(/^\[(.*)\]$/, '$1')
  return { heading, version: first && /^v?\d/.test(first) ? first.replace(/^v/, '') : undefined }
}

/** Each disagreement between the tag and the files, as one message per file. */
export function check(tag, changelog, manifests, read = (file) => readFileSync(file, 'utf8')) {
  const version = tag.replace(/^v/, '')
  const problems = []
  for (const file of manifests) {
    const held = manifestVersion(file, read(file))
    if (held === undefined) problems.push({ file, message: `${file} holds no version; tag ${tag} names ${version}` })
    else if (held !== version) problems.push({ file, message: `${file} holds version ${held}; tag ${tag} names ${version}` })
  }
  const top = changelogVersion(read(changelog))
  if (top.heading === undefined) {
    problems.push({ file: changelog, message: `${changelog} has no "## " heading; tag ${tag} names ${version}` })
  } else if (top.version !== version) {
    problems.push({ file: changelog, message: `${changelog} starts with "## ${top.heading}"; tag ${tag} names ${version}` })
  }
  return problems
}

function stringOrUndefined(value) {
  return typeof value === 'string' ? value : undefined
}

function main(argv) {
  const [tag, changelog, ...manifests] = argv.slice(2)
  if (!tag || !changelog || manifests.length === 0) {
    console.error('usage: check-tag-version.mjs <tag> <changelog> <manifest> [<manifest> ...]')
    return 2
  }
  const problems = check(tag, changelog, manifests)
  for (const { file, message } of problems) console.log(`::error file=${file}::${message}`)
  console.log(
    `check-tag-version: tag ${tag} against ${[...manifests, changelog].join(', ')}: ${problems.length} disagreements`
  )
  return problems.length === 0 ? 0 : 1
}

if (process.argv[1] === new URL(import.meta.url).pathname) {
  try {
    process.exitCode = main(process.argv)
  } catch (err) {
    console.error(`check-tag-version: ${err.message ?? err}`)
    process.exitCode = 2
  }
}
