from __future__ import annotations

import os
import re
from pathlib import Path
from textwrap import dedent
from typing import TYPE_CHECKING, Final

import pytest

if TYPE_CHECKING:
    from pytest_mock import MockerFixture

_TEST_NAME_PATTERN: Final[re.Pattern[str]] = re.compile(r"\W|^(?=\d)")


@pytest.mark.parametrize(
    ("env", "ini", "expected_env"),
    [
        pytest.param(
            {},
            "[pytest]\nenv = MAGIC=alpha",
            {"MAGIC": "alpha"},
            id="new key - add to env",
        ),
        pytest.param(
            {},
            "[pytest]\nenv = MAGIC=alpha\n SORCERY=beta",
            {"MAGIC": "alpha", "SORCERY": "beta"},
            id="two new keys - add to env",
        ),
        pytest.param(
            # This test also tests for non-interference of env variables between this test and tests above
            {},
            "[pytest]\nenv = d:MAGIC=beta",
            {"MAGIC": "beta"},
            id="D flag - add to env",
        ),
        pytest.param(
            {"MAGIC": "alpha"},
            "[pytest]\nenv = MAGIC=beta",
            {"MAGIC": "beta"},
            id="key exists in env - overwrite",
        ),
        pytest.param(
            {"MAGIC": "alpha"},
            "[pytest]\nenv = D:MAGIC=beta",
            {"MAGIC": "alpha"},
            id="D exists - original val kept",
        ),
        pytest.param(
            {"PLANET": "world"},
            "[pytest]\nenv = MAGIC=hello_{PLANET}",
            {"MAGIC": "hello_world"},
            id="curly exist - interpolate var",
        ),
        pytest.param(
            {"Planet": "world"},
            "[pytest]\nenv = MAGIC={Planet}",
            {"MAGIC": "world"},
            id="mixed-case environment reference",
        ),
        pytest.param(
            {"PLANET": "world"},
            "[pytest]\nenv = R:MAGIC=hello_{PLANET}",
            {"MAGIC": "hello_{PLANET}"},
            id="R exists - not interpolate var",
        ),
        pytest.param(
            {"MAGIC": "a"},
            "[pytest]\nenv = R:MAGIC={MAGIC}b\n D:MAGIC={MAGIC}c\n MAGIC={MAGIC}d",
            {"MAGIC": "{MAGIC}bd"},
            id="incremental interpolation",
        ),
        pytest.param(
            {"PLANET": "world"},
            "[pytest]\nenv = D:R:RESULT=hello_{PLANET}",
            {"RESULT": "hello_{PLANET}"},
            id="two flags",
        ),
        pytest.param(
            {"PLANET": "world"},
            "[pytest]\nenv = R:D:RESULT=hello_{PLANET}",
            {"RESULT": "hello_{PLANET}"},
            id="two flags - reversed",
        ),
        pytest.param(
            {"PLANET": "world"},
            "[pytest]\nenv = d:r:RESULT=hello_{PLANET}",
            {"RESULT": "hello_{PLANET}"},
            id="lowercase flags",
        ),
        pytest.param(
            {"PLANET": "world"},
            "[pytest]\nenv =  D  :  R  :  RESULT  =  hello_{PLANET}",
            {"RESULT": "hello_{PLANET}"},
            id="whitespace is ignored",
        ),
        pytest.param(
            {"MAGIC": "zero"},
            "",
            {"MAGIC": "zero"},
            id="empty ini works",
        ),
        pytest.param(
            {"MAGIC": "alpha"},
            "[pytest]\nenv = U:MAGIC",
            {"MAGIC": None},
            id="U flag - unset existing var",
        ),
        pytest.param(
            {},
            "[pytest]\nenv = U:MAGIC",
            {"MAGIC": None},
            id="U flag - unset non-existing var",
        ),
        pytest.param(
            {"MAGIC": "alpha"},
            "[pytest]\nenv = U:MAGIC\n MAGIC=beta",
            {"MAGIC": "beta"},
            id="U flag then set - var is set",
        ),
        pytest.param(
            {"KEEP": "caller-value"},
            "[pytest]\nenv = D:U:KEEP",
            {"KEEP": "caller-value"},
            id="D and U flags - existing var kept",
        ),
        pytest.param(
            {"KEEP": "caller-value"},
            "[pytest]\nenv = U:D:KEEP",
            {"KEEP": "caller-value"},
            id="U and D flags reversed - existing var kept",
        ),
        pytest.param(
            {},
            "[pytest]\nenv = D:U:KEEP",
            {"KEEP": None},
            id="D and U flags - non-existing var stays unset",
        ),
    ],
)
def test_env_via_pytest(
    pytester: pytest.Pytester,
    env_test_template: str,
    env: dict[str, str],
    ini: str,
    expected_env: dict[str, str],
    request: pytest.FixtureRequest,
    mocker: MockerFixture,
) -> None:
    test_name = _TEST_NAME_PATTERN.sub("_", request.node.callspec.id).lower()
    (pytester.path / f"test_{test_name}.py").write_text(env_test_template, encoding="utf-8")
    (pytester.path / "pytest.ini").write_text(ini, encoding="utf-8")

    new_env = {
        **env,
        "_TEST_ENV": repr(expected_env),
        "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1",
        "PYTEST_PLUGINS": "pytest_env.plugin",
    }

    mocker.patch.dict(os.environ, new_env, clear=True)
    pytester.runpytest().assert_outcomes(passed=1)


@pytest.mark.parametrize(
    ("env", "message", "hidden"),
    [
        pytest.param(
            ["DR:API_TOKEN=secret-value"],
            "pytest-env: env entry 1: unknown flag 'DR', expected D, R or U",
            "secret-value",
            id="unknown-flag-hides-value",
        ),
        pytest.param(
            ["DB_HOST: test-db"],
            "pytest-env: env entry 1: unknown flag 'DB_HOST', expected D, R or U",
            "DB_HOST: test-db",
            id="unknown-flag-without-equals",
        ),
        pytest.param(["=value"], "pytest-env: env entry 1: missing variable name", "=value", id="missing-name"),
        pytest.param(["D:"], "pytest-env: env entry 1: missing variable name", "D:", id="flag-without-name"),
        pytest.param(
            ["GOOD=1", "BAD: x"],
            "pytest-env: env entry 2: unknown flag 'BAD', expected D, R or U",
            "BAD: x",
            id="second-entry-reported",
        ),
    ],
)
def test_env_via_ini_invalid_line(pytester: pytest.Pytester, env: list[str], message: str, hidden: str) -> None:
    (pytester.path / "pytest.ini").write_text(
        "[pytest]\nenv =\n" + "\n".join(f"    {line}" for line in env), encoding="utf-8"
    )

    result = pytester.runpytest()
    assert (result.ret, result.errlines) == (pytest.ExitCode.USAGE_ERROR, [f"ERROR: {message}", ""])
    assert hidden not in result.stdout.str() + result.stderr.str()


