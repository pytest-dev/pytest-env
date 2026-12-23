"""Adopt environment section in pytest configuration files."""

from __future__ import annotations

__lazy_modules__ = [
    "graphlib",
    "string",
    "tomllib",
]

import os
import tomllib
from dataclasses import dataclass
from datetime import datetime
from graphlib import CycleError, TopologicalSorter
from string import Formatter
from typing import TYPE_CHECKING, Final, TypeAlias, TypeVar

import pytest

if TYPE_CHECKING:
    from collections.abc import Generator, Iterable, Iterator
    from pathlib import Path

_Option = TypeVar("_Option", bool, list[str])

_ENV_ACTIONS_KEY: Final[pytest.StashKey[list[str]]] = pytest.StashKey[list[str]]()


_TomlValue: TypeAlias = str | int | float | bool | datetime | list["_TomlValue"] | dict[str, "_TomlValue"]


def pytest_addoption(parser: pytest.Parser) -> None:
    """Add section to configuration files."""
    help_msg = "a line separated list of environment variables of the form (FLAG:)NAME=VALUE"
    parser.addini("env", type="linelist", help=help_msg, default=[])
    parser.addini("env_files", type="linelist", help="a line separated list of .env files to load", default=[])
    parser.addini(
        "env_files_skip_if_set",
        type="bool",
        help="only set .env file variables when not already defined",
        default=False,
    )
    parser.addini(
        "pytest_env_limit_to_rootdir",
        type="bool",
        help="limit pytest-env TOML discovery to pytest's rootdir and its subdirectories",
        default=False,
    )
    parser.addoption(
        "--envfile",
        action="store",
        dest="envfile",
        default=None,
        help="path to .env file to load (prefix with + to extend config files, otherwise replaces them)",
    )
    parser.addoption(
        "--pytest-env-verbose",
        action="store_true",
        dest="pytest_env_verbose",
        default=False,
        help="print environment variable assignments made by pytest-env",
    )


@pytest.hookimpl(tryfirst=True)
def pytest_load_initial_conftests(
    args: list[str],  # ruff:ignore[unused-function-argument] the hookspec passes it
    early_config: pytest.Config,
    parser: pytest.Parser,  # ruff:ignore[unused-function-argument] the hookspec passes it
) -> None:
    """Load environment variables from configuration files."""
    verbose = getattr(early_config.known_args_namespace, "pytest_env_verbose", False)
    actions: list[tuple[str, str, str, str]] | None = [] if verbose else None

    env_files_list: list[str] | None = None
    env_files_skip_if_set: bool | None = None
    if (toml := _toml_config(early_config)) is not None:
        # pytest applies -o values through getini, so an overridden key must not come from the table.
        overridden = _overridden_options(early_config)
        env_files_list = None if "env_files" in overridden else toml.env_files
        env_files_skip_if_set = None if "env_files_skip_if_set" in overridden else toml.env_files_skip_if_set

    if env_files_skip_if_set is None:
        env_files_skip_if_set = _get_option(early_config, "env_files_skip_if_set", bool)

    preexisting = dict(os.environ) if env_files_skip_if_set else {}
    for env_file in _load_env_files(early_config, env_files_list):
        _apply_env_file(early_config, env_file, actions, preexisting, skip_if_set=env_files_skip_if_set)
    _apply_entries(early_config, toml, actions)

    if verbose and actions:
        early_config.stash[_ENV_ACTIONS_KEY] = _format_actions(actions)


def _toml_config(early_config: pytest.Config) -> _TomlConfig | None:
    if (root := _find_toml_config(early_config)) is None:
        return None
    config = _load_toml_config(root)
    if not config.merge_nested:
        return config
    root_dir = root.parent.resolve()
    tables = {target: _nested_tables(root_dir, target) for target in dict.fromkeys(_target_dirs(early_config))}
    # Every tested path shares one process environment, so they must agree on the tables to merge.
    if len(chains := set(tables.values())) > 1:
        msg = (
            f"pytest-env: with merge_nested, {', '.join(map(str, tables))} read different pytest_env tables, "
            "run them separately"
        )
        raise pytest.UsageError(msg)
    for nested in chains.pop():
        config = config.merged(_load_toml_config(nested), nested.parent)
    return config


