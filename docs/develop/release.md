# Release

How a version gets from `main` to the public repository.

Development happens in a private repository. The public one gets the branch `release` as its `main`, so its history has only what is meant to be read.
There is no CI service, and GitHub Actions are off: the checks run on the maintainer's machine.

## Before

1. `tools/check --full` and `tools/check --vm` pass on `main`, with nothing skipped.
2. `python3 tools/docs check` finds no private name, path or address in a page. It doesn't read the code and the tests, so search those as well:

   ```sh
   git grep -nE '/home/[a-z]+|[[:alnum:]._]+@[[:alnum:]-]+\.(com|org|net)'
   ```

3. Look at every picture that is new. It must show a sealed session with made-up networks, songs and names.
4. `CHANGELOG.md` says under **Unreleased** what changed for someone who uses Digitalis, and what to do when they update.
5. Someone has used the desktop from this state for a day.

## The release branch

Work in a worktree, so that the running desktop stays as it is.

```sh
git worktree add ../digitalis-release release
cd ../digitalis-release
git cherry-pick -x COMMIT…
```

- `-x` writes down which commit each one came from. `git log --cherry-pick --right-only release...main` lists what is still missing.
- In `CHANGELOG.md`, give **Unreleased** its number and the date, and start an empty **Unreleased**. The number also goes into `pyproject.toml`.
- Run `tools/check --full` here again. It proves this branch, not `main`.
- Install it once from a fresh clone, with `install/install.sh --dry-run`, and follow the pages from the start as a new user would.

[Semantic Versioning](https://semver.org/) counts what a user has to do: a third number for repairs, a second one for something new, and the first when their own files or shortcuts need a change.

## Publish

```sh
git tag -a v0.2.0 -m "Digitalis 0.2.0"
git push public release:main v0.2.0
```

Then make the release on GitHub from the tag, with the part of the changelog as its text. Only the maintainer pushes. An agent prepares everything and stops here.

A mistake in a published version gets a new version. A tag that people may have fetched is never moved.

[All pages](../README.md)
