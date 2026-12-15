# Contributing

Install the package in a Python 3.12 virtual environment and run the test suite from the repository root.

```sh
python -m pip install -e .
python -m unittest discover -s tests -v
```

Use synthetic resources and fictional machine paths in tests, screenshots and public reports. When reporting a scanner bug, include a minimal project, the expected finding and the actual exit code. The CI matrix runs the suite on Windows and Linux.

For portability fixes, add a small fixture or test that checks the diagnostic code and source location. Keep existing exit codes and JSON report fields compatible. Run both demos and build the package before opening a pull request.

```sh
python -m pip wheel --no-deps --wheel-dir dist .
fixture-doctor check "./examples/pass"
fixture-doctor check "./examples/fail"
```

In the pull request, describe the user-facing change, the checks you ran, and any cases that need another platform. Use the [bug report form](.github/ISSUE_TEMPLATE/bug_report.yml) for public bugs and the [security policy](SECURITY.md) for sensitive reports.
