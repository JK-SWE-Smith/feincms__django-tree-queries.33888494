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
    list_display = ['collapse_column', 'indented_title', 'move_column']
    list_display_links = ['indented_title']

    def check(self, **kwargs):
        """Check that position_field refers to an existing field if set."""
        errors = super().check(**kwargs)
        if self.position_field:
            if self.position_field not in [f.name for f in self.model._meta.get_fields()]:
                errors.append(
                    checks.Error(
                        f"position_field '{self.position_field}' does not exist on {self.model._meta.label}.",
                        id='tree_admin.E001',
                    )
                )
        return errors

    @csrf_protect_m
    def changelist_view(self, request, **kwargs):
        """Show the tree, taking into account which nodes should be expanded."""
        # Pass expanded nodes to the template
        expanded = set(map(int, request.GET.getlist("expanded")))
        request.expanded = expanded
        return super().changelist_view(request, **kwargs)

    def tree_admin_context(self, request):
        """Context for the tree admin templates."""
        expanded = set(map(int, request.GET.getlist("expanded")))
        return {
            "expanded": expanded,
        }

    def get_queryset(self, request):
        """Return the queryset ordered by tree fields."""
        qs = super().get_queryset(request)
        return qs.with_tree_fields().order_by("tree_path")

    @display(description='')
    def collapse_column(self, instance):
        """Show a collapse or expand icon if the node has children."""
        if instance.children.exists():
            expanded = getattr(self, '_expanded', set())
            # We can't easily access request here, so we use a class-level cache
            # This will be set in tree_admin_context
            return format_html(
                '<a class="collapse-toggle" data-id="{}" href="?expanded={}">{}</a>',
                instance.pk,
                instance.pk if instance.pk not in expanded else '',
                '▼' if instance.pk in expanded else '▶'
            )
        return ''
    collapse_column.allow_tags = True

    def indented_title(self, instance, *, ellipsize=True):
        """
        Use Unicode box-drawing characters to visualize the tree hierarchy.
        """
        depth = instance.tree_depth
        title = str(instance)
        
        if ellipsize and len(title) > 50:
            title = title[:47] + "..."
        
        # Build the indentation using box-drawing characters
        if depth == 0:
            return format_html('<span>{}</span>', title)
        
        # Get path components to determine branch characters
        path = instance.tree_path
        prefix = ""
        
        # tree_path format is like "0001", "00010001", etc.
        # Each level has 4 characters
        for i in range(depth):
            level_path = path[(i * 4):((i + 1) * 4)]
            if i == depth - 1:
                # Last level - this is the current node
                if instance.children.exists():
                    prefix += "├─ "
                else:
                    prefix += "└─ "
            else:
                # Check if this is the last child at this level
                next_level_path = path[((i + 1) * 4):((i + 2) * 4)]
                if level_path >= next_level_path:
                    prefix += "    "  # Continuation line
                else:
                    prefix += "│   "  # Vertical line
        
        return format_html('<span>{}</span>', prefix + title)
    indented_title.short_description = _('title')

    @admin.display(description=_('move'))
    def move_column(self, instance):
        """
        Show a ``move`` link which leads to a separate page where the move
        destination may be selected.
        """
        return format_html(
            '<a href="{}">{}</a>',
            self.get_move_url(instance),
            _("move"),
        )
    move_column.allow_tags = True

    def get_move_url(self, obj=None):
        """Get the URL for moving a node."""
        if obj is None:
            return "move/"
        return f"move/{obj.pk}/"

    def get_urls(self):
        """
        Add our own ``move`` view.
        """
        urls = super().get_urls()
        info = self.model._meta.app_label, self.model._meta.model_name
        return [
            path("move/", self.move_node_view, name="%s_%s_move" % info),
            path("move/<path:object_id>/", self.move_node_view, name="%s_%s_move" % info),
        ] + urls

    def move_node_view(self, request, object_id=None):
        """View for moving a node."""
        if request.method == "POST":
            # Process the move
            obj = self.get_object(request, object_id)
            if obj is None:
                return self._get_obj_does_not_exist_redirect(request, object_id, self.opts)
            
            form = MoveNodeForm(request.POST, modeladmin=self, request=request)
            if form.is_valid():
                result = form.process()
                if result == "ok":
                    return self.response_change(request, obj)
                # If there was an error, fall through to show the form again
            
            return self.action_form_view(request, obj, form_class=MoveNodeForm, title=_("Move node"))
        else:
            # Show the move form
            obj = self.get_object(request, object_id)
            if obj is None:
                return self._get_obj_does_not_exist_redirect(request, object_id, self.opts)
            
            initial = {"move": obj.pk}
            form = MoveNodeForm(initial=initial, modeladmin=self, request=request)
            return self.action_form_view(request, obj, form_class=MoveNodeForm, title=_("Move node"))

    def action_form_view(self, request, obj, *, form_class, title):
        """View for rendering an action form."""
        form = form_class(modeladmin=self, request=request)
        return self.render_action_form(request, form, title=title, obj=obj)

    def render_action_form(self, request, form, *, title, obj):
        """Render the action form."""
        opts = self.model._meta
        preserved_filters = self.get_preserved_filters(request)
        
        context = {
            **self.admin_site.each_context(request),
            "title": title,
            "object": obj,
            "form": form,
            "opts": opts,
            "preserved_filters": preserved_filters,
            "is_popup": False,
            "has_view_permission": self.has_view_permission(request, obj),
            "has_change_permission": self.has_change_permission(request, obj),
        }
        
        return HttpResponse(
            helpers.render_form_contextless(form, context)
        )


