# Rajudesktop

**A collection of independent Windows desktop applications, source projects and developer utilities.**

Rajudesktop is a repository of separate tools—not one monolithic desktop application. Each app has its own source, dependencies, launch instructions, packaging workflow and verification status. Start with the [application index](docs/APP_INDEX.md) and then follow the README inside the app you intend to use.

## Current applications

| Application | Purpose | Guide |
| --- | --- | --- |
| **Original Concat** | Verified upstream Windows package for the original Concat editor | [README](apps/concat_original/README.md) |
| **Edge Voice Studio** | Desktop text-to-speech workflow with integrated Auto SRT support | [README](apps/edge_voice_studio/README.md) |
| **Image Renamer** | Offline batch image renaming with preview and guarded undo | [README](apps/image_renamer/README.md) |
| **Multi Segment Extractor** | Queue-based extraction of selected video segments | [README](apps/multi_segment_extractor/README.txt) |
| **Smart Media Manager** | Combined desktop workspace for media-management and batch-video workflows | [README](apps/smart_media_manager/README.md) |
| **Video Clip Cutter** | Standalone local-video cutter that exports numbered MP4 clips | [README](apps/video_clip_cutter/README.md) |
| **VideoFlow Desktop** | Electron desktop wrapper for the upstream VideoFlow React editor | [README](apps/videoflow_desktop/README.md) |

The application index is the source of truth for which applications are currently listed on main. Retired tools and earlier experiments are not automatically current just because their history remains in Git.

## Developer utility

[tools/windows-powershell-mcp/](tools/windows-powershell-mcp/README.md) contains a reusable Windows PowerShell two-way MCP bridge. It is maintained separately from the desktop applications under apps/.

## Repository layout

| Path | Contents |
| --- | --- |
| [apps/](apps/) | Individual applications, shared launchers, requirements and app-level tests |
| [docs/APP_INDEX.md](docs/APP_INDEX.md) | Current application list and links to each app's instructions |
| [tools/](tools/) | Reusable developer utilities |
| [.github/](.github/) | CI and application-specific packaging workflows |

Some shared support directories under apps/ are not standalone end-user applications. Check the application index rather than assuming every folder is independently launchable.

## Running and developing an application

There is no single root-level install command for the whole repository.

1. Choose an application from the table above.
2. Read its README completely, including its Windows requirements and download/build instructions.
3. Follow that app's own setup commands from the documented working directory.
4. Keep its dependencies and generated files within the paths described by that app.
5. Run only the tests relevant to the application you changed.

Many projects are Windows-oriented. Some are distributed as portable EXE/ZIP artifacts, while others require Python, FFmpeg, Node or other app-specific dependencies. Do not assume that one application's runtime or packaging process applies to another.

## Safety and data handling

- Keep credentials, OAuth tokens, API keys, .env files and private configuration out of Git.
- Do not commit user videos, photos, audio, exports, local databases or machine-specific data.
- Preserve original media unless the individual application explicitly documents a user-confirmed in-place operation.
- Verify upstream download sources and SHA-256 checksums where the app's guide requires them.
- Treat an Actions artifact as a build output, not as proof of full end-to-end acceptance.

## Licensing and attribution

Licensing is specific to each application and its dependencies. Original Concat, VideoFlow and bundled libraries have their own upstream terms and notices. Review the relevant app README and licence files before modifying or redistributing any component. This repository-level README does not grant one blanket licence to all projects.
