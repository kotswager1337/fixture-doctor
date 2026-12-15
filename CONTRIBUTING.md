# Contributing

Install the package in a Python 3.12 virtual environment and run the test suite from the repository root.

```sh
python -m pip install -e .
python -m unittest discover -s tests -v
```

Use synthetic resources and fictional machine paths in tests, screenshots and public reports. When reporting a scanner bug, include a minimal project, the expected finding and the actual exit code. The CI matrix runs the suite on Windows and Linux.
