# Security

Nexora controls your mouse and keyboard and sends screenshots to the model provider you configure.

- Report vulnerabilities privately through GitHub's **Report a vulnerability** button (Security tab) rather
  than in a public issue.
- API keys are kept in Windows Credential Manager via `keyring` or read from environment variables. They are
  never written to `config.toml` or logs.
- Prompt injection (instructions hidden in web pages, emails or documents) is a known, unsolved risk for all
  computer-use agents. Keep `approval` on `countdown` or `ask`, and supervise Nexora on untrusted content.
