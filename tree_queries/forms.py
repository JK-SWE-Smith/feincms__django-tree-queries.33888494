from django import forms


class TreeNodeIndentedLabels:
    def __init__(self, queryset, *args, **kwargs):
        """TODO: Implement this function"""
        super().__init__(queryset, *args, **kwargs)

    def label_from_instance(self, obj):
        depth = getattr(obj, "tree_depth", 0)
        return "{}{}".format("".join(["--- "] * depth), obj)


class TreeNodeChoiceField(forms.ModelChoiceField, TreeNodeIndentedLabels):
    pass


class TreeNodeMultipleChoiceField(
    TreeNodeIndentedLabels, forms.ModelMultipleChoiceField
):
    pass
