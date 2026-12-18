# Working on this project

- Do work on a branch from `main` (`git checkout -b feature/short-name`), then open a pull
  request into `main` (the only development line; see DEVELOPMENT.md, section 8).
- Keep processing logic out of `gui/` (`processing.py`, `processing2d.py`, the readers: no GUI
  imports) so it can be tested.
- Add or update a test for any processing change.
- Run `ruff check .` and `pytest` before pushing.
- Add a line to `CHANGELOG.md` (under "Next") for every change users will notice.
- Real test data sets go in `testdata/` (anonymized, kept small: no large 2D sets); synthetic
  data are made inside the tests.

## Adding test data

Run `python -m nmrproc.anonymize testdata` on any new Bruker data before committing it (see the
README, "Test data and privacy"). A test checks this, so an un-anonymized data set fails CI.
