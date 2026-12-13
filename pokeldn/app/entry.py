import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from pokeldn.app import paths  # noqa: F401  (puts the repository and vendor/LDN on sys.path)
from pokeldn.app.runner import child

if __name__ == "__main__":
    if sys.argv[1:] == ["--mcp"]:
        from pokeldn.app.mcp_bridge import main
        sys.exit(main())
    child(sys.argv[1:])
