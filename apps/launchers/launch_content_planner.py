"""Launch Content Planner GUI or its stdio MCP endpoint."""
from pathlib import Path
import sys

APPS_DIR = Path(__file__).resolve().parents[1]
if not getattr(sys, "frozen", False):
    sys.path.insert(0, str(APPS_DIR))


def main():
    executable_name = Path(sys.executable).stem.lower()
    mcp_mode = "--mcp" in sys.argv[1:] or executable_name == "contentplannermcp"
    if mcp_mode:
        from content_planner.mcp_server import serve
        serve()
    else:
        from content_planner.app import main as run_app
        run_app()


if __name__ == "__main__":
    main()