class MoveNodeForm(forms.Form):
    def __init__(self, *args, **kwargs):
        self.modeladmin = kwargs.pop("modeladmin")
        self.request = kwargs.pop("request")
        super().__init__(*args, **kwargs)

        self.fields["move"] = forms.ModelChoiceField(
            queryset=self.modeladmin.get_queryset(self.request)
        )
        self.fields["relative_to"] = forms.ModelChoiceField(
            queryset=self.modeladmin.get_queryset(self.request), required=False
        )
        positions = (
            MOVE_POSITIONS
            if self.modeladmin.position_field
            else MOVE_POSITIONS_PARENT_ONLY
        )
        # Always allow "root" position even if not shown in dropdown (handled by separate button)
        all_choices = list(positions.items())
        if ("root", _("to root")) not in all_choices:
            all_choices.append(("root", _("to root")))

        self.fields["position"] = forms.ChoiceField(choices=all_choices)

    def clean(self):
        cleaned_data = super().clean()
        position = cleaned_data.get("position")
        relative_to = cleaned_data.get("relative_to")

        # relative_to is required for all positions except "root"
        if position != "root" and not relative_to:
            raise forms.ValidationError(
                _("A target node is required for this move position.")
            )

        return cleaned_data

    def process(self):
        if not self.is_valid():
            messages.error(self.request, _("Invalid node move request."))
            messages.error(self.request, str(self.errors))
            return "error"

        move = self.cleaned_data["move"]
        relative_to = self.cleaned_data["relative_to"]
        position = self.cleaned_data["position"]

        if position == "root":
            move.parent = None
            siblings_qs = move.__class__._default_manager.filter(parent=None)
        elif position in {"first-child", "last-child"} or position == "child":
            move.parent = relative_to
            siblings_qs = relative_to.children
        else:
            move.parent = relative_to.parent
            siblings_qs = relative_to.__class__._default_manager.filter(
                parent=relative_to.parent
            )

        try:
            # All fields of model are not in this form
            move.full_clean(exclude=[f.name for f in move._meta.get_fields()])
        except ValidationError as exc:
            messages.error(
                self.request,
                _("Error while validating the new position of '{}'.").format(move),
            )
            messages.error(self.request, str(exc))
            return "error"

        position_field = self.modeladmin.position_field

        if position == "before" and position_field:
            siblings_qs.filter(**{
                f"{position_field}__gte": getattr(relative_to, position_field)
            }).update(**{position_field: F(position_field) + 10})
            setattr(move, position_field, getattr(relative_to, position_field))
            move.save()

        elif position == "after" and position_field:
            siblings_qs.filter(**{
                f"{position_field}__gt": getattr(relative_to, position_field)
            }).update(**{position_field: F(position_field) + 10})
            setattr(move, position_field, getattr(relative_to, position_field) + 10)
            move.save()

        elif position == "first-child" and position_field:
            siblings_qs.update(**{position_field: F(position_field) + 10})
            setattr(move, position_field, 10)
            move.save()

        elif position == "last-child" and position_field:
            setattr(
                move, position_field, 0
            )  # Let model's save method handle the position
            move.save()

        elif position in {"child", "root"}:
            # Parent already set above, just save
            if position_field and position == "root":
                setattr(move, position_field, 0)  # Let model handle positioning
            move.save()

        else:  # pragma: no cover
            pass

        messages.success(
            self.request,
            _("Node '{}' has been moved to its new position.").format(move),
        )
        return "ok"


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
