import django
from django.core.exceptions import FieldDoesNotExist
from django.db import connections
from django.db.models import Expression, F, QuerySet, Value, Window
from django.db.models.functions import RowNumber
from django.db.models.sql.compiler import SQLCompiler
from django.db.models.sql.query import Query


SEPARATOR = "\x1f"


def _find_tree_model(cls):
    return cls._meta.get_field("parent").model


class TreeQuery(Query):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._setup_query()

    def _setup_query(self):
        """
        Run on initialization and at the end of chaining. Any attributes that
        would normally be set in __init__() should go here instead.
        """
        # We add the variables for `sibling_order` and `rank_table_query` here so they
        # act as instance variables which do not persist between user queries
        # the way class variables do

        # Only add the sibling_order attribute if the query doesn't already have one to preserve cloning behavior
        if not hasattr(self, "sibling_order"):
            # Add an attribute to control the ordering of siblings within trees
            opts = _find_tree_model(self.model)._meta
            self.sibling_order = opts.ordering if opts.ordering else opts.pk.attname

        # Only add the rank_table_query attribute if the query doesn't already have one to preserve cloning behavior
        if not hasattr(self, "rank_table_query"):
            # Create a default QuerySet for the rank_table to use
            # so we can avoid recursion
            self.rank_table_query = QuerySet(model=_find_tree_model(self.model))

        if not hasattr(self, "tree_fields"):
            self.tree_fields = {}

    def get_compiler(self, using=None, connection=None, **kwargs):
        # Copied from django/db/models/sql/query.py
        if using is None and connection is None:
            raise ValueError("Need either using or connection")
        if using:
            connection = connections[using]
        # Difference: Not connection.ops.compiler, but our own compiler which
        # adds the CTE.

        # **kwargs passes on elide_empty from Django 4.0 onwards
        return TreeCompiler(self, connection, using, **kwargs)

    def get_sibling_order(self):
        return self.sibling_order

    def get_rank_table_query(self):
        return self.rank_table_query

    def get_tree_fields(self):
        return self.tree_fields


