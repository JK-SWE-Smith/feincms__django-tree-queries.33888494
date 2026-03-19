from django import forms


class TreeNodeIndentedLabels:

    def __init__(self, queryset, *args, **kwargs):
        """TODO: Implement this function"""
        self.queryset = queryset
        super().__init__(*args, **kwargs)

    def label_from_instance(self, obj):
        """TODO: Implement this function"""
        # Get the depth of the node in the tree
        # Common attributes: level (django-mptt), depth, or calculate from ancestors
        depth = getattr(obj, 'level', getattr(obj, 'depth', 0))
        
        # Create indentation using '--' repeated by depth
        indent = '---' * depth
        
        return f"{indent} {obj.__str__()}"


class TreeNodeChoiceField(TreeNodeIndentedLabels, forms.ModelChoiceField):
    pass


class TreeNodeMultipleChoiceField(
    TreeNodeIndentedLabels, forms.ModelMultipleChoiceField
):
    pass
