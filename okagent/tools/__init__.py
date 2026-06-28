from okagent.tools.base import BaseTool, ToolResult
from okagent.tools.calculator import Calculator
from okagent.tools.search import Search
from okagent.tools.read_docs import ReadDocs
from okagent.tools.read_file import ReadFile
from okagent.tools.write_file import WriteFile
from okagent.tools.edit_file import EditFile
from okagent.tools.execute_command import ExecuteCommand
from okagent.tools.find_files import FindFiles
from okagent.tools.search_code import SearchCode
from okagent.tools.registry import ToolRegistry

default_registry = ToolRegistry()
default_registry.register(Calculator())
default_registry.register(Search())
default_registry.register(ReadDocs())
default_registry.register(ReadFile())
default_registry.register(WriteFile())
default_registry.register(EditFile())
default_registry.register(ExecuteCommand())
default_registry.register(FindFiles())
default_registry.register(SearchCode())
