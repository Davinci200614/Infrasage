"""The flask-mysql adapter descriptor: services from the vendored compose file, probes from probes.py."""
from __future__ import annotations

from lab.apps.flask_mysql.lab import UPSTREAM
from lab.apps.flask_mysql.probes import LIVE_PROBES
from lab.voting_app_descriptor import load_descriptor

FLASK_MYSQL = load_descriptor(
    UPSTREAM / 'compose.yaml', application='flask-mysql', live_probes=LIVE_PROBES,
    aliases={'nginx': 'proxy', 'flask': 'backend', 'api': 'backend', 'app': 'backend',
             'mariadb': 'db', 'mysql': 'db', 'database': 'db'},
    pipeline=('proxy', 'backend', 'db'), unknown_hypotheses=('other_unknown',),
    tcp_probe='backend_db_connectivity', default_log_service='backend', default_probe='backend_db_connectivity')
