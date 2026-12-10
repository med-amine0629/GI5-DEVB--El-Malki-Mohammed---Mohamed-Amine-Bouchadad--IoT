from datetime import timedelta
from unittest import mock

from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from .incidents import process_measure
from .models import Comment, Dht11, Incident, Operator


def measure(temp, hum=50.0):
    m = Dht11.objects.create(temp=temp, hum=hum)
    process_measure(m)
    return m


@override_settings(TELEGRAM_TOKEN='', TELEGRAM_CHAT_ID='')
class IncidentLogicTests(TestCase):
    def test_default_operators_exist(self):
        self.assertEqual(list(Operator.objects.values_list('level', flat=True)), [1, 2, 3])

    def test_in_range_creates_no_incident(self):
        measure(5.0)
        self.assertFalse(Incident.objects.exists())

    def test_bounds_are_inside_range(self):
        measure(2.0)
        measure(8.0)
        self.assertFalse(Incident.objects.exists())

    def test_out_of_range_opens_incident_and_invites_level_1(self):
        measure(9.5)
        incident = Incident.objects.get()
        self.assertTrue(incident.is_open)
        self.assertEqual(incident.alert_count, 1)
        self.assertEqual(incident.level, 1)
        self.assertEqual(incident.comments.count(), 1)
        self.assertIn('niveau 1', incident.comments.get().text)

    def test_escalation_at_4_and_7(self):
        levels = []
        for _ in range(8):
            measure(10.0)
            levels.append(Incident.objects.get().level)
        self.assertEqual(levels, [1, 1, 1, 2, 2, 2, 3, 3])
        self.assertEqual(Incident.objects.get().alert_count, 8)
        self.assertEqual(Comment.objects.count(), 3)  # une invitation par niveau

    def test_min_max_and_close(self):
        measure(9.0)
        measure(12.0)
        measure(1.0)
        measure(5.0)
        incident = Incident.objects.get()
        self.assertEqual((incident.max_temp, incident.min_temp), (12.0, 1.0))
        self.assertFalse(incident.is_open)
        self.assertIn('clôturé', incident.comments.last().text)

    def test_new_incident_after_close(self):
        measure(10.0)
        measure(5.0)
        measure(10.0)
        self.assertEqual(Incident.objects.count(), 2)
        self.assertEqual(Incident.objects.filter(end__isnull=True).count(), 1)

    @override_settings(TELEGRAM_TOKEN='token', TELEGRAM_CHAT_ID='-100')
    @mock.patch('DHT.incidents.requests.post')
    def test_telegram_sent_on_invitation(self, post):
        measure(10.0)
        measure(10.0)
        self.assertEqual(post.call_count, 1)  # le 2e relevé n'invite personne
        self.assertIn('Incident #', post.call_args.kwargs['data']['text'])

    @override_settings(TELEGRAM_TOKEN='token', TELEGRAM_CHAT_ID='-100')
    @mock.patch('DHT.incidents.requests.post', side_effect=__import__('requests').ConnectionError)
    def test_telegram_failure_does_not_break_api(self, post):
        res = self.client.post('/api/post', {'temp': 15.0, 'hum': 40.0}, content_type='application/json')
        self.assertEqual(res.status_code, 201)
        self.assertEqual(Incident.objects.get().alert_count, 1)


@override_settings(TELEGRAM_TOKEN='', TELEGRAM_CHAT_ID='')
class ApiAndPagesTests(TestCase):
    def test_http_post_triggers_incident(self):
        res = self.client.post('/api/post', {'temp': 9.0, 'hum': 40.0}, content_type='application/json')
        self.assertEqual(res.status_code, 201)
        self.assertTrue(Incident.objects.filter(end__isnull=True).exists())

    def test_status_without_data_is_stale(self):
        data = self.client.get('/api/status').json()
        self.assertIsNone(data['last'])
        self.assertTrue(data['stale'])

    def test_status_reports_stale_and_incident(self):
        m = measure(10.0)
        Dht11.objects.filter(pk=m.pk).update(dt=timezone.now() - timedelta(minutes=21))
        data = self.client.get('/api/status').json()
        self.assertTrue(data['stale'])
        self.assertEqual(data['incident']['alert_count'], 1)

    def test_history_and_csv(self):
        measure(4.0, 40.0)
        measure(6.0, 60.0)
        today = timezone.localdate().isoformat()
        data = self.client.get('/api/history', {'date': today}).json()
        self.assertEqual(data['stats']['count'], 2)
        self.assertEqual(data['stats']['temp_avg'], 5.0)
        self.assertEqual(sum(h['count'] for h in data['hours']), 2)

        res = self.client.get('/api/export.csv', {'date': today})
        self.assertEqual(res['Content-Type'], 'text/csv; charset=utf-8')
        lines = res.content.decode().strip().splitlines()
        self.assertEqual(lines[0], 'id,date_heure,temperature_c,humidite_pct')
        self.assertEqual(len(lines), 3)

    def test_invalid_dates(self):
        for value in ('hier', '2026-02-30'):
            self.assertEqual(self.client.get('/api/history', {'date': value}).status_code, 400)
            self.assertEqual(self.client.get('/api/export.csv', {'date': value}).status_code, 400)

    def test_only_invited_operator_can_comment(self):
        measure(10.0)  # niveau 1 invité
        incident = Incident.objects.get()
        url = reverse('incident', args=[incident.pk])
        op1, op2 = Operator.objects.get(level=1), Operator.objects.get(level=2)

        res = self.client.post(url, {'author': op2.pk, 'text': 'je regarde'})
        self.assertEqual(res.status_code, 400)
        self.assertFalse(incident.comments.filter(author=op2).exists())

        res = self.client.post(url, {'author': op1.pk, 'text': 'porte du frigo fermée'})
        self.assertRedirects(res, url)
        self.assertTrue(incident.comments.filter(author=op1).exists())

    def test_pages_render(self):
        measure(10.0)
        incident = Incident.objects.get()
        for url in ('/', '/incidents/', f'/incidents/{incident.pk}/'):
            self.assertEqual(self.client.get(url).status_code, 200, url)
        self.assertContains(self.client.get('/incidents/'), 'En cours')