@pytest.mark.parametrize(
    ("env", "files", "expected_env", "test_dir"),
    [
        pytest.param(
            {},
            {
                "pyproject.toml": '[tool.pytest.ini_options]\nenv = ["MAGIC=toml", "MAGIC_2=toml2"]',
                "pytest.ini": "[pytest]\nenv = MAGIC=ini\n MAGIC_2=ini2",
            },
            {"MAGIC": "ini", "MAGIC_2": "ini2"},
            ".",
            id="ini over pyproject toml ini_options",
        ),
        pytest.param(
            {},
            {"pyproject.toml": '[tool.pytest.ini_options]\nenv = ["MAGIC=toml", "MAGIC_2=toml2"]'},
            {"MAGIC": "toml", "MAGIC_2": "toml2"},
            ".",
            id="pyproject toml via ini_options",
        ),
        pytest.param(
            {},
            {"pyproject.toml": '[tool.pytest]\nenv = ["MAGIC=toml", "MAGIC_2=toml2"]'},
            {"MAGIC": "toml", "MAGIC_2": "toml2"},
            ".",
            id="pyproject toml via tool.pytest",
        ),
        pytest.param(
            {},
            {"pyproject.toml": '[tool.pytest_env]\nMAGIC = 1\nMAGIC_2 = "toml2"'},
            {"MAGIC": "1", "MAGIC_2": "toml2"},
            ".",
            id="pyproject toml native",
        ),
        pytest.param(
            {},
            {"pytest.toml": '[pytest_env]\nMAGIC = 1\nMAGIC_2 = "toml2"'},
            {"MAGIC": "1", "MAGIC_2": "toml2"},
            ".",
            id="pytest toml",
        ),
        pytest.param(
            {},
            {".pytest.toml": '[pytest_env]\nMAGIC = 1\nMAGIC_2 = "toml2"'},
            {"MAGIC": "1", "MAGIC_2": "toml2"},
            ".",
            id="hidden pytest toml",
        ),
        pytest.param(
            {},
            {
                "pyproject.toml": '[tool.pytest_env]\nMAGIC = 1\nMAGIC_2 = "toml2"',
                "pytest.ini": "[pytest]\nenv = MAGIC=ini\n MAGIC_2=ini2",
            },
            {"MAGIC": "1", "MAGIC_2": "toml2"},
            ".",
            id="pyproject toml native over ini",
        ),
        pytest.param(
            {},
            {
                "pytest.toml": '[pytest_env]\nMAGIC = 1\nMAGIC_2 = "toml2"',
                "pytest.ini": "[pytest]\nenv = MAGIC=ini\n MAGIC_2=ini2",
            },
            {"MAGIC": "1", "MAGIC_2": "toml2"},
            ".",
            id="pytest toml native over ini",
        ),
        pytest.param(
            {},
            {
                ".pytest.toml": '[pytest_env]\nMAGIC = 1\nMAGIC_2 = "toml2"',
                "pytest.ini": "[pytest]\nenv = MAGIC=ini\n MAGIC_2=ini2",
            },
            {"MAGIC": "1", "MAGIC_2": "toml2"},
            ".",
            id="hidden pytest toml native over ini",
        ),
        pytest.param(
            {},
            {"pyproject.toml": "[tool.pytest_env]\n", "pytest.ini": "[pytest]\nenv = FROM_INI=unexpected"},
            {"FROM_INI": None},
            ".",
            id="empty pyproject native over ini",
        ),
        pytest.param(
            {},
            {"pytest.toml": "[pytest_env]\n", "pytest.ini": "[pytest]\nenv = FROM_INI=unexpected"},
            {"FROM_INI": None},
            ".",
            id="empty pytest toml native over ini",
        ),
        pytest.param(
            {},
            {".pytest.toml": "[pytest_env]\n", "pytest.ini": "[pytest]\nenv = FROM_INI=unexpected"},
            {"FROM_INI": None},
            ".",
            id="empty hidden pytest toml native over ini",
        ),
        pytest.param(
            {},
            {"pyproject.toml": '[tool.pytest_env]\nMAGIC = {value = "toml", "transform"= true, "skip_if_set" = true}'},
            {"MAGIC": "toml"},
            ".",
            id="pyproject toml inline table",
        ),
        pytest.param(
            {},
            {"pytest.toml": '[pytest_env]\nMAGIC = {value = "toml", "transform"= true, "skip_if_set" = true}'},
            {"MAGIC": "toml"},
            ".",
            id="pytest toml inline table",
        ),
        pytest.param(
            {},
            {
                "pyproject.toml": '[tool.pytest_env]\nMAGIC = 1\nMAGIC_2 = "pyproject"',
                "pytest.toml": '[pytest_env]\nMAGIC = 1\nMAGIC_2 = "pytest"',
            },
            {"MAGIC": "1", "MAGIC_2": "pytest"},
            ".",
            id="pytest toml over pyproject toml",
        ),
        pytest.param(
            {"MAGIC": "alpha"},
            {"pyproject.toml": "[tool.pytest_env]\nMAGIC = {unset = true}"},
            {"MAGIC": None},
            ".",
            id="pyproject toml unset",
        ),
        pytest.param(
            {},
            {"pyproject.toml": "[tool.pytest_env]\nMAGIC = {unset = true}"},
            {"MAGIC": None},
            ".",
            id="pyproject toml unset non-existing",
        ),
        pytest.param(
            {"KEEP": "caller-value"},
            {"pyproject.toml": "[tool.pytest_env]\nKEEP = {unset = true, skip_if_set = true}"},
            {"KEEP": "caller-value"},
            ".",
            id="pyproject toml unset and skip_if_set - existing var kept",
        ),
        pytest.param(
            {},
            {"pyproject.toml": "[tool.pytest_env]\nKEEP = {unset = true, skip_if_set = true}"},
            {"KEEP": None},
            ".",
            id="pyproject toml unset and skip_if_set - non-existing var stays unset",
        ),
        pytest.param(
            {},
            {
                "pyproject.toml": '[tool.pytest_env]\nMAGIC = "parent"',
                "sub/pytest.toml": '[pytest_env]\nMAGIC = "child"',
            },
            {"MAGIC": "child"},
            "sub",
            id="subdir pytest toml over parent pyproject toml",
        ),
    ],
)
def test_env_via_toml(
    pytester: pytest.Pytester,
    env_test_template: str,
    env: dict[str, str],
    files: dict[str, str],
    expected_env: dict[str, str],
    test_dir: str,
    request: pytest.FixtureRequest,
    mocker: MockerFixture,
) -> None:
    test_name = _TEST_NAME_PATTERN.sub("_", request.node.callspec.id).lower()
    for name, content in files.items():
        (pytester.path / name).parent.mkdir(parents=True, exist_ok=True)
        (pytester.path / name).write_text(content, encoding="utf-8")
    (pytester.path / test_dir / f"test_{test_name}.py").write_text(env_test_template, encoding="utf-8")

    new_env = {
        **env,
        "_TEST_ENV": repr(expected_env),
        "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1",
        "PYTEST_PLUGINS": "pytest_env.plugin",
    }
    mocker.patch.dict(os.environ, new_env, clear=True)
    pytester.runpytest(str(pytester.path / test_dir)).assert_outcomes(passed=1)


@pytest.mark.parametrize(
    ("env", "env_file_content", "config", "expected_env", "config_type"),
    [
        pytest.param(
            {},
            "MAGIC=alpha\nSORCERY=beta",
            '[tool.pytest_env]\nenv_files = [".env"]',
            {"MAGIC": "alpha", "SORCERY": "beta"},
            "pyproject",
            id="basic env file via pyproject toml",
        ),
        pytest.param(
            {},
            "MAGIC=alpha\nSORCERY=beta",
            '[pytest_env]\nenv_files = [".env"]',
            {"MAGIC": "alpha", "SORCERY": "beta"},
            "pytest.toml",
            id="basic env file via pytest toml",
        ),
        pytest.param(
            {},
            "MAGIC=alpha\nSORCERY=beta",
            "[pytest]\nenv_files = .env",
            {"MAGIC": "alpha", "SORCERY": "beta"},
            "ini",
            id="basic env file via ini",
        ),
        pytest.param(
            {},
            "# comment line\n\nMAGIC=alpha\n  # indented comment\n",
            '[tool.pytest_env]\nenv_files = [".env"]',
            {"MAGIC": "alpha"},
            "pyproject",
            id="comments and blank lines",
        ),
        pytest.param(
            {},
            "SINGLE='hello world'\nDOUBLE=\"hello world\"",
            '[tool.pytest_env]\nenv_files = [".env"]',
            {"SINGLE": "hello world", "DOUBLE": "hello world"},
            "pyproject",
            id="quoted values",
        ),
        pytest.param(
            {},
            "MAGIC=alpha",
            '[tool.pytest_env]\nenv_files = [".env"]\nMAGIC = "beta"',
            {"MAGIC": "beta"},
            "pyproject",
            id="inline overrides env file",
        ),
        pytest.param(
            {},
            "",
            '[tool.pytest_env]\nenv_files = ["missing.env"]',
            {},
            "pyproject",
            id="missing env file is skipped",
        ),
        pytest.param(
            {},
            "KEY_ONLY\nVALID=yes",
            '[tool.pytest_env]\nenv_files = [".env"]',
            {"VALID": "yes"},
            "pyproject",
            id="line without equals is skipped",
        ),
        pytest.param(
            {},
            "MAGIC=has=equals",
            '[tool.pytest_env]\nenv_files = [".env"]',
            {"MAGIC": "has=equals"},
            "pyproject",
            id="value with equals sign",
        ),
        pytest.param(
            {},
            "  MAGIC  =  alpha  ",
            '[tool.pytest_env]\nenv_files = [".env"]',
            {"MAGIC": "alpha"},
            "pyproject",
            id="whitespace around key and value",
        ),
        pytest.param(
            {"MAGIC": "original"},
            "MAGIC=from_file",
            '[tool.pytest_env]\nenv_files = [".env"]\nMAGIC = {value = "from_file", skip_if_set = true}',
            {"MAGIC": "from_file"},
            "pyproject",
            id="skip if set respects env file",
        ),
        pytest.param(
            {"MAGIC": "original"},
            "MAGIC=from_file",
            dedent("""\
                [tool.pytest_env]
                env_files = [".env"]
                env_files_skip_if_set = true
            """),
            {"MAGIC": "original"},
            "pyproject",
            id="env_files_skip_if_set pyproject",
        ),
        pytest.param(
            {"MAGIC": "original"},
            "MAGIC=from_file",
            dedent("""\
                [pytest]
                env_files = .env
                env_files_skip_if_set = true
            """),
            {"MAGIC": "original"},
            "ini",
            id="env_files_skip_if_set ini",
        ),
        pytest.param(
            {},
            "=no_key\nVALID=yes",
            '[tool.pytest_env]\nenv_files = [".env"]',
            {"VALID": "yes"},
            "pyproject",
            id="empty key is skipped",
        ),
        pytest.param(
            {},
            "",
            '[tool.pytest_env]\nenv_files = "some_value"',
            {"env_files": "some_value"},
            "pyproject",
            id="env_files as env var when string",
        ),
        pytest.param(
            {},
            "export MAGIC=alpha",
            '[tool.pytest_env]\nenv_files = [".env"]',
            {"MAGIC": "alpha"},
            "pyproject",
            id="export prefix",
        ),
        pytest.param(
            {},
            'MAGIC="hello\\nworld"',
            '[tool.pytest_env]\nenv_files = [".env"]',
            {"MAGIC": "hello\nworld"},
            "pyproject",
            id="escape sequences in double quotes",
        ),
        pytest.param(
            {},
            "MAGIC=alpha #comment",
            '[tool.pytest_env]\nenv_files = [".env"]',
            {"MAGIC": "alpha"},
            "pyproject",
            id="inline comment",
        ),
    ],
)
def test_env_via_env_file(
    pytester: pytest.Pytester,
    env_test_template: str,
    env: dict[str, str],
    env_file_content: str,
    config: str,
    expected_env: dict[str, str | None],
    config_type: str,
    request: pytest.FixtureRequest,
    mocker: MockerFixture,
) -> None:
    test_name = _TEST_NAME_PATTERN.sub("_", request.node.callspec.id).lower()
    (pytester.path / f"test_{test_name}.py").write_text(env_test_template, encoding="utf-8")
    (pytester.path / ".env").write_text(env_file_content, encoding="utf-8")
    config_file_names = {"pyproject": "pyproject.toml", "pytest.toml": "pytest.toml", "ini": "pytest.ini"}
    (pytester.path / config_file_names[config_type]).write_text(config, encoding="utf-8")

    new_env = {
        **env,
        "_TEST_ENV": repr(expected_env),
        "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1",
        "PYTEST_PLUGINS": "pytest_env.plugin",
    }

    mocker.patch.dict(os.environ, new_env, clear=True)
    pytester.runpytest().assert_outcomes(passed=1)


