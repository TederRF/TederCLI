# Governance

- **Maintainers** review and merge pull requests, cut releases and enforce the code of conduct.
- **Decisions** are made by lazy consensus in issues and pull requests. If consensus fails,
  the maintainers vote and a simple majority decides.
- **Becoming a maintainer**: sustained, high-quality contributions and an invitation from
  an existing maintainer.
- **Public contract**: CLI JSON output, exit codes, MCP tool schemas and the family plugin
  API follow SemVer. Breaking changes need a major (or, before 1.0, minor) bump, a
  deprecation note in `CHANGELOG.md`, and at least one release of overlap where feasible.
- **Data quality**: knowledge-base entries require a verifiable source (see CONTRIBUTING).
