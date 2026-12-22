#!/usr/bin/env python3
"""Runs check-caps.py as a subprocess against throwaway directories and git repos.

Run: python3 scripts/check-caps.test.py
"""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).with_name('check-caps.py')
GIT_ENV = {**os.environ, 'GIT_CONFIG_GLOBAL': os.devnull, 'GIT_CONFIG_NOSYSTEM': '1'}

# Built from parts, so that this file adds no suppression comment the guard would read.
NOQA = '# ' + 'noqa'
DISABLE = 'eslint-' + 'disable'

# The three layouts the caller configs use.
DOUBLE = '''export default [
  {
    // complexity: ["error", 40] in a comment is not read.
    rules: {
      complexity: ["error", 25],
      "max-lines-per-function": [
        "error",
        { max: 150, skipBlankLines: true, skipComments: true },
      ],
      "max-depth": ["error", 4],
      "max-params": ["error", 6],
    },
  },
  {
    files: ["test/**"],
    rules: { "max-lines-per-function": "off" },
  },
];
'''
SINGLE = '''export default [
  {
    rules: {
      complexity: ['error', 25],
      'max-lines-per-function': [
        'error',
        { max: 150, skipBlankLines: true, skipComments: true },
      ],
      'max-depth': ['error', 4],
      'max-params': ['error', 6],
      'max-lines': ['error', 1000],
    },
  },
  { files: ['test/**'], rules: { 'max-lines-per-function': 'off' } },
];
'''
QUOTED = '''export default [
  {
    rules: {
      "complexity": [
        "error",
        25,
      ],
      "max-lines-per-function": [
        "error",
        {
          max: 150,
          skipBlankLines: true,
          skipComments: true,
        },
      ],
      "max-depth": [
        "error",
        4,
      ],
      "max-params": [
        "error",
        6,
      ],
      "max-lines": [
        "error",
        1000,
      ],
    },
  },
];
'''
PYPROJECT = '''[project]
name = "x"

[tool.ruff.lint]
select = ["E", "F", "C901", "PLR0913", "PLR0915"]

[tool.ruff.lint.mccabe]
max-complexity = 25

[tool.ruff.lint.pylint]
max-args = 6
max-statements = 50
'''
FILE_SIZE = '// The one cap.\nexport const CAP = 1000;\n'


class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def tree(self, files):
        root = Path(tempfile.mkdtemp(dir=self.tmp.name))
        for path, content in files.items():
            target = root / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content)
        return root


