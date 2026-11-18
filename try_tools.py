"""Try the tools by hand, no model needed.   python try_tools.py [scenario]"""
import os
import sys

if len(sys.argv) > 1:
    os.environ["SCENARIO"] = sys.argv[1]

from agent.tools import search_logs, get_recent_deploys  # noqa: E402,F401
from agent.tools.deploys import get_recent_deploys  # noqa: E402
from agent.tools.logs import search_logs  # noqa: E402

print("== search_logs(level='ERROR') ==")
print(search_logs(level="ERROR"))
print("\n== get_recent_deploys() ==")
print(get_recent_deploys())
