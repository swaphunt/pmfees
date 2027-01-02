# Contributing to pmfees

Thanks for helping. Issues and pull requests are welcome.

## Wrong or outdated rates

Every rate comes from the platform's official fee page (see [Sources](README.md#sources)).
If a rate is wrong, open an issue or a pull request with a link to the official page that
shows the correct value. Rates from memory, screenshots or third-party sites cannot be merged.
Rates live in `src/pmfees/data/prediction_market_fees.json`; update the platform's `as_of`
when you change them.

## Code changes

```bash
pip install -e . pytest ruff mypy
pytest
ruff check . && ruff format --check .
mypy
```

- Keep the library free of runtime dependencies.
- A formula change needs a test that matches a worked example or fee table from the
  official source, with a link to that source in the test.
- Describe user-visible changes in the pull request; the maintainers write the
  `CHANGELOG.md` entry when they release.

CI runs the same checks on every pull request. Releases are made by the maintainers.

## The JavaScript package

`js/` holds the npm package, which does the same calculations as the Python package. A change to a
calculation, an input check or an error message in `src/pmfees` needs the same change in `js/src`,
or the comparison fails.

```bash
npm --prefix js ci
npm --prefix js test              # build, then the JavaScript tests
python3 tests/js_parity.py        # compare Python and JavaScript on random cases, after a build
```

`pytest` builds the package, runs both and needs Node 20 or newer. Without Node those tests are
skipped, except in CI (`CI` is set), where they fail.

The rate files live only in `src/pmfees/data`. The build copies them into the package, so never
commit a copy under `js/`.

## Code of conduct

This project follows the [Contributor Covenant](CODE_OF_CONDUCT.md). Security problems go
by email, see [SECURITY.md](SECURITY.md).
