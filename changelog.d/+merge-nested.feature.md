Merge the `pytest_env` tables of subprojects into the root one when the root table sets `merge_nested = true`, for
monorepos where one pytest configuration serves several packages. A nested value wins for the same variable.
