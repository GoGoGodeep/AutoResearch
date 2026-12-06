# Minimal capability round-trip for workbuddy
# Run from the project root in PowerShell.
& ".\.venv\Scripts\python.exe" -m auto_research.cli harness test --provider workbuddy --mode manual
# Then give the printed task/prompt to the desktop client, import the result JSON
# in Web -> Agent Center, and check that structured_result.nonce matches.