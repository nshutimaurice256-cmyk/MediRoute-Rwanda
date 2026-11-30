# Changelog — v1.0.0-rc2

## Changes since RC1

- Disabled Flask's automatic static-file serving, which previously used the entire project directory as its static folder.
- Added explicit routes for the public stylesheet and browser JavaScript only.
- Updated API health version and interface footer to `1.0.0-rc2`.
- Added `.gitignore` rules to exclude SQLite databases, backups, environment files and Python cache.
- Added a safe `.env.example` template.
- Expanded README with installation, data safety, forecast method, API overview and limitations.
- Added architecture notes, build verification report and target-device acceptance guide.
- Added CV and LinkedIn publication copy.
- Removed an unused delivery-timeline renderer that referenced UI elements not present in the page markup.

## Release status

Release Candidate 2. Static syntax checks and archive integrity checks are required before distribution. Flask runtime, Android behavior, migration and end-to-end acceptance tests remain pending.
