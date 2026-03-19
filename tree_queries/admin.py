import json

from django import forms
from django.conf import settings
from django.contrib import admin, messages
from django.contrib.admin import ModelAdmin, SimpleListFilter, display, helpers
from django.contrib.admin.options import (
    IncorrectLookupParameters,
    csrf_protect_m,
)
from django.core import checks
from django.core.exceptions import ValidationError
from django.db.models import F
from django.http import HttpResponse
from django.urls import path
from django.utils.html import format_html, format_html_join, mark_safe
from django.utils.translation import gettext_lazy as _


__all__ = (
    "TreeAdmin",
    "AncestorFilter",
)


MOVE_POSITIONS = {
    "before": _("before"),
    "first-child": _("as first child"),
    "last-child": _("as last child"),
    "after": _("after"),
}

# Positions available when we don't control sibling ordering
MOVE_POSITIONS_PARENT_ONLY = {
    "child": _("as child"),
}


class TreeAdmin(ModelAdmin):
    """
    Position field configuration. Set to the name of the field used for positioning
    siblings, or None if no position field exists or if positioning is not controllable.
    """

    position_field = None

    """
    ``ModelAdmin`` subclass for managing models using `django-tree-queries
    <https://github.com/matthiask/django-tree-queries>`_ trees.

    Shows the tree's hierarchy and adds a view to move nodes around. To use
    this class the three columns ``collapse_column``, ``indented_title`` and
    ``move_column`` should be added to subclasses ``list_display``::

        class NodeAdmin(TreeAdmin):
            list_display = [*TreeAdmin.list_display, ...]
            # This is the default:
            # list_display_links = ["indented_title"]

        admin.site.register(Node, NodeAdmin)
    """

    list_display = ["collapse_column", "indented_title", "move_column"]
    list_display_links = ["indented_title"]

    def check(self, **kwargs):
        errors = super().check(**kwargs)
        if "tree_queries" not in settings.INSTALLED_APPS:
            errors.append(
                checks.Error(
                    '"tree_queries" must be in INSTALLED_APPS.',
                    obj=self.__class__,
                    id="tree_queries.E001",
                )
            )
        return errors

    @csrf_protect_m
    def changelist_view(self, request, **kwargs):
        from js_asset.js import JS  # noqa: PLC0415

        response = super().changelist_view(request, **kwargs)
        if not hasattr(response, "context_data"):
            return response
        context = self.tree_admin_context(request)
        response.context_data["media"] += forms.Media(
            css={
                "all": [
                    "tree_queries/tree_admin.css",
                ]
            },
            js=[
                JS(
                    "tree_queries/tree_admin.js",
                    {"id": "tree-admin-context", "data-context": json.dumps(context)},
                ),
            ],
        )
        return response

    def tree_admin_context(self, request):
        return {
            "initiallyCollapseDepth": 1,
        }

    def get_queryset(self, request):
        return self.model._default_manager.with_tree_fields()

    @display(description="")
    def collapse_column(self, instance):
        return format_html(
            '<div class="collapse-toggle collapse-hide" data-pk="{}" data-tree-depth="{}"></div>',
            instance.pk,
            instance.tree_depth,
        )

    def indented_title(self, instance, *, ellipsize=True):
        """
        Use Unicode box-drawing characters to visualize the tree hierarchy.
        """
        box_drawing = []
        for _i in range(instance.tree_depth - 1):
            box_drawing.append('<i class="l"></i>')
        if instance.tree_depth > 0:
            box_drawing.append('<i class="a"></i>')

        return format_html(
            '<div class="box">'
            '<div class="box-drawing">{}</div>'
            '<div class="box-text{}" style="text-indent:{}px">{}</div>'
            "</div>",
            mark_safe("".join(box_drawing)),
            " ellipsize" if ellipsize else "",
            instance.tree_depth * 30,
            instance,
        )

    indented_title.short_description = _("title")

    @admin.display(description=_("move"))
    def move_column(self, instance):
        """
        Show a ``move`` link which leads to a separate page where the move
        destination may be selected.
        """
        positions = (
            MOVE_POSITIONS if self.position_field else MOVE_POSITIONS_PARENT_ONLY
        )
        options = format_html_join(
            "", '<option value="{}">{}</option>', positions.items()
        )

        # Add "to root" button for models without controllable positioning
        # Only show for nodes that aren't already at root level
        root_button = ""
        if not self.position_field and instance.parent_id is not None:
            root_button = format_html(
                '<button class="move-to-root" type="button" data-pk="{}" title="{}">'
                '<span class="tree-icon"></span>'
                "</button>",
                instance.pk,
                _("Move '{}' to root level").format(instance),
            )

        return format_html(
            """\
<div class="move-controls">
<button class="move-cut" type="button" data-pk="{}" title="{}">
  <span class="tree-icon"></span>
</button>
{}
<select class="move-paste" data-pk="{}" title="{}">
  <option value="">---</option>
  {}
</select>
</div>
""",
            instance.pk,
            _("Move '{}' to a new location").format(instance),
            root_button,
            instance.pk,
            _("Choose new location"),
            options,
        )

    def get_urls(self):
        """
        Add our own ``move`` view.
        """

        return [
            path(
                "move-node/",
                self.admin_site.admin_view(self.move_node_view),
            ),
        ] + super().get_urls()

    def move_node_view(self, request):
        kw = {"request": request, "modeladmin": self}
        form = MoveNodeForm(request.POST, **kw)
        return HttpResponse(form.process())

    def action_form_view(self, request, obj, *, form_class, title):
        kw = {"request": request, "obj": obj, "modeladmin": self}
        form = form_class(request.POST if request.method == "POST" else None, **kw)
        if form.is_valid():
            return form.process()
        return self.render_action_form(request, form, title=title, obj=obj)

    def render_action_form(self, request, form, *, title, obj):
        adminform = helpers.AdminForm(
            form,
            [
                (None, {"fields": form.fields.keys()})
            ],  # list(self.get_fieldsets(request, obj)),
            {},  # self.get_prepopulated_fields(request, obj),
            (),  # self.get_readonly_fields(request, obj),
            model_admin=self,
        )
        media = self.media + adminform.media

        context = dict(
            self.admin_site.each_context(request),
            title=title,
            object_id=obj.pk,
            original=obj,
            adminform=adminform,
            errors=helpers.AdminErrorList(form, ()),
            preserved_filters=self.get_preserved_filters(request),
            media=media,
            is_popup=False,
            inline_admin_formsets=[],
            save_as_new=False,
            show_save_and_add_another=False,
            show_save_and_continue=False,
            show_delete=False,
        )

        response = self.render_change_form(
            request, context, add=False, change=True, obj=obj
        )

        # Suppress the rendering of the "save and add another" button.
        response.context_data["has_add_permission"] = False
        return response