@pytest.mark.parametrize(
    ("config_content", "config_file"),
    [
        pytest.param(
            "[pytest]\nenv = MAGIC=alpha",
            "pytest.ini",
            id="ini",
        ),
        pytest.param(
            '[tool.pytest_env]\nMAGIC = "alpha"',
            "pyproject.toml",
            id="pyproject toml",
        ),
        pytest.param(
            '[pytest_env]\nMAGIC = "alpha"',
            "pytest.toml",
            id="pytest toml",
        ),
    ],
)
def test_conftest_import_uses_env(
    pytester: pytest.Pytester,
    config_content: str,
    config_file: str,
    mocker: MockerFixture,
) -> None:
    (pytester.path / config_file).write_text(config_content, encoding="utf-8")
    (pytester.path / "app_config.py").write_text(
        dedent("""\
            import os

            VALUE = os.environ['MAGIC']
        """),
        encoding="utf-8",
    )
    pytester.makeconftest("from app_config import VALUE")
    pytester.makepyfile(
        test_it=dedent("""\
            from conftest import VALUE

            def test_it() -> None:
                assert VALUE == 'alpha'
        """),
    )

    new_env = {"PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1", "PYTEST_PLUGINS": "pytest_env.plugin"}
    mocker.patch.dict(os.environ, new_env, clear=True)
    pytester.runpytest().assert_outcomes(passed=1)


@pytest.mark.parametrize(
    "toml_name",
    [
        pytest.param("pytest.toml", id="pytest-toml"),
        pytest.param(".pytest.toml", id="hidden-pytest-toml"),
        pytest.param("pyproject.toml", id="pyproject-toml"),
    ],
)
def test_env_via_pyproject_toml_bad(pytester: pytest.Pytester, toml_name: str) -> None:
    toml_file = pytester.path / toml_name
    toml_file.write_text("bad toml", encoding="utf-8")

    result = pytester.runpytest()
    assert (result.ret, result.errlines) == (
        4,
        [f"ERROR: {toml_file}: Expected '=' after a key in a key/value pair (at line 1, column 5)", ""],
    )


@pytest.mark.parametrize(
    ("config_file", "config_content"),
    [
        pytest.param("pytest.ini", "[pytest]\nenv = MAGIC={PLANET:-{SECRET}}", id="ini"),
        pytest.param("pytest.ini", "[pytest]\nenv = MAGIC={MISSING}", id="missing-variable"),
        pytest.param("pytest.ini", "[pytest]\nenv = MAGIC={0}", id="positional-field"),
        pytest.param("pytest.ini", "[pytest]\nenv = MAGIC={PLANET[name]}", id="invalid-index-type"),
        pytest.param("pytest.ini", "[pytest]\nenv = MAGIC={PLANET.missing}", id="missing-attribute"),
        pytest.param(
            "pyproject.toml",
            '[tool.pytest_env]\nMAGIC = { value = "{PLANET:-{SECRET}}", transform = true }',
            id="native toml",
        ),
    ],
)
def test_invalid_template_is_usage_error_without_value(
    pytester: pytest.Pytester, config_file: str, config_content: str, mocker: MockerFixture
) -> None:
    (pytester.path / config_file).write_text(config_content, encoding="utf-8")
    pytester.makepyfile(test_it="def test_it() -> None:\n    pass")

    new_env = {
        "PLANET": "world",
        "SECRET": "hunter2",
        "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1",
        "PYTEST_PLUGINS": "pytest_env.plugin",
    }
    mocker.patch.dict(os.environ, new_env, clear=True)
    result = pytester.runpytest()

    assert (result.ret, result.errlines) == (
        pytest.ExitCode.USAGE_ERROR,
        ["ERROR: pytest-env: invalid {VAR} template in the value of 'MAGIC'", ""],
    )
    assert "hunter2" not in result.stdout.str() + result.stderr.str()


@pytest.mark.parametrize(
    ("filename", "section"), [("pyproject.toml", "tool.pytest_env"), ("pytest.toml", "pytest_env")]
)
def test_native_env_files_requires_strings(pytester: pytest.Pytester, filename: str, section: str) -> None:
    config = pytester.path / filename
    config.write_text(f'[{section}]\nenv_files = ["first.env", 42]', encoding="utf-8")

    result = pytester.runpytest()

    assert (result.ret, result.errlines) == (
        pytest.ExitCode.USAGE_ERROR,
        [f"ERROR: {config}: env_files must be a list of strings", ""],
    )


@pytest.mark.parametrize("value", [pytest.param('"true"', id="string"), pytest.param("1", id="integer")])
@pytest.mark.parametrize("option", ["env_files_skip_if_set", "merge_nested"])
def test_native_option_requires_boolean(pytester: pytest.Pytester, option: str, value: str) -> None:
    config = pytester.path / "pyproject.toml"
    config.write_text(f"[tool.pytest_env]\n{option} = {value}", encoding="utf-8")

    result = pytester.runpytest()

    assert (result.ret, result.errlines) == (
        pytest.ExitCode.USAGE_ERROR,
        [f"ERROR: {config}: {option} must be true or false", ""],
    )


@pytest.mark.parametrize(
    ("entry", "message"),
    [
        pytest.param(
            'MAGIC = { value = "secret-value", unset = "false" }',
            "entry 'MAGIC': unset must be true or false",
            id="unset-string",
        ),
        pytest.param(
            'MAGIC = { value = "x", skip_if_set = 1 }',
            "entry 'MAGIC': skip_if_set must be true or false",
            id="skip-if-set-integer",
        ),
        pytest.param('MAGIC = { val = "x" }', "entry 'MAGIC' has unknown key 'val'", id="unknown-key"),
        pytest.param('MAGIC.HOST = "x"', "entry 'MAGIC' has unknown key 'HOST'", id="nested-table"),
        pytest.param(
            "MAGIC = { transform = true }",
            "entry 'MAGIC' needs a value or unset = true",
            id="flag-without-value",
        ),
    ],
)
def test_env_via_toml_bad_entry(pytester: pytest.Pytester, entry: str, message: str) -> None:
    (pytester.path / "pyproject.toml").write_text(f"[tool.pytest_env]\n{entry}\n", encoding="utf-8")

    result = pytester.runpytest()
    assert (result.ret, result.errlines) == (pytest.ExitCode.USAGE_ERROR, [f"ERROR: pytest-env: {message}", ""])


