# Security Policy

## Reporting a vulnerability

Please report security issues privately via GitHub's private vulnerability
reporting:

https://github.com/roboalchemist/stlhunt/security/advisories/new

Do not open a public issue for a vulnerability. Include reproduction steps,
affected version/commit, and any relevant logs with secrets removed.

## API keys and session data

stlhunt stores configuration and session cookies under
`~/.config/stlhunt/` with user-only permissions. Never commit API keys, cookie
headers, session-state files, or `config.json` to the repository. If you
believe a credential was exposed, rotate it with the relevant service.
