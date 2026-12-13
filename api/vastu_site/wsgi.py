"""WSGI config for Vastu Area Intelligence Engine."""

import os
import sys
from pathlib import Path
from django.core.wsgi import get_wsgi_application

root = Path(__file__).resolve().parent.parent.parent
if str(root) not in sys.path:
    sys.path.insert(0, str(root))

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "vastu_site.settings")
application = get_wsgi_application()
