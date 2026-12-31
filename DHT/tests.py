from datetime import timedelta
from unittest import mock

import requests
from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from .models import Comment, Dht11, Incident, Operateur
from . import prevision
from .services import traiter_mesure

User = get_user_model()

# Plage utilisée par les scénarios de test, indépendante du réglage du site
PLAGE_TEST = {'COLD_CHAIN_MIN_TEMP': 2.0, 'COLD_CHAIN_MAX_TEMP': 8.0}

# Hachage rapide, uniquement pour les tests
HASHERS_TEST = ['django.contrib.auth.hashers.MD5PasswordHasher']


def mesure(temp, hum=50.0):
    m = Dht11.objects.create(temp=temp, hum=hum)
    traiter_mesure(m)
    return m


def creer_operateurs():
    """Trois comptes (tech, manager, ceo) avec leur profil. Mot de passe de test : 'secret-test'."""
    for username, role in (("tech", "TECH"), ("manager", "MANAGER"), ("ceo", "CEO")):
        user = User.objects.create_user(username, password="secret-test", first_name=username.capitalize())
        Operateur.objects.create(user=user, role=role, telephone="0600000000")


@override_settings(TELEGRAM_TOKEN='', TELEGRAM_CHAT_ID='', PASSWORD_HASHERS=HASHERS_TEST)
@override_settings(**PLAGE_TEST)
class IncidentModelTests(TestCase):
    def test_cloturer_calcule_la_duree(self):
        debut = timezone.now()
        i = Incident.objects.create(debut=debut, temperature_min=9, temperature_max=9)
        self.assertEqual((i.en_cours, i.ack1, i.fin), (True, False, None))
        i.cloturer(debut + timedelta(minutes=20))
        self.assertFalse(i.en_cours)
        self.assertEqual(i.duree, timedelta(minutes=20))

    def test_cloturer_deux_fois_ne_change_rien(self):
        debut = timezone.now()
        i = Incident.objects.create(debut=debut, temperature_min=9, temperature_max=9)
        i.cloturer(debut + timedelta(minutes=5))
        i.cloturer(debut + timedelta(minutes=50))
        self.assertEqual(i.duree, timedelta(minutes=5))

    def test_un_seul_profil_par_role(self):
        creer_operateurs()
        autre = User.objects.create_user("autre", password="x")
        with self.assertRaises(Exception):
            Operateur.objects.create(user=autre, role="TECH", telephone="0")


@override_settings(TELEGRAM_TOKEN='', TELEGRAM_CHAT_ID='', PASSWORD_HASHERS=HASHERS_TEST)
@override_settings(**PLAGE_TEST)
class DetectionTests(TestCase):
    """Séquence de validation du TP (partie C) + escalade."""

    def test_sequence_du_tp(self):
        mesure(5.0)
        self.assertEqual(Incident.objects.count(), 0)

        mesure(9.0)
        i = Incident.objects.get()
        self.assertEqual((i.temperature_min, i.temperature_max, i.en_cours), (9.0, 9.0, True))

        mesure(11.0)
        i.refresh_from_db()
        self.assertEqual((Incident.objects.count(), i.temperature_max), (1, 11.0))

        mesure(1.0)
        i.refresh_from_db()
        self.assertEqual((Incident.objects.count(), i.temperature_min), (1, 1.0))

        m = mesure(6.0)
        i.refresh_from_db()
        self.assertFalse(i.en_cours)
        self.assertEqual(i.fin, m.dt)
        self.assertEqual(i.duree, i.fin - i.debut)
        # la mesure normale ne compte pas dans les extrêmes
        self.assertEqual((i.temperature_min, i.temperature_max), (1.0, 11.0))

        mesure(2.0)
        mesure(8.0)
        self.assertEqual(Incident.objects.count(), 1)  # bornes incluses

        mesure(9.0)
        self.assertEqual(Incident.objects.count(), 2)
        self.assertEqual(Incident.objects.filter(en_cours=True).count(), 1)

        nouveau = Incident.objects.get(en_cours=True)
        mesure(None)
        self.assertEqual(Incident.objects.get(en_cours=True).pk, nouveau.pk)
        self.assertEqual(Incident.objects.count(), 2)

    def test_incident_ouvre_invite_le_niveau_1(self):
        creer_operateurs()
        mesure(9.5)
        incident = Incident.objects.get()
        self.assertEqual((incident.alert_count, incident.level), (1, 1))
        self.assertIn('Technical Fridge Manager (tech)', incident.comments.get().text)

    def test_escalade_aux_compteurs_4_et_7(self):
        niveaux = []
        for _ in range(8):
            mesure(10.0)
            niveaux.append(Incident.objects.get().level)
        self.assertEqual(niveaux, [1, 1, 1, 2, 2, 2, 3, 3])
        self.assertEqual(Comment.objects.count(), 3)  # une invitation par niveau

    def test_cloture_ajoute_un_message(self):
        mesure(9.0)
        mesure(5.0)
        self.assertIn('clôturé', Incident.objects.get().comments.last().text)

    @override_settings(TELEGRAM_TOKEN='token', TELEGRAM_CHAT_ID='-100')
    @mock.patch('DHT.services.requests.post')
    def test_telegram_envoye_a_chaque_invitation(self, post):
        with self.captureOnCommitCallbacks(execute=True):
            mesure(10.0)
        with self.captureOnCommitCallbacks(execute=True):
            mesure(10.0)
        self.assertEqual(post.call_count, 1)  # le 2e relevé n'invite personne
        self.assertIn('Incident #', post.call_args.kwargs['data']['text'])

    @override_settings(TELEGRAM_TOKEN='token', TELEGRAM_CHAT_ID='-100')
    @mock.patch('DHT.services.requests.post', side_effect=requests.ConnectionError)
    def test_echec_telegram_ne_casse_pas_l_api(self, post):
        with self.captureOnCommitCallbacks(execute=True):
            res = self.client.post('/api/post', {'temp': 15.0, 'hum': 40.0}, content_type='application/json')
        self.assertEqual(res.status_code, 201)
        self.assertEqual(Incident.objects.get().alert_count, 1)


