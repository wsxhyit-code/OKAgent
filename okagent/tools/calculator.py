import ast
import logging
import math
import operator
import time

from okagent.tools.base import BaseTool, ToolResult

logger = logging.getLogger(__name__)

SAFE_NODES = {
    ast.Expression,                    # top-level
    ast.Constant,                      # literals (int, float, str)
    ast.BinOp, ast.UnaryOp,            # arithmetic operators
    ast.Add, ast.Sub, ast.Mult, ast.Div, ast.Pow, ast.Mod, ast.FloorDiv,
    ast.UAdd, ast.USub, ast.Not, ast.Invert,
    ast.Call,                          # function calls (safety via Name whitelist)
    ast.keyword,                       # keyword arguments
    ast.Load,
}

ALLOWED_NAMES = {
    "sin", "cos", "tan", "asin", "acos", "atan",
    "sinh", "cosh", "tanh",
    "log", "log10", "log2", "ln",
    "sqrt", "pow", "abs", "ceil", "floor", "round",
    "pi", "e", "tau", "inf", "nan",
    "gcd", "lcm", "factorial", "exp",
}

class Calculator(BaseTool):
    name = "calculator"
    is_readonly = True
    description = (
        "Evaluate a mathematical expression. "
        "Supports +, -, *, /, **, parentheses, and math functions "
        "(sin, cos, tan, sqrt, log, log10, abs, pow, pi, e, etc.). "
        "Return the numerical result as a string."
    )
    parameters = {
        "type": "object",
        "properties": {
            "expression": {
                "type": "string",
                "description": "The mathematical expression to evaluate, e.g. '3 + 5 * 2' or 'sqrt(16) + log10(100)'",
            }
        },
        "required": ["expression"],
    }

    async def execute(self, expression: str = "", **kwargs) -> ToolResult:
        if not expression.strip():
            return ToolResult(
                success=False, content="",
                error="Required parameter 'expression' is empty",
                tool_name=self.name,
            )
        t0 = time.perf_counter()
        try:
            tree = ast.parse(expression.strip(), mode="eval")
            for node in ast.walk(tree):
                if type(node) not in SAFE_NODES:
                    if isinstance(node, ast.Name):
                        if node.id not in ALLOWED_NAMES:
                            return ToolResult(
                                success=False,
                                content="",
                                error=f"Forbidden name: {node.id!r}",
                                tool_name=self.name,
                            )
                        continue
                    return ToolResult(
                        success=False,
                        content="",
                        error=f"Forbidden node type: {type(node).__name__}",
                        tool_name=self.name,
                    )

            safe_math = {name: getattr(math, name) for name in ALLOWED_NAMES if hasattr(math, name)}
            safe_math["abs"] = abs
            safe_math["round"] = round
            safe_math["pow"] = pow
            safe_math["ln"] = math.log

            compiled = compile(tree, "<calculator>", "eval")
            result = eval(compiled, {"__builtins__": {}}, safe_math)
            duration_ms = int((time.perf_counter() - t0) * 1000)
            logger.info("expression=%s result=%s duration_ms=%d", expression.strip()[:80], str(result)[:50], duration_ms)
            return ToolResult(
                success=True,
                content=str(result),
                tool_name=self.name,
                duration_ms=duration_ms,
            )
        except SyntaxError as e:
            duration_ms = int((time.perf_counter() - t0) * 1000)
            logger.warning("Syntax error in expression: %s", e)
            return ToolResult(
                success=False,
                content="",
                error=f"Invalid expression syntax: {e}",
                tool_name=self.name,
                duration_ms=duration_ms,
            )
        except Exception as e:
            duration_ms = int((time.perf_counter() - t0) * 1000)
            logger.error("Evaluation error: %s", e)
            return ToolResult(
                success=False,
                content="",
                error=f"Evaluation error: {e}",
                tool_name=self.name,
                duration_ms=duration_ms,
            )
