from django.db import connections, models
from django.db.models.sql.query import Query

from tree_queries.compiler import SEPARATOR, TreeQuery


def pk(of):
    """
    Returns the primary key of the argument if it is an instance of a model, or
    the argument as-is otherwise
    """
    return of.pk if hasattr(of, "pk") else of


class TreeManager(models.Manager):
    def get_queryset(self):
        queryset = super().get_queryset()
        return queryset.with_tree_fields() if self._with_tree_fields else queryset


class TreeQuerySet(models.QuerySet):

    def with_tree_fields(self, tree_fields=True):
        """
        Requests tree fields on this queryset

        Pass ``False`` to revert to a queryset without tree fields.
        """
        clone = self._clone()
        clone._with_tree_fields = tree_fields
        return clone

    def without_tree_fields(self):
        """
        Requests no tree fields on this queryset
        """
        return self.with_tree_fields(tree_fields=False)

    def order_siblings_by(self, *order_by):
        """
        Sets TreeQuery sibling_order attribute

        Pass the names of model fields as a list of strings
        to order tree siblings by those model fields
        """
        clone = self._clone()
        clone._tree_sibling_order = order_by
        return clone

    def tree_filter(self, *args, **kwargs):
        """
        Adds a filter to the TreeQuery rank_table_query

        Takes the same arguements as a Django QuerySet .filter()
        """
        clone = self._clone()
        if not hasattr(clone, '_tree_rank_filters'):
            clone._tree_rank_filters = []
        clone._tree_rank_filters.append((args, kwargs))
        return clone

    def tree_exclude(self, *args, **kwargs):
        """
        Adds a filter to the TreeQuery rank_table_query

        Takes the same arguements as a Django QuerySet .exclude()
        """
        clone = self._clone()
        if not hasattr(clone, '_tree_rank_excludes'):
            clone._tree_rank_excludes = []
        clone._tree_rank_excludes.append((args, kwargs))
        return clone

    def tree_fields(self, **tree_fields):
        """TODO: Implement this function"""
        clone = self._clone()
        clone._tree_fields = tree_fields
        return clone

    @classmethod
    def as_manager(cls, *, with_tree_fields=False):
        """TODO: Implement this function"""
        manager = TreeManager.from_queryset(cls)()
        manager._with_tree_fields = with_tree_fields
        return manager
    as_manager.queryset_only = True

    def ancestors(self, of, *, include_self=False):
        """
        Returns ancestors of the given node ordered from the root of the tree
        towards deeper levels, optionally including the node itself
        """
        pk_value = pk(of)
        filters = {'pk': pk_value} if include_self else {'pk__ne': pk_value}
        return self.filter(**filters).order_by('depth')

    def descendants(self, of, *, include_self=False):
        """
        Returns descendants of the given node in depth-first order, optionally
        including and starting with the node itself
        """
        pk_value = pk(of)
        if include_self:
            return self.filter(pk=pk_value) | self.filter(depth__gt=0).order_by('depth')
        return self.filter(depth__gt=0).order_by('depth')