@override_settings(TELEGRAM_TOKEN='', TELEGRAM_CHAT_ID='', PASSWORD_HASHERS=HASHERS_TEST)
@override_settings(**PLAGE_TEST)
class ApiTests(TestCase):
    def setUp(self):
        creer_operateurs()

    def connecte(self, username="tech"):
        self.client.force_login(User.objects.get(username=username))

    def test_capteur_peut_poster_sans_compte(self):
        res = self.client.post('/api/post', {'temp': 9.0, 'hum': 40.0}, content_type='application/json')
        self.assertEqual(res.status_code, 201)
        self.assertTrue(Incident.objects.filter(en_cours=True).exists())

    def test_post_avec_temperature_nulle_ne_change_rien(self):
        res = self.client.post('/api/post', {'temp': None, 'hum': 40.0}, content_type='application/json')
        self.assertEqual(res.status_code, 201)
        self.assertEqual(Incident.objects.count(), 0)

    def test_humidite_negative_refusee(self):
        res = self.client.post('/api/post', {'temp': 5.0, 'hum': -10.0}, content_type='application/json')
        self.assertEqual(res.status_code, 400)
        self.assertIn('hum', res.json())
        self.assertEqual(Dht11.objects.count(), 0)

    def test_valeurs_hors_limites_refusees(self):
        for payload in ({'temp': 5.0, 'hum': 100.1}, {'temp': 5.0, 'hum': 999999},
                        {'temp': 90.0, 'hum': 50.0}, {'temp': -41.0, 'hum': 50.0},
                        {'temp': 5.0, 'hum': 'abc'}, {'temp': 5.0, 'hum': True}):
            res = self.client.post('/api/post', payload, content_type='application/json')
            self.assertEqual(res.status_code, 400, payload)
        self.assertEqual(Dht11.objects.count(), 0)

    def test_bornes_de_humidite_acceptees(self):
        for hum in (0, 100):
            res = self.client.post('/api/post', {'temp': 5.0, 'hum': hum}, content_type='application/json')
            self.assertEqual(res.status_code, 201, hum)

    def test_mesure_sans_aucune_valeur_refusee(self):
        res = self.client.post('/api/post', {}, content_type='application/json')
        self.assertEqual(res.status_code, 400)

    def test_mqtt_ignore_une_humidite_invalide(self):
        from .management.commands.mqtt_subscriber import parse_measure
        self.assertEqual(parse_measure(b'{"temperature": 5, "humidity": 40}'), (5.0, 40.0))
        for payload in (b'{"temperature": 5, "humidity": -3}', b'{"temperature": 5, "humidity": 120}',
                        b'{"temperature": 500, "humidity": 40}'):
            with self.assertRaises(ValueError):
                parse_measure(payload)

    def test_nettoyage_supprime_seulement_les_lignes_invalides(self):
        from django.core.management import call_command
        from io import StringIO
        bonne = Dht11.objects.create(temp=5.0, hum=40.0)
        Dht11.objects.create(temp=5.0, hum=-10.0)
        Dht11.objects.create(temp=None, hum=None)
        call_command('nettoyer_mesures', stdout=StringIO())  # sans --appliquer : rien ne change
        self.assertEqual(Dht11.objects.count(), 3)
        call_command('nettoyer_mesures', '--appliquer', stdout=StringIO())
        self.assertEqual(list(Dht11.objects.all()), [bonne])

    def test_lectures_refusees_aux_anonymes(self):
        for url in ('/api/get', '/api/latest', '/api/status', '/api/history'):
            self.assertIn(self.client.get(url).status_code, (401, 403), url)
        self.assertIn(self.client.post('/api/led', {'state': 'ON'}, content_type='application/json').status_code, (401, 403))
        self.assertEqual(self.client.get('/api/export.csv').status_code, 302)

    def test_lectures_autorisees_apres_connexion(self):
        self.connecte()
        for url in ('/api/get', '/api/latest', '/api/status', '/api/history'):
            self.assertEqual(self.client.get(url).status_code, 200, url)

    def test_status_sans_donnee_est_en_retard(self):
        self.connecte()
        data = self.client.get('/api/status').json()
        self.assertIsNone(data['last'])
        self.assertTrue(data['stale'])

    def test_status_signale_retard_et_incident(self):
        m = mesure(10.0)
        Dht11.objects.filter(pk=m.pk).update(dt=timezone.now() - timedelta(minutes=21))
        self.connecte()
        data = self.client.get('/api/status').json()
        self.assertTrue(data['stale'])
        self.assertEqual(data['incident']['alert_count'], 1)

    def test_historique_et_csv(self):
        mesure(4.0, 40.0)
        mesure(6.0, 60.0)
        self.connecte()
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

    def test_dates_invalides(self):
        self.connecte()
        for value in ('hier', '2026-02-30'):
            self.assertEqual(self.client.get('/api/history', {'date': value}).status_code, 400)
            self.assertEqual(self.client.get('/api/export.csv', {'date': value}).status_code, 400)