class TreeCompiler(SQLCompiler):
    CTE_POSTGRESQL = """
    WITH RECURSIVE __rank_table(
        {tree_fields_columns}
        "{pk}",
        "{parent}",
        "rank_order"
    ) AS (
        {rank_table}
    ),
    __tree (
        {tree_fields_names}
        "tree_depth",
        "tree_path",
        "tree_ordering",
        "tree_pk"
    ) AS (
        SELECT
            {tree_fields_initial}
            0,
            array[T.{pk}],
            array[T.rank_order],
            T."{pk}"
        FROM __rank_table T
        WHERE T."{parent}" IS NULL

        UNION ALL

        SELECT
            {tree_fields_recursive}
            __tree.tree_depth + 1,
            __tree.tree_path || T.{pk},
            __tree.tree_ordering || T.rank_order,
            T."{pk}"
        FROM __rank_table T
        JOIN __tree ON T."{parent}" = __tree.tree_pk
    )
    """
    CTE_MYSQL = """
    WITH RECURSIVE __rank_table(
        {tree_fields_columns}
        {pk},
        {parent},
        rank_order
    ) AS (
        {rank_table}
    ),
    __tree(
        {tree_fields_names}
        tree_depth,
        tree_path,
        tree_ordering,
        tree_pk
    ) AS (
        SELECT
            {tree_fields_initial}
            0,
            -- Limit to max. 50 levels...
            CAST(CONCAT("{sep}", {pk}, "{sep}") AS char(1000)),
            CAST(CONCAT("{sep}", LPAD(CONCAT(T.rank_order, "{sep}"), 20, "0"))
                AS char(1000)),
            T.{pk}
        FROM __rank_table T
        WHERE T.{parent} IS NULL

        UNION ALL

        SELECT
            {tree_fields_recursive}
            __tree.tree_depth + 1,
            CONCAT(__tree.tree_path, T2.{pk}, "{sep}"),
            CONCAT(__tree.tree_ordering, LPAD(CONCAT(T2.rank_order, "{sep}"), 20, "0")),
            T2.{pk}
        FROM __tree, __rank_table T2
        WHERE __tree.tree_pk = T2.{parent}
    )
    """
    CTE_SQLITE = """
    WITH RECURSIVE __rank_table(
        {tree_fields_columns}
        {pk},
        {parent},
        rank_order
    ) AS (
        {rank_table}
    ),
    __tree(
        {tree_fields_names}
        tree_depth,
        tree_path,
        tree_ordering,
        tree_pk
    ) AS (
        SELECT
            {tree_fields_initial}
            0,
            printf("{sep}%%s{sep}", {pk}),
            printf("{sep}%%020s{sep}", T.rank_order),
            T."{pk}" tree_pk
        FROM __rank_table T
        WHERE T."{parent}" IS NULL

        UNION ALL

        SELECT
            {tree_fields_recursive}
            __tree.tree_depth + 1,
            __tree.tree_path || printf("%%s{sep}", T.{pk}),
            __tree.tree_ordering || printf("%%020s{sep}", T.rank_order),
            T."{pk}"
        FROM __rank_table T
        JOIN __tree ON T."{parent}" = __tree.tree_pk
    )
    """
    CTE_POSTGRESQL_SIMPLE = """
    WITH RECURSIVE __tree (
        {tree_fields_names}"tree_depth",
        "tree_path",
        "tree_ordering",
        "tree_pk"
    ) AS (
        SELECT
            {tree_fields_initial}0,
            array[T.{pk}],
            array[T."{order_field}"],
            T.{pk}
        FROM {db_table} T
        WHERE T."{parent}" IS NULL

        UNION ALL

        SELECT
            {tree_fields_recursive}__tree.tree_depth + 1,
            __tree.tree_path || T.{pk},
            __tree.tree_ordering || T."{order_field}",
            T.{pk}
        FROM {db_table} T
        JOIN __tree ON T."{parent}" = __tree.tree_pk
    )
    """
    CTE_MYSQL_SIMPLE = """
    WITH RECURSIVE __tree(
        {tree_fields_names}tree_depth,
        tree_path,
        tree_ordering,
        tree_pk
    ) AS (
        SELECT
            {tree_fields_initial}0,
            CAST(CONCAT("{sep}", T.{pk}, "{sep}") AS char(1000)),
            CAST(CONCAT("{sep}", LPAD(CONCAT(T.`{order_field}`, "{sep}"), 20, "0")) AS char(1000)),
            T.{pk}
        FROM {db_table} T
        WHERE T.`{parent}` IS NULL

        UNION ALL

        SELECT
            {tree_fields_recursive}__tree.tree_depth + 1,
            CONCAT(__tree.tree_path, T.{pk}, "{sep}"),
            CONCAT(__tree.tree_ordering, LPAD(CONCAT(T.`{order_field}`, "{sep}"), 20, "0")),
            T.{pk}
        FROM {db_table} T, __tree
        WHERE __tree.tree_pk = T.`{parent}`
    )
    """
    CTE_SQLITE_SIMPLE = """
    WITH RECURSIVE __tree(
        {tree_fields_names}tree_depth,
        tree_path,
        tree_ordering,
        tree_pk
    ) AS (
        SELECT
            {tree_fields_initial}0,
            "{sep}" || T."{pk}" || "{sep}",
            "{sep}" || printf("%%020s", T."{order_field}") || "{sep}",
            T."{pk}"
        FROM {db_table} T
        WHERE T."{parent}" IS NULL

        UNION ALL

        SELECT
            {tree_fields_recursive}__tree.tree_depth + 1,
            __tree.tree_path || T."{pk}" || "{sep}",
            __tree.tree_ordering || printf("%%020s", T."{order_field}") || "{sep}",
            T."{pk}"
        FROM {db_table} T
        JOIN __tree ON T."{parent}" = __tree.tree_pk
    )
    """

    def _can_skip_rank_table(self):
        """
        Determine if we can skip the rank table optimization.
        We can skip it when:
        1. No tree filters are applied (rank_table_query is unchanged)
        2. Simple ordering (single field, ascending)
        3. No custom tree fields
        """
        query = self.query

        # Check if rank_table_query is unchanged (default QuerySet)
        default_rank_table_query = QuerySet(model=_find_tree_model(query.model))
        if query.rank_table_query.query != default_rank_table_query.query:
            return False

        # Check for simple ordering (single field, ascending)
        sibling_order = query.get_sibling_order()
        if isinstance(sibling_order, str):
            # Single field - check it's not descending
            if sibling_order.startswith('-'):
                return False
        elif isinstance(sibling_order, (list, tuple)):
            if len(sibling_order) != 1:
                return False
            field = sibling_order[0]
            if isinstance(field, str) and field.startswith('-'):
                return False
        else:
            return False

        # Check for custom tree fields
        if query.get_tree_fields():
            return False

        return True

    def get_rank_table(self):
        """
        Get the rank table subquery that assigns rank orders to siblings.
        """
        query = self.query

        # If we can skip the rank table, return empty string
        if self._can_skip_rank_table():
            return ""

        # Get the model and fields
        tree_model = _find_tree_model(query.model)
        pk_field = tree_model._meta.pk
        parent_field = tree_model._meta.get_field('parent')
        sibling_order = query.get_sibling_order()

        # Build the order by clause
        if isinstance(sibling_order, str):
            order_by = f'"{sibling_order}"'
        else:
            # For list/tuple, use the first element
            order_field = sibling_order[0] if sibling_order else pk_field.attname
            if isinstance(order_field, str):
                order_by = f'"{order_field}"'
            else:
                order_by = str(order_field)

        # Create the rank table subquery using Window function
        rank_table_query = query.rank_table_query.all()

        # Build the subquery
        subquery = rank_table_query.query

        # Add window function for ranking
        window_expr = Window(expression=RowNumber(), partition_by=[F(parent_field.attname)], order_by=order_by)

        # Clone the query and add the rank column
        subquery = subquery.clone()
        subquery.add_annotation(window_expr, 'rank_order')

        # Get the compiler for the subquery
        rank_compiler = subquery.get_compiler(using=self.using)

        return rank_compiler.as_sql()

    def as_sql(self, *args, **kwargs):
        """
        Generate the SQL with the CTE for tree traversal.
        """
        query = self.query
        connection = self.connection

        # Determine the database backend
        db_alias = connection.alias
        db_vendor = connection.vendor

        # Get tree model info
        tree_model = _find_tree_model(query.model)
        pk_field = tree_model._meta.pk
        parent_field = tree_model._meta.get_field('parent')

        # Get the pk and parent column names
        pk = pk_field.attname
        parent = parent_field.attname

        # Get tree fields
        tree_fields = query.get_tree_fields()

        # Build tree fields columns and names
        tree_fields_columns = ''
        tree_fields_names = ''
        tree_fields_initial = ''
        tree_fields_recursive = ''

        for field_name, field in tree_fields.items():
            tree_fields_columns += f'"{field_name}", '
            tree_fields_names += f'"{field_name}", '
            tree_fields_initial += f'T."{field_name}", '
            tree_fields_recursive += f'T."{field_name}", '

        # Check if we can skip the rank table
        can_skip_rank = self._can_skip_rank_table()

        # Get sibling order for simple case
        sibling_order = query.get_sibling_order()
        if isinstance(sibling_order, str):
            order_field = sibling_order.lstrip('-')
        elif isinstance(sibling_order, (list, tuple)) and sibling_order:
            first = sibling_order[0]
            order_field = first.lstrip('-') if isinstance(first, str) else str(first)
        else:
            order_field = pk

        # Select the appropriate CTE template
        if can_skip_rank:
            # Use simple CTE without rank table
            if db_vendor == 'postgresql':
                cte_template = self.CTE_POSTGRESQL_SIMPLE
            elif db_vendor == 'mysql':
                cte_template = self.CTE_MYSQL_SIMPLE
            else:
                cte_template = self.CTE_SQLITE_SIMPLE

            cte = cte_template.format(
                tree_fields_names=tree_fields_names,
                tree_fields_initial=tree_fields_initial,
                tree_fields_recursive=tree_fields_recursive,
                db_table=tree_model._meta.db_table,
                pk=pk,
                parent=parent,
                order_field=order_field,
                sep=SEPARATOR,
            )
        else:
            # Use CTE with rank table
            if db_vendor == 'postgresql':
                cte_template = self.CTE_POSTGRESQL
            elif db_vendor == 'mysql':
                cte_template = self.CTE_MYSQL
            else:
                cte_template = self.CTE_SQLITE

            rank_table = self.get_rank_table()

            cte = cte_template.format(
                tree_fields_columns=tree_fields_columns,
                tree_fields_names=tree_fields_names,
                tree_fields_initial=tree_fields_initial,
                tree_fields_recursive=tree_fields_recursive,
                rank_table=rank_table,
                pk=pk,
                parent=parent,
                sep=SEPARATOR,
            )

        # Get the original SQL
        sql, params = super().as_sql(*args, **kwargs)

        # Prepend the CTE
        full_sql = f'{cte} {sql}'

        return full_sql, params

    def get_converters(self, expressions):
        """
        Get converters for the tree fields to handle array conversion.
        """
        converters = []

        for expression in expressions:
            # Check if this is a tree field that needs conversion
            if hasattr(expression, 'alias'):
                if expression.alias in ('tree_path', 'tree_ordering'):
                    # These fields need the separator converter
                    converters.append(converter)
                else:
                    converters.append(None)
            else:
                converters.append(None)

        return converters


def converter(value, expression, connection, context=None):
    # context can be removed as soon as we only support Django>=2.0
    if isinstance(value, str):
        # MySQL/MariaDB and sqlite3 do not support arrays. Split the value on
        # the ASCII unit separator (chr(31)).
        # NOTE: The representation of array is NOT part of the API.
        value = value.split(SEPARATOR)[1:-1]

    try:
        # Either all values are convertible to int or don't bother
        return [int(v) for v in value]  # Maybe Field.to_python()?
    except ValueError:
        return value