@pytest.mark.parametrize(
    ("files", "cli_arg", "expected_env"),
    [
        pytest.param(
            {
                "cli.env": "MAGIC=from_cli",
                ".env": "MAGIC=from_env",
                "pyproject.toml": '[tool.pytest_env]\nenv_files = [".env"]',
            },
            "cli.env",
            {"MAGIC": "from_cli"},
            id="override mode",
        ),
        pytest.param(
            {
                "cli.env": "MAGIC=from_cli",
                ".env": "MAGIC=from_env\nEXTRA=config",
                "pyproject.toml": '[tool.pytest_env]\nenv_files = [".env"]',
            },
            "+cli.env",
            {"MAGIC": "from_cli", "EXTRA": "config"},
            id="extend mode",
        ),
        pytest.param(
            {"cli.env": "MAGIC=from_cli"},
            "cli.env",
            {"MAGIC": "from_cli"},
            id="no config files override",
        ),
        pytest.param(
            {"cli.env": "MAGIC=from_cli"},
            "+cli.env",
            {"MAGIC": "from_cli"},
            id="no config files extend",
        ),
        pytest.param(
            {
                "cli.env": "EXTRA=from_cli",
                ".env": "MAGIC=from_env",
                "pyproject.toml": '[tool.pytest_env]\nenv_files = [".env", "missing.env"]',
            },
            "+cli.env",
            {"MAGIC": "from_env", "EXTRA": "from_cli"},
            id="extend with missing config file",
        ),
    ],
)
def test_envfile_cli(
    pytester: pytest.Pytester,
    env_test_template: str,
    files: dict[str, str],
    cli_arg: str,
    expected_env: dict[str, str],
    mocker: MockerFixture,
) -> None:
    (pytester.path / "test_cli.py").write_text(env_test_template, encoding="utf-8")
    for name, content in files.items():
        (pytester.path / name).write_text(content, encoding="utf-8")

    new_env = {
        "_TEST_ENV": repr(expected_env),
        "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1",
        "PYTEST_PLUGINS": "pytest_env.plugin",
    }

    mocker.patch.dict(os.environ, new_env, clear=True)
    pytester.runpytest("--envfile", cli_arg).assert_outcomes(passed=1)


def test_skipped_dotenv_line_warns(pytester: pytest.Pytester) -> None:
    env_file = pytester.path / ".env"
    env_file.write_text("MODE=local\n\n  \nbad line here\n# comment\n", encoding="utf-8")
    pytester.makepyfile(test_mode="import os\ndef test_mode():\n    assert os.environ['MODE'] == 'local'")

    result = pytester.runpytest("--envfile=.env")

    result.assert_outcomes(passed=1, warnings=1)
    result.stdout.fnmatch_lines([f"*PytestConfigWarning: {env_file}:4: skipped malformed dotenv statement"])


def test_invalid_utf8_envfile_is_usage_error(pytester: pytest.Pytester) -> None:
    env_file = pytester.path / ".env"
    env_file.write_bytes(b"KEY=\xff\n")

    result = pytester.runpytest("--envfile=.env")

    assert result.ret == pytest.ExitCode.USAGE_ERROR
    result.stderr.fnmatch_lines([f"ERROR: {env_file}: could not decode as UTF-8: *"])


def test_envfile_cli_skip_if_set(pytester: pytest.Pytester, env_test_template: str, mocker: MockerFixture) -> None:
    (pytester.path / "test_cli_skip.py").write_text(env_test_template, encoding="utf-8")
    (pytester.path / "cli.env").write_text("MAGIC=from_cli", encoding="utf-8")
    (pytester.path / "pyproject.toml").write_text(
        dedent("""\
            [tool.pytest_env]
            env_files_skip_if_set = true
        """),
        encoding="utf-8",
    )

    expected_env = {"MAGIC": "original"}
    new_env = {
        "MAGIC": "original",
        "_TEST_ENV": repr(expected_env),
        "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1",
        "PYTEST_PLUGINS": "pytest_env.plugin",
    }

    mocker.patch.dict(os.environ, new_env, clear=True)
    pytester.runpytest("--envfile", "cli.env").assert_outcomes(passed=1)


@pytest.mark.parametrize(
    ("override", "expected_env"),
    [
        pytest.param(
            "env_files_skip_if_set=true",
            {"MAGIC": "original", "SORCERY": "from_toml"},
            id="env_files_skip_if_set",
        ),
        pytest.param(
            "env_files=other.env",
            {"MAGIC": "from_other", "SORCERY": "from_toml"},
            id="env_files",
        ),
    ],
)
@pytest.mark.parametrize(
    ("args", "pytest_table", "pytest_addopts"),
    [
        pytest.param(("-o", "{override}"), "", "", id="cli"),
        pytest.param(("--override-ini={override}",), "", "", id="cli-long"),
        pytest.param((), '[{prefix}pytest]\naddopts = ["-o", "{override}"]\n', "", id="addopts"),
        pytest.param((), "", "-o {override}", id="PYTEST_ADDOPTS"),
    ],
)
@pytest.mark.parametrize(
    ("config_file", "prefix"),
    [pytest.param("pyproject.toml", "tool.", id="pyproject"), pytest.param("pytest.toml", "", id="pytest-toml")],
)
def test_override_ini_beats_native_table(
    pytester: pytest.Pytester,
    env_test_template: str,
    mocker: MockerFixture,
    override: str,
    expected_env: dict[str, str],
    args: tuple[str, ...],
    pytest_table: str,
    pytest_addopts: str,
    config_file: str,
    prefix: str,
) -> None:
    (pytester.path / "test_override.py").write_text(env_test_template, encoding="utf-8")
    (pytester.path / ".env").write_text("MAGIC=from_env", encoding="utf-8")
    (pytester.path / "other.env").write_text("MAGIC=from_other", encoding="utf-8")
    (pytester.path / config_file).write_text(
        dedent(f"""\
            [{prefix}pytest_env]
            env_files = [".env"]
            env_files_skip_if_set = false
            SORCERY = "from_toml"

        """)
        + pytest_table.format(prefix=prefix, override=override),
        encoding="utf-8",
    )
    mocker.patch.dict(
        os.environ,
        {
            "MAGIC": "original",
            "_TEST_ENV": repr(expected_env),
            "PYTEST_ADDOPTS": pytest_addopts.format(override=override),
            "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1",
            "PYTEST_PLUGINS": "pytest_env.plugin",
        },
        clear=True,
    )

    pytester.runpytest(*(arg.format(override=override) for arg in args)).assert_outcomes(passed=1)


@pytest.mark.parametrize(
    "cli_arg",
    [
        pytest.param("nonexistent.env", id="missing file override"),
        pytest.param("+nonexistent.env", id="missing file extend"),
        pytest.param("", id="empty value"),
    ],
)
def test_envfile_cli_missing_file(pytester: pytest.Pytester, cli_arg: str, mocker: MockerFixture) -> None:
    pytester.makepyfile(test_it="def test_it() -> None:\n    pass")

    new_env = {
        "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1",
        "PYTEST_PLUGINS": "pytest_env.plugin",
    }

    mocker.patch.dict(os.environ, new_env, clear=True)
    result = pytester.runpytest("--envfile", cli_arg)

    assert (result.ret, result.errlines) == (
        pytest.ExitCode.USAGE_ERROR,
        [f"ERROR: Environment file not found: {cli_arg.removeprefix('+')}", ""],
    )


@pytest.mark.parametrize("args", [pytest.param((), id="configured"), pytest.param(("--envfile=data.env",), id="cli")])
def test_envfile_rejects_directory(pytester: pytest.Pytester, args: tuple[str, ...]) -> None:
    path = pytester.path / "data.env"
    path.mkdir()
    pytester.makeini("[pytest]\nenv_files = data.env")

    result = pytester.runpytest(*args)

    assert (result.ret, result.errlines) == (
        pytest.ExitCode.USAGE_ERROR,
        [f"ERROR: Environment file is not a regular file: {path}", ""],
    )


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="POSIX FIFO")
def test_envfile_rejects_fifo(pytester: pytest.Pytester) -> None:  # pragma: win32 no cover
    path = pytester.path / "stream.env"
    os.mkfifo(path)

    result = pytester.runpytest("--envfile=stream.env")

    assert (result.ret, result.errlines) == (
        pytest.ExitCode.USAGE_ERROR,
        [f"ERROR: Environment file is not a regular file: {path}", ""],
    )


def test_envfile_cli_separate_arg_resolves_from_invocation_dir(
    pytester: pytest.Pytester, monkeypatch: pytest.MonkeyPatch, mocker: MockerFixture
) -> None:
    (pytester.path / "ci.env").write_text("WHICH=too-high", encoding="utf-8")
    work: Final[Path] = pytester.path / "work"
    project: Final[Path] = work / "project"
    project.mkdir(parents=True)
    (work / "ci.env").write_text("WHICH=named", encoding="utf-8")
    (project / "pytest.ini").write_text("[pytest]\n", encoding="utf-8")
    (project / "test_which.py").write_text(
        'import os\ndef test_which() -> None:\n    assert os.environ["WHICH"] == "named"\n', encoding="utf-8"
    )

    mocker.patch.dict(
        os.environ,
        {"PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1", "PYTEST_PLUGINS": "pytest_env.plugin"},
        clear=True,
    )
    monkeypatch.chdir(project)
    pytester.runpytest("--envfile", "../ci.env").assert_outcomes(passed=1)


def test_envfile_cli_falls_back_to_rootdir(
    pytester: pytest.Pytester, monkeypatch: pytest.MonkeyPatch, mocker: MockerFixture
) -> None:
    (pytester.path / "pytest.ini").write_text("[pytest]\n", encoding="utf-8")
    (pytester.path / "root.env").write_text("WHICH=root", encoding="utf-8")
    sub: Final[Path] = pytester.mkdir("sub")
    (sub / "test_which.py").write_text(
        'import os\ndef test_which() -> None:\n    assert os.environ["WHICH"] == "root"\n', encoding="utf-8"
    )

    mocker.patch.dict(
        os.environ,
        {"PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1", "PYTEST_PLUGINS": "pytest_env.plugin"},
        clear=True,
    )
    monkeypatch.chdir(sub)
    pytester.runpytest("--envfile=root.env").assert_outcomes(passed=1)