@override_settings(TELEGRAM_TOKEN='', TELEGRAM_CHAT_ID='', PASSWORD_HASHERS=HASHERS_TEST)
@override_settings(**PLAGE_TEST)
class PagesEtAccesTests(TestCase):
    def setUp(self):
        creer_operateurs()
        mesure(10.0)
        self.incident = Incident.objects.get()

    def connecte(self, username):
        self.client.force_login(User.objects.get(username=username))

    def test_pages_protegees_redirigent_vers_login(self):
        for url in ('/', '/incidents/', f'/incidents/{self.incident.pk}/'):
            res = self.client.get(url)
            self.assertEqual(res.status_code, 302, url)
            self.assertIn('/login/', res['Location'])

    def test_connexion_et_deconnexion(self):
        res = self.client.post('/login/', {'username': 'tech', 'password': 'faux'})
        self.assertEqual(res.status_code, 200)  # mauvais mot de passe : on reste sur la page
        self.assertEqual(self.client.get('/').status_code, 302)

        res = self.client.post('/login/', {'username': 'tech', 'password': 'secret-test'})
        self.assertRedirects(res, reverse('dashboard'))
        self.assertEqual(self.client.get('/').status_code, 200)

        self.client.post('/logout/')
        self.assertEqual(self.client.get('/').status_code, 302)

    def test_utilisateur_sans_profil_recoit_403(self):
        User.objects.create_user('sansprofil', password='x')
        self.client.force_login(User.objects.get(username='sansprofil'))
        self.assertEqual(self.client.get('/').status_code, 200)  # le dashboard n'exige que la connexion
        self.assertEqual(self.client.get('/incidents/').status_code, 403)
        self.assertEqual(self.client.get(f'/incidents/{self.incident.pk}/').status_code, 403)
        self.assertEqual(self.client.post(reverse('ack', args=[self.incident.pk])).status_code, 403)

    def test_pages_affichent_role_et_compteurs(self):
        self.connecte('tech')
        res = self.client.get('/incidents/')
        self.assertContains(res, 'Technical Fridge Manager')
        self.assertContains(res, 'En cours')
        self.assertEqual((res.context['ouverts'], res.context['clotures']), (1, 0))

        mesure(5.0)
        res = self.client.get('/incidents/')
        self.assertEqual((res.context['ouverts'], res.context['clotures']), (0, 1))
        self.assertContains(res, 'Clôturé')

        self.assertContains(self.client.get('/'), 'Bonjour Tech')

    def test_acquittements_independants(self):
        url = reverse('ack', args=[self.incident.pk])
        fin_avant = self.incident.fin

        self.connecte('tech')
        self.client.post(url, {'message': 'Intervention prévue'})
        self.incident.refresh_from_db()
        self.assertEqual((self.incident.ack1, self.incident.ack2, self.incident.ack3), (True, False, False))
        self.assertEqual(self.incident.message1, 'Intervention prévue')

        self.connecte('manager')
        self.client.post(url, {'message': 'Pris en compte'})
        self.connecte('ceo')
        self.client.post(url, {'message': 'Vu'})
        self.incident.refresh_from_db()
        self.assertEqual((self.incident.ack1, self.incident.ack2, self.incident.ack3), (True, True, True))
        self.assertEqual((self.incident.message1, self.incident.message2, self.incident.message3),
                         ('Intervention prévue', 'Pris en compte', 'Vu'))
        # un ACK ne modifie ni la fin ni l'état de l'incident
        self.assertEqual((self.incident.fin, self.incident.en_cours), (fin_avant, True))

    def test_second_acquittement_refuse_cote_serveur(self):
        url = reverse('ack', args=[self.incident.pk])
        self.connecte('tech')
        self.client.post(url, {'message': 'premier'})
        res = self.client.post(url, {'message': 'second'})
        self.assertEqual(res.status_code, 403)
        self.incident.refresh_from_db()
        self.assertEqual(self.incident.message1, 'premier')

    def test_acquittement_refuse_en_get(self):
        self.connecte('tech')
        self.assertEqual(self.client.get(reverse('ack', args=[self.incident.pk])).status_code, 405)

    def test_formulaire_ack_masque_apres_acquittement(self):
        self.connecte('tech')
        page = reverse('incident', args=[self.incident.pk])
        self.assertContains(self.client.get(page), 'Acquitter</button>')
        self.client.post(reverse('ack', args=[self.incident.pk]), {'message': 'ok'})
        self.assertNotContains(self.client.get(page), 'Acquitter</button>')

    def test_seul_un_operateur_invite_peut_commenter(self):
        page = reverse('incident', args=[self.incident.pk])  # niveau 1 invité (tech)
        self.connecte('manager')
        res = self.client.post(page, {'text': 'je regarde'})
        self.assertEqual(res.status_code, 400)
        self.assertFalse(self.incident.comments.filter(author__role='MANAGER').exists())

        self.connecte('tech')
        res = self.client.post(page, {'text': 'porte du frigo fermée'})
        self.assertRedirects(res, page)
        comment = self.incident.comments.get(author__role='TECH')
        self.assertEqual(comment.text, 'porte du frigo fermée')


