# Fixture Doctor v0.59.0

- Harden `review-pr` path resolution so an existing file or a path with no existing ancestor directory returns a structured error (exit 2) instead of raising an uncaught exception, while preserving missing subdirectory support inside Git repositories.
