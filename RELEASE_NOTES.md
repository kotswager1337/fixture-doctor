# Fixture Doctor v0.14.0

- Resolve the project and Git worktree root before comparing their filesystem paths.
- Keep support for projects present in a reviewed commit and absent from the checkout.
- Preserve exact path spelling when reading Git trees.
- Restore two unittest error paths by renaming the commit fixture that shadowed TestCase.fail.
