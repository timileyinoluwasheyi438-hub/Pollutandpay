from django.contrib import admin
from .models import Declaration

@admin.register(Declaration)
class DeclarationAdmin(admin.ModelAdmin):
    list_display = ("ref", "user", "category", "quantity", "levy", "status", "created")
    list_filter = ("status", "category")
    search_fields = ("ref", "user__email", "facility")

from .models import  State, Article


@admin.register(State)
class StateAdmin(admin.ModelAdmin):
    list_display = ("name", "active", "order")


@admin.register(Article)
class ArticleAdmin(admin.ModelAdmin):
    list_display = ("title", "kind", "state", "date", "published")
    list_filter = ("kind", "state", "published")
    search_fields = ("title", "summary")