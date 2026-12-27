# Branch protection

`main` and `develop` are protected on GitHub. To apply or restore the protection:

```sh
task setup:branch-protection
```

It needs `gh`, signed in as a user with admin rights on the repository.

## What it sets

| Setting | What it does | Why |
|---|---|---|
| Pull request required, no approval needed | A commit reaches the branch through a pull request. One maintainer can merge their own | Every change is read as a diff and checked before it lands |
| Required status checks | The `gates` job of `.github/workflows/ci.yml` has to pass; with `ci_shards: N`, each of `gates (1/N)` to `gates (N/N)` | A change that fails the checks cannot be merged |
| Applies to admins | The owner of the repository cannot go around the two rows above | A rule its only maintainer can skip protects little |
| Force pushes blocked | The history of the branch is not rewritten | What others have fetched stays valid |
| Deletion blocked | The branch cannot be removed | The long-lived branches stay |

## When to run it

- after creating a repository (`task init:github` runs it too)
- after changing `ci_shards`, since the names of the checks change with it

Each run replaces the whole protection of the two branches, so a setting added by hand on GitHub is lost.
A branch the repository does not have is skipped.

## Things to know

- A direct push to a protected branch is refused, including the one `task release:cut` makes when it is run on
  `main` or `develop`.
- On a private repository `ci.yml` skips its job, and GitHub counts a skipped check as passing. Some plans do not
  offer branch protection for private repositories; the command then stops with the error GitHub returns.
