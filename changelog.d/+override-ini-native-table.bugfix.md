pytest's `-o env_files=...` and `-o env_files_skip_if_set=...` now take effect when a native `[pytest_env]` or
`[tool.pytest_env]` table sets the same key, as they already did for INI-style configuration.
