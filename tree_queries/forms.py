from django import forms


class TreeNodeIndentedLabels:
    def __init__(self, queryset, *args, **kwargs):
        if hasattr(queryset, "with_tree_fields"):
            queryset = queryset.with_tree_fields()
        if "label_from_instance" in kwargs:
            self.label_from_instance = kwargs.pop("label_from_instance")
        super().__init__(queryset, *args, **kwargs)

    def label_from_instance(self, obj):
        """Return a label for the given object, with indentation based on tree level."""
        if hasattr(obj, 'indentation'):
            return f"{obj.indentation}{obj}"
        return str(obj)


class TreeNodeChoiceField(TreeNodeIndentedLabels, forms.ModelChoiceField):
    pass


class TreeNodeMultipleChoiceField(
    TreeNodeIndentedLabels, forms.ModelMultipleChoiceField
):
    pass