class MoveNodeForm(forms.Form):
    """
    Form for moving a tree node to a new position.
    """

    position = forms.ChoiceField(choices=[], required=True)
    pk = forms.IntegerField(required=True, widget=forms.HiddenInput)
    parent = forms.IntegerField(required=False, widget=forms.HiddenInput)

    def __init__(self, *args, **kwargs):
        self.modeladmin = kwargs.pop("modeladmin")
        super().__init__(*args, **kwargs)
        
        # Set position choices based on whether position_field exists
        if self.modeladmin.position_field:
            self.fields["position"].choices = [
                (key, value) for key, value in MOVE_POSITIONS.items()
            ]
        else:
            self.fields["position"].choices = [
                (key, value) for key, value in MOVE_POSITIONS_PARENT_ONLY.items()
            ]

    def clean(self):
        cleaned_data = super().clean()
        
        pk = cleaned_data.get("pk")
        position = cleaned_data.get("position")
        parent = cleaned_data.get("parent")
        
        if not pk or not position:
            return cleaned_data
        
        # Get the node being moved
        try:
            node = self.modeladmin.model._default_manager.get(pk=pk)
        except self.modeladmin.model.DoesNotExist:
            raise forms.ValidationError(_("Node not found."))
        
        # Validate position
        if self.modeladmin.position_field:
            valid_positions = MOVE_POSITIONS.keys()
        else:
            valid_positions = MOVE_POSITIONS_PARENT_ONLY.keys()
        
        if position not in valid_positions:
            raise forms.ValidationError(_("Invalid position."))
        
        # Get target node if specified
        target_node = None
        if parent:
            try:
                target_node = self.modeladmin.model._default_manager.get(pk=parent)
            except self.modeladmin.model.DoesNotExist:
                raise forms.ValidationError(_("Target node not found."))
        
        # Prevent node from being moved to itself or its descendants
        if target_node:
            if target_node.pk == node.pk:
                raise forms.ValidationError(_("Cannot move a node to itself."))
            if hasattr(node, 'descendants') and node.descendants(include_self=True).filter(pk=target_node.pk).exists():
                raise forms.ValidationError(_("Cannot move a node to its own descendant."))
        
        cleaned_data["node"] = node
        cleaned_data["target_node"] = target_node
        
        return cleaned_data

    def process(self):
        """
        Process the form and move the node to the new position.
        Returns an HttpResponse with the result.
        """
        if not self.is_valid():
            return HttpResponse(
                json.dumps({"success": False, "errors": self.errors}),
                content_type="application/json",
                status=400,
            )
        
        cleaned_data = self.clean()
        node = cleaned_data["node"]
        position = cleaned_data["position"]
        target_node = cleaned_data.get("target_node")
        
        try:
            if self.modeladmin.position_field:
                # Move with position control
                self._move_with_position(node, position, target_node)
            else:
                # Move without position control (just change parent)
                self._move_without_position(node, target_node)
            
            return HttpResponse(
                json.dumps({"success": True}),
                content_type="application/json",
            )
        except Exception as e:
            return HttpResponse(
                json.dumps({"success": False, "errors": [str(e)]}),
                content_type="application/json",
                status=400,
            )

    def _move_with_position(self, node, position, target_node):
        """
        Move node with position field control.
        """
        if position == "first-child":
            node.parent = target_node
            node.save()
            # Set as first child by updating position
            if self.modeladmin.position_field:
                first_sibling = node.get_siblings().filter(
                    **{f"{self.modeladmin.position_field}__isnull": False}
                ).order_by(self.modeladmin.position_field).first()
                if first_sibling:
                    setattr(node, self.modeladmin.position_field, getattr(first_sibling, self.modeladmin.position_field))
                    node.save()
        elif position == "last-child":
            node.parent = target_node
            node.save()
            # Set as last child
            if self.modeladmin.position_field:
                last_sibling = node.get_siblings().order_by(f"-{self.modeladmin.position_field}").first()
                if last_sibling:
                    setattr(node, self.modeladmin.position_field, getattr(last_sibling, self.modeladmin.position_field) + 1)
                    node.save()
        elif position == "before":
            if target_node:
                node.parent = target_node.parent
                node.save()
                if self.modeladmin.position_field:
                    target_pos = getattr(target_node, self.modeladmin.position_field)
                    setattr(node, self.modeladmin.position_field, target_pos)
                    node.save()
                    # Shift siblings
                    node.get_siblings().filter(
                        **{f"{self.modeladmin.position_field}__gte": target_pos}
                    ).update(
                        **{self.modeladmin.position_field: F(self.modeladmin.position_field) + 1}
                    )
        elif position == "after":
            if target_node:
                node.parent = target_node.parent
                node.save()
                if self.modeladmin.position_field:
                    target_pos = getattr(target_node, self.modeladmin.position_field)
                    setattr(node, self.modeladmin.position_field, target_pos + 1)
                    node.save()
                    # Shift siblings
                    node.get_siblings().filter(
                        **{f"{self.modeladmin.position_field}__gt": target_pos}
                    ).update(
                        **{self.modeladmin.position_field: F(self.modeladmin.position_field) + 1}
                    )

    def _move_without_position(self, node, target_node):
        """
        Move node without position field control (just change parent).
        """
        if target_node:
            node.parent = target_node
        else:
            # Move to root
            node.parent = None
        node.save()


class AncestorFilter(SimpleListFilter):
    """
    Only show the subtree of an ancestor

    By default, the first two levels are shown in the ``list_filter`` sidebar.
    This can be changed by setting the ``max_depth`` class attribute to a
    different value.

    Usage::

        class NodeAdmin(TreeAdmin):
            list_display = ("indented_title", "move_column", ...)
            list_filter = ("is_active", AncestorFilter, ...)

        admin.site.register(Node, NodeAdmin)
    """

    title = _("subtree")
    parameter_name = "ancestor"
    max_depth = 1

    def indent(self, depth):
        return mark_safe("&#x251c;" * depth)

    def lookups(self, request, model_admin):
        return [
            (node.id, format_html("{} {}", self.indent(node.tree_depth), node))
            for node in model_admin.model._default_manager.with_tree_fields().extra(
                where=[f"tree_depth <= {self.max_depth}"]
            )
        ]

    def queryset(self, request, queryset):
        if self.value():
            try:
                node = queryset.model._default_manager.get(pk=self.value())
            except (TypeError, ValueError, queryset.model.DoesNotExist) as exc:
                raise IncorrectLookupParameters() from exc
            return queryset.descendants(node, include_self=True)
        return queryset