def _find_toml_config(early_config: pytest.Config) -> Path | None:
    config_path = early_config.inipath
    start_path = config_path.parent if config_path is not None else early_config.rootpath
    boundary = early_config.rootpath if _get_option(early_config, "pytest_env_limit_to_rootdir", bool) else None
    if boundary is not None and not start_path.is_relative_to(boundary):
        return _env_table_file(boundary)
    if config_path is not None and config_path.suffix == ".toml" and _has_env_section(config_path):
        return config_path

    for directory in (start_path, *start_path.parents):
        if env_table := _env_table_file(directory):
            return env_table
        if directory == boundary:
            break
    return None


def _env_table_file(directory: Path) -> Path | None:
    for toml_name in ("pytest.toml", ".pytest.toml", "pyproject.toml"):
        if (toml_file := directory / toml_name).is_file() and _has_env_section(toml_file):
            return toml_file
    return None


def _has_env_section(config_path: Path) -> bool:
    # Check section presence without treating an explicit empty section as absent.
    with config_path.open("rb") as file_handler:
        try:
            config = tomllib.load(file_handler)
        except (tomllib.TOMLDecodeError, UnicodeDecodeError) as error:
            msg = f"{config_path}: {error}"
            raise pytest.UsageError(msg) from error
    if config_path.name == "pyproject.toml":
        tool = config.get("tool", {})
        return isinstance(tool, dict) and isinstance(tool.get("pytest_env"), dict)
    return isinstance(config.get("pytest_env"), dict)


def _load_toml_config(config_path: Path) -> _TomlConfig:
    # Load env_files and entries from TOML config file.
    with config_path.open("rb") as file_handler:
        config = tomllib.load(file_handler)

    if config_path.name == "pyproject.toml":
        config = config.get("tool", {})

    pytest_env_config = config.get("pytest_env", {})
    if not pytest_env_config:
        return _TomlConfig(env_files=None, entries=[], env_files_skip_if_set=None, merge_nested=False)

    env_files = pytest_env_config.get("env_files")
    if not isinstance(env_files, list):
        env_files = None
    elif not all(isinstance(filename, str) for filename in env_files):
        msg = f"{config_path}: env_files must be a list of strings"
        raise pytest.UsageError(msg)
    raw_skip = pytest_env_config.get("env_files_skip_if_set")
    raw_merge = pytest_env_config.get("merge_nested", False)
    for name, raw in (("env_files_skip_if_set", raw_skip), ("merge_nested", raw_merge)):
        if raw is not None and not isinstance(raw, bool):
            msg = f"{config_path}: {name} must be true or false"
            raise pytest.UsageError(msg)
    return _TomlConfig(
        env_files=env_files,
        entries=list(_parse_toml_config(pytest_env_config, str(config_path))),
        env_files_skip_if_set=raw_skip,
        merge_nested=raw_merge,
    )


@dataclass(frozen=True, kw_only=True, slots=True)
class _TomlConfig:
    env_files: list[str] | None
    entries: list[Entry]
    env_files_skip_if_set: bool | None
    merge_nested: bool

    def merged(self, nested: _TomlConfig, directory: Path) -> _TomlConfig:
        # A nested entry replaces the parent's entry for the same variable, and its env files resolve from its own
        # directory.
        env_files = (
            None
            if self.env_files is None and nested.env_files is None
            else [*(self.env_files or ()), *(str(directory / name) for name in nested.env_files or ())]
        )
        return _TomlConfig(
            env_files=env_files,
            entries=list(
                (
                    {_env_key(entry.key): entry for entry in self.entries}
                    | {_env_key(entry.key): entry for entry in nested.entries}
                ).values()
            ),
            env_files_skip_if_set=(
                self.env_files_skip_if_set if nested.env_files_skip_if_set is None else nested.env_files_skip_if_set
            ),
            merge_nested=True,
        )


def _env_key(key: str) -> str:
    return key.upper() if os.name == "nt" else key