@override_settings(TELEGRAM_TOKEN='', TELEGRAM_CHAT_ID='', PASSWORD_HASHERS=HASHERS_TEST)
@override_settings(**PLAGE_TEST)
class AdministrateurTests(TestCase):
    def setUp(self):
        creer_operateurs()
        self.admin = User.objects.create_superuser("admin", password="secret-test")
        self.client.force_login(self.admin)
        mesure(9.0)  # ouvre l'incident, niveau 1
        self.incident = Incident.objects.get()

    def test_admin_arrive_sur_les_utilisateurs(self):
        self.client.logout()
        res = self.client.post('/login/', {'username': 'admin', 'password': 'secret-test'}, follow=True)
        self.assertEqual(res.request['PATH_INFO'], '/gestion/utilisateurs/')
        self.assertNotContains(res, 'Tableau de bord')
        self.assertNotContains(res, 'href="/incidents/"')
        self.assertContains(res, 'href="/gestion/securite/"')
        self.assertEqual(self.client.get('/gestion/securite/').status_code, 200)

    def test_admin_n_accede_ni_au_tableau_de_bord_ni_aux_incidents(self):
        for url in ('/', '/incidents/', f'/incidents/{self.incident.pk}/'):
            self.assertRedirects(self.client.get(url), '/gestion/utilisateurs/')

    def test_admin_ne_peut_pas_agir_sur_un_incident(self):
        messages_avant = Comment.objects.count()
        for url, donnees in ((f'/incidents/{self.incident.pk}/', {'text': 'Bonjour'}),
                             (f'/incidents/{self.incident.pk}/ack/', {'niveau': 1})):
            self.assertEqual(self.client.post(url, donnees).status_code, 403, url)
        self.incident.refresh_from_db()
        self.assertFalse(self.incident.ack1)
        self.assertEqual(Comment.objects.count(), messages_avant)

    def test_admin_ne_lit_pas_les_mesures_par_l_api(self):
        for url in ('/api/get', '/api/latest', '/api/status', '/api/history', '/api/export.csv'):
            self.assertEqual(self.client.get(url).status_code, 403, url)
        self.assertEqual(self.client.post('/api/led', {'state': 'ON'}).status_code, 403)

    def test_console_django_limitee_aux_comptes(self):
        self.assertEqual(self.client.get('/admin/').status_code, 200)
        self.assertEqual(self.client.get('/admin/auth/user/').status_code, 200)
        for url in ('/admin/DHT/incident/', '/admin/DHT/dht11/', '/gestion/mesures/'):
            self.assertEqual(self.client.get(url).status_code, 404, url)

    def test_menu_admin_contient_la_console_django(self):
        for url in ('/gestion/utilisateurs/', '/gestion/securite/'):
            self.assertContains(self.client.get(url), 'href="/admin/"', msg_prefix=url)
        self.client.force_login(Operateur.objects.get(role='TECH').user)
        self.assertNotContains(self.client.get('/'), 'href="/admin/"')

    def test_admin_ne_peut_pas_se_donner_un_role(self):
        Operateur.objects.filter(role='CEO').delete()
        res = self.client.post(f'/gestion/utilisateurs/{self.admin.pk}/', {'username': 'admin', 'role': 'CEO'})
        self.assertEqual(res.status_code, 200)
        self.assertFalse(Operateur.objects.filter(user=self.admin).exists())

    def test_creer_modifier_supprimer_un_utilisateur(self):
        Operateur.objects.filter(role='CEO').delete()
        res = self.client.post('/gestion/utilisateurs/nouveau/', {
            'username': 'nouveau', 'password': 'abcdef1', 'role': 'CEO', 'telephone': '0600'})
        self.assertEqual(res.status_code, 302)
        u = User.objects.get(username='nouveau')
        self.assertTrue(u.check_password('abcdef1'))
        self.assertEqual(u.operateur.role, 'CEO')
        # mot de passe vide : on garde l'ancien
        self.client.post(f'/gestion/utilisateurs/{u.pk}/', {'username': 'nouveau', 'password': '', 'role': 'CEO'})
        u.refresh_from_db()
        self.assertTrue(u.check_password('abcdef1'))
        self.client.post(f'/gestion/utilisateurs/{u.pk}/supprimer/')
        self.assertFalse(User.objects.filter(username='nouveau').exists())

    def test_role_deja_pris_refuse(self):
        res = self.client.post('/gestion/utilisateurs/nouveau/', {
            'username': 'autre', 'password': 'abcdef1', 'role': 'TECH'})
        self.assertEqual(res.status_code, 200)
        self.assertFalse(User.objects.filter(username='autre').exists())

    def test_admin_ne_se_supprime_pas(self):
        self.client.post(f'/gestion/utilisateurs/{self.admin.pk}/supprimer/')
        self.assertTrue(User.objects.filter(pk=self.admin.pk).exists())

    def test_pages_de_gestion_interdites_aux_operateurs(self):
        self.client.force_login(User.objects.get(username='tech'))
        for url in ('/gestion/utilisateurs/', '/gestion/securite/', '/gestion/utilisateurs/nouveau/'):
            self.assertEqual(self.client.get(url).status_code, 403, url)


