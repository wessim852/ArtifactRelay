# Issue tracker: Local Markdown

Issues and specifications live under `.scratch/`.

## Conventions

- One feature per directory: `.scratch/<feature-slug>/`.
- Specification: `.scratch/<feature-slug>/spec.md`.
- Implementation tickets: `.scratch/<feature-slug>/issues/<NN>-<slug>.md`,
  numbered from 01, with one file per ticket.
- Record triage state using a `Status:` line near the top.
  Use the vocabulary in `triage-labels.md`.
- Append comments under a `## Comments` heading.
- Preserve existing issues and history.

## Publishing and reading

When a skill requests publication, create the appropriate Markdown file
under the feature directory. Do not overwrite existing work silently.

When a skill requests a ticket, read the referenced file or numbered
ticket within the relevant feature directory.

No external issue-tracker service is required.
