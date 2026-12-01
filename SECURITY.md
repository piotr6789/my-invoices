# Security

MyInvoices handles sensitive financial data and runs only on its owner's machine.

- The app binds to `127.0.0.1` by default; it has no login yet (planned), so never expose it to a network.
- Secrets (KSeF token or certificate) live only in the local production folder, never in the repository
  or in GitHub secrets. A privacy guard in pre-commit and CI blocks tax IDs, bank accounts, tokens and
  real invoice files from being committed.
- Nothing is sent to a real KSeF environment unless explicitly enabled.
- The deploy workflow runs only on pushes to `main` on a self-hosted runner and never for pull requests.

Found a vulnerability? Open a private security advisory on the repository or contact the owner directly.
