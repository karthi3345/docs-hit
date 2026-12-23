from django.contrib import admin

from .models import ContactMessage


@admin.register(ContactMessage)
class ContactMessageAdmin(admin.ModelAdmin):
    list_display = ('name', 'email', 'topic', 'created_at', 'handled')
    list_filter = ('handled', 'topic')
    list_editable = ('handled',)
    search_fields = ('name', 'email', 'message')
    readonly_fields = ('created_at',)
