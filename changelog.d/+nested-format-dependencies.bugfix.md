With `merge_nested = true`, a template that names a variable inside its format specification, such as
`{BUILD_ID:0>{WIDTH}}`, now applies after that variable, as `{VAR}` references in the field name already did.