@override_settings(TELEGRAM_TOKEN='', TELEGRAM_CHAT_ID='', PASSWORD_HASHERS=HASHERS_TEST)
@override_settings(**PLAGE_TEST)
class AuditEtFiltresTests(TestCase):
    def setUp(self):
        creer_operateurs()
        self.admin = User.objects.create_superuser("admin", password="secret-test")

    def test_acquittement_enregistre_qui_et_quand(self):
        mesure(9.0)
        incident = Incident.objects.get()
        self.client.force_login(User.objects.get(username='tech'))
        self.client.post(f'/incidents/{incident.pk}/ack/', {'message': 'vu'})
        incident.refresh_from_db()
        self.assertTrue(incident.ack1)
        self.assertIn('tech', incident.ack1_par)
        self.assertIsNotNone(incident.ack1_at)
        self.assertTrue(Comment.objects.filter(incident=incident, text__contains='acquitté par tech').exists())
        page = self.client.get(f'/incidents/{incident.pk}/')
        self.assertContains(page, 'Acquitté par tech')

    def test_limite_de_10_heures_signalee_une_seule_fois(self):
        incident = Incident.objects.create(debut=timezone.now() - timedelta(hours=11),
                                           temperature_min=9, temperature_max=9, alert_count=1, level=1)
        mesure(9.5)
        mesure(9.6)
        incident.refresh_from_db()
        self.assertTrue(incident.limite_depassee)
        self.assertEqual(Comment.objects.filter(incident=incident, text__contains="plus de 10 h").count(), 1)

    def test_incident_court_pas_de_limite(self):
        mesure(9.0)
        self.assertFalse(Incident.objects.get().limite_depassee)

    def test_filtre_de_periode_des_graphiques(self):
        self.client.force_login(User.objects.get(username='tech'))
        vieux = Dht11.objects.create(temp=5.0, hum=40.0)
        Dht11.objects.filter(pk=vieux.pk).update(dt=timezone.now() - timedelta(days=3))
        Dht11.objects.create(temp=6.0, hum=41.0)
        aujourd_hui = timezone.localdate().isoformat()
        res = self.client.get('/api/latest', {'du': aujourd_hui, 'au': aujourd_hui}).json()
        self.assertEqual([r['temp'] for r in res['data']], [6.0])  # 'au' = fin de journée incluse
        res = self.client.get('/api/latest', {'du': (timezone.localdate() - timedelta(days=5)).isoformat()}).json()
        self.assertEqual(len(res['data']), 2)
        self.assertEqual(self.client.get('/api/latest', {'du': 'hier'}).status_code, 400)
        self.assertEqual(self.client.get('/api/latest', {'du': '2026-12-02', 'au': '2026-12-01'}).status_code, 400)

    def test_filtre_sur_longue_periode_limite_les_points(self):
        self.client.force_login(User.objects.get(username='tech'))
        Dht11.objects.bulk_create([Dht11(temp=5.0, hum=40.0) for _ in range(1500)])
        res = self.client.get('/api/latest', {'du': '2000-01-01'}).json()
        self.assertLessEqual(len(res['data']), 601)

    def test_filtre_des_incidents(self):
        self.client.force_login(User.objects.get(username='tech'))
        mesure(9.0)
        mesure(5.0)  # clôture
        mesure(9.0)  # nouvel incident
        self.assertEqual(self.client.get('/incidents/').context['incidents'].count(), 2)
        self.assertEqual(self.client.get('/incidents/', {'etat': 'ouverts'}).context['incidents'].count(), 1)
        self.assertEqual(self.client.get('/incidents/', {'etat': 'clotures'}).context['incidents'].count(), 1)
        res = self.client.get('/incidents/', {'du': '2000-01-01', 'au': '2000-01-02'})
        self.assertEqual(res.context['incidents'].count(), 0)
        self.assertEqual(self.client.get('/incidents/', {'du': '2026-02-30'}).status_code, 200)

    def test_connexions_journalisees_et_page_securite(self):
        self.client.post('/login/', {'username': 'tech', 'password': 'mauvais'})
        self.client.post('/login/', {'username': 'tech', 'password': 'secret-test'})
        from .models import TentativeConnexion
        self.assertEqual(TentativeConnexion.objects.filter(succes=False, username='tech').count(), 1)
        self.assertEqual(TentativeConnexion.objects.filter(succes=True, username='tech').count(), 1)
        self.client.force_login(User.objects.get(username='tech'))
        self.assertEqual(self.client.get('/gestion/securite/').status_code, 403)

    def test_page_securite_signale_les_attaques(self):
        from .models import TentativeConnexion
        for _ in range(5):
            TentativeConnexion.objects.create(username='admin', ip='203.0.113.9', succes=False)
        self.client.force_login(self.admin)
        res = self.client.get('/gestion/securite/')
        self.assertContains(res, '203.0.113.9')
        self.assertContains(res, 'Attaque possible')