def _parse_toml_config(config: dict[str, _TomlValue], source: str) -> Generator[Entry, None, None]:
    for key, entry in config.items():
        if key == "env_files" and isinstance(entry, list):
            continue
        if key in {"env_files_skip_if_set", "merge_nested"}:
            continue
        if isinstance(entry, dict):
            yield _parse_toml_table(key, entry, source)
        else:
            yield Entry(key=key, value=str(entry), transform=False, skip_if_set=False, unset=False, source=source)


def _parse_toml_table(key: str, entry: dict[str, _TomlValue], source: str) -> Entry:
    if unknown := sorted(entry.keys() - {"value", "transform", "skip_if_set", "unset"}):
        msg = f"pytest-env: entry {key!r} has unknown key {unknown[0]!r}"
        raise pytest.UsageError(msg)
    for flag in ("unset", "transform", "skip_if_set"):
        if flag in entry and not isinstance(entry[flag], bool):
            msg = f"pytest-env: entry {key!r}: {flag} must be true or false"
            raise pytest.UsageError(msg)
    unset = bool(entry.get("unset"))
    if not unset and "value" not in entry:
        msg = f"pytest-env: entry {key!r} needs a value or unset = true"
        raise pytest.UsageError(msg)
    value = "" if unset else str(entry["value"])
    return Entry(
        key=key,
        value=value,
        transform=bool(entry.get("transform")),
        skip_if_set=bool(entry.get("skip_if_set")),
        unset=unset,
        source=source,
    )


@dataclass
class Entry:
    """Configuration entries."""

    key: str
    value: str
    transform: bool
    skip_if_set: bool
    unset: bool
    source: str


def _nested_tables(root_dir: Path, target: Path) -> tuple[Path, ...]:
    if not target.is_relative_to(root_dir):
        return ()
    below_root = [target, *target.parents][: len(target.relative_to(root_dir).parts)]
    return tuple(filter(None, map(_env_table_file, reversed(below_root))))


def _target_dirs(early_config: pytest.Config) -> list[Path]:
    invocation = early_config.invocation_params.dir
    # A node id such as tests/test_a.py::test_b names a file before its first ::.
    paths = [invocation / arg.partition("::")[0] for arg in early_config.known_args_namespace.file_or_dir or ()]
    return [(path if path.is_dir() else path.parent).resolve() for path in paths or [invocation]]


def _overridden_options(early_config: pytest.Config) -> set[str]:
    return {item.partition("=")[0] for item in early_config.known_args_namespace.override_ini or ()}


def _get_option(config: pytest.Config, name: str, kind: type[_Option]) -> _Option:
    try:
        return config.getini(name)
    except (pytest.UsageError, TypeError, ValueError):
        # pytest includes the rejected value in its type diagnostic.
        expected = "true or false" if kind is bool else "a list of strings"
        msg = f"pytest-env: invalid {name} option, expected {expected}"
        raise pytest.UsageError(msg) from None


def _load_env_files(early_config: pytest.Config, env_files: list[str] | None) -> Generator[Path, None, None]:
    # Resolve and yield existing env files, with CLI option taking precedence.
    configured_env_files: Final[list[str]] = (
        env_files if env_files is not None else _get_option(early_config, "env_files", list[str])
    )
    if (cli_envfile := getattr(early_config.known_args_namespace, "envfile", None)) is None:
        yield from _existing_env_files(early_config, configured_env_files)
        return
    extend = cli_envfile.startswith("+")
    name = cli_envfile[1:] if extend else cli_envfile
    # pytest resolves the rootdir before --envfile is registered, so a separate PATH value may have moved it.
    candidates = (early_config.invocation_params.dir / name, early_config.rootpath / name)
    if not name or (resolved := _regular_env_file(candidates)) is None:
        msg = f"Environment file not found: {name}"
        raise pytest.UsageError(msg)
    if extend:
        yield from _existing_env_files(early_config, configured_env_files)
    yield resolved


def _existing_env_files(early_config: pytest.Config, env_files: list[str]) -> Generator[Path, None, None]:
    for env_file_str in env_files:
        if (resolved := _regular_env_file((early_config.rootpath / env_file_str,))) is not None:
            yield resolved


