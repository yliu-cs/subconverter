# Security and privacy

Report vulnerabilities privately through [GitHub security advisories](https://github.com/yliu-cs/subconverter/security/advisories/new). Include the affected version, platform, impact and steps to reproduce with synthetic data.

Never attach a subscription URL, QR code, controller key, access log, traffic snapshot, private hostname, local settings file or generated profile. Remove secrets from screenshots and terminal output.

If credentials have been exposed, rotate them with the provider and stop any affected sharing session. Removing a file from the latest commit cannot revoke a credential or remove copies that others already downloaded.

The local commit hook can compare staged files with your private settings. GitHub Actions has access only to the repository. Always review the staged diff before pushing.
