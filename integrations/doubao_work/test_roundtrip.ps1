# Minimal capability round-trip for doubao_work
# Run from the project root in PowerShell.
& ".\.venv\Scripts\python.exe" -m auto_research.cli harness test --provider doubao_work --mode manual
# Then give the printed task/prompt to the desktop client, import the result JSON
# in Web -> Agent Center, and check that structured_result.nonce matches.