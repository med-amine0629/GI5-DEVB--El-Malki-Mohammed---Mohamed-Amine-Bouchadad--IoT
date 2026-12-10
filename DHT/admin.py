from django.contrib import admin
from DHT import models

# Register your models here.
admin.site.register(models.Dht11)


@admin.register(models.Operator)
class OperatorAdmin(admin.ModelAdmin):
    list_display = ('level', 'name', 'telegram_username')


class CommentInline(admin.TabularInline):
    model = models.Comment
    extra = 0


@admin.register(models.Incident)
class IncidentAdmin(admin.ModelAdmin):
    list_display = ('id', 'start', 'end', 'alert_count', 'max_temp', 'level')
    inlines = [CommentInline]
