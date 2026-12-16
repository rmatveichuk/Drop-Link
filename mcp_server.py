"""Launch from an MCP client; no credentials or cloud access in this process."""
import sys
from droplink.mcp_bridge import main

if __name__ == '__main__':
    raise SystemExit(main(sys.argv[1] if len(sys.argv) > 1 else None))
