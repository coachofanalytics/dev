"""CODA local development settings for Windows.

Save alongside coda_project/settings.py. Run with
DJANGO_SETTINGS_MODULE=coda_project.settings_local. Never deploy this module.
This module is standalone so it does not execute the shared settings file.
"""
import os
from importlib.util import find_spec

import django
from django.conf import global_settings
from django.conf import settings

# Paths: preserve the original SQLite database location.
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_DIR = os.path.dirname(BASE_DIR)

# Local development only.
DEBUG = True
SECRET_KEY = os.environ.get('CODA_LOCAL_SECRET_KEY') or (
    'django-insecure-coda-local-development-only-not-for-deployment-2026'
)
ALLOWED_HOSTS = ['localhost', '127.0.0.1', '[::1]']
SITEURL = 'http://127.0.0.1:8000'
SECURE_SSL_REDIRECT = False
CSRF_COOKIE_SECURE = False
SESSION_COOKIE_SECURE = False

AUTH_USER_MODEL = 'accounts.CustomerUser'
AUTHENTICATION_BACKENDS = (
    'accounts.custom_backend.EmailOrUsernameModelBackend',
    'django.contrib.auth.backends.ModelBackend',
    'allauth.account.auth_backends.AuthenticationBackend',
)

INSTALLED_APPS = [
    'main.apps.MainConfig',
    'accounts.apps.AccountsConfig',
    'application.apps.ApplicationConfig',
    'crispy_forms',
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
    'storages',
    'django_countries',
    'mathfilters',
    'mptt',
    'django_filters',
    'django_celery_beat',
    'django_celery_results',
    'django.contrib.sites',
    'allauth',
    'allauth.account',
]
# Newer django-crispy-forms versions use a separate Bootstrap 4 package.
if find_spec('crispy_bootstrap4') is not None:
    INSTALLED_APPS.append('crispy_bootstrap4')

DEFAULT_AUTO_FIELD = 'django.db.models.AutoField'

MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    'whitenoise.middleware.WhiteNoiseMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
    'Middleware.MiddlewareFile.MailMiddleware',
    'allauth.account.middleware.AccountMiddleware',
]

ROOT_URLCONF = 'coda_project.urls'
WSGI_APPLICATION = 'coda_project.wsgi.application'

TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [
            path for path in (
                os.path.join(BASE_DIR, 'templates'),
                os.path.join(PROJECT_DIR, 'templates'),
            ) if os.path.isdir(path)
        ],
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.debug',
                'django.template.context_processors.request',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
            ],
        },
    },
]

# SQLite only. DATABASE_URL is intentionally ignored in this local module.
DATABASES = {
    'default': {
        'ENGINE': 'django.db.backends.sqlite3',
        'NAME': os.path.join(BASE_DIR, 'db.sqlite3'),
    },
}
# Django creates a separate test database automatically.

# Keep compatibility with code that imports this legacy helper, without
# reading or exposing remote database credentials.
def dba_values():
    return None, None, None, None

AUTH_PASSWORD_VALIDATORS = [
    {'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator'},
    {'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator'},
    {'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator'},
    {'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator'},
]
# Strong default hashers for new passwords; legacy MD5 only for existing
# CODA accounts, so Django can upgrade their hashes when they log in.
PASSWORD_HASHERS = list(global_settings.PASSWORD_HASHERS)
if 'django.contrib.auth.hashers.MD5PasswordHasher' not in PASSWORD_HASHERS:
    PASSWORD_HASHERS.append('django.contrib.auth.hashers.MD5PasswordHasher')

LANGUAGE_CODE = 'en-us'
TIME_ZONE = 'UTC'
USE_I18N = True
USE_TZ = True
if django.VERSION < (5, 0):
    USE_L10N = True

MEDIA_URL = '/media/'
MEDIA_ROOT = os.path.join(BASE_DIR, 'media')
STATIC_URL = '/static/'
STATIC_ROOT = os.path.join(PROJECT_DIR, 'staticfiles')
STATICFILES_DIRS = [
    path for path in (
        os.path.join(BASE_DIR, 'static'),
        os.path.join(PROJECT_DIR, 'static'),
    ) if os.path.isdir(path)
]

# Standard local storage; avoid manifest errors and remote file uploads.
if django.VERSION >= (4, 2):
    STORAGES = {
        'default': {
            'BACKEND': 'django.core.files.storage.FileSystemStorage',
        },
        'staticfiles': {
            'BACKEND': 'django.contrib.staticfiles.storage.StaticFilesStorage',
        },
    }
else:
    DEFAULT_FILE_STORAGE = 'django.core.files.storage.FileSystemStorage'
    STATICFILES_STORAGE = 'django.contrib.staticfiles.storage.StaticFilesStorage'

CRISPY_ALLOWED_TEMPLATE_PACKS = ('bootstrap4',)
CRISPY_TEMPLATE_PACK = 'bootstrap4'
LOGIN_REDIRECT_URL = 'main:layout'