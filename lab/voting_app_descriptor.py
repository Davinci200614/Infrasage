"""The Voting App adapter descriptor: the one place the tools, agent and console learn the app.

Backend code reads service names, aliases, the pipeline, UI services and probe names from
here and never keeps a second list. A different application supplies its own descriptor
(``load_descriptor`` with its own compose file and probe map); nothing in ``backend/core``
changes.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping

import yaml

from lab.voting_app_probes import LIVE_PROBES

COMPOSE_PATH = Path(__file__).resolve().parent / 'compose.yaml'


@dataclass(frozen=True)
class AdapterDescriptor:
    application: str
    services: tuple[str, ...]
    aliases: Mapping[str, str]
    pipeline: tuple[str, ...]
    ui_services: tuple[str, ...]
    live_probes: Mapping[str, str]
    unknown_hypotheses: tuple[str, ...]
    tcp_probe: str
    default_log_service: str
    default_probe: str

    def __post_init__(self) -> None:
        known = set(self.services)
        if not known:
            raise ValueError('an adapter descriptor needs at least one service')
        for name, values in (('pipeline', self.pipeline), ('ui_services', self.ui_services),
                             ('aliases', tuple(self.aliases.values())),
                             ('live_probes', tuple(self.live_probes.values())),
                             ('default_log_service', (self.default_log_service,))):
            unknown = sorted(set(values) - known)
            if unknown:
                raise ValueError(f'{name} names services the compose file does not declare: {unknown}')
        for name, probe in (('tcp_probe', self.tcp_probe), ('default_probe', self.default_probe)):
            if probe not in self.live_probes:
                raise ValueError(f'{name} {probe!r} is not a live probe')

    @property
    def pipeline_text(self) -> str:
        return ' -> '.join(self.pipeline)

    def resolve_service(self, word: str) -> str | None:
        """A service name or alias, as the user typed it, to the declared service name."""
        word = word.lower()
        return word if word in self.services else self.aliases.get(word)

    def public(self) -> dict[str, Any]:
        """What the console and API may show: names only, no identities."""
        return {'application': self.application, 'services': list(self.services),
                'aliases': dict(self.aliases), 'pipeline': list(self.pipeline),
                'ui_services': list(self.ui_services), 'live_probes': dict(self.live_probes),
                'default_probe': self.default_probe}


def declared_compose(path: str | Path) -> dict[str, Any]:
    try:
        data = yaml.safe_load(Path(path).read_text(encoding='utf-8')) or {}
    except (OSError, yaml.YAMLError) as error:
        raise RuntimeError(f'{path} is required for the adapter descriptor') from error
    services = data.get('services') if isinstance(data, dict) else None
    if not isinstance(services, dict) or not services:
        raise RuntimeError(f'{path} declares no services')
    return services


def load_descriptor(compose_path: str | Path = COMPOSE_PATH, *, application: str = 'voting-app',
                    live_probes: Mapping[str, str] = LIVE_PROBES,
                    aliases: Mapping[str, str] | None = None,
                    pipeline: tuple[str, ...] = ('vote', 'redis', 'worker', 'db', 'result'),
                    unknown_hypotheses: tuple[str, ...] = ('other_unknown',),
                    tcp_probe: str = 'worker_redis_connectivity',
                    default_log_service: str = 'worker',
                    default_probe: str = 'worker_redis_connectivity') -> AdapterDescriptor:
    """Services and UI services come from the compose file; the rest is the adapter's knowledge."""
    services = declared_compose(compose_path)
    return AdapterDescriptor(
        application=application,
        services=tuple(sorted(services)),
        aliases=dict({'postgres': 'db', 'database': 'db'} if aliases is None else aliases),
        pipeline=tuple(pipeline),
        # A service that publishes a port serves a user interface.
        ui_services=tuple(sorted(name for name, spec in services.items()
                                 if isinstance(spec, dict) and spec.get('ports'))),
        live_probes=dict(live_probes),
        unknown_hypotheses=tuple(unknown_hypotheses),
        tcp_probe=tcp_probe,
        default_log_service=default_log_service,
        default_probe=default_probe,
    )


VOTING_APP = load_descriptor()