class Values(Base):
    def run_values(self, files):
        root = self.tree(files)
        result = subprocess.run([sys.executable, str(SCRIPT), 'values', str(root)],
                                capture_output=True, text=True, timeout=60)
        return result.returncode, result.stdout, result.stderr

    def assert_fails(self, files, message):
        code, _, err = self.run_values(files)
        self.assertEqual(code, 1, err)
        self.assertIn(message, err)

    def test_the_three_layouts_at_the_caps_pass(self):
        for name, text, extra in (('double', DOUBLE, {'file-size-baseline.json': '{}'}),
                                  ('single', SINGLE, {}), ('quoted', QUOTED, {})):
            with self.subTest(name):
                code, out, err = self.run_values({'eslint.config.mjs': text, **extra})
                self.assertEqual(code, 0, err)
                self.assertIn('1 config files read, 0 findings', out)

    def test_a_raised_complexity_fails_in_each_layout(self):
        cases = (('double', DOUBLE.replace('complexity: ["error", 25]', 'complexity: ["error", 40]'),
                  {'file-size-baseline.json': '{}'}),
                 ('single', SINGLE.replace("complexity: ['error', 25]", "complexity: ['error', 40]"), {}),
                 ('quoted', QUOTED.replace('"error",\n        25,', '"error",\n        40,'), {}))
        for name, text, extra in cases:
            with self.subTest(name):
                self.assert_fails({'eslint.config.mjs': text, **extra},
                                  'complexity is ["error", 40], the cap is ["error", 25]')

    def test_a_cap_at_warn_fails(self):
        self.assert_fails({'eslint.config.mjs': SINGLE.replace("'max-depth': ['error', 4]",
                                                               "'max-depth': ['warn', 4]")},
                          'max-depth is ["warn", 4]')

    def test_a_changed_option_of_the_function_length_cap_fails(self):
        self.assert_fails({'eslint.config.mjs': SINGLE.replace('skipComments: true', 'skipComments: false')},
                          'max-lines-per-function is')

    def test_turning_a_cap_other_than_function_length_off_fails(self):
        text = SINGLE.replace("rules: { 'max-lines-per-function': 'off' }", "rules: { complexity: 'off' }")
        self.assert_fails({'eslint.config.mjs': text}, 'complexity is "off"')

    def test_only_the_test_block_left_fails(self):
        text = "export default [{ files: ['test/**'], rules: { 'max-lines-per-function': 'off' } }];\n"
        code, _, err = self.run_values({'eslint.config.mjs': text})
        self.assertEqual(code, 1)
        for rule in ('complexity', 'max-lines-per-function', 'max-depth', 'max-params', 'max-lines'):
            self.assertIn(f'sets caps but not {rule} ', err)

    def test_max_lines_is_required_only_without_a_file_size_baseline(self):
        self.assert_fails({'eslint.config.mjs': DOUBLE}, 'sets caps but not max-lines at')
        code, _, err = self.run_values({'eslint.config.mjs': DOUBLE, 'file-size-baseline.json': '{}'})
        self.assertEqual(code, 0, err)

    def test_a_value_that_is_not_a_literal_fails(self):
        self.assert_fails({'eslint.config.mjs': SINGLE.replace("['error', 4]", "['error', DEPTH]")},
                          'max-depth: cannot read the value as a literal')

    def test_a_second_config_without_caps_fails(self):
        self.assert_fails({'eslint.config.mjs': SINGLE, 'eslint.config.js': 'export default [];\n'},
                          'eslint.config.js: sets no caps, but eslint.config.mjs beside it does')

    def test_a_repo_without_caps_passes(self):
        code, out, err = self.run_values({'eslint.config.mjs': 'export default [{ rules: { eqeqeq: "error" } }];\n',
                                          'pyproject.toml': '[tool.ruff.lint]\nselect = ["F"]\n',
                                          'README.md': 'complexity: 40\n'})
        self.assertEqual(code, 0, err)
        self.assertIn('2 config files read, 0 findings', out)

    def test_ruff_at_the_caps_passes(self):
        code, _, err = self.run_values({'pyproject.toml': PYPROJECT})
        self.assertEqual(code, 0, err)

    def test_a_raised_ruff_limit_fails(self):
        self.assert_fails({'pyproject.toml': PYPROJECT.replace('max-statements = 50', 'max-statements = 60')},
                          'pylint.max-statements is 60, the cap is 50')

    def test_a_missing_ruff_limit_fails(self):
        self.assert_fails({'pyproject.toml': PYPROJECT.replace('max-args = 6\n', '')},
                          'sets caps but not pylint.max-args = 6')

    def test_a_cap_code_left_out_of_select_fails(self):
        self.assert_fails({'pyproject.toml': PYPROJECT.replace('"PLR0913", ', '')},
                          'does not select PLR0913')

    def test_a_family_selector_covers_the_codes(self):
        code, _, err = self.run_values({'pyproject.toml': PYPROJECT.replace('"C901", "PLR0913", "PLR0915"',
                                                                            '"C90", "PLR"')})
        self.assertEqual(code, 0, err)

    def test_ignoring_a_cap_code_fails(self):
        self.assert_fails({'pyproject.toml': PYPROJECT.replace('select = [', 'ignore = ["PLR"]\nselect = [')},
                          'ignores PLR0913 through "PLR"')

    def test_a_per_file_ignore_of_a_cap_code_fails(self):
        text = PYPROJECT + '\n[tool.ruff.lint.per-file-ignores]\n"tests/**" = ["S101", "C901"]\n'
        self.assert_fails({'pyproject.toml': text}, 'per-file-ignores "tests/**" ignores a cap code through "C901"')

    def test_a_ruff_toml_without_caps_beside_a_capped_pyproject_fails(self):
        self.assert_fails({'pyproject.toml': PYPROJECT, 'ruff.toml': '[lint]\nselect = ["F"]\n'},
                          'ruff.toml: sets no caps, but pyproject.toml beside it does')

    def test_a_raised_file_size_cap_fails(self):
        self.assert_fails({'scripts/check-file-size.mjs': FILE_SIZE.replace('1000', '1200')},
                          'CAP is 1200, the cap is 1000')
        self.assert_fails({'scripts/check-file-size.mjs': 'export const LIMIT = 1000;\n'},
                          'no `export const CAP = <number>` to read')
        code, _, err = self.run_values({'scripts/check-file-size.mjs': FILE_SIZE})
        self.assertEqual(code, 0, err)


