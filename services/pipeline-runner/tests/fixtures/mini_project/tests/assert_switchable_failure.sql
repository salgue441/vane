-- Returns a row, and so fails, only when the build runs with --vars '{fail_test: true}'.
select 1 as failing where {{ 'true' if var('fail_test') else 'false' }}
