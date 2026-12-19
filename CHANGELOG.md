# Changelog

## 0.2.0

- Split parsing, conversion, grouping, routing, generation, validation and storage into modules. Added the `subconverter` CLI and retained the original entry point.
- Moved public policies to YAML. Kept existing private input and output paths. Disabled ad blocking in the default Singapore profile.
- Added source labels and priorities, optional deduplication, rule conflict reporting and INI health check support.
- Added offline caches, batch validation, write locks, backups and rollback. Kept the current profile on source failure.

## 0.1.0

- Introduced subscription merging, route generation, private inputs and local commit checks.