@pytest.mark.parametrize(
    "config_name",
    [
        pytest.param("pytest.toml", id="pytest-toml"),
        pytest.param(".pytest.toml", id="hidden-pytest-toml"),
    ],
)
@pytest.mark.parametrize(
    "fallback_dir",
    [
        pytest.param("child", id="sibling"),
        pytest.param(".", id="parent"),
    ],
)
def test_pyproject_env_with_native_pytest_config(
    pytester: pytest.Pytester, child: Path, config_name: str, fallback_dir: str
) -> None:
    (child / config_name).write_text('[pytest]\naddopts = ["-q"]\n', encoding="utf-8")
    (pytester.path / fallback_dir / "pyproject.toml").write_text(
        '[tool.pytest_env]\nNATIVE_CONFIG_ENV = "configured"\n', encoding="utf-8"
    )
    (child / "test_configured_env.py").write_text(
        'import os\ndef test_env() -> None:\n    assert os.environ["NATIVE_CONFIG_ENV"] == "configured"\n',
        encoding="utf-8",
    )
    result: Final[pytest.RunResult] = pytester.runpytest(str(child))
    result.assert_outcomes(passed=1)
    assert result.ret == pytest.ExitCode.OK


@pytest.mark.parametrize(
    ("setting", "args", "expected"),
    [
        pytest.param("", (), "parent", id="default"),
        pytest.param("pytest_env_limit_to_rootdir = false\n", (), "parent", id="disabled"),
        pytest.param("pytest_env_limit_to_rootdir = true\n", (), "ini", id="enabled"),
        pytest.param("pytest_env_limit_to_rootdir = true\n", ("--rootdir=.",), "parent", id="walk-to-root"),
        pytest.param("", ("-o", "pytest_env_limit_to_rootdir=true"), "ini", id="override"),
    ],
)
def test_rootdir_limit_controls_parent_lookup(
    pytester: pytest.Pytester,
    child: Path,
    env_test_template: str,
    monkeypatch: pytest.MonkeyPatch,
    setting: str,
    args: tuple[str, ...],
    expected: str,
) -> None:
    (pytester.path / "pyproject.toml").write_text('[tool.pytest_env]\nDISCOVERY_SOURCE = "parent"\n', encoding="utf-8")
    (child / "pytest.ini").write_text(f"[pytest]\n{setting}env = DISCOVERY_SOURCE=ini\n", encoding="utf-8")
    (child / "test_configured_env.py").write_text(env_test_template, encoding="utf-8")
    monkeypatch.setenv("_TEST_ENV", repr({"DISCOVERY_SOURCE": expected}))

    pytester.runpytest(*args, "-c", "child/pytest.ini", "child").assert_outcomes(passed=1)


@pytest.mark.parametrize(
    ("config_file", "root_toml", "expected"),
    [
        pytest.param(
            "child/ci/settings.toml", '[tool.pytest_env]\nDISCOVERY_SOURCE = "root"\n', "selected", id="selected-inside"
        ),
        pytest.param("settings.toml", '[tool.pytest_env]\nDISCOVERY_SOURCE = "root"\n', "root", id="selected-outside"),
        pytest.param("settings.toml", "", "ini", id="selected-outside-ini-fallback"),
    ],
)
def test_rootdir_limit_with_selected_toml(
    pytester: pytest.Pytester,
    child: Path,
    env_test_template: str,
    monkeypatch: pytest.MonkeyPatch,
    config_file: str,
    root_toml: str,
    expected: str,
) -> None:
    config_path = pytester.path / config_file
    config_path.parent.mkdir(exist_ok=True)
    config_path.write_text(
        '[pytest]\npytest_env_limit_to_rootdir = true\nenv = ["DISCOVERY_SOURCE=ini"]\n'
        '[pytest_env]\nDISCOVERY_SOURCE = "selected"\n',
        encoding="utf-8",
    )
    (child / "pyproject.toml").write_text(root_toml, encoding="utf-8")
    (child / "test_configured_env.py").write_text(env_test_template, encoding="utf-8")
    monkeypatch.setenv("_TEST_ENV", repr({"DISCOVERY_SOURCE": expected}))

    pytester.runpytest("--rootdir=child", "-c", config_file, "child").assert_outcomes(passed=1)


@pytest.mark.parametrize(
    ("config_name", "section", "fallback_name", "fallback_section"),
    [
        pytest.param("pytest.toml", "pytest_env", "pyproject.toml", "tool.pytest_env", id="pytest-toml"),
        pytest.param(".pytest.toml", "pytest_env", "pyproject.toml", "tool.pytest_env", id="hidden-pytest-toml"),
        pytest.param("pyproject.toml", "tool.pytest_env", "pytest.toml", "pytest_env", id="pyproject-toml"),
    ],
)
@pytest.mark.parametrize(
    "empty_section",
    [pytest.param("", id="empty-table"), pytest.param("env_files = []\n", id="empty-env-files")],
)
@pytest.mark.parametrize(
    "fallback_dir",
    [
        pytest.param("child", id="sibling"),
        pytest.param(".", id="parent"),
    ],
)
def test_empty_env_section_stops_discovery(
    pytester: pytest.Pytester,
    child: Path,
    config_name: str,
    section: str,
    fallback_name: str,
    fallback_section: str,
    empty_section: str,
    fallback_dir: str,
) -> None:
    (child / config_name).write_text(f"[{section}]\n{empty_section}", encoding="utf-8")
    (pytester.path / fallback_dir / fallback_name).write_text(
        f'[{fallback_section}]\nPYTEST_ENV_INHERITED = "parent-value"\n', encoding="utf-8"
    )
    (child / "test_configured_env.py").write_text(
        'import os\ndef test_env() -> None:\n    assert "PYTEST_ENV_INHERITED" not in os.environ\n', encoding="utf-8"
    )
    result: Final[pytest.RunResult] = pytester.runpytest("-c", str(child / config_name), str(child))
    result.assert_outcomes(passed=1)
    assert result.ret == pytest.ExitCode.OK


def test_invalid_parent_toml_names_file(pytester: pytest.Pytester, child: Path) -> None:
    (child / "pytest.ini").write_text("[pytest]\n", encoding="utf-8")
    parent_file = pytester.path / "pyproject.toml"
    parent_file.write_text("bad toml", encoding="utf-8")
    result: Final[pytest.RunResult] = pytester.runpytest("-c", str(child / "pytest.ini"), str(child))
    assert (result.ret, result.errlines) == (
        pytest.ExitCode.USAGE_ERROR,
        [f"ERROR: {parent_file}: Expected '=' after a key in a key/value pair (at line 1, column 5)", ""],
    )


@pytest.mark.parametrize(
    ("parent_name", "parent_text"),
    [
        pytest.param("pyproject.toml", 'tool = "notes: try pytest_env later"\n', id="tool-string"),
        pytest.param("pyproject.toml", "tool = 1\n", id="tool-int"),
        pytest.param("pytest.toml", "pytest_env = 1\n", id="pytest-env-int"),
    ],
)
def test_non_table_section_skipped_during_discovery(
    pytester: pytest.Pytester, child: Path, parent_name: str, parent_text: str
) -> None:
    (child / "pytest.ini").write_text("[pytest]\n", encoding="utf-8")
    (pytester.path / parent_name).write_text(parent_text, encoding="utf-8")
    (child / "test_configured_env.py").write_text("def test_env() -> None:\n    pass\n", encoding="utf-8")
    result: Final[pytest.RunResult] = pytester.runpytest("-c", str(child / "pytest.ini"), str(child))
    result.assert_outcomes(passed=1)
    assert result.ret == pytest.ExitCode.OK


@pytest.mark.parametrize(
    "name",
    [
        pytest.param("pytest.toml", id="pytest-toml"),
        pytest.param(".pytest.toml", id="hidden-pytest-toml"),
        pytest.param("pyproject.toml", id="pyproject-toml"),
    ],
)
def test_directory_named_like_toml_config_skipped_in_parent(pytester: pytest.Pytester, child: Path, name: str) -> None:
    (pytester.path / name).mkdir()
    (child / "pytest.ini").write_text("[pytest]\n", encoding="utf-8")
    (child / "test_configured_env.py").write_text("def test_env() -> None:\n    pass\n", encoding="utf-8")
    result: Final[pytest.RunResult] = pytester.runpytest("-c", str(child / "pytest.ini"), str(child))
    result.assert_outcomes(passed=1)
    assert result.ret == pytest.ExitCode.OK


