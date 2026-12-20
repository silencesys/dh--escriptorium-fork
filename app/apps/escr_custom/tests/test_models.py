"""
Models as cards and a model's page (escr_custom/ocrmodels).
"""
from django.contrib.auth.models import Group, Permission
from django.urls import reverse
from escr_custom.runs.models import TrainingRun

from core.models import OcrModel, OcrModelRight
from core.tests.factory import CoreFactoryTestCase


class ModelPagesTestCase(CoreFactoryTestCase):

    def setUp(self):
        super().setUp()
        self.user = self.factory.make_user(legacy_mode=False)
        self.other = self.factory.make_user(legacy_mode=False)
        self.parent = self.make_model('base', owner=self.other)
        self.model = self.make_model('latin', owner=self.user, training_accuracy=0.964, parent=self.parent)

    def make_model(self, name, **kwargs):
        return OcrModel.objects.create(name=name, job=OcrModel.MODEL_JOB_RECOGNIZE, file_size=1024,
                                       file=f'models/{name}.mlmodel', **kwargs)

    def test_list_shows_cards_linking_to_the_models_pages(self):
        self.client.force_login(self.user)
        response = self.client.get(reverse('user-models'))
        self.assertTemplateUsed(response, 'escr_custom/models/list.html')
        self.assertContains(response, 'class="escr-grid-card escr-model-card"', count=1)
        self.assertContains(response, f'href="{reverse("model-detail", args=[self.model.pk])}"')
        self.assertContains(response, '96.4%')
        self.assertContains(response, f'data-escr-model-delete="{reverse("model-delete", args=[self.model.pk])}"')
        # its parent is someone else's private model: named, not linked
        self.assertNotContains(response, f'href="{reverse("model-detail", args=[self.parent.pk])}"')

    def test_list_draws_the_last_training_curve_of_ones_own_runs(self):
        epochs = [{'epoch': n, 'metrics': {'val_accuracy': 0.8 + n / 100}} for n in range(3)]
        TrainingRun.objects.create(user=self.user, model=self.model, kind='recognition', epochs=epochs)
        self.client.force_login(self.user)
        self.assertContains(self.client.get(reverse('user-models')), 'class="escr-model-curve"')
        self.model.owner = self.other
        self.model.public = True
        self.model.save()
        self.client.force_login(self.other)
        self.assertNotContains(self.client.get(reverse('user-models')), 'class="escr-model-curve"')

    def test_legacy_ui_keeps_upstreams_list(self):
        self.user.legacy_mode = True
        self.user.save()
        self.client.force_login(self.user)
        self.assertTemplateUsed(self.client.get(reverse('user-models')), 'core/models_list/main.html')

    def test_page_shows_the_model_to_who_may_read_it(self):
        self.client.force_login(self.user)
        response = self.client.get(reverse('model-detail', args=[self.model.pk]))
        self.assertContains(response, '<h1>latin</h1>', html=True)
        self.assertContains(response, 'id="sharing"')
        self.client.force_login(self.other)
        self.assertEqual(self.client.get(reverse('model-detail', args=[self.model.pk])).status_code, 404)

    def test_page_of_a_public_model_has_no_owner_actions(self):
        self.model.public = True
        self.model.save()
        self.client.force_login(self.other)
        response = self.client.get(reverse('model-detail', args=[self.model.pk]))
        self.assertContains(response, 'Public')
        self.assertNotContains(response, 'data-escr-model-delete="')

    def test_page_lists_only_documents_the_viewer_may_open(self):
        mine = self.factory.make_document(owner=self.user, name='My charters')
        theirs = self.factory.make_document(owner=self.other, name='Their charters',
                                            project=self.factory.make_project(name='Theirs', owner=self.other))
        mine.ocr_models.add(self.model)
        theirs.ocr_models.add(self.model)
        self.client.force_login(self.user)
        response = self.client.get(reverse('model-detail', args=[self.model.pk]))
        self.assertContains(response, 'My charters')
        self.assertNotContains(response, 'Their charters')

    def test_staff_who_may_change_models_make_any_model_public_or_private(self):
        url = reverse('model-public', args=[self.parent.pk])
        self.client.force_login(self.user)
        self.assertEqual(self.client.post(url, {'public': '1'}).status_code, 403)
        admin = self.factory.make_user(legacy_mode=False, is_staff=True)
        self.client.force_login(admin)
        self.assertEqual(self.client.post(url, {'public': '1'}).status_code, 403)
        admin.user_permissions.add(Permission.objects.get(codename='change_ocrmodel'))
        page = reverse('model-detail', args=[self.parent.pk])
        self.assertContains(self.client.get(page), 'Make public')
        self.assertRedirects(self.client.post(url, {'public': '1'}), page)
        self.parent.refresh_from_db()
        self.assertTrue(self.parent.public)
        self.assertContains(self.client.get(page), 'Make private')
        self.client.post(url, {'public': '0'})
        self.parent.refresh_from_db()
        self.assertFalse(self.parent.public)

    def test_owners_without_the_permission_get_no_public_switch(self):
        self.client.force_login(self.user)
        self.assertNotContains(self.client.get(reverse('model-detail', args=[self.model.pk])), 'Make public')

    def test_owner_shares_with_a_user_and_a_team_from_the_page(self):
        team = Group.objects.create(name='Saga team')
        self.user.groups.add(team)
        self.client.force_login(self.user)
        page = reverse('model-detail', args=[self.model.pk])
        self.assertContains(self.client.get(page), f'<option value="{team.pk}">Saga team</option>', html=True)
        response = self.client.post(reverse('model-share', args=[self.model.pk]), {'user': self.other.username})
        self.assertRedirects(response, page + '#sharing', fetch_redirect_response=False)
        self.client.post(reverse('model-share', args=[self.model.pk]), {'group': team.pk})
        self.assertEqual(set(self.model.ocr_model_rights.values_list('user', 'group')),
                         {(self.other.pk, None), (None, team.pk)})
        # the owner's page lists both, each with its own way to stop sharing
        response = self.client.get(page)
        self.assertContains(response, 'Stop sharing with Saga team')
        self.assertContains(response, f'Stop sharing with {self.other.username}')
        # with its only team shared, both cards stay: more people can be added
        self.assertContains(response, 'id="escr-share-user"')
        self.assertContains(response, 'Every team you are in has it.')
        self.assertNotContains(response, 'id="escr-share-group"')
        self.client.force_login(self.other)
        self.assertEqual(self.client.get(page).status_code, 200)

    def test_owner_in_no_team_is_led_to_create_one(self):
        self.client.force_login(self.user)
        response = self.client.get(reverse('model-detail', args=[self.model.pk]))
        self.assertContains(response, 'Not shared with anyone yet.')
        self.assertContains(response, f'href="{reverse("profile-team-list")}"')

    def test_an_unknown_user_is_told_not_shared(self):
        self.client.force_login(self.user)
        response = self.client.post(reverse('model-share', args=[self.model.pk]), {'user': 'nobody'}, follow=True)
        self.assertContains(response, 'Unknown user or already shared')
        self.assertFalse(self.model.ocr_model_rights.exists())

    def test_owner_stops_sharing_and_others_cannot(self):
        right = OcrModelRight.objects.create(ocr_model=self.model, user=self.other)
        url = reverse('model-unshare', args=[self.model.pk, right.pk])
        self.client.force_login(self.other)
        self.assertEqual(self.client.post(url).status_code, 403)
        self.client.force_login(self.user)
        self.assertRedirects(self.client.post(url), reverse('model-detail', args=[self.model.pk]) + '#sharing',
                             fetch_redirect_response=False)
        self.assertFalse(OcrModelRight.objects.filter(pk=right.pk).exists())

    def test_rights_page_leads_to_the_models_page_in_the_new_ui(self):
        self.client.force_login(self.user)
        url = reverse('model-rights', args=[self.model.pk])
        self.assertRedirects(self.client.get(url), reverse('model-detail', args=[self.model.pk]) + '#sharing',
                             fetch_redirect_response=False)
        self.user.legacy_mode = True
        self.user.save()
        self.assertTemplateUsed(self.client.get(url), 'core/models_list/rights/main.html')

    def test_public_model_has_no_sharing(self):
        self.model.public = True
        self.model.save()
        self.client.force_login(self.user)
        self.assertNotContains(self.client.get(reverse('model-detail', args=[self.model.pk])), 'id="sharing"')
