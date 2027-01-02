With `merge_nested = true`, a subproject's `env_files` no longer drop the `env_files` set in pytest's own configuration
when the root `pytest_env` table leaves the key out.
