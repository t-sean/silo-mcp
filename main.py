import os

from dotenv import load_dotenv

load_dotenv()

from tools import mcp


if __name__ == "__main__":
    mcp.run(
        transport="http",
        host=os.getenv("MCP_HOST", "localhost"),
        port=int(os.getenv("MCP_PORT", "8787")),
    )
