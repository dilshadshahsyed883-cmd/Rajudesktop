# Windows PowerShell MCP — Agent Rules

These rules apply to all work under `tools/windows-powershell-mcp/`.

## Testing policy: manual only

- **Never run tests automatically** after editing code, creating commits, pushing changes, or opening/updating a pull request.
- Do not add or enable `push`, `pull_request`, `schedule`, or other automatic test triggers for this app.
- The only permitted GitHub Actions test trigger is `workflow_dispatch`.
- Run tests only when the user explicitly asks for a test run, or when the user manually starts the workflow from GitHub Actions.
- Do not interpret a successful build, commit, or code review as permission to run tests.
- Before a manual test run, confirm the target branch and exact test scope. Run only the requested tests.
- Report tests as **not run** unless a user-requested/manual workflow actually executed them. Never imply unrun tests passed.

## Implementation workflow

- Work only within this app's project scope unless the user explicitly authorizes repository-wide changes.
- Inspect existing code and project instructions before modifying files.
- Keep commits focused and describe exactly what changed.
- Do not create automatic CI test jobs for this app.
- Keep build/test commands documented so the user can run them manually.

## Manual test command

From the repository root:

```powershell
dotnet test tools/windows-powershell-mcp/tests/PowerShellWorker.Tests/PowerShellWorker.Tests.csproj --configuration Release
```

Manual GitHub Actions entry point: `.github/workflows/windows-powershell-mcp.yml`.
