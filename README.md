# beliq-eu shared configuration

Org-wide Renovate presets for the [beliq](https://beliq.eu) repos, and the guard workflow every repo's CI calls. Repos reference
these instead of duplicating the full policy.

## Presets

- `default.json` (`local>beliq-eu/.github`) — base policy: weekly schedule, dependency
  dashboard, semantic commits, grouped patch and minor updates (the `beliq-eu/.github` pin
  takes a group of its own, see "Guard" below), one PR per major (the one
  exception being the vitest family, whose packages peer-pin each other and so share a
  branch), security alerts labelled and assigned, a three-day minimum release age for npm,
  PyPI and GitHub Actions updates (see "Minimum release age" below), GitHub Actions pinned
  to a commit that Renovate moves only with a new release, the `beliq-eu/.github` pin apart
  (see "GitHub Actions policy" below), no update of an npm `overrides`
  entry inside its range (see "npm `overrides`" below), plus the custom manager described
  under "Version pins no built-in manager reads" below. No auto-merge.
- `automerge.json` (`local>beliq-eu/.github:automerge`) — extends the base and adds
  auto-merge for patch and digest updates (and security updates) once CI passes. Only use
  this in repos that run a check on `pull_request`, otherwise updates merge with no gate.
  Minor updates are not auto-merged by this preset (see "Auto-merging minor updates" below).
  For a GitHub Action that leaves its patch releases: the base preset turns digest updates
  off for every action but the `beliq-eu/.github` pin, and a minor release of an action
  waits for a hand merge like any other minor update.
  It also sets `rebaseWhen: "conflicted"`. Renovate's default, `auto`, turns into
  `behind-base-branch` as soon as auto-merge is on, so every open update PR is rebased, and
  its whole CI re-run, each time `main` moves. Between 2026-09-19 and 2026-09-23 one patch-update
  PR in a consuming repo ran its CI 16 times and two further checks 18 and 17 times,
  all billed Actions minutes. `conflicted` is safe
  here because no consuming repo requires branches to be up to date before merging (none
  has `strict_required_status_checks_policy: true`, checked
  2026-09-24), and each repo's `main` CI tests the merged tree anyway. A repo that turns
  strict on needs `"rebaseWhen": "auto"` in its own `renovate.json`, or its auto-merge
  stalls on the first out-of-date PR.

## Usage

Repo without a PR-triggered CI check:

```json
{
  "$schema": "https://docs.renovatebot.com/renovate-schema.json",
  "extends": ["local>beliq-eu/.github"]
}
```

Repo with a PR-triggered CI check:

```json
{
  "$schema": "https://docs.renovatebot.com/renovate-schema.json",
  "extends": ["local>beliq-eu/.github:automerge"]
}
```

### Auto-merging minor updates

A repo that also wants minor updates merged on green adds the rule to its own
`renovate.json`:

```json
{
  "$schema": "https://docs.renovatebot.com/renovate-schema.json",
  "extends": ["local>beliq-eu/.github:automerge"],
  "packageRules": [{ "matchUpdateTypes": ["minor"], "automerge": true }]
}
```

Add it only where the default branch carries a required status check set with a non-empty
context list, so that `green` means a named check ran and passed, not that nothing ran.
`GET /repos/{owner}/{repo}/rules/branches/{branch}` answers it. A repo with no ruleset reports
`mergeable_state: clean` with nothing enforcing it, which an auto-merge rule must never read
as a pass. On 2026-09-22 no beliq-eu repo had such a ruleset, so none of them carries the rule.

### Consumers in another org

`local>` resolves against the platform, not the org, so both forms above reach this repo
from anywhere on github.com. `github>beliq-eu/.github:automerge` is the same preset under
another spelling. The two are interchangeable, so a repo already wired one way
stays that way: the only thing worth checking in a new repo is that it extends this preset
at all.

## Minimum release age

`default.json` extends Renovate's `security:minimumReleaseAgeNpm` and
`security:minimumReleaseAgePypi`. Renovate offers no npm or PyPI version until it has been
on the registry for three days. Both presets also set `internalChecksFilter: "strict"`, so
no branch exists before then either: Renovate proposes the newest version that is old
enough, and the Dependency Dashboard lists the younger ones as pending.

GitHub Actions get the same three days from a rule in `default.json` itself, because
Renovate's presets match their own datasources only. The rule covers every `uses:` line
that names an action or a reusable workflow, all but the `beliq-eu/.github` pin. An action
has no registry date. Renovate 44.145.1 takes the date of the tag, which is the tagger's
date on an annotated tag and the commit's date on a lightweight one, or the publish date of
the GitHub release of that name when that is later. The younger release is pending here
too: a dry run on 2026-10-10 offered `astral-sh/setup-uv` v10.2.0 while v10.3.0,
published the day before, waited.

Why this preset needs it: through `automerge.json` it merges patch and digest updates on
green CI (for a GitHub Action: patch releases, and the digest updates of the
`beliq-eu/.github` pin), and minor updates in the repos that add that rule, with nobody
looking. Before anything
merges, the Renovate branch's own CI installs the new version with whatever that workflow
can reach. Where a Renovate branch needs its lockfile repaired by hand, the new version is
installed on a laptop too. The 2025 npm compromises (the chalk and
debug hijack in September, then the Shai-Hulud worm waves) were pulled within hours to
about a day, so three days outlasts them.

Not covered, by design or by limit:

- **Security updates bypass the delay**, by Renovate's design, so a vulnerability fix is
  never held back.
- **`lockFileMaintenance`, `pin`, `replacement`, `bump`, `rollback` and `lockfileUpdate`
  updates get no age check.** Renovate cannot age them, so the presets exempt them and add a
  warning to the PR body.
- **A dependency added by hand** (`yarn add`, `npm install <pkg>`) is not a Renovate update
  and is not delayed. The guard's new-dependency check reads it instead, see
  [New dependencies](#new-dependencies). That check reads package manifests, so it does not
  see an action added by hand.
- **For GitHub Actions** the list is longer: see
  [What the Renovate rules do not cover](#what-the-renovate-rules-do-not-cover).

Renovate itself recommends 14 days wherever third-party dependencies auto-merge. Three days
is the presets' own value, chosen 2026-09-27 because security fixes bypass the delay
either way. Sources:
[minimum release age](https://docs.renovatebot.com/key-concepts/minimum-release-age/),
[security presets](https://docs.renovatebot.com/presets-security/),
[upgrade best practices](https://docs.renovatebot.com/upgrade-best-practices/).

## npm `overrides`

`default.json` sets `rangeStrategy: "replace"` for npm's `overrides` dependency type. Renovate
then proposes a new version of an overridden package only when the range does not allow it,
which for a caret range from 1.0.0 up is a new major. A version inside the range is not
proposed.

Renovate's default cannot write that update. For a version the range already allows, it
leaves `package.json` alone and moves the lockfile with `npm install <name>@<version>`.
Naming the package makes it a direct dependency for that command, and when it is listed under
`overrides` only, npm stops:

```
npm error code EOVERRIDE
npm error Override for ip-address@10.7.3 conflicts with direct dependency
```

Renovate then writes no lockfile, sets a failed `renovate/artifacts` status on the PR and
leaves the branch as it is, so every other update in the same group waits with it. From
2026-10-05 that held the patch group in beliq-sdk-node (esbuild), directus-extension-beliq
(@unhead/vue) and zapier-beliq (ip-address). On 2026-10-08 those three were the only
`beliq-eu` repos with an `overrides` block.

What the rule costs: an overridden package moves inside its range only when someone raises
the range by hand. That is what every other transitive package gets: the presets do not
turn on `lockFileMaintenance`, so Renovate moves none of them.

Not `bump`, which would raise the range on every release and regenerate the lockfile with an
install that names no package. `security:minimumReleaseAgeNpm` clears `minimumReleaseAge` for
every `bump` update (see "Minimum release age" above). Renovate would still propose a version
that is three days old, but it would not check the age again on the branch, and npm gets its
`--before` cutoff only when the first update in the group carries an age. Without the cutoff
npm resolves the raised range to the newest version that fits it, whatever its age, and
`automerge.json` merges a patch update on green CI.

Setting the age again on the same rule was tried in the dry run: the same updates are
planned, each with a release timestamp. It was not taken, because only a hosted run shows
whether the age is then applied, and the three days would be typed in two places.

Not covered: a security update. Renovate applies its `vulnerabilityAlerts` settings over
every package rule, and their default strategy is the lockfile-only one, so this rule does
not reach one. A fix that the range already allows may fail the same way and then needs the
range raised by hand. Read in Renovate's source, not tried against an alert.

### Checking it

`renovate-config-validator` accepts a rule that matches nothing. What shows that this one
matches is a dry run in a consuming repo, once without the rule and once with it:

```bash
LOG_LEVEL=debug npx --yes -p node@24 -p renovate renovate --platform=local --enabled-managers=npm
```

`--platform=local` reads the working tree and writes nothing. It cannot resolve a `local>`
preset, so for the run the repo's `renovate.json` is replaced by a copy of `default.json`.
In the log's `packageFiles with updates` block, an `overrides` entry with a new version
inside its range carries an update with `"isLockfileUpdate": true` without the rule, and no
update for that version with it. Run on 2026-10-08 with Renovate 44.145.1 in
beliq-sdk-node, directus-extension-beliq and zapier-beliq.

The dry run stops before the lockfile step, so it does not show the `EOVERRIDE`. That was
reproduced with npm 10.9.8 in the same three repos:
`npm install --package-lock-only --ignore-scripts --no-audit <name>@<version>` ends in the
error above and changes no file.

## Version pins no built-in manager reads

Renovate reads a version only where one of its managers looks. A version typed into a
`run:` line is invisible to all of them, so a pin added there freezes on the day it was
typed, and pinning without a manager trades a moving-target risk for a stale-CVE one.

Seven release workflows pin npm itself so a publish cannot silently move to a newly
released npm:

```yaml
      - name: Upgrade npm
        # renovate: datasource=npm depName=npm
        run: npm install -g npm@12.0.2
```

The marker comment is what `default.json`'s `customManagers` entry matches. It has to sit
directly above the line holding the version, because the regex reads the first
`<major>.<minor>.<patch>` on the next line: one line higher and it would read whatever
version that line happens to carry, or nothing at all.

Two things this is deliberately not:

- Not the built-in `customManagers:githubActionsVersions` preset, which only reads
  `<NAME>_VERSION:` environment variables and so does not cover a `run:` line.
- Not needed for `astral-sh/setup-uv`'s `version:` input. Renovate's `github-actions`
  manager already extracts that as a `uses-with` dependency. Verified 2026-09-22 against
  `beliq-sdk-python`: lowering all three sites to `0.12.10` made Renovate propose
  `0.12.17` with no marker comment and no custom manager. A marker there would be read
  twice and reported as a duplicate.

The file scope is `ci.yml` and `release.yml` rather than every workflow, so the manager
does not also claim `beliq-validate-action/.github/workflows/test-action.yml`, whose pin
that repo's own `renovate.json` manager owns. A preset's `customManagers` and a repo's are
appended, not replaced, so an overlapping file pattern reads the same line through both.

### Checking it

`renovate-config-validator` proves `default.json` is well formed. It never opens a
consuming repo, so it cannot tell a working manager from one whose file pattern matches
nothing, which is exactly how the npm pin sat unread from 2026-09-19 to 2026-09-22. CI runs
both:

```bash
npx --yes --package renovate renovate-config-validator --strict default.json automerge.json
node scripts/check-custom-managers.mjs ../activepieces-beliq ../beliq-cli ...
```

The script takes repo checkouts and fails when a workflow carries a marker comment no
manager claims or can read, when an `npm install -g npm@` line carries no marker, when a
marker sits on an input the `github-actions` manager already reads, or when the run finds
nothing at all to check. `.github/workflows/ci.yml` clones every `beliq-eu` repo and passes
them in, so a marker deleted in any of them reds this repo.

## GitHub Actions policy

Two rules. They apply to `.github/workflows/**` **and** to any `action.yml` this org
publishes, because a `uses:` inside a published composite action runs in the caller's CI,
not ours.

### 1. Pin to a full commit SHA, keep the full version as a trailing comment

```yaml
- uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1 # v7.0.1
```

A tag is mutable: whoever can move `v4` can run their code inside a workflow holding GHCR
push credentials, sibling PATs and deploy access. `default.json` sets `pinDigests` for the
`github-actions` manager, so Renovate pins anything new.
Scoped to that manager on purpose: a repo-wide `pinDigests` would also freeze the Docker
`:latest` reference that a deploy script moves by hand. Inside the manager it covers
actions, reusable workflows, `docker://` steps and the images under `container:` and
`services:`. It leaves out a version typed into a `with:` input, which the manager reads too: without that scope
Renovate proposes a commit digest for `astral-sh/setup-uv`'s `version:` input, which takes
a version of uv.

The comment holds the full version because Renovate reads it as the version the line is
pinned to. `default.json` extends `helpers:pinGitHubActionDigestsToSemver`. Under it a new
release arrives as a patch, minor or major update that moves the commit and the comment
together, and waits until it is three days old (see "Minimum release age" above). A
major-only comment still works: Renovate reads `# v7` as 7.0.0 and writes the full version
the next time it updates the line.

Renovate moves a pin in no other way: `default.json` turns `digest` updates off for
actions and reusable workflows. A digest update keeps the comment and moves the commit to
wherever the tag points now. Under a `# v7` comment that was how a new release in the
major arrived once its maintainers had moved the `v7` tag, and `automerge.json` merged it
on green CI with no age check. Under a full version it can only mean that a release tag
was moved to another commit, and the release age does not hold that case either.
Renovate's docs: "If an existing tag is force-pushed to new commits, the digest update
ages against the original release date, so it may pass Minimum Release Age immediately"
([digest updates](https://docs.renovatebot.com/key-concepts/minimum-release-age/#digest-updates)).

One of them keeps its digest update: the guard workflow's pin, which follows the `main`
branch of this repo on purpose (see "Guard" below). The digest rule and the age rule both leave it
out by name.

What changes for a repo that extends `automerge.json`: a patch release of an action still
merges itself. A minor release waits in the `dependency updates (minor)` pull request for
a hand merge, unless the repo auto-merges minor updates.

### 2. Track the latest major, and never sit on a retired Node runtime

Every JavaScript action declares a `runs.using` runtime, and GitHub retires those on a
schedule: **Node 20 is removed from the runners on 2026-09-23**, and the
`ACTIONS_ALLOW_USE_UNSECURE_NODE_VERSION=true` opt-out is removed with it
([changelog](https://github.blog/changelog/2025-09-19-deprecation-of-node-20-on-github-actions-runners/)).
A pinned SHA is not protection here: it pins the *code*, and the runtime that code asks for
is what disappears.

So the convention is the latest major of every `actions/*` action, which is also the way to
stay on a current runtime without tracking runtime deprecations per action. Baseline as of
2026-08-31, all `node24`, with the version each SHA is the release tag of:

| action | version | SHA |
| --- | --- | --- |
| `actions/checkout` | v7.0.1 | `3d3c42e5aac5ba805825da76410c181273ba90b1` |
| `actions/setup-node` | v7.0.0 | `820762786026740c76f36085b0efc47a31fe5020` |
| `actions/setup-python` | v7.0.0 | `5fda3b95a4ea91299a34e894583c3862153e4b97` |
| `actions/upload-artifact` | v7.0.1 | `043fb46d1a93c77aae656e7c1c64a875d1fc6a0a` |
| `actions/cache` | v6.1.0 | `55cc8345863c7cc4c66a329aec7e433d2d1c52a9` |

Renovate opens one PR per major (`groupName: null` for majors, deliberately), so majors
arrive as separate PRs and **need merging by hand**. They are the ones that carry the
runtime bump, so an unmerged stack of them is the failure mode this rule exists to catch:
the org sat on `actions/checkout` v7 PRs from 2026-08-17 while the estate stayed on node20.

Node 24 releases of these actions require self-hosted runners at **v2.327.1 or newer**.
Every beliq-eu job runs on `ubuntu-latest`, so this only constrains self-hosted runners
in consuming repos outside this org.

### Checking the estate

```bash
# every uses: in the org, with the runtime the pinned SHA actually declares
gh api /repos/beliq-eu/<repo>/contents/<path> -H 'Accept: application/vnd.github.raw' \
  | grep -oE 'uses:[[:space:]]*[^[:space:]]+@[^[:space:]]+'
gh api /repos/<action>/contents/action.yml?ref=<sha> -H 'Accept: application/vnd.github.raw' \
  | sed -n '/^runs:/,/^[a-z]/p'
```

A `uses:` with no 40-character SHA fails rule 1. A `runs.using` of `node20` fails rule 2.

### What the Renovate rules do not cover

- **The first pin of a newly added action is not aged.** An action added by hand as
  `actions/cache@v6` gets a `pinDigest` update, which pins the commit the tag points at on
  that day. The guard's new-dependency check reads package manifests and does not see a
  `uses:` line.
- **A version in a `with:` input is not aged.** `node-version`, `python-version` and
  `astral-sh/setup-uv`'s `version:` are dependencies of another type (`uses-with`), and the
  age rule matches actions and reusable workflows only. A dry run on 2026-10-10 offered uv
  0.13.0 within a day of its release.
- **A `# v7` comment stays while the action's newest release is `v7.0.0`.** Renovate reads
  both as one version and proposes nothing. The pin holds all the same, because the digest
  rule does not read the comment, and the full version arrives with the action's next
  release. `actions/setup-python` was in that state on 2026-10-10.
- **A moved tag is not followed, and nothing reports it.** The pinned commit stays, which
  is the point. No check here says that a tag no longer points at the commit pinned under
  its name.
- **A pin that follows a branch gets no update at all**, the guard pin apart. A comment
  such as `# release/v1` gives Renovate a branch and no version, so the only update it can
  propose is the digest update that is off. Pin a release tag, with its full version in
  the comment.
- **A security update for an action was not tried.** Renovate's docs say that security
  updates bypass the release age. No alert for an action existed to try it on.

### Checking the Renovate rules

`renovate-config-validator` accepts a rule that matches nothing, and these rules fail
silently. Scoped or ordered another way by a later edit, they let digest updates for
actions come back and merge themselves, or they stop the guard pin in every repo. So the
`presets` job of `.github/workflows/ci.yml` runs Renovate itself and reads what it would
open:

```bash
node scripts/check-action-pin-rules.mjs build /tmp/action-pins
(cd /tmp/action-pins && LOG_LEVEL=trace LOG_FORMAT=json GITHUB_COM_TOKEN=<token> \
  npx --yes --package renovate renovate --platform=local --enabled-managers=github-actions) \
  > /tmp/renovate.ndjson
node scripts/check-action-pin-rules.mjs judge /tmp/renovate.ndjson
```

`build` copies the 14 workflows of `test/action-pins/workflows` into `.github/workflows`
of a new directory and writes a `renovate.json` there that holds `default.json` with
`automerge.json` applied on top. `--platform=local` reads the directory, writes nothing and
cannot resolve a `local>` preset. The fixture is kept outside `.github/` so that Renovate
does not read it as workflows of this repo and update the planted lines.

`judge` exits 0 only when all three hold. It exits 1 when one does not, and 2 when it
could not read the run:

1. The lookup offers a `digest` update for case 1, a full-version comment on a commit that
   is not the tag's. Without it the second read would pass on a run that saw no digest
   update at all.
2. No branch holds a `digest` update of an action or a reusable workflow, the guard pin
   apart.
3. A branch holds the guard pin's `digest` update, not pending, with auto-merge on.

It reads two records of the log. `packageFiles with updates` is the lookup, and it lists an
update that a rule turns off like any other, so the lookup alone cannot show that a rule
works. `branches`, written at trace level only, is what Renovate would open.

`judge` also prints the message of every warning and error Renovate logged. Renovate
exits 1 when it logged an error, and its output went to the file.

Three things that make the run say nothing, each of which `judge` turns into a failure:

- **Node 22.** Renovate 44 needs Node 24. Under Node 22 npx installs the newest Renovate
  that runs there, 42.99.0 on 2026-10-10. That version rejects `default.json` and stops
  before the lookup.
- **No token.** Without `GITHUB_COM_TOKEN` Renovate cannot look up the tags of an action
  and warns `GitHub token is required for some dependencies`. Any token that reads public
  repos will do.
- **A directory inside a git checkout.** Renovate then lists only the files git tracks
  there.

Not checked: the release age. That needs a release from the three days before the run,
which no fixture can hold. Cases 2, 3 and 8 show it when read by hand, and their result
moves as upstream releases age. Not checked either: which dep types the pin rule covers.
Cases 8, 11, 13 and 14 show that when read by hand. What Renovate 44.145.1 did with each
case on 2026-10-10:

| Case | The line | What it stands for | Result |
| --- | --- | --- | --- |
| 1 | `actions/checkout@<commit of v7.0.0> # v7.0.1` | a release tag that does not point at the pinned commit | the `digest` update is looked up and is in no branch |
| 2 | `actions/setup-node@<commit of v7.0.0> # v7` | a major-only comment whose major tag moved on, to v7.1.0 | no `digest` update in a branch; `minor` v7.1.0 pending, 2.6 days old |
| 3 | `actions/setup-node@<commit of v7.0.0> # v7.0.0` | a full version with a newer release | `minor` v7.1.0 pending |
| 4 | `beliq-eu/.github/.github/workflows/guard.yml@<an older commit> # main` | the guard pin, behind `main` | `digest`, in its own branch, auto-merge on |
| 5 | `pypa/gh-action-pypi-publish@<an older commit of the branch> # release/v1` | a third-party pin that follows a branch | no update in a branch |
| 6 | `pypa/gh-action-pypi-publish@<commit of v1.14.1> # v1.14.1` | a full version, one release behind | `patch` v1.14.2, patches group, auto-merge on |
| 7 | `actions/setup-python@<commit of v7.0.0> # v7` | a major-only comment on a `7.0.0` release | nothing |
| 8 | `astral-sh/setup-uv@<commit of v10.1.0> # v10.1.0`, `with: version: "0.12.23"` | a release from the day before, and a `with:` version input | `minor` v10.2.0, with v10.3.0 pending; uv `minor` 0.13.0 with no age and no pin |
| 9 | a service image `postgres:18-alpine@sha256:<64 zeros>` | a Docker digest inside a workflow | `digest`, patches group, auto-merge on |
| 10 | `actions/checkout@<commit of v7.0.1> # v7` | a major-only comment on the current commit | `patch`: the comment becomes `# v7.0.1` on the same commit, patches group, auto-merge on |
| 11 | `actions/cache@v6` | an action added by hand, not pinned yet | `pinDigest`, and `minor` v6.1.0 |
| 12 | `pypa/gh-action-pypi-publish@<commit of v1.14.2> # v1.14.2` | a full version, current | nothing |
| 13 | a service image `redis:8-alpine` | a Docker image not pinned yet | `pinDigest` |
| 14 | a step `uses: docker://alpine:3.20` | a `docker://` step not pinned yet | `pinDigest`, and `minor` 3.24 |

## Guard

`.github/workflows/guard.yml` is a reusable workflow that every repo calls from its own CI,
so a pull request fails before it merges:

```yaml
  guard:
    uses: beliq-eu/.github/.github/workflows/guard.yml@<commit> # main
```

Pin it to a commit, as rule 1 above asks of every `uses:`. Each job that runs a check
checks this repo out at `job.workflow_sha`, the commit the caller pinned, and runs the scripts and config found
there, so a repo's checks stay fixed until a Renovate digest PR moves the pin. Renovate
reads the `# main` comment as the branch the digest follows, and `automerge.json` merges the
digest PR once CI passes, so a change here reaches every repo within one Renovate run.
`default.json` gives the pin its own branch, `renovate/beliq-eu-github-workflows`, so a
patch elsewhere in the repo that fails its CI does not hold it back. It is the one action or
reusable workflow whose digest update `default.json` leaves on and whose update it does not
age: a branch has no release date, and Renovate holds an update it cannot date.

A private repository calls it with `with: public-scrub: false`. The scrub enforces what may
appear in a public repository; the other checks run either way. A repository turns the
`no-test` job on by naming its source directories and files, for example
`with: source-paths: src/ index.js`.

Three jobs do the work:

- `content`: four groups of checks in one job, because a runner bills every started minute and
  each group alone takes about ten seconds. Every step runs whatever the ones before it said,
  so one run shows every failure.
  - The public scrub, the hidden-character check, the session-path check and the cap check,
    all below.
  - On a pull request, the new-dependency check below.
  - zizmor at `high` and actionlint over the repo's `.github`. zizmor gets the job's token, so
    its online audits run too, among them the check that a pinned commit belongs to the
    action's own repository. The `medium` findings are `artipacked`, a checkout that keeps its
    token, and some workflows push with exactly that token, so each needs its own decision
    before the floor can drop. actionlint runs the shellcheck the runner image ships on every
    `run:` script.
  - gitleaks over every commit reachable from the one under test, with `--redact`, because a
    public repo's CI log is public. A repo's own `.gitleaks.toml` and `.gitleaksignore` apply.
- `lockfile-age`: on a pull request only, the lockfile age check below. Otherwise it is
  skipped. It reads npm lockfiles only where the caller sets `npm-lockfiles: true`.
- `no-test`: on a pull request by a person, in a repository that sets `source-paths`, the
  check on source changes without a test below. Otherwise it is skipped.

Three more, `workflows`, `secrets` and `dependencies`, check nothing and are always skipped.
Each was a job of its own before its checks moved into `content`, and the rulesets of the
calling repos still require the names. GitHub counts a skipped job as passed for a required
check, so `content`, which the rulesets require too, decides. Removing one of the three names
blocks every pull request in a repo whose ruleset still asks for it.

zizmor is pinned with every hash in `.github/guard-requirements.txt`; Renovate's
`pip_requirements` manager moves the version and rewrites the hashes with hashin. actionlint
and gitleaks are release downloads checked against upstream's own checksum files. Nothing
bumps those two, so a bump is a hand edit that moves the version and the hash together.
`.github/actionlint.yaml` ignores actionlint's errors on the `job.workflow_*` properties in
`guard.yml` until https://github.com/rhysd/actionlint/pull/707 ships in a release.

### A change here, and the repos that pin it

A repo compares its `AGENTS.md` and `CLAUDE.md` with the copies at the commit it pins, and
checks its links against that commit's `publicOwners`. So a change to either file, or a new
public owner, reaches a repo through one pull request there that takes the new copy or link
and moves the guard pin to the commit that made the change. Until then the repo stays green
on its old pin, and the `content` job in this repo's CI, which checks every repo against
the current commit, names it. A Renovate digest PR that arrives first fails on the old copy,
and Renovate closes it once the pin has moved past it.

A new check reaches a repo the same way: the pull request that moves its pin runs the check
for the first time, and goes green only once the repo passes it or lists its exceptions.

### Public scrub

`scripts/check-public-scrub.mjs` checks the files a repo tracks against the rules in the
script and in `public-scrub.json`, and skips `vendor/` and `node_modules/`. A failure names
the file, line and rule.

A new link to a public account that fails the check goes into `publicOwners`, and the repo
that needs it moves its guard pin to that commit. Locally:
`node scripts/check-public-scrub.mjs ../<repo> ...` and
`node --test scripts/check-public-scrub.test.mjs`.

### Hidden characters

`scripts/check-hidden-text.mjs` fails a repo that tracks a text file holding a bidirectional
control or mark (U+061C, U+200E, U+200F, U+202A to U+202E, U+2066 to U+2069), a zero-width
character (U+200B to U+200D, U+2060, and U+FEFF anywhere but the very start of a file), or a
Unicode tag character (U+E0000 to U+E007F). A bidi override shows a reviewer code in a
different order than the compiler reads it (CVE-2021-42574), and tag characters spell out
text that an agent reads and a reviewer cannot see.

A file that has to hold one, an official fixture for instance, goes into the repo's
`.github/hidden-text-allow.txt`, one path per line, `#` for comments. An entry whose file no
longer holds such a character fails too, so the list only shrinks. Skips and output follow
the scrub: no `vendor/` or `node_modules/`, and no line text in the log. Locally:
`node scripts/check-hidden-text.mjs ../<repo> ...` and
`node --test scripts/check-hidden-text.test.mjs`.

### Claude Code plans and session transcripts

`scripts/check-session-paths.mjs` fails a repo that tracks a text file naming a path into
Claude Code's plan files or session transcripts: `.claude` followed by `/plans/`, or by
`/projects/` anywhere but a project's `memory/` directory. Claude Code deletes both once they
are older than `cleanupPeriodDays`, 30 days by default
(https://code.claude.com/docs/en/claude-directory, "Cleaned up automatically"), and both exist
only on the machine that wrote them. A committed path to one is a link no other reader can
follow, and after a month the writer cannot either, so what a reader needs from such a file
goes into the repo itself. The tilde, the home directory and a relative prefix all count.

A file that has to keep such a path, a dated snapshot of what was true on its date for
instance, goes into the repo's `.github/session-paths-allow.txt`, one path per line, `#` for
comments. An entry whose file no longer names such a path fails too, so the list only
shrinks. Skips and output follow the scrub. Locally:
`node scripts/check-session-paths.mjs ../<repo> ...` and
`node --test scripts/check-session-paths.test.mjs`.

### Size and complexity caps

The repos that cap function size and complexity all use the same values, and
`cap-values.json` is their one source. `scripts/check-caps.py values .` reads the repo's root
config files as text and never runs them, so it needs none of the repo's packages:

- An ESLint config (`eslint.config.js`, `.mjs`, `.cjs`, `.ts`, `.mts` or `.cts`) that names
  any of `complexity`, `max-lines-per-function`, `max-depth`, `max-params` or `max-lines` must
  set all of them at `error` with the value in `cap-values.json`, and every other mention of
  them must carry the same value. The one exception is `max-lines-per-function` set to `off`,
  which is how a config spares its test files. `max-lines` is not required in a repo with a
  `file-size-baseline.json`, which measures file length with its own script.
- A ruff config (`pyproject.toml`'s `[tool.ruff]`, `ruff.toml` or `.ruff.toml`) that selects
  `C901`, `PLR0913` or `PLR0915`, or sets one of their limits, must select all three, set
  `max-complexity`, `max-args` and `max-statements` to the values in `cap-values.json`, and
  ignore none of the three, in `ignore` or in `per-file-ignores`.
- A `scripts/check-file-size.mjs` must hold `export const CAP` at `fileSizeCap`.
- ESLint and ruff each read only one config file. Where a repo's root holds two for the same
  tool and one sets caps, the other must too.

A repo whose configs name no cap passes, because no list here says which repos must have
them. So deleting every cap from a config passes the check; the pull request's diff shows it.

On a pull request, `scripts/check-caps.py exceptions <base> <head>` reads what the pull
request adds. A new exception to a cap needs a `Cap-Exception: <reason>` line in the body:

- an `eslint-disable` comment or an inline `/* eslint ... */` config that names a cap rule,
  or an `eslint-disable` that names no rule, which turns every rule off;
- a `# noqa` comment, or ruff's or flake8's file-wide one, that names a cap code or names no
  code;
- one more block in a root ESLint config that turns `max-lines-per-function` off;
- a higher count for a file and cap rule in `eslint-suppressions.json`;
- a file new to `file-size-baseline.json`. A recorded file whose record rises needs no line:
  the record shows the growth in the diff, and the pull request says why.

A renamed file keeps the comments and entries of its old path. Within one file, an added
comment is matched by a removed one of the same kind, and on a line that starts a function or
class, by one on the same function or class, so an edited line keeps its comment. An ESLint
comment above a function names no function, so one removed and another added in the same file
match. A comment that moves from one line to a whole file counts as new. ruff's
`per-file-ignores` takes no cap code, with or without the line: the values check refuses it.

The body is read as with the new-dependency check, and a `Cap-Exception:`
line inside an HTML comment or a fenced code block does not count. Locally:
`python3 scripts/check-caps.py values ../<repo> ...`,
`PR_BODY="..." python3 scripts/check-caps.py exceptions <base> <head>` in a repo, and
`python3 scripts/check-caps.test.py` here.

### New dependencies

`scripts/check-new-dependencies.py` compares the dependency manifests of a pull request's
test merge commit with those of its base. A package name that no manifest of the same
ecosystem listed before is new, and each new one must:

- exist on npm, PyPI or Packagist with at least one published release;
- be at least 30 days past its first release, or carry a
  `Young-Dependency: <name> <reason>` line in the pull request body;
- carry a `New-Dependency: <name> <reason>` line in the pull request body.

A model can invent a package name, and a squatter can register the invented name with
malware in it. The first rule catches a name nobody registered, the second a name
registered last week, and the third puts the reason where a reviewer reads it.

It reads `package.json`, `pyproject.toml`, `requirements*.txt`, `requirements*.in` and
`composer.json`, and skips a requirements file that pip-compile wrote, since that pins every
transitive package. A dependency moved between sections or manifests is not new. A local path
is not checked; a git or URL source needs its reason line, but no registry can vouch for it.

The body comes from the pull request event, so a re-run reads it as it was when the run
started. After adding a line, push a commit or close and reopen the pull request, unless the
calling workflow also runs on `pull_request` `edited`. Locally:
`PR_BODY="..." python3 scripts/check-new-dependencies.py <base> <head>` in a repo, and
`python3 scripts/check-new-dependencies.test.py` here (`GUARD_LIVE_REGISTRIES=1` adds one
case against the real registries).

### Lockfile age

`scripts/check-lockfile-age.py` compares every yarn 1 `yarn.lock` at a pull request's test
merge commit with the same path at its base. Each `name@version` the base did not hold,
dependencies of dependencies included, must have been published on npm at least 72 hours
before the run. The machines that install these lockfiles run Aikido Safe Chain, which refuses
a tarball younger than that, so a lockfile with a younger version fails to install there.

This is the half of [Minimum release age](#minimum-release-age) that Renovate cannot do for
yarn 1. Renovate ages the version it proposes. The `yarn upgrade` or `yarn install` it then
runs locks the newest version inside each range, whatever its age, for the package and for
everything below it, because yarn 1 has no publish-date cutoff. On 2026-11-23 a knip update
that Renovate had aged to 6.46.1 locked 6.48.0, a day old, and a dependency of knip that the
pull request did not name moved with it.

npm lockfiles (`package-lock.json` and `npm-shrinkwrap.json`, lockfile version 2 or 3) are read
only where the caller sets `npm-lockfiles: true`; elsewhere the job names each one it did not
read. npm does have a publish-date cutoff, and Renovate sets it. But a security update skips
Renovate's release age, and Renovate retries without the cutoff when the existing lockfile
already holds a version younger than it ([Renovate's documentation](https://docs.renovatebot.com/key-concepts/minimum-release-age/)). A
repo that turns this on also holds a security update until its versions are 72 hours old.

Only added versions are read: one packument can weigh over 30 MB, and a version on the base
was checked by the pull request that added it. A local path in a `yarn.lock` is not read. A tarball from a host
other than the npm registry has no age to read: a `yarn.lock` entry is named in the output, an
npm lockfile entry fails the job, a local tarball included. An npm lockfile entry also fails when its registry tarball is not
that package at that version, because npm installs the tarball. A registry that fails
three times makes the job exit 2, never pass.

Nothing re-runs a failed job once its versions have aged. A repo that wants the pull request to
go green on its own, so that auto-merge goes ahead, calls
`.github/workflows/lockfile-age-rerun.yml` once a day; its header shows the caller. It runs
`scripts/rerun-lockfile-age.py`, which re-runs the newest `lockfile-age` job on the head of
each open pull request when that job failed. It needs only the run's own token, with
`actions: write`. A pull request can wait up to a day longer than 72 hours that way; a push or
a manual re-run is sooner. Locally: `python3 scripts/check-lockfile-age.py <base> <head>` in a
repo (`GUARD_NPM_LOCKFILES=true` before it for npm lockfiles), and `python3 scripts/check-lockfile-age.test.py` and
`python3 scripts/rerun-lockfile-age.test.py` here (`GUARD_LIVE_REGISTRIES=1` adds one case
against the real npm).

### Source changes without a test

`scripts/check-untested-source.py` reads the files a pull request adds or changes, compared
with its base. When one of them is source code and none of them is a test, the pull request
body needs a `No-Test: <reason>` line.

A bug that comes back is the costly kind, and a test that fails without the fix is what keeps
it out. No check can tell a bug fix from any other change, so this one asks every untested
source change for its reason, where a reviewer reads it.

- Source: a file named in the caller's `source-paths`, or under a directory named there, with
  a code extension (`.py`, `.ts`, `.tsx`, `.mts`, `.cts`, `.js`, `.jsx`, `.mjs`, `.cjs`,
  `.php`) that is not a test.
- Test: any file in the repository with a `test`, `tests`, `e2e` or `__tests__` directory on
  its path, or named `*.test.*`, `*.spec.*`, `test_*.py` or `*_test.py`. A new fixture under a
  test directory counts; Markdown there does not.
- A deleted file needs no test. A rename reads as a deletion and an addition, so a moved
  source file needs a test or the line. `vendor/` and `node_modules/` are skipped.
- A pull request opened by a bot is skipped.
- A `No-Test:` line inside an HTML comment or a fenced code block does not count, so a pull
  request template can show the line without meeting it.

The body is read as with the new-dependency check: a re-run reads it as it was when the run
started, unless the calling workflow also runs on `pull_request` `edited`. Locally:
`PR_BODY="..." python3 scripts/check-untested-source.py <base> <head> src/` in a repo, and
`python3 scripts/check-untested-source.test.py` here.

### Where the content checks run

- In each repo's own CI, through the `content` job of `guard.yml`.
- In `.github/workflows/ci.yml`, job `content`, over this repo and a fresh clone of every
  non-fork repo of the account, on each push and pull request here and daily at 04:23 UTC.

## Tag version

`.github/workflows/tag-version.yml` is a reusable workflow for a repo whose releases are made
by hand, such as a shop plugin uploaded to its store. The repo calls it from a workflow of its
own on every pushed tag, and it fails when the tag does not name the version that each
manifest holds and that the changelog's first `## ` heading names:

```yaml
on:
  push:
    tags: ['**']
permissions:
  contents: read
jobs:
  tag-version:
    uses: beliq-eu/.github/.github/workflows/tag-version.yml@<commit> # main
    with:
      manifests: composer.json
```

Pin it to a commit, as for the guard. A tag `v1.2.3` or `1.2.3` names version 1.2.3. A
heading names the version it starts with: `## 1.2.3`, `## 1.2.3 (2026-12-17)`,
`## 1.2.3 - 2026-12-17` and `## [1.2.3]` all name 1.2.3, and `## Unreleased` names none, so
a tag pushed before the changelog was moved to the new version fails.

`manifests` lists one or more files, separated by spaces; `changelog` defaults to
`CHANGELOG.md`. The script, `scripts/check-tag-version.mjs`, reads a version from:

- `package.json` and `composer.json`: the `version` field.
- a WordPress plugin's main `.php` file: its `Version:` header.
- `readme.txt`: its `Stable tag:`.
- a Make app's `base.json`: the version in its `User-Agent`, `<app>/<version>`.

The check runs after the tag is pushed, so a red run means the tag and the files disagree:
fix the files or move the tag before the upload to the store.
