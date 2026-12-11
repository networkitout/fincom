# FinCom

Local, single-user finance planner: Python standard library server in `fincom/`, plain JavaScript and CSS in `static/`. See README.md for how it works.

- Before changing anything people see, read DESIGN.md and follow it. If a change needs a new pattern, add it to DESIGN.md in the same change.
- Run `python3 -m unittest discover -s tests` after every change. `tests/test_design_system.py` checks the design rules.
- Try changes with sample data in a separate database (`python3 -m fincom --port 8091 --database /path/to/sample.sqlite3`), never with the real one. FinCom needs a sign-in password for each database: pipe a made-up one into the same command with `--set-password` added.
