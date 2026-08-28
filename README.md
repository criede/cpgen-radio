# cpgen Radio

Codeplug Generator for Amateur Radio

Generated codeplugs are written to `~/Documents/cpgen-Radio` by default. Change the
`output_dir:` setting in `cpgen-config.yaml` (or the General tab in the GUI) to use another
location.

## API
To download data from repeaterbook and repeatermap, you need API tokens. All other APIs being used by cpgen work without API keys.

### Repeatermap
Apply for API here: https://repeatermap.de/Imprint.php . Mention that you are using my cpgen application to generate a codeplug.

### Repeaterbook
The exact procedure is still unclear. Information on repeaterbook API keys will be updated here when available.

### Radioid.net
The API can be used without authentication.

### Brandmeister
The API can be used without authentication.

### geoapi.world
The API can be used without authentication.

## Roadmap

See [TODO.md](TODO.md) for the current roadmap/task list.

## Contributing / AI agents

See [AGENTS.md](AGENTS.md) for repo conventions, [ARCHITECTURE.md](ARCHITECTURE.md) for how
the pieces fit together, and [DECISIONS.md](DECISIONS.md) for why they fit together that
way. [CHANGELOG_AI.md](CHANGELOG_AI.md) tracks AI-assisted changes.