@pytest.mark.parametrize(
    "ci_toml",
    [
        pytest.param('[pytest_env]\nMAGIC = "ci"\n', id="entries"),
        pytest.param('[pytest_env]\nenv_files = [".env"]\n', id="env-files"),
    ],
)
def test_custom_named_toml_selected_with_c(pytester: pytest.Pytester, mocker: MockerFixture, ci_toml: str) -> None:
    mocker.patch.dict(
        os.environ,
        {"PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1", "PYTEST_PLUGINS": "pytest_env.plugin"},
        clear=True,
    )
    (pytester.path / "pyproject.toml").write_text('[tool.pytest_env]\nMAGIC = "dev"\n', encoding="utf-8")
    (pytester.path / "ci.toml").write_text(ci_toml, encoding="utf-8")
    (pytester.path / ".env").write_text("MAGIC=ci\n", encoding="utf-8")
    (pytester.path / "test_magic.py").write_text(
        'import os\ndef test_env() -> None:\n    assert os.environ["MAGIC"] == "ci"\n', encoding="utf-8"
    )
    result: Final[pytest.RunResult] = pytester.runpytest("-c", "ci.toml")
    result.assert_outcomes(passed=1)
    assert result.ret == pytest.ExitCode.OK


@pytest.fixture
def child(pytester: pytest.Pytester, mocker: MockerFixture) -> Path:
    mocker.patch.dict(
        os.environ,
        {"PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1", "PYTEST_PLUGINS": "pytest_env.plugin"},
        clear=True,
    )
    child: Final[Path] = pytester.path / "child"
    child.mkdir()
    return child


@pytest.mark.parametrize(
    ("files", "expected_ini"),
    [
        pytest.param(
            {"pytest.toml": '[pytest_env]\n\n[pytest]\nenv_files = ["fallback.env"]\n'},
            "from_ini",
            id="pytest-toml-omitted",
        ),
        pytest.param(
            {"pytest.toml": '[pytest_env]\nenv_files = []\n\n[pytest]\nenv_files = ["fallback.env"]\n'},
            None,
            id="pytest-toml-empty",
        ),
        pytest.param(
            {".pytest.toml": '[pytest_env]\n\n[pytest]\nenv_files = ["fallback.env"]\n'},
            "from_ini",
            id="hidden-pytest-toml-omitted",
        ),
        pytest.param(
            {".pytest.toml": '[pytest_env]\nenv_files = []\n\n[pytest]\nenv_files = ["fallback.env"]\n'},
            None,
            id="hidden-pytest-toml-empty",
        ),
        pytest.param(
            {"pyproject.toml": "[tool.pytest_env]\n", "tox.ini": "[pytest]\nenv_files = fallback.env\n"},
            "from_ini",
            id="pyproject-toml-omitted",
        ),
        pytest.param(
            {
                "pyproject.toml": "[tool.pytest_env]\nenv_files = []\n",
                "tox.ini": "[pytest]\nenv_files = fallback.env\n",
            },
            None,
            id="pyproject-toml-empty",
        ),
    ],
)
@pytest.mark.parametrize(
    ("cli_args", "expected_cli", "python_env", "expected_python"),
    [
        pytest.param((), None, {}, (False, None), id="config-only-unset"),
        pytest.param(
            (),
            None,
            {"PYTHONPATH": "pythonpath_marker", "PYTHONDONTWRITEBYTECODE": "1"},
            (True, "1"),
            id="config-only-set",
        ),
        pytest.param(("--envfile", "+cli.env"), "from_cli", {}, (False, None), id="cli-extend-unset"),
        pytest.param(
            ("--envfile", "+cli.env"),
            "from_cli",
            {"PYTHONPATH": "pythonpath_marker", "PYTHONDONTWRITEBYTECODE": "1"},
            (True, "1"),
            id="cli-extend-set",
        ),
    ],
)
def test_native_env_files_override_ini(
    pytester: pytest.Pytester,
    mocker: MockerFixture,
    files: dict[str, str],
    expected_ini: str | None,
    cli_args: tuple[str, ...],
    expected_cli: str | None,
    python_env: dict[str, str],
    expected_python: tuple[bool, str | None],
) -> None:
    (pytester.path / "fallback.env").write_text("INHERITED=from_ini\n", encoding="utf-8")
    (pytester.path / "cli.env").write_text("FROM_CLI=from_cli\n", encoding="utf-8")
    for name, content in files.items():
        (pytester.path / name).write_text(content, encoding="utf-8")
    expected_env: Final[tuple[str | None, str | None, bool, str | None]] = (
        expected_ini,
        expected_cli,
        *expected_python,
    )
    pytester.makepyfile(
        test_env=dedent(f"""\
            import os

            def test_env() -> None:
                assert (
                    os.environ.get("INHERITED"),
                    os.environ.get("FROM_CLI"),
                    "pythonpath_marker" in os.environ.get("PYTHONPATH", "").split(os.pathsep),
                    os.environ.get("PYTHONDONTWRITEBYTECODE"),
                ) == {expected_env!r}
        """),
    )
    system_env: Final[dict[str, str]] = {key: os.environ[key] for key in ("SYSTEMROOT", "WINDIR") if key in os.environ}
    mocker.patch.dict(
        os.environ,
        {
            **system_env,
            **python_env,
            # Packagers may expose the plugin only through the caller's PYTHONPATH.
            "PYTHONPATH": os.pathsep.join(filter(None, (os.environ.get("PYTHONPATH"), python_env.get("PYTHONPATH")))),
            "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1",
            "PYTEST_PLUGINS": "pytest_env.plugin",
        },
        clear=True,
    )
    pytester.runpytest_subprocess(*cli_args).assert_outcomes(passed=1)


@pytest.mark.parametrize(
    ("file_key", "expected", "action"),
    [
        pytest.param("PYTEST_ENV_CASE", "original", "SKIP", id="same-case"),
        pytest.param(
            "pytest_env_case",
            "original" if os.name == "nt" else "from_file",
            "SKIP" if os.name == "nt" else "SET",
            id="different-case",
        ),
    ],
)
def test_env_files_skip_if_set_respects_platform_case(
    pytester: pytest.Pytester, file_key: str, expected: str, action: str, mocker: MockerFixture
) -> None:
    (pytester.path / ".env").write_text(f"{file_key}=from_file\n", encoding="utf-8")
    (pytester.path / "pytest.ini").write_text(
        "[pytest]\nenv_files = .env\nenv_files_skip_if_set = true\n", encoding="utf-8"
    )
    pytester.makepyfile(
        test_case=(
            f'import os\ndef test_case() -> None:\n    assert os.environ["{file_key}"] == {expected!r}\n'
            '    assert os.environ["PYTEST_ENV_CASE"] == "original"\n'
        )
    )
    mocker.patch.dict(
        os.environ,
        {
            "PYTEST_ENV_CASE": "original",
            "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1",
            "PYTEST_PLUGINS": "pytest_env.plugin",
        },
        clear=True,
    )
    result: Final[pytest.RunResult] = pytester.runpytest("--pytest-env-verbose")

    result.assert_outcomes(passed=1)
    result.stdout.fnmatch_lines([f"*{action}*{file_key}={expected}*(from*.env*"])


@pytest.mark.parametrize(
    ("config_name", "config"),
    [
        pytest.param("pytest.ini", "[pytest]\nenv_files = .env\nenv_files_skip_if_set = true\n", id="ini"),
        pytest.param(
            "pyproject.toml",
            '[tool.pytest_env]\nenv_files = [".env"]\nenv_files_skip_if_set = true\n',
            id="toml",
        ),
    ],
)
@pytest.mark.parametrize(
    ("env", "env_file_content", "expected"),
    [
        pytest.param(
            {"DB_HOST": "ci-db.internal"},
            "DB_HOST=localhost\nDATABASE_URL=postgres://${DB_HOST}/app\n",
            {"DB_HOST": "ci-db.internal", "DATABASE_URL": "postgres://ci-db.internal/app"},
            id="reference to kept value",
        ),
        pytest.param(
            {},
            "DB_HOST=localhost\nDATABASE_URL=postgres://${DB_HOST}/app\n",
            {"DB_HOST": "localhost", "DATABASE_URL": "postgres://localhost/app"},
            id="reference to value set by file",
        ),
        pytest.param(
            {"DB_HOST": "shell"},
            "DB_HOST=localhost\nDATABASE_URL=postgres://${db_host:-fallback}/app\n",
            {"DATABASE_URL": "postgres://shell/app" if os.name == "nt" else "postgres://fallback/app"},
            id="mixed-case reference to kept value",
        ),
        pytest.param(
            {},
            "DB_HOST=localhost\nDATABASE_URL=postgres://${db_host:-fallback}/app\n",
            {"DATABASE_URL": "postgres://localhost/app" if os.name == "nt" else "postgres://fallback/app"},
            id="mixed-case reference to value set by file",
        ),
        pytest.param(
            {"DB_HOST": "shell"},
            "DB_HOST\nDATABASE_URL=postgres://${db_host:-fallback}/app\n",
            {"DATABASE_URL": "postgres://shell/app" if os.name == "nt" else "postgres://fallback/app"},
            id="mixed-case reference to kept bare name",
        ),
        pytest.param(
            {},
            "DB_HOST=first\ndb_host=second\nDB_HOST=third\nDATABASE_URL=postgres://${DB_HOST}/app\n",
            {"DB_HOST": "third", "DATABASE_URL": "postgres://third/app"},
            id="mixed-case repeated definition",
        ),
        pytest.param(
            {},
            "DATABASE_URL=postgres://${MISSING:-fallback}/app\n",
            {"DATABASE_URL": "postgres://fallback/app"},
            id="reference with default",
        ),
    ],
)
def test_env_files_skip_if_set_expands_kept_value(
    pytester: pytest.Pytester,
    mocker: MockerFixture,
    config_name: str,
    config: str,
    env: dict[str, str],
    env_file_content: str,
    expected: dict[str, str],
) -> None:
    (pytester.path / config_name).write_text(config, encoding="utf-8")
    (pytester.path / ".env").write_text(env_file_content, encoding="utf-8")
    pytester.makepyfile(
        test_kept=dedent(f"""\
            import os

            def test_kept() -> None:
                assert {{key: os.environ.get(key) for key in {tuple(expected)!r}}} == {expected!r}
        """),
    )
    mocker.patch.dict(
        os.environ,
        {**env, "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1", "PYTEST_PLUGINS": "pytest_env.plugin"},
        clear=True,
    )
    pytester.runpytest().assert_outcomes(passed=1)


