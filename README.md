# Rajudesktop

Independent desktop utilities and packaging records. See [docs/APP_INDEX.md](docs/APP_INDEX.md) for current applications and their instructions.

- [Original Concat](apps/concat_original/README.md) — `apps/concat_original/`
- [Edge Voice Studio](apps/edge_voice_studio/README.md) — `apps/edge_voice_studio/`
- [Image Renamer](apps/image_renamer/README.md) — `apps/image_renamer/`
- [Multi Segment Extractor](apps/multi_segment_extractor/README.txt) — `apps/multi_segment_extractor/`
- [Smart Media Manager](apps/smart_media_manager/README.md) — `apps/smart_media_manager/`
- [Video Clip Cutter](apps/video_clip_cutter/README.md) — `apps/video_clip_cutter/`
- [VideoFlow Desktop](apps/videoflow_desktop/README.md) — `apps/videoflow_desktop/`

## Repository layout

- `apps/` — all seven application directories, shared Python launchers, requirements and tests.
- `docs/` — application index.
- `tools/` — auxiliary utilities, including [Windows PowerShell Two-Way MCP Bridge](tools/windows-powershell-mcp/README.md).
- `.github/` — Windows packaging workflows and repository policies.

For Python development, change into `apps/` first and run the commands in the corresponding app README. Each application has its own launch and packaging instructions. Windows builds remain available through the corresponding GitHub Actions workflow. No automatic PC or VPS installation is configured by this cleanup.

Do not commit user media, credentials, OAuth tokens or machine-specific private data.
