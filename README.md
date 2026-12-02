# Rajudesktop

Independent desktop utilities and packaging records. See [docs/APP_INDEX.md](docs/APP_INDEX.md) for current applications and their instructions.

- [Original Concat](concat_original/README.md) — `concat_original/`
- [Edge Voice Studio](edge_voice_studio/README.md) — `edge_voice_studio/`
- [Image Renamer](image_renamer/README.md) — `image_renamer/`
- [Multi Segment Extractor](multi_segment_extractor/README.txt) — `multi_segment_extractor/`
- [Smart Media Manager](smart_media_manager/README.md) — `smart_media_manager/`
- [Video Clip Cutter](video_clip_cutter/README.md) — `video_clip_cutter/`
- [VideoFlow Desktop](videoflow_desktop/README.md) — `videoflow_desktop/`

## Repository layout

- Application directories contain source and app-specific guides.
- `launchers/` contains Python application entry points.
- `requirements/` contains shared runtime and build dependencies.
- `tests/` contains shared regression tests; app-specific tests may also live with their app.
- `tools/` contains auxiliary utilities.
- `.github/workflows/` contains Windows packaging workflows.
- `docs/` contains the application index.

Run documented Python commands from the repository root. Each application has its own launch and packaging instructions. Windows builds remain available through the corresponding GitHub Actions workflow. No automatic PC or VPS installation is configured by this cleanup.

Do not commit user media, credentials, OAuth tokens or machine-specific private data.