@pytest.mark.parametrize("skip_if_set", [True, False])
@pytest.mark.parametrize(
    ("content", "expected"),
    [
        pytest.param(
            "BASE=first\nDERIVED=${BASE}\nBASE=last\n",
            {"BASE": "last", "DERIVED": "first"},
            id="duplicate-definition",
        ),
        pytest.param(
            "BASE=first\nBASE=${BASE}/second\nDERIVED=${BASE}\n",
            {"BASE": "first/second", "DERIVED": "first/second"},
            id="self-reference",
        ),
        pytest.param(
            "BASE\nDERIVED=${BASE:-fallback}\n",
            {"BASE": None, "DERIVED": ""},
            id="bare-name",
        ),
        pytest.param(
            "BASE=first\nDERIVED=${BASE}\nBASE\n",
            {"BASE": None, "DERIVED": "first"},
            id="bare-name-after-assignment",
        ),
    ],
)
def test_env_file_interpolation_preserves_binding_order(
    pytester: pytest.Pytester,
    env_test_template: str,
    mocker: MockerFixture,
    skip_if_set: bool,
    content: str,
    expected: dict[str, str | None],
) -> None:
    (pytester.path / ".env").write_text(content, encoding="utf-8")
    (pytester.path / "pytest.ini").write_text(
        f"[pytest]\nenv_files = .env\nenv_files_skip_if_set = {skip_if_set}\n", encoding="utf-8"
    )
    pytester.makepyfile(test_interpolation=env_test_template)
    mocker.patch.dict(
        os.environ,
        {
            "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1",
            "PYTEST_PLUGINS": "pytest_env.plugin",
            "_TEST_ENV": repr(expected),
        },
        clear=True,
    )

    pytester.runpytest().assert_outcomes(passed=1)


def test_verbose_envfile_without_config(pytester: pytest.Pytester, mocker: MockerFixture) -> None:
    (pytester.path / "cli.env").write_text("MAGIC=from_cli\n", encoding="utf-8")
    pytester.makepyfile(
        test_verbose_cli_env='import os\ndef test_env() -> None:\n    assert os.environ["MAGIC"] == "from_cli"\n'
    )
    mocker.patch.dict(
        os.environ,
        {"PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1", "PYTEST_PLUGINS": "pytest_env.plugin"},
        clear=True,
    )

    result = pytester.runpytest("--pytest-env-verbose", "--envfile", "cli.env")

    result.assert_outcomes(passed=1)
    result.stdout.fnmatch_lines(["*pytest-env:", "*SET*MAGIC=from_cli*(from*cli.env*"])


@pytest.mark.parametrize(
    ("name", "value", "expected"),
    [
        pytest.param("env", "42", "a list of strings", id="entries"),
        pytest.param("env", "[42]", "a list of strings", id="entry-type"),
        pytest.param("env_files", "[42]", "a list of strings", id="files"),
        pytest.param("env_files_skip_if_set", "42", "true or false", id="skip"),
        pytest.param("pytest_env_limit_to_rootdir", "42", "true or false", id="rootdir-limit"),
    ],
)
def test_invalid_option_type(pytester: pytest.Pytester, name: str, value: str, expected: str) -> None:
    (pytester.path / "pytest.toml").write_text(f"[pytest]\n{name} = {value}\n", encoding="utf-8")

    result = pytester.runpytest()

    assert (result.ret, result.errlines) == (
        pytest.ExitCode.USAGE_ERROR,
        [f"ERROR: pytest-env: invalid {name} option, expected {expected}", ""],
    )


@pytest.mark.parametrize(
    ("name", "contents", "args", "source"),
    [
        pytest.param("pyproject.toml", '[tool.pytest_env]\n"BAD=NAME" = "x"', (), "{path}", id="toml-key"),
        pytest.param("pytest.ini", "[pytest]\nenv = BAD=x\0y", (), "{path}", id="ini-value"),
        pytest.param("data.env", "BAD=x\0y", ("--envfile=data.env",), "{path}", id="dotenv-value"),
        pytest.param("pytest.ini", "[pytest]", ("-o", "env=BAD=x\0y"), "-o env", id="override"),
    ],
)
def test_rejected_assignment(
    pytester: pytest.Pytester, name: str, contents: str, args: tuple[str, ...], source: str
) -> None:
    path = pytester.path / name
    path.write_text(contents, encoding="utf-8")

    result = pytester.runpytest(*args)

    assert (result.ret, result.errlines) == (
        pytest.ExitCode.USAGE_ERROR,
        [f"ERROR: pytest-env: cannot set environment variable 'BAD' from {source.format(path=path)}", ""],
    )


@pytest.mark.parametrize(
    ("args", "workdir", "expected"),
    [
        pytest.param(("packages/storage",), ".", {"APP_ENV": "test", "SOME_ENV_VAR": "A"}, id="storage"),
        pytest.param(("packages/logic",), ".", {"APP_ENV": "test", "SOME_ENV_VAR": "B"}, id="logic"),
        pytest.param(("packages/storage/tests/test_it.py::test_env",), ".", {"SOME_ENV_VAR": "A"}, id="node-id"),
        pytest.param((), "packages/logic", {"SOME_ENV_VAR": "B"}, id="invocation-dir"),
        pytest.param(("packages/admin",), ".", {"APP_ENV": "test", "SOME_ENV_VAR": "root"}, id="no-nested-table"),
    ],
)
def test_merge_nested_reads_tables_down_to_the_tested_path(
    monorepo: Path,
    monkeypatch: pytest.MonkeyPatch,
    pytester: pytest.Pytester,
    args: tuple[str, ...],
    workdir: str,
    expected: dict[str, str],
) -> None:
    monkeypatch.setenv("_TEST_ENV", repr(expected))
    monkeypatch.chdir(monorepo / workdir)

    pytester.runpytest(*args).assert_outcomes(passed=1)


def test_merge_nested_scans_a_directory_once(
    monorepo: Path, monkeypatch: pytest.MonkeyPatch, pytester: pytest.Pytester, mocker: MockerFixture
) -> None:
    tests = monorepo / "packages" / "storage" / "tests"
    first, second = tests / "test_it.py", tests / "test_other.py"
    second.write_text(first.read_text(encoding="utf-8"), encoding="utf-8")
    monkeypatch.setenv("_TEST_ENV", repr({"APP_ENV": "test", "SOME_ENV_VAR": "A"}))
    probes = mocker.spy(Path, "is_file")

    pytester.runpytest_inprocess("-c", "pyproject.toml", first, f"{second}::test_env").assert_outcomes(passed=2)

    assert probes.call_args_list.count(mocker.call(tests / "pytest.toml")) == 1


def test_merge_nested_is_opt_in(monorepo: Path, monkeypatch: pytest.MonkeyPatch, pytester: pytest.Pytester) -> None:
    (monorepo / "pyproject.toml").write_text(
        '[tool.pytest]\nminversion = "9"\n\n[tool.pytest_env]\nSOME_ENV_VAR = "root"\n', encoding="utf-8"
    )
    monkeypatch.setenv("_TEST_ENV", repr({"SOME_ENV_VAR": "root"}))

    pytester.runpytest("packages/storage").assert_outcomes(passed=1)