def _regular_env_file(candidates: tuple[Path, ...]) -> Path | None:
    if path := next((path for path in candidates if path.is_file()), None):
        return path
    if path := next((path for path in candidates if path.exists()), None):
        msg = f"Environment file is not a regular file: {path}"
        raise pytest.UsageError(msg)
    return None


def _apply_env_file(
    config: pytest.Config,
    env_file: Path,
    actions: list[tuple[str, str, str, str]] | None,
    preexisting: dict[str, str],
    *,
    skip_if_set: bool,
) -> None:
    from dotenv.main import resolve_variables  # ruff: ignore[import-outside-top-level]  # only needed for env files

    entries = _read_env_file(config, env_file)
    try:
        resolved = (
            _resolve_env_file(entries, preexisting)
            if skip_if_set
            else resolve_variables(entries, override=True).items()
        )
    except UnicodeDecodeError as error:
        msg = f"{env_file}: could not decode as UTF-8: {error}"
        raise pytest.UsageError(msg) from error
    for key, value in resolved:
        if value is None:
            continue
        if skip_if_set and (env_key := _env_key(key)) in preexisting:
            if actions is not None:
                actions.append(("SKIP", key, preexisting[env_key], str(env_file)))
        else:
            _set_variable(key, value, env_file)
            if actions is not None:
                actions.append(("SET", key, value, str(env_file)))


def _read_env_file(config: pytest.Config, env_file: Path) -> Iterator[tuple[str, str | None]]:
    from dotenv.parser import parse_stream  # ruff: ignore[import-outside-top-level]  # only needed for env files

    with env_file.open(encoding="utf-8") as stream:
        for binding in parse_stream(stream):
            if binding.error:
                # python-dotenv includes preceding blank lines in the binding.
                raw = binding.original.string
                line = binding.original.line + raw.count("\n", 0, len(raw) - len(raw.lstrip()))
                msg = f"{env_file}:{line}: skipped malformed dotenv statement"
                config.issue_config_time_warning(pytest.PytestConfigWarning(msg), stacklevel=2)
            elif binding.key is not None:
                yield binding.key, binding.value


def _resolve_env_file(
    entries: Iterator[tuple[str, str | None]], preexisting: dict[str, str]
) -> Iterable[tuple[str, str | None]]:
    environment: dict[str, str | None] = dict(os.environ)
    resolved: dict[str, tuple[str, str | None]] = {}
    for key, value in entries:
        env_key = _env_key(key)
        expanded = value
        if env_key not in preexisting:
            if value is not None:
                expanded = _expand_env_file_value(value, environment)
            environment[env_key] = expanded
        resolved[env_key] = key, expanded
    return resolved.values()


def _expand_env_file_value(value: str, environment: dict[str, str | None]) -> str:
    from dotenv.variables import Variable, parse_variables  # ruff: ignore[import-outside-top-level]  # defer dotenv loading

    parts = []
    for atom in parse_variables(value):
        if isinstance(atom, Variable):
            parts.append(Variable(_env_key(atom.name), atom.default).resolve(environment))
        else:
            parts.append(atom.resolve(environment))
    return "".join(parts)


def _set_variable(key: str, value: str, source: Path | str) -> None:
    try:
        os.environ[key] = value
    except (OSError, ValueError):
        # A malformed key may contain an entire assignment.
        msg = f"pytest-env: cannot set environment variable {key.partition('=')[0]!r} from {source}"
        raise pytest.UsageError(msg) from None


def _apply_entries(
    early_config: pytest.Config, toml: _TomlConfig | None, actions: list[tuple[str, str, str, str]] | None
) -> None:
    # TOML entries take precedence over INI ones.
    entries: Iterable[Entry]
    if toml is None:
        entries = _ini_entries(early_config)
    elif toml.merge_nested:
        # Dotenv values can suppress conditional templates.
        entries = _in_dependency_order(toml.entries)
    else:
        entries = toml.entries
    for entry in entries:
        if entry.skip_if_set and entry.key in os.environ:
            if actions is not None:
                actions.append(("SKIP", entry.key, os.environ[entry.key], entry.source))
        elif entry.unset:
            os.environ.pop(entry.key, None)
            if actions is not None:
                actions.append(("UNSET", entry.key, "", entry.source))
        else:
            final = _expand_value(entry)
            _set_variable(entry.key, final, entry.source)
            if actions is not None:
                actions.append(("SET", entry.key, final, entry.source))


