# Security Policy

## Supported versions
Only the latest minor release receives security fixes while the project is in alpha.

## Reporting a vulnerability
Use GitHub's private "Report a vulnerability" feature on the repository. Do not open a
public issue. Expect an acknowledgement within 7 days.

## Threat model summary
- Config files, images and SVG files are untrusted input. They are size-limited,
  schema-validated, and SVG files containing `DOCTYPE` or `ENTITY` declarations are rejected.
- Run directories are confined to the configured runs root; `..` and absolute names are rejected.
- No command uses `shell=True`. Process cleanup only targets AEDT processes the tool can
  identify, and never a session the user opened (the tool asks or refuses).
- The MCP server speaks stdio only and opens no network port. For remote use, run it over
  SSH (`ssh host antenna mcp`) with key authentication and a restricted account.
- The tool sends no telemetry and makes no network calls.
