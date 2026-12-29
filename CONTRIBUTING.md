# Contributing

[Documentation map](docs/README.md) · [Checks](docs/VALIDATION.md) · [Security](SECURITY.md)

Start with one reproducible issue or a small reusable improvement. Keep app-specific identifiers and private artifacts in the consuming project. Use synthetic values and local fixtures in this repository.

1. Describe the expected result and the failure or missing case.
2. Add a regression test. Run `python3 -m unittest discover -s tests -v` from the repository root.
3. For configuration changes, run the suite in a renamed copy too. For UI changes, check taps, scrolling, resizing, pause and resume.
4. Record the checks you actually ran and any missing device coverage. Trusted builds use [shared signing](SIGNING.md). Pull request checks need no shared credentials.

Keep the default scope limited to the selected main process. Maintain quiet release logs and preserve cleanup when an optional feature is unavailable.

## License

Contributions must be compatible with the repository's [license](LICENSE).
