#!/usr/bin/env bash
set -o errexit
pip install -r requirements.txt
python manage.py collectstatic --no-input
python manage.py migrate
python manage.py shell <<'EOF'
import os
from django.contrib.auth import get_user_model

name = os.environ.get("DJANGO_SUPERUSER_USERNAME")
email = os.environ.get("DJANGO_SUPERUSER_EMAIL", "")
password = os.environ.get("DJANGO_SUPERUSER_PASSWORD")
if name and password:
    U = get_user_model()
    u, _ = U.objects.get_or_create(username=name)
    u.email = email
    u.is_staff = True
    u.is_superuser = True
    u.set_password(password)
    u.save()
EOF