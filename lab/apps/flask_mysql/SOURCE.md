# Vendored application: nginx-flask-mysql

`upstream/` is an unmodified copy of the `nginx-flask-mysql` sample from
[docker/awesome-compose](https://github.com/docker/awesome-compose/tree/2fee7d3e736cd8a6576bdbc8ac8b85508b5f5959/nginx-flask-mysql),
commit `2fee7d3e736cd8a6576bdbc8ac8b85508b5f5959`. The sample is licensed CC0 1.0 Universal.

Three services: `proxy` (nginx) forwards to `backend` (Flask), which reads a blog table
from `db` (MariaDB 11.8, with a health check). `proxy` and `backend` share `frontnet`;
`backend` and `db` share `backnet`.

One upstream file is not copied: `db/password.txt`, a fixed sample password. The lab
generates a random one per machine at start (`state/db-password`, not committed) and the
overlay points the `db-password` secret at it.

`compose.infrasage.yml` is the only InfraSage addition to the deployment. It publishes
`proxy` and `backend` on random loopback ports instead of the upstream's fixed public
ports 80 and 8000, and labels every service. Nothing else changes.