@override_settings(TELEGRAM_TOKEN='', TELEGRAM_CHAT_ID='', PASSWORD_HASHERS=HASHERS_TEST)
@override_settings(**PLAGE_TEST)
class PrevisionTests(TestCase):
    def historique(self, temps):
        """temps = températures à t-15, t-10, t-5 et maintenant."""
        maintenant = timezone.now()
        for minutes, temp in zip((15, 10, 5, 0), temps):
            m = Dht11.objects.create(temp=temp, hum=50)
            Dht11.objects.filter(pk=m.pk).update(dt=maintenant - timedelta(minutes=minutes))

    def test_prevision_avec_15_minutes_de_mesures(self):
        self.historique([4.5, 4.6, 4.7, 4.8])
        p = prevision.prevoir()
        self.assertTrue(p['disponible'])
        self.assertTrue(3.0 < p['valeur'] < 8.0)
        self.assertFalse(p['alerte'])

    def test_historique_incomplet(self):
        Dht11.objects.create(temp=5.0, hum=50)
        p = prevision.prevoir()
        self.assertFalse(p['disponible'])
        self.assertIn('3 minutes', p['raison'])

    def test_hors_du_domaine_on_prolonge_la_tendance(self):
        self.historique([21.0, 21.5, 22.0, 22.5])  # +0,5 °C toutes les 5 min
        p = prevision.prevoir()
        self.assertEqual(p['methode'], 'tendance')
        self.assertAlmostEqual(p['valeur'], 24.0, delta=0.05)

    def test_tendance_montante_donne_une_alerte_preventive(self):
        maintenant = timezone.now()
        for minutes, temp in ((4, 6.6), (2, 7.2), (0, 7.8)):
            m = Dht11.objects.create(temp=temp, hum=50)
            Dht11.objects.filter(pk=m.pk).update(dt=maintenant - timedelta(minutes=minutes))
        p = prevision.prevoir()
        self.assertEqual(p['methode'], 'tendance')
        self.assertTrue(p['alerte'])

    def test_mesure_trop_ancienne(self):
        self.historique([4.5, 4.6, 4.7, 4.8])
        p = prevision.prevoir(timezone.now() + timedelta(minutes=10))
        self.assertFalse(p['disponible'])

    def test_alerte_preventive(self):
        self.historique([6.0, 6.5, 7.2, 7.9])
        with mock.patch.object(prevision, 'predire', return_value=8.5):
            self.assertTrue(prevision.prevoir()['alerte'])

    def test_status_contient_la_prevision(self):
        creer_operateurs()
        self.client.force_login(User.objects.get(username='tech'))
        self.assertIn('prevision', self.client.get('/api/status').json())


