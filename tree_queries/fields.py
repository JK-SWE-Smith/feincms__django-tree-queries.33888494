from django.db import models

from tree_queries.forms import TreeNodeChoiceField


class TreeNodeForeignKey(models.ForeignKey):
    def deconstruct(self):
        name, _path, args, kwargs = super().deconstruct()
        return (name, "django.db.models.ForeignKey", args, kwargs)

    def formfield(self, **kwargs):
        """TODO: Implement this function"""
        kwargs.setdefault('form', TreeNodeChoiceField)
        return super().formfield(**kwargs)
