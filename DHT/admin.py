from django.contrib import admin
from DHT import models

# Register your models here.
admin.site.register([models.Dht11, models.Operateur])


class CommentInline(admin.TabularInline):
    model = models.Comment
    extra = 0


@admin.register(models.Incident)
class IncidentAdmin(admin.ModelAdmin):
    list_display = ('id', 'debut', 'fin', 'en_cours', 'alert_count', 'temperature_max', 'ack1', 'ack2', 'ack3')
    inlines = [CommentInline]
