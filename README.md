# pytest-env

[![PyPI](https://img.shields.io/pypi/v/pytest-env?style=flat-square)](https://pypi.org/project/pytest-env/)
[![Supported Python versions](https://img.shields.io/pypi/pyversions/pytest-env.svg)](https://pypi.org/project/pytest-env/)
[![check](https://github.com/pytest-dev/pytest-env/actions/workflows/check.yaml/badge.svg)](https://github.com/pytest-dev/pytest-env/actions/workflows/check.yaml)
[![Downloads](https://static.pepy.tech/badge/pytest-env/month)](https://pepy.tech/project/pytest-env)
[![OpenSSF Scorecard](https://api.scorecard.dev/projects/github.com/pytest-dev/pytest-env/badge)](https://scorecard.dev/viewer/?uri=github.com/pytest-dev/pytest-env)
[![OpenSSF Best Practices](https://www.bestpractices.dev/projects/16274/badge)](https://www.bestpractices.dev/projects/16274)

A `pytest` plugin that sets environment variables from `pyproject.toml`, `pytest.toml`, `.pytest.toml`, or `pytest.ini`
configuration files. It can also load variables from `.env` files.

[Changelog](CHANGELOG.md) · [Contributing](CONTRIBUTING.md).

<!-- mdformat-toc start --slug=github --no-anchors --maxlevel=6 --minlevel=2 -->

- [Installation](#installation)
- [Quick start](#quick-start)
- [How-to guides](#how-to-guides)
  - [Load variables from `.env` files](#load-variables-from-env-files)
  - [Control variable behavior](#control-variable-behavior)
  - [Set different environments for test suites](#set-different-environments-for-test-suites)
  - [Share variables across a monorepo](#share-variables-across-a-monorepo)
- [Reference](#reference)
  - [TOML configuration format](#toml-configuration-format)
  - [INI configuration format](#ini-configuration-format)
  - [`.env` file format](#env-file-format)
  - [CLI options](#cli-options)
    - [`--envfile PATH`](#--envfile-path)
    - [`--pytest-env-verbose`](#--pytest-env-verbose)
- [Explanation](#explanation)
  - [Precedence](#precedence)
  - [File discovery](#file-discovery)
  - [Choosing a configuration format](#choosing-a-configuration-format)

<!-- mdformat-toc end -->

## Installation

```shell
pip install pytest-env
```

## Quick start

Add environment variables to your `pyproject.toml`:

```toml
[tool.pytest_env]
DATABASE_URL = "postgresql://localhost/test_db"
DEBUG = "true"
```

Run your tests. The environment variables are now available:

```python
import os


def test_database_connection():
    assert os.environ["DATABASE_URL"] == "postgresql://localhost/test_db"
    assert os.environ["DEBUG"] == "true"
```

To see exactly what pytest-env sets, pass `--pytest-env-verbose`:

```
$ pytest --pytest-env-verbose
pytest-env:
  SET   DATABASE_URL=postgresql://localhost/test_db  (from /project/pyproject.toml)
  SET   DEBUG=true                                   (from /project/pyproject.toml)
```

## How-to guides

### Load variables from `.env` files

Specify `.env` files in your configuration:

```toml
[tool.pytest_env]
env_files = [".env", ".env.test"]
```

Save your `.env` file as UTF-8:

```shell
DATABASE_URL=postgres://localhost/mydb
SECRET_KEY='my-secret-key'
DEBUG="true"
```

Files are loaded before inline variables, so inline configuration takes precedence. To switch `.env` files at runtime
without changing configuration, use the `--envfile` CLI option:

```shell
pytest --envfile .env.local           # ignore configured env_files, load only this file
pytest --envfile +.env.override       # load configured env_files first, then this file on top
```

To keep existing environment variables (including with `--envfile`), set `env_files_skip_if_set = true`. A `${VAR}`
reference in a `.env` file then expands to the kept value. Native TOML reserves `env_files_skip_if_set` for this option
and requires an unquoted `true` or `false`. A string such as `"true"` stops pytest before collection.

```toml
[tool.pytest_env]
env_files = [".env", ".env.test"]
env_files_skip_if_set = true
```

```ini
[pytest]
env_files =
    .env
    .env.test
env_files_skip_if_set = true
```

### Control variable behavior

Variables set as plain values are assigned directly. For more control, use inline tables with the `transform`,
`skip_if_set`, and `unset` keys:

```toml
[tool.pytest_env]
SIMPLE = "value"
RUN_PATH = { value = "/run/path/{USER}", transform = true }
HOME = { value = "~/tmp", skip_if_set = true }
TEMP_VAR = { unset = true }
```

`transform` expands `{VAR}` placeholders using existing environment variables. Windows looks up these names without
regard to case. `skip_if_set` leaves the variable unchanged when it already exists. For `.env` files, use
`env_files_skip_if_set = true`. `unset` removes it entirely (different from setting to empty string). When an entry
combines `skip_if_set` with `unset`, an existing variable is kept.

### Set different environments for test suites

Create a subdirectory config to override parent settings:

```
project/
├── pyproject.toml          # [tool.pytest_env] DB_HOST = "prod-db"
└── tests_integration/
    ├── pytest.toml          # [pytest_env] DB_HOST = "test-db"
    └── test_api.py
```

Running `pytest tests_integration/` uses the subdirectory configuration. The plugin walks up the directory tree and
stops at the first file containing a `pytest_env` section, so subdirectory configs naturally override parent configs.

### Share variables across a monorepo

A subdirectory config replaces the parent one. To keep the parent's variables and add or override a few per subproject,
set `merge_nested = true` in the table pytest-env finds first, at or above pytest's configuration directory:

```
repo/
├── pyproject.toml          # [tool.pytest] ... and [tool.pytest_env] merge_nested = true, APP_ENV = "test"
└── packages/
    ├── storage/
    │   └── pyproject.toml  # [tool.pytest_env] SOME_ENV_VAR = "A"
    └── logic/
        └── pyproject.toml  # [tool.pytest_env] SOME_ENV_VAR = "B"
```

`pytest packages/storage` sees `APP_ENV=test` and `SOME_ENV_VAR=A`, and `pytest packages/logic` sees `APP_ENV=test` and
`SOME_ENV_VAR=B`. The plugin reads every table between that file and each path given on the command line (or the current
directory when none is given; `testpaths` is not read, so run `pytest packages/storage` rather than a bare `pytest` from
the root) and merges them from the top down:

- a nested entry replaces the parent's entry for the same variable, including its `transform`, `skip_if_set` and `unset`
  keys;
- a `{VAR}` template applies after the variables it names, whichever table sets them. For example, a root
  `DB_URL = { value = "pg://db/{DB_NAME}", transform = true }` uses the `DB_NAME` a subproject sets. A self-reference
  such as `PATH = { value = "{PATH}:/opt/bin", transform = true }` uses the previous value.
- a cycle between templates stops pytest with a usage error. If `skip_if_set` keeps a value from the shell or a `.env`
  file, pytest-env ignores references in the skipped template. Other templates can use the kept value.
- nested `env_files` load after the parent's and resolve from the directory of their own file; like every `.env` file,
  they do not override variables set in a table;
- a nested `env_files_skip_if_set` replaces the parent's.

All tests in a run share one environment, so paths that would read different tables
(`pytest packages/storage packages/logic`) stop pytest with a usage error; run them separately.

## Reference

### TOML configuration format

Define environment variables under `[tool.pytest_env]` in `pyproject.toml`, or `[pytest_env]` in `pytest.toml` /
`.pytest.toml`:

```toml
[tool.pytest_env]
SIMPLE_VAR = "value"
NUMBER_VAR = 42
EXPANDED = { value = "{HOME}/path", transform = true }
CONDITIONAL = { value = "default", skip_if_set = true }
REMOVED = { unset = true }
```

A TOML file with another name selected with `-c` is read like `pytest.toml`, from its `[pytest_env]` table.

Besides variables, the table accepts `env_files` (a list of paths written as strings), `env_files_skip_if_set` (a
boolean), and `merge_nested` (a boolean, read from the root table only; see
[Share variables across a monorepo](#share-variables-across-a-monorepo)).

Each key is the environment variable name. Values can be plain values (cast to string) or inline tables with the
following keys:

| Key           | Type   | Description                                                                  |
| ------------- | ------ | ---------------------------------------------------------------------------- |
| `value`       | string | The value to set.                                                            |
| `transform`   | bool   | Expand `{VAR}` references in the value using existing environment variables. |
| `skip_if_set` | bool   | Only set the variable if it is not already defined.                          |
| `unset`       | bool   | Remove the variable from the environment (ignores `value`).                  |

A table with any other key, a flag that is not a boolean, or neither `value` nor `unset = true` stops pytest with a
usage error that names the entry. A dotted name must be quoted, as in `"DATABASE.HOST" = "x"`: unquoted
`DATABASE.HOST = "x"` creates a `DATABASE` table instead.

### INI configuration format

Define environment variables as line-separated `KEY=VALUE` entries:

```ini
# pytest.ini
[pytest]
env =
    HOME=~/tmp
    RUN_ENV=test
    D:CONDITIONAL=value
    R:RAW_VALUE={USER}
    U:REMOVED_VAR
```

```toml
# pyproject.toml (INI-style)
[tool.pytest]
env = [
  "HOME=~/tmp",
  "RUN_ENV=test",
]
```

```toml
# pytest.toml / .pytest.toml
[pytest]
env = [
  "HOME=~/tmp",
  "RUN_ENV=test",
]
```

In `pytest.toml` / `.pytest.toml`, this pytest-native `[pytest]` table is an alternative to the plugin-specific
`[pytest_env]` TOML table described above. Both forms work there, so `pytest.toml` does not have to use `[pytest_env]`.

In pytest’s native TOML options, `env` and `env_files` take lists of strings and `env_files_skip_if_set` takes a
boolean. A type error names the option and expected type.

Prefix flags modify behavior. Flags are case-insensitive and can be combined in any order (e.g., `R:D:KEY=VALUE`):

| Flag | Description                                                          |
| ---- | -------------------------------------------------------------------- |
| `D:` | Default -- only set if the variable is not already defined.          |
| `R:` | Raw -- skip `{VAR}` expansion (INI expands by default, unlike TOML). |
| `U:` | Unset -- remove the variable from the environment entirely.          |

A line with a flag other than `D`, `R` or `U`, or without a variable name, stops pytest with a usage error that gives
the entry's position. The error does not show the line's value.

In INI format variable expansion is enabled by default. In TOML format it requires `transform = true`. When an entry
combines `D:` with `U:`, an existing variable is kept. A malformed `{VAR}` template stops pytest with a usage error that
names the entry.

### `.env` file format

Specify `.env` files using the `env_files` configuration option:

```toml
[tool.pytest_env]
env_files = [".env", ".env.test"]
```

```ini
[pytest]
env_files =
    .env
    .env.test
```

Files are parsed by [python-dotenv](https://github.com/theskumar/python-dotenv) and support `KEY=VALUE` lines, `#`
comments, `export` prefix, quoted values with escape sequences in double quotes, and `${VAR:-default}` expansion.

References expand in file order. Given `BASE=first`, `DERIVED=${BASE}`, and then `BASE=last`, pytest sees
`DERIVED=first` and `BASE=last`. With `env_files_skip_if_set = true`, an existing `BASE` supplies the reference and
keeps its value. In this mode, Windows matches names without regard to case.

If a file contains invalid UTF-8, pytest stops before collection with a usage error that names the file. For malformed
statements in a UTF-8 file, pytest skips the statement and reports its file and line number in the warning summary.

Example `.env` file:

```shell
DATABASE_URL=postgres://localhost/mydb
export SECRET_KEY='my-secret-key'
DEBUG="true"
MESSAGE="hello\nworld"
API_KEY=${FALLBACK_KEY:-default_key}
```

Both `env_files` and `--envfile` accept regular files. A directory or named pipe at a selected path stops pytest with a
usage error. Missing `.env` files from configuration are silently skipped. Configured `env_files` are resolved relative
to the project root. An explicit `env_files = []` in native TOML configuration disables INI-style `env_files` fallback;
omitting the key preserves that fallback. CLI `--envfile` paths still load in either case, resolved relative to the
directory pytest was invoked from, then the project root.

### CLI options

#### `--envfile PATH`

Override or extend configuration-based `env_files` at runtime.

**Override mode** (`--envfile PATH`): loads only the specified file, ignoring all `env_files` from configuration.

**Extend mode** (`--envfile +PATH`): loads configuration files first in their normal order, then loads the CLI file.
Variables from the CLI file override those from configuration files.

Unlike configuration-based `env_files`, CLI-specified files must exist. Missing files raise `FileNotFoundError`. Paths
are resolved relative to the directory pytest was invoked from, then the project root. Configured `env_files` are
resolved relative to the project root.

#### `--pytest-env-verbose`

Print all environment variable assignments in the test session header. Each line shows the action (`SET`, `SKIP`, or
`UNSET`), the variable name with its final value, and the source file:

```
pytest-env:
  SET   DATABASE_URL=postgres://localhost/test  (from /path/to/.env)
  SET   DEBUG=true                              (from /path/to/pyproject.toml)
  SKIP  HOME=/Users/me                         (from /path/to/pyproject.toml)
  UNSET TEMP_VAR                               (from /path/to/pyproject.toml)
```

Entries supplied through `-o env=...` show `-o env` as their source.

Non-printable characters in names, values and paths are shown escaped, so each assignment stays on one line.

Useful for debugging when multiple env files, inline configuration, and CLI options interact.

## Explanation

### Precedence

When multiple sources define the same variable, precedence applies in this order (highest to lowest):

1. Inline variables in configuration files (TOML or INI format).
1. Variables from `.env` files loaded via `env_files`. When using `--envfile`, CLI files take precedence over
   configuration-based `env_files`.
1. Variables already present in the environment (preserved when `skip_if_set = true`, `D:` flag is used, or
   `env_files_skip_if_set = true`).

When multiple configuration formats are present, TOML native format (`[pytest_env]` / `[tool.pytest_env]`) takes
precedence over INI format. Among TOML files, the first file with a `pytest_env` section wins, checked in order:
`pytest.toml`, `.pytest.toml`, `pyproject.toml`. A TOML file with another name selected with `-c` is checked first and
is read like `pytest.toml`. If no TOML file contains `pytest_env`, the plugin falls back to INI-style `env`
configuration.

pytest's `-o`/`--override-ini`, given on the command line, in `addopts` or in `PYTEST_ADDOPTS`, replaces the configured
`env_files` or `env_files_skip_if_set` in either format. For example, `-o env_files_skip_if_set=true` keeps exported
variables even when the native table sets `env_files_skip_if_set = false`. `-o env=...` replaces the INI-style `env`
lines, but has no effect when a native table is in use.

When the operating system rejects an assignment, pytest stops before collection and names the variable and its source.

### File discovery

The plugin walks up the directory tree starting from pytest's resolved configuration directory. For each directory, it
checks `pytest.toml`, `.pytest.toml`, and `pyproject.toml` in order, stopping at the first file containing a
`pytest_env` section. Only regular files are considered, so directories and other entries with these names are skipped.
A TOML file with another name selected with `-c` is checked before the walk and is read like `pytest.toml`. This means
subdirectory configurations take precedence over parent configurations, allowing different settings for integration
tests versus unit tests. A file on that path that is not valid TOML stops pytest with a usage error naming the file.
With `merge_nested = true` in the file found this way, the plugin also reads the files below it, down to each tested
path, and merges them into it.

Set `pytest_env_limit_to_rootdir = true` in pytest's configuration or pass `-o pytest_env_limit_to_rootdir=true` to stop
the walk after checking pytest's `rootdir`. If `-c` selects a file outside `rootdir`, the native TOML search starts at
`rootdir` and pytest options such as `env` still come from the selected file. The default is `false`, so
`pytest -c ci/pytest.ini` can find a `pytest_env` table above `ci/`.

### Choosing a configuration format

**TOML native format** (`[pytest_env]`) is best when you need fine-grained control over expansion and conditional
setting, or when your configuration uses multiple inline tables. Variable expansion requires explicit
`transform = true`.

**INI format** (`env` key) is best for simple `KEY=VALUE` pairs with minimal syntax. Variable expansion is on by default
(use `R:` to disable). Both formats are fully supported and can coexist -- TOML takes precedence if both are present.

**`.env` files** work well when you have many variables that would clutter your config file, want to share environment
configuration with other tools (Docker, shell scripts), or need different files for different environments. **Inline
configuration** is better for a small number of test-specific variables that should be version-controlled, or when you
need `transform`, `skip_if_set`, or `unset`. You can combine both -- inline variables always take precedence over `.env`
files.
