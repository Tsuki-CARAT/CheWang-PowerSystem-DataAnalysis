"""MySQL SELECT subset for P2. Never execute the caller's original SQL."""
import math
import re
from dataclasses import dataclass

import sqlglot
from sqlglot import exp

if __package__:
    from .sql_schema import ALLOWED
else:
    from sql_schema import ALLOWED

MAX_ROWS = 500
ALLOWED_TABLES = frozenset(ALLOWED)
NAME = re.compile(r"[a-zA-Z_][a-zA-Z_0-9]{0,63}")
BIND = re.compile(r":([a-zA-Z_][a-zA-Z_0-9]*)")
NODES = frozenset({
    exp.Select, exp.From, exp.Table, exp.TableAlias, exp.Identifier, exp.Column, exp.Alias,
    exp.Where, exp.And, exp.EQ, exp.NEQ, exp.GT, exp.GTE, exp.LT, exp.LTE, exp.Placeholder,
    exp.Order, exp.Ordered, exp.Limit, exp.Literal, exp.Group, exp.Between, exp.In,
    exp.Count, exp.Sum, exp.Avg, exp.Max, exp.Min, exp.Is, exp.Not, exp.Null, exp.Star,
    exp.Join, exp.Paren,
})
# Only reviewed, keyed inner joins with the daily dimension of a grid.
JOIN_KEYS = {
    frozenset(("ads_grid_15min", "ads_grid_heatmap")): {"dt", "grid_id"},
    frozenset(("ads_forecast", "ads_grid_heatmap")): {"dt", "grid_id"},
}


class SQLPolicyError(ValueError):
    def __init__(self, code, message):
        self.code = code
        self.message = message
        super().__init__(message)


@dataclass(frozen=True)
class SQLPolicyResult:
    sql: str
    params: dict
    tables: tuple
    columns: tuple
    rewritten_limit: bool = False

    @property
    def driver_sql(self):
        return BIND.sub(r"%(\1)s", self.sql)


def require(condition, code, message):
    if not condition:
        raise SQLPolicyError(code, message)


def check_tables(tree, allowed_tables):
    mapping = {}
    tables = list(tree.find_all(exp.Table))
    require(1 <= len(tables) <= 2, "table_count", "查询需要一张授权表或一对允许关联的表。")
    for table in tables:
        name = table.name
        require(isinstance(table.this, exp.Identifier) and not table.catalog
                and table.db in ("", "cpw_app") and name in ALLOWED and name in allowed_tables,
                "table_not_allowed", "查询的库或表未获授权。")
        alias = table.alias_or_name
        require(alias not in mapping and not table.alias_column_names,
                "table_alias", "数据表别名必须唯一且不能重新定义列。")
        mapping[alias] = name
        table.set("db", exp.to_identifier("cpw_app"))
    if len(tables) > 1:
        joins = tree.args.get("joins", [])
        keys = JOIN_KEYS.get(frozenset(mapping.values()))
        require(keys and len(joins) == 1, "bad_join", "仅允许已登记的关联关系。")
        join = joins[0]
        on = join.args.get("on")
        require(on is not None and not join.side and join.kind in ("", "INNER") and not join.method,
                "bad_join", "多表查询必须按指定键显式连接。")
        found = set()
        for term in on.flatten() if isinstance(on, exp.And) else [on]:
            require(isinstance(term, exp.EQ) and isinstance(term.left, exp.Column)
                    and isinstance(term.right, exp.Column) and term.left.name == term.right.name
                    and {term.left.table, term.right.table} == set(mapping),
                    "bad_join", "连接条件必须比较两表对应的键。")
            found.add(term.left.name)
        require(found == keys, "bad_join", "连接缺少必要的日期或网格键。")
    return mapping


def check_bindings(tree, params):
    names = {p.name for p in tree.find_all(exp.Placeholder)}
    require(all(NAME.fullmatch(k) for k in names) and names == set(params),
            "bad_binding", "占位符与参数不一致。")
    for v in params.values():
        valid = ((type(v) is int and abs(v) < 2**63) or (type(v) is float and math.isfinite(v))
                 or (type(v) is str and len(v) <= 128 and v.isprintable()))
        require(valid, "bad_value", "参数类型或长度超出查询范围。")


def validate_sql(sql, params=None, *, allowed_tables=ALLOWED_TABLES, max_rows=MAX_ROWS):
    """Validate the entire AST, qualify tables and return canonical bound SQL."""
    require(isinstance(sql, str) and 0 < len(sql.strip()) <= 8000,
            "invalid_sql", "查询为空或过长。")
    text = sql.strip().removesuffix(";").rstrip()
    require(";" not in text, "multi_statement", "只允许单条查询。")
    require(not re.search(r"[^a-zA-Z0-9_.,:()\s*<>=!]", text),
            "invalid_syntax", "仅支持参数化查询，不允许注释、字符串或特殊指令。")
    try:
        statements = sqlglot.parse(text, read="mysql")
    except (sqlglot.errors.SqlglotError, ValueError, RecursionError) as exc:
        raise SQLPolicyError("parse_error", "SQL 语法无法解析，请换个说法。") from exc
    require(len(statements) == 1 and type(statements[0]) is exp.Select,
            "not_select", "只允许一条只读 SELECT。")
    tree = statements[0]
    require(not tree.args.get("into") and not tree.args.get("locks") and
            not tree.args.get("operation_modifiers") and not tree.args.get("options"),
            "modifier", "不允许查询修饰符、锁或外部输出。")
    nodes = list(tree.walk())
    require(len(nodes) <= 300, "too_complex", "查询过于复杂，请缩小范围。")
    for n in nodes:
        require(type(n) in NODES and (not isinstance(n, exp.Select) or n is tree),
                "expression_not_allowed", "不允许该表达式、函数或子查询。")
        if isinstance(n, exp.Identifier):
            require(NAME.fullmatch(n.name), "identifier", "不允许该标识符。")
        if isinstance(n, exp.Star):
            require(isinstance(n.parent, exp.Count), "all_columns", "请显式指定列名。")
        if isinstance(n, exp.Literal):
            require(isinstance(n.parent, exp.Limit) and n.is_int,
                    "literal", "业务值必须使用绑定参数。")
    tables = check_tables(tree, set(allowed_tables))
    columns = []
    for col in tree.find_all(exp.Column):
        owner = col.table or (next(iter(tables)) if len(tables) == 1 else "")
        require(not col.db and not col.catalog and owner in tables and col.name in ALLOWED[tables[owner]],
                "column_not_allowed", "字段不属于所选授权表，或未明确所属表。")
        columns.append(col.name)
    params = dict(params or {})
    check_bindings(tree, params)
    require(type(max_rows) is int and 1 <= max_rows <= MAX_ROWS, "limit", "最多允许返回 500 行。")
    limit = tree.args.get("limit")
    if limit is None:
        tree = tree.limit(max_rows)
    else:
        expr = limit.expression
        n = (params[expr.name] if isinstance(expr, exp.Placeholder)
             else int(expr.this) if isinstance(expr, exp.Literal) and len(expr.this) <= 3 else None)
        require(type(n) is int and 1 <= n <= max_rows, "limit", "请将行数限制在 1 至 500 之间。")
    return SQLPolicyResult(tree.sql(dialect="mysql"), params, tuple(tables.values()),
                           tuple(dict.fromkeys(columns)), limit is None)