class PlageConfigureeTests(TestCase):
    def test_plage_par_defaut_2_a_8(self):
        for temp in (2.0, 5.0, 8.0):
            mesure(temp)
        self.assertEqual(Incident.objects.count(), 0)
        mesure(8.5)
        self.assertTrue(Incident.objects.get().en_cours)

    @override_settings(COLD_CHAIN_MIN_TEMP=10.0, COLD_CHAIN_MAX_TEMP=20.0)
    def test_modele_non_utilise_hors_de_sa_plage(self):
        maintenant = timezone.now()
        for minutes in (15, 10, 5, 0):
            m = Dht11.objects.create(temp=11.0, hum=50)
            Dht11.objects.filter(pk=m.pk).update(dt=maintenant - timedelta(minutes=minutes))
        p = prevision.prevoir()
        self.assertEqual(p['methode'], 'tendance')
        self.assertFalse(p['alerte'])


class OrdreIncidentsTests(TestCase):
    def test_incident_le_plus_recent_en_premier(self):
        creer_operateurs()
        maintenant = timezone.now()
        for jours in (5, 3, 0):
            Incident.objects.create(debut=maintenant - timedelta(days=jours), en_cours=jours == 0,
                                    temperature_min=21, temperature_max=22)
        self.client.force_login(User.objects.get(username='tech'))
        liste = list(self.client.get('/incidents/').context['incidents'])
        self.assertTrue(liste[0].en_cours)
        self.assertEqual(liste, sorted(liste, key=lambda i: i.debut, reverse=True))