@pytest.mark.parametrize(
    ("root_files", "nested_skip", "preexisting", "expected"),
    [
        pytest.param("", "", {}, {"FROM_FILE": "storage", "STORAGE_FILE": "loaded"}, id="own-directory"),
        pytest.param(
            'env_files = ["root.env"]\n',
            "",
            {},
            {"FROM_FILE": "storage", "ROOT_FILE": "loaded", "STORAGE_FILE": "loaded"},
            id="after-root-files",
        ),
        pytest.param(
            "",
            "env_files_skip_if_set = true\n",
            {"FROM_FILE": "outer"},
            {"FROM_FILE": "outer", "STORAGE_FILE": "loaded"},
            id="skip",
        ),
    ],
)
def test_merge_nested_env_files(
    monorepo: Path,
    monkeypatch: pytest.MonkeyPatch,
    pytester: pytest.Pytester,
    root_files: str,
    nested_skip: str,
    preexisting: dict[str, str],
    expected: dict[str, str],
) -> None:
    with (monorepo / "pyproject.toml").open("a", encoding="utf-8") as root:
        root.write(root_files)
    (monorepo / "root.env").write_text("FROM_FILE=root\nROOT_FILE=loaded\n", encoding="utf-8")
    storage = monorepo / "packages" / "storage"
    (storage / "pyproject.toml").write_text(
        f'[tool.pytest_env]\nenv_files = ["storage.env"]\n{nested_skip}', encoding="utf-8"
    )
    (storage / "storage.env").write_text("FROM_FILE=storage\nSTORAGE_FILE=loaded\n", encoding="utf-8")
    for key, value in preexisting.items():
        monkeypatch.setenv(key, value)
    monkeypatch.setenv("_TEST_ENV", repr(expected))

    pytester.runpytest("packages/storage").assert_outcomes(passed=1)


def test_merge_nested_keeps_root_env_files_fallback(
    monorepo: Path, monkeypatch: pytest.MonkeyPatch, pytester: pytest.Pytester
) -> None:
    (monorepo / "pyproject.toml").write_text(
        '[tool.pytest]\nenv_files = ["root.env"]\n[tool.pytest_env]\nmerge_nested = true\n', encoding="utf-8"
    )
    (monorepo / "root.env").write_text("ROOT_FILE=loaded\nFROM_FILE=root\n", encoding="utf-8")
    storage = monorepo / "packages" / "storage"
    (storage / "pyproject.toml").write_text('[tool.pytest_env]\nenv_files = ["storage.env"]\n', encoding="utf-8")
    (storage / "storage.env").write_text("FROM_FILE=storage\n", encoding="utf-8")
    monkeypatch.setenv("_TEST_ENV", repr({"ROOT_FILE": "loaded", "FROM_FILE": "storage"}))

    pytester.runpytest("packages/storage").assert_outcomes(passed=1)


@pytest.mark.parametrize(
    ("root_entries", "nested_entries", "expected"),
    [
        pytest.param(
            'DB_URL = "sqlite://"\n',
            'DB_HOST = "pg.local"\nDB_URL = { value = "pg://{DB_HOST}", transform = true }\n',
            {"DB_URL": "pg://pg.local"},
            id="nested-template-reads-nested",
        ),
        pytest.param(
            'DB_NAME = "app"\nDB_URL = { value = "pg://db/{DB_NAME}", transform = true }\n',
            'DB_NAME = "storage"\n',
            {"DB_URL": "pg://db/storage"},
            id="root-template-reads-nested",
        ),
        pytest.param(
            'PORT = { value = "1", skip_if_set = true }\n', 'PORT = "2"\n', {"PORT": "2"}, id="nested-flags-replace"
        ),
        pytest.param(
            'REF = { value = "{DB_NAME}", transform = true }\nDb_Name = "root"\n',
            'DB_NAME = "storage"\n',
            {"DB_NAME": "storage", "REF": "storage"},
            id="key-case",
        ),
    ],
)
def test_merge_nested_replaces_parent_entries(
    monorepo: Path,
    monkeypatch: pytest.MonkeyPatch,
    pytester: pytest.Pytester,
    root_entries: str,
    nested_entries: str,
    expected: dict[str, str],
) -> None:
    monkeypatch.setenv("PORT", "0")
    with (monorepo / "pyproject.toml").open("a", encoding="utf-8") as root:
        root.write(root_entries)
    (monorepo / "packages" / "storage" / "pyproject.toml").write_text(
        f"[tool.pytest_env]\n{nested_entries}", encoding="utf-8"
    )
    monkeypatch.setenv("_TEST_ENV", repr(expected))

    pytester.runpytest("packages/storage").assert_outcomes(passed=1)


@pytest.mark.parametrize(
    ("template", "expected"),
    [
        ("{BUILD_ID:0>{WIDTH}}", "0007"),
        ("{BUILD_ID:0>{WIDTH[0]}}", "0007"),
        ("{{literal}}{BUILD_ID:0>{WIDTH}}", "{literal}0007"),
    ],
)
def test_merge_nested_format_spec_dependencies(
    monorepo: Path, monkeypatch: pytest.MonkeyPatch, pytester: pytest.Pytester, template: str, expected: str
) -> None:
    with (monorepo / "pyproject.toml").open("a", encoding="utf-8") as root:
        root.write(f'PADDED = {{ value = "{template}", transform = true }}\nWIDTH = "4"\n')
    monkeypatch.setenv("BUILD_ID", "7")
    monkeypatch.setenv("_TEST_ENV", repr({"PADDED": expected}))

    pytester.runpytest("packages/storage").assert_outcomes(passed=1)


@pytest.mark.parametrize(
    ("env_files", "shell_env"),
    [
        pytest.param("", {"SHARED_MODE": "integration"}, id="shell"),
        pytest.param('env_files = ["root.env"]\n', {}, id="env-file"),
    ],
)
def test_merge_nested_ignores_dependencies_of_skipped_templates(
    monorepo: Path,
    mocker: MockerFixture,
    pytester: pytest.Pytester,
    env_files: str,
    shell_env: dict[str, str],
) -> None:
    with (monorepo / "pyproject.toml").open("a", encoding="utf-8") as root:
        root.write('SHARED_MODE = { value = "{STORAGE_MODE}", transform = true, skip_if_set = true }\n')
        root.write(env_files)
    (monorepo / "root.env").write_text("SHARED_MODE=integration\n", encoding="utf-8")
    (monorepo / "packages" / "storage" / "pyproject.toml").write_text(
        '[tool.pytest_env]\nSTORAGE_MODE = { value = "{SHARED_MODE}", transform = true }\n', encoding="utf-8"
    )
    expected = {"SHARED_MODE": "integration", "STORAGE_MODE": "integration"}
    mocker.patch.dict(os.environ, shell_env, _TEST_ENV=repr(expected))

    pytester.runpytest("packages/storage").assert_outcomes(passed=1)


@pytest.mark.parametrize(
    ("template", "message"),
    [
        pytest.param("{B}", "{VAR} templates refer to each other in a cycle: A -> B -> A", id="cycle"),
        pytest.param("{", "invalid {VAR} template in the value of 'A'", id="malformed"),
    ],
)
def test_merge_nested_rejects_template(pytester: pytest.Pytester, template: str, message: str) -> None:
    (pytester.path / "pyproject.toml").write_text(
        f'[tool.pytest_env]\nmerge_nested = true\nA = {{ value = "{template}", transform = true }}\n'
        'B = { value = "{A}", transform = true }\n',
        encoding="utf-8",
    )

    result = pytester.runpytest()

    assert (result.ret, result.errlines) == (pytest.ExitCode.USAGE_ERROR, [f"ERROR: pytest-env: {message}", ""])


def test_merge_nested_ignores_tables_outside_the_root(
    monorepo: Path, monkeypatch: pytest.MonkeyPatch, pytester: pytest.Pytester
) -> None:
    (monorepo / "packages" / "storage" / "ci.toml").write_text(
        '[pytest_env]\nmerge_nested = true\nSOME_ENV_VAR = "ci"\n', encoding="utf-8"
    )
    monkeypatch.setenv("_TEST_ENV", repr({"SOME_ENV_VAR": "ci"}))

    pytester.runpytest("-c", "packages/storage/ci.toml", "packages/logic").assert_outcomes(passed=1)


def test_merge_nested_rejects_paths_with_different_tables(monorepo: Path, pytester: pytest.Pytester) -> None:
    result = pytester.runpytest("packages/storage", "packages/logic")

    storage, logic = monorepo / "packages" / "storage", monorepo / "packages" / "logic"
    assert (result.ret, result.errlines) == (
        pytest.ExitCode.USAGE_ERROR,
        [
            (
                f"ERROR: pytest-env: with merge_nested, {storage}, {logic} read different pytest_env tables, "
                "run them separately"
            ),
            "",
        ],
    )


@pytest.fixture
def monorepo(pytester: pytest.Pytester, mocker: MockerFixture, env_test_template: str) -> Path:
    mocker.patch.dict(
        os.environ,
        {"PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1", "PYTEST_PLUGINS": "pytest_env.plugin"},
        clear=True,
    )
    (pytester.path / "pyproject.toml").write_text(
        dedent("""\
            [tool.pytest]
            minversion = "9"

            [tool.pytest_env]
            merge_nested = true
            APP_ENV = "test"
            SOME_ENV_VAR = "root"
        """),
        encoding="utf-8",
    )
    for name, table in (("storage", 'SOME_ENV_VAR = "A"\n'), ("logic", 'SOME_ENV_VAR = "B"\n'), ("admin", None)):
        tests = pytester.path / "packages" / name / "tests"
        tests.mkdir(parents=True)
        (tests / "test_it.py").write_text(env_test_template, encoding="utf-8")
        if table is not None:
            (tests.parent / "pyproject.toml").write_text(f"[tool.pytest_env]\n{table}", encoding="utf-8")
    return pytester.path
