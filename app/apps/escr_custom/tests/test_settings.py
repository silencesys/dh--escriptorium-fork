"""
Our settings read from the environment (escr_custom.settings).
"""
import importlib
import os
from unittest import mock

from django.test import SimpleTestCase

EMAIL = ('EMAIL_HOST_USER', 'EMAIL_HOST_PASSWORD', 'EMAIL_USE_TLS', 'EMAIL_USE_SSL')


def load_settings(**env):
    """The settings module, made with these variables and without the email
    ones the machine running the tests may have set."""
    kept = {key: value for key, value in os.environ.items() if key not in EMAIL}
    with mock.patch.dict(os.environ, {**kept, **env}, clear=True):
        return importlib.reload(importlib.import_module('escr_custom.settings'))


class EmailSettingsTestCase(SimpleTestCase):

    def tearDown(self):
        importlib.reload(importlib.import_module('escr_custom.settings'))

    def test_the_mail_container_needs_no_login(self):
        settings = load_settings()
        self.assertEqual((settings.EMAIL_HOST_USER, settings.EMAIL_HOST_PASSWORD), ('', ''))
        self.assertFalse(settings.EMAIL_USE_TLS or settings.EMAIL_USE_SSL)

    def test_a_relay_takes_a_login_and_tls(self):
        settings = load_settings(EMAIL_HOST_USER='escr', EMAIL_HOST_PASSWORD='secret', EMAIL_USE_TLS='true')
        self.assertEqual((settings.EMAIL_HOST_USER, settings.EMAIL_HOST_PASSWORD), ('escr', 'secret'))
        self.assertTrue(settings.EMAIL_USE_TLS)
        self.assertFalse(settings.EMAIL_USE_SSL)