def _ini_entries(early_config: pytest.Config) -> Iterator[Entry]:
    if "env" in _overridden_options(early_config):
        source = "-o env"
    else:
        source = str(early_config.inipath) if early_config.inipath else "config"
    for index, line in enumerate(_get_option(early_config, "env", list[str]), start=1):
        # INI lines e.g. D:R:NAME=VAL has two flags (R and D), NAME key, and VAL value
        parts = line.partition("=")
        ini_key_parts = parts[0].split(":")
        flags = {k.strip().upper() for k in ini_key_parts[:-1]}
        if unknown := flags - {"D", "R", "U"}:
            # The value may be a secret, so the message names only the flag.
            msg = f"pytest-env: env entry {index}: unknown flag {min(unknown)!r}, expected D, R or U"
            raise pytest.UsageError(msg)
        key = ini_key_parts[-1].strip()
        if not key:
            msg = f"pytest-env: env entry {index}: missing variable name"
            raise pytest.UsageError(msg)
        unset = "U" in flags
        if not parts[1] and not unset:
            msg = f"pytest-env: env entry {index}: missing '=' for an assignment"
            raise pytest.UsageError(msg)
        # R: is a way to designate whether to use raw value -> perform no transformation of the value
        transform = "R" not in flags
        # D: is a way to mark the value to be set only if it does not exist yet
        skip_if_set = "D" in flags
        # U: is a way to unset (remove) an environment variable
        yield Entry(
            key=key,
            value=parts[2].strip(),
            transform=transform,
            skip_if_set=skip_if_set,
            unset=unset,
            source=source,
        )


def _in_dependency_order(entries: list[Entry]) -> list[Entry]:
    # Merged tables lose any single file order, so each {VAR} template applies after the variables it names.
    by_key = {_env_key(entry.key): entry for entry in entries}
    graph = {key: _template_names(entry) & by_key.keys() - {key} for key, entry in by_key.items()}
    try:
        return [by_key[key] for key in TopologicalSorter(graph).static_order()]
    except CycleError as error:
        msg = f"pytest-env: {{VAR}} templates refer to each other in a cycle: {' -> '.join(error.args[1])}"
        raise pytest.UsageError(msg) from None


def _template_names(entry: Entry) -> set[str]:
    if not entry.transform or (entry.skip_if_set and entry.key in os.environ):
        return set()
    formatter = Formatter()
    fields = []
    try:
        for _, field, spec, _ in formatter.parse(entry.value):
            if field:
                fields.append(field)
            if spec:
                fields.extend(nested for _, nested, _, _ in formatter.parse(spec) if nested)
    except ValueError:
        # Expanding the malformed template reports it.
        return set()
    return {_env_key(field.partition(".")[0].partition("[")[0]) for field in fields}


def _expand_value(entry: Entry) -> str:
    if not entry.transform:
        return entry.value
    try:
        return entry.value.format_map(os.environ)
    except (KeyError, IndexError, AttributeError, TypeError, ValueError):
        # Formatting exceptions can include literal text from the template or an expanded value.
        msg = f"pytest-env: invalid {{VAR}} template in the value of {entry.key!r}"
        raise pytest.UsageError(msg) from None


def _format_actions(actions: list[tuple[str, str, str, str]]) -> list[str]:
    lines = ["pytest-env:"]
    for action, key, value, source in actions:
        if action == "UNSET":
            lines.append(f"  {action:<5} {_escape(key)}  (from {_escape(source)})")
        else:
            lines.append(f"  {action:<5} {_escape(key)}={_escape(value)}  (from {_escape(source)})")
    return lines


def _escape(text: str) -> str:
    return "".join(char if char.isprintable() else char.encode("unicode_escape").decode() for char in text)


def pytest_report_header(config: pytest.Config) -> list[str] | None:
    """Display environment variable assignments in test session header."""
    if _ENV_ACTIONS_KEY in config.stash:
        return config.stash[_ENV_ACTIONS_KEY]
    return None