class Exceptions(Base):
    BASE = {
        'src/a.ts': 'export function a() {\n  return 1;\n}\n',
        'app/b.py': 'def b(x):\n    return x\n',
        'eslint-suppressions.json': json.dumps({'src/a.ts': {'complexity': {'count': 1}}}),
        'file-size-baseline.json': json.dumps({'src/big.ts': 1200}),
        'pyproject.toml': PYPROJECT,
        'README.md': 'x\n',
    }

    def run_exceptions(self, head, body=''):
        repo = self.tree(self.BASE)

        def commit(message):
            subprocess.run(['git', 'add', '-A'], cwd=repo, check=True, env=GIT_ENV)
            subprocess.run(['git', '-c', 'user.name=test', '-c', 'user.email=test@example.invalid',
                            'commit', '-q', '--allow-empty', '-m', message], cwd=repo, check=True, env=GIT_ENV)

        subprocess.run(['git', 'init', '-q', str(repo)], check=True, env=GIT_ENV)
        commit('base')
        for path, content in head.items():
            if content is None:
                (repo / path).unlink()
                continue
            (repo / path).parent.mkdir(parents=True, exist_ok=True)
            (repo / path).write_text(content)
        commit('head')
        result = subprocess.run([sys.executable, str(SCRIPT), 'exceptions', 'HEAD~1', 'HEAD'], cwd=repo,
                                env={**GIT_ENV, 'PR_BODY': body}, capture_output=True, text=True, timeout=60)
        return result.returncode, result.stdout, result.stderr

    def assert_refused(self, head, message):
        code, _, err = self.run_exceptions(head)
        self.assertEqual(code, 1, err)
        self.assertIn(message, err)
        code, out, err = self.run_exceptions(head, body='Why.\n\nCap-Exception: a parser of one long switch\n')
        self.assertEqual(code, 0, err)
        self.assertIn('Cap-Exception: a parser of one long switch', out)

    def test_a_new_noqa_for_a_cap_code_is_refused_without_a_line(self):
        self.assert_refused({'app/b.py': f'def b(x, y, z, u, v, w, q):  {NOQA}: PLR0913\n    return x\n'},
                            'app/b.py:1: a comment that turns off PLR0913')

    def test_a_bare_noqa_is_refused(self):
        self.assert_refused({'app/b.py': f'def b(x):  {NOQA}\n    return x\n'},
                            'a comment that turns off every rule')

    def test_a_noqa_for_another_code_passes(self):
        code, _, err = self.run_exceptions({'app/b.py': f'import os  {NOQA}: F401\ndef b(x):\n    return x\n'})
        self.assertEqual(code, 0, err)

    def test_an_edited_line_that_keeps_its_noqa_passes(self):
        self.BASE = {**Exceptions.BASE, 'app/b.py': f'def b(x, y, z, u, v, w, q):  {NOQA}: PLR0913\n    return x\n'}
        try:
            code, _, err = self.run_exceptions(
                {'app/b.py': f'def b(x, y, z, u, v, w, r):  {NOQA}: PLR0913\n    return x\n'})
        finally:
            del self.BASE
        self.assertEqual(code, 0, err)

    def test_eslint_comments_naming_a_cap_rule_are_refused(self):
        for line, rule in ((f'// {DISABLE}-next-line complexity -- one switch', 'complexity'),
                           (f'/* {DISABLE} max-depth, eqeqeq */', 'max-depth'),
                           (f'// {DISABLE}-line', 'every rule'),
                           ("/* eslint max-params: 'off' */", 'max-params')):
            with self.subTest(line):
                self.assert_refused({'src/a.ts': f'{line}\nexport function a() {{\n  return 1;\n}}\n'},
                                    f'src/a.ts:1: a comment that turns off {rule}')

    def test_an_eslint_comment_for_another_rule_passes(self):
        code, _, err = self.run_exceptions(
            {'src/a.ts': f'// {DISABLE}-next-line eqeqeq\nexport function a() {{\n  return 1;\n}}\n'})
        self.assertEqual(code, 0, err)

    def test_a_comment_in_a_document_passes(self):
        code, _, err = self.run_exceptions({'README.md': f'Write `{NOQA}: C901` and `{DISABLE} complexity`.\n'})
        self.assertEqual(code, 0, err)

    def test_a_higher_suppression_count_is_refused_and_a_lower_one_passes(self):
        self.assert_refused({'eslint-suppressions.json': json.dumps({'src/a.ts': {'complexity': {'count': 2}}})},
                            'src/a.ts complexity count 1 -> 2')
        self.assert_refused({'eslint-suppressions.json': json.dumps({'src/c.ts': {'max-depth': {'count': 1}}})},
                            'src/c.ts max-depth count 0 -> 1')
        code, _, err = self.run_exceptions({'eslint-suppressions.json': '{}'})
        self.assertEqual(code, 0, err)

    def test_a_suppression_moved_to_a_renamed_file_passes_and_to_another_file_is_refused(self):
        renamed = {'src/a.ts': None, 'src/renamed.ts': self.BASE['src/a.ts'],
                   'eslint-suppressions.json': json.dumps({'src/renamed.ts': {'complexity': {'count': 1}}})}
        code, _, err = self.run_exceptions(renamed)
        self.assertEqual(code, 0, err)
        self.assert_refused({'eslint-suppressions.json': json.dumps({'src/other.ts': {'complexity': {'count': 1}}})},
                            'src/other.ts complexity count 0 -> 1')

    def test_a_new_file_size_record_is_refused_and_a_raised_or_renamed_one_passes(self):
        self.assert_refused({'file-size-baseline.json': json.dumps({'src/big.ts': 1200, 'src/new.ts': 1100})},
                            'src/new.ts is new, at 1100 lines')
        self.assert_refused({'file-size-baseline.json': json.dumps({'src/new.ts': 1100})},
                            'src/new.ts is new, at 1100 lines')
        self.BASE = {**Exceptions.BASE, 'src/big.ts': 'x\n' * 30}
        try:
            for records, files in (({'src/big.ts': 1300}, {}), ({'src/big.ts': 1100}, {}),
                                   ({'src/moved.ts': 1200}, {'src/big.ts': None, 'src/moved.ts': 'x\n' * 30})):
                with self.subTest(records):
                    code, _, err = self.run_exceptions({'file-size-baseline.json': json.dumps(records), **files})
                    self.assertEqual(code, 0, err)
        finally:
            del self.BASE

    def test_a_noqa_moved_to_another_function_or_file_is_refused(self):
        self.BASE = {**Exceptions.BASE, 'app/b.py': f'def b(x, y, z, u, v, w, q):  {NOQA}: PLR0913\n    return x\n'}
        try:
            self.assert_refused({'app/b.py': 'def b(x):\n    return x\n\n\n'
                                             f'def c(x, y, z, u, v, w, q):  {NOQA}: PLR0913\n    return x\n'},
                                'app/b.py:5: a comment that turns off PLR0913 for a line')
            self.assert_refused({'app/b.py': 'def b(x):\n    return x\n',
                                 'app/c.py': f'def b(x, y, z, u, v, w, q):  {NOQA}: PLR0913\n    return x\n'},
                                'app/c.py:1: a comment that turns off PLR0913 for a line')
            code, _, err = self.run_exceptions(
                {'app/b.py': None, 'app/renamed.py': f'def b(x, y, z, u, v, w, q):  {NOQA}: PLR0913\n    return x\n'})
            self.assertEqual(code, 0, err)
        finally:
            del self.BASE

    def test_a_new_block_that_turns_function_length_off_is_refused(self):
        config = "export default [{ files: ['test/**'], rules: { 'max-lines-per-function': 'off' } }];\n"
        self.BASE = {**Exceptions.BASE, 'eslint.config.mjs': config}
        try:
            self.assert_refused({'eslint.config.mjs': config.replace('];', ", { files: ['src/**'], rules: "
                                                                     "{ 'max-lines-per-function': 'off' } }];")},
                                'max-lines-per-function turned off in 2 blocks, 1 before')
            code, _, err = self.run_exceptions({'eslint.config.mjs': config.replace('test/**', 'tests/**')})
            self.assertEqual(code, 0, err)
        finally:
            del self.BASE

    def test_a_comment_widened_from_a_line_to_the_file_is_refused(self):
        self.BASE = {**Exceptions.BASE, 'app/b.py': f'def b(x):  {NOQA}: C901\n    return x\n'}
        try:
            self.assert_refused({'app/b.py': f'# ruff: {NOQA[2:]}: C901\ndef b(x):\n    return x\n'},
                                'app/b.py:1: a comment that turns off C901 for a file')
        finally:
            del self.BASE

    def test_codes_separated_by_spaces_are_read(self):
        self.assert_refused({'app/b.py': f'def b(x):  {NOQA}: E501 C901\n    return x\n'},
                            'a comment that turns off C901 for a line')

    def test_a_content_line_that_looks_like_a_diff_header_does_not_hide_a_comment(self):
        self.BASE = {**Exceptions.BASE, 'src/a.ts': 'const q = `\n-- old filter\n`;\n'}
        try:
            self.assert_refused({'src/a.ts': f'const q = `\n++ new\n`;\n// {DISABLE}-next-line complexity\n'},
                                'src/a.ts:4: a comment that turns off complexity for a line')
        finally:
            del self.BASE

    def test_a_comment_in_a_path_with_a_space_is_read(self):
        self.assert_refused({'src/legacy code/parse.ts': f'// {DISABLE}-next-line max-depth\nexport const p = 1;\n'},
                            'src/legacy code/parse.ts:1: a comment that turns off max-depth')

    def test_a_line_hidden_in_a_comment_or_without_a_reason_does_not_count(self):
        head = {'app/b.py': f'def b(x):  {NOQA}: C901\n    return x\n'}
        for body in ('<!-- Cap-Exception: example -->', '```\nCap-Exception: example\n```', 'Cap-Exception:  '):
            with self.subTest(body):
                code, _, _ = self.run_exceptions(head, body=body)
                self.assertEqual(code, 1)


if __name__ == '__main__':
    unittest.main()
