# Location request monitoring and audit events

## Current low-resource attendance audit choice

The web **AUDIT > Attendance Patterns** viewer uses existing PostgreSQL
attendance metadata and rejected punch attempts. It does not require this
Elastic stack. Do **not** enable the optional production observability overlay
for that viewer. Access requires a current AUDITOR role and authorized company
assignments; GPS indicators are not proof of spoofing.

The viewer does not archive or purge NDJSON logs, expose a general Logs tab,
or implement 90-day file retention. The Elastic instructions below remain an
optional alternative, not a dependency or an enabled production service.

The location router keeps its existing authentication, database operations, and
response envelopes. Opt-in ASGI middleware records one ECS-compatible JSON event
per HTTP request under `/locations`, including handled 400/401/422/500 responses.
It records the route template (not location IDs), status, response size, completion,
duration in nanoseconds, and a generated request ID. Responses started inside the
middleware include `X-Request-ID`; errors handled by FastAPI's outer server-error
middleware may not include that header.

Request events omit tokens, cookies, query strings, request/response bodies,
client IPs, user IDs, and exception messages. Unmatched paths are redacted.
Location create/update operations also write structured audit events to a
separate per-worker NDJSON file. Those events include the `location` tag, actor
and location IDs, changed fields, and full before/after values. Treat these
values as sensitive business data and restrict Kibana access accordingly.

## Architecture

`FastAPI -> per-worker rotating NDJSON files -> Filebeat disk queue -> Elasticsearch -> Kibana`

No Elasticsearch calls run inside API requests. Filebeat retries independently,
and the web service no longer depends on Elasticsearch availability. Files and
Filebeat registry/queue survive container recreation in named volumes.
Filesystem write failures are reported to stderr without breaking API responses;
failure to create the log directory prevents middleware startup explicitly.

Elasticsearch and Kibana keep matching 8.11.3 versions; Filebeat uses the same
version. This reuses the repository's existing stack; it is not a recommendation
to deploy this older version to production.

## Start and verify

From the project root:

```powershell
docker compose config --quiet
docker compose up -d elasticsearch kibana filebeat web
docker compose logs --tail 50 filebeat
```

Make authenticated calls through your existing frontend or API client to
`/locations/list` and other location endpoints. Check `X-Request-ID` in response
headers. The backend exposes this header through CORS when monitoring is enabled
so cross-origin browser clients can read it in JavaScript.

Open http://localhost:5601. In **Stack Management -> Data Views**, create a data
view named `Magnus logs`, with pattern `filebeat-*` and time field
`@timestamp`. In **Discover**, use:

```text
event.dataset : "magnus.requests" and service.name : "magnus-timekeeping"
```

To find location create/update audit events, use:

```text
tags : "location" and event.dataset : "magnus.location_audit"
```

Expand `before`, `after`, and `changed_fields` in Discover to inspect the
record values and fields changed by each operation.

Useful filters:

```text
http.response.status_code >= 500
http.response.status_code : 401
event.outcome : "failure"
http.request.id : "<X-Request-ID value>"
```

Use Kibana Lens to create a dashboard with:

- Request count over time.
- Counts grouped by `http.response.status_code` and `url.path`.
- p50/p95/p99 of `event.duration`, divided by 1,000,000 for milliseconds.
- A failure-rate formula: failed requests divided by total requests.

The stack ships raw events; it does not automatically create a saved dashboard.
Duration covers application handling through the final response body send,
not browser/network latency. Incomplete responses are marked as failures even
when response headers already had a 200 status.

## Configuration and retention

Compose enables `REQUEST_LOGGING_ENABLED=true` and writes request and location
audit logs to `/var/log/magnus`.
Outside Compose, request monitoring defaults to disabled. Location audit events
are still written to `REQUEST_LOG_DIRECTORY` (default `logs`) when the app starts;
make sure Filebeat watches that directory if you want to ingest them into
Elasticsearch.

Each worker keeps a 10 MiB current file plus five backups (about 60 MiB per worker).
Filebeat has a persistent 1 GiB disk queue. Elasticsearch's
`magnus-request-logs` ILM policy rolls indices daily or at 10 GiB per primary
shard and deletes rolled indices after 14 days. Deletion age is relative to
rollover, not individual event timestamps.

This is bounded buffering, not guaranteed lossless delivery: sufficiently long
outages can exhaust the queue and allow rotation to remove unread events.
Alert on Filebeat output errors, queue usage, and volume disk space. Per-worker
filenames prevent unsafe cross-process rotation; retired workers' files persist
and require operational cleanup after ingestion. Never delete active worker logs
or Filebeat registry/queue data. Registry loss can cause duplicate ingestion.

## Secure production activation (location logs, 90 days)

Use the opt-in [production observability overlay](../docker-compose.observability.yml)
**after** the base and production Compose files. The default two-file production
configuration still disables observability. Do not enable the plain
`observability` profile without this secured overlay.

The overlay pins Elasticsearch, Kibana and Filebeat to matching **8.19.24**
images; `ELASTIC_STACK_VERSION` can select another compatible, reviewed release.
It enables authentication and TLS, restores the shared request-log volume,
uses a publishing-only Filebeat API key, and marks ingested events as production.
Elasticsearch/Kibana ports stay localhost-only. Public CA certificates are
shared with clients; Elasticsearch/Kibana private keys are isolated in separate
volumes. The default production stack allocates up to an additional 4.5 GiB of
container memory; allow further host headroom for the application and database.

Production Filebeat only ingests `/locations` request metadata and
`magnus.location_audit` events. It does not collect all application errors,
container output, or attendance requests. Location audit records include
sensitive business values; restrict access to authorized administrators.

The [production ILM policy](magnus-ilm.prod.json) rolls daily or at 10 GiB per
primary shard and automatically deletes rolled indices after **90 days**.
This is approximately three months, measured from rollover, not individual
event timestamps: an event may remain about 91 days plus ILM scheduling/ingestion
delay. No cron job is needed for index deletion. Source NDJSON files remain
bounded rotating ingestion buffers, not a separate 90-day archive; retired
workers' files still need operational cleanup after ingestion. Docker logs and
database audit tables are not deleted by this policy.

Use Docker Compose 2.24.4 or newer (`!override` support). These are Linux
production-server commands, run from the repository root after
deploying the configuration files. They are not commands for your local mobile
build. No backend image rebuild or mobile rebuild is needed for logging activation.

### 1. Prepare the server and private configuration

The overlay uses new production data/registry volumes, leaving development
`esdata` untouched. If an existing Elastic deployment already contains logs,
back it up and plan its migration before replacing its containers. This is a
single-node installation with no index replicas: it is not highly available,
and retention is not a backup. Monitor disk space, certificate expiry, queue
usage and output errors; schedule Elasticsearch snapshots independently.

Have the server administrator configure/persist Elasticsearch's kernel limit:

```bash
sudo sysctl -w vm.max_map_count=1048576
```

Persist that setting using the server's sysctl configuration. Generate a
different value for each secret with `openssl rand -hex 32`, and add these
entries to the existing private production `.env`:

```dotenv
ELASTIC_PASSWORD=<generated-hex-password>
KIBANA_PASSWORD=<different-generated-hex-password>
KIBANA_SECURITY_KEY=<generated-hex-key>
KIBANA_SAVED_OBJECTS_KEY=<different-generated-hex-key>
KIBANA_REPORTING_KEY=<different-generated-hex-key>
```

Keep existing database/application settings. Do not commit `.env`, paste these
secrets into chat, or expose them in shell command arguments. Store/recover the
encryption keys securely: changing them invalidates encrypted Kibana data.
Leave `FILEBEAT_API_KEY` unset until step 3.

```bash
chmod 600 .env
sudo chown root:root observability/filebeat.prod.yml
sudo chmod 644 observability/filebeat.prod.yml

dc() {
  docker compose -f docker-compose.yml -f docker-compose.prod.yml \
    -f docker-compose.observability.yml --profile observability "$@"
}

dc config --quiet
dc pull elastic_certs_setup elasticsearch kibana filebeat
dc run --rm --no-deps elastic_certs_setup
dc up -d --no-deps elasticsearch
dc ps elasticsearch
```

Production Filebeat enforces config-file ownership/permissions; the read-only
mounted YAML must be owned by root and not writable by group/others. Certificate
setup preserves an existing complete certificate set and refuses a partial set.
It does not automatically renew expired certificates; plan renewal before expiry
and back up the private-key volumes securely. Its temporary CA signing key is
removed after creating the node certificates.

Copy only the **public** CA certificate out for administrative HTTPS requests:

```bash
mkdir -p "$HOME/.magnus-observability"
dc cp elasticsearch:/usr/share/elasticsearch/config/public-ca/ca.crt \
  "$HOME/.magnus-observability/ca.crt"
curl --fail --cacert "$HOME/.magnus-observability/ca.crt" \
  -u elastic 'https://localhost:9200/_cluster/health'
```

`curl -u elastic` prompts for `ELASTIC_PASSWORD`; do not use `-k`.
Wait until the node is healthy. If startup fails, check
`dc logs --tail=100 elasticsearch`.

### 2. Set the Kibana service password

Enter the same generated hex `KIBANA_PASSWORD` you stored in `.env`. This sets
the built-in service account password in Elasticsearch; it is **not** your
interactive Kibana login.

```bash
read -r -s -p 'KIBANA_PASSWORD from .env: ' KIBANA_PASSWORD
printf '\n'
printf '{"password":"%s"}' "$KIBANA_PASSWORD" | \
  curl --fail --cacert "$HOME/.magnus-observability/ca.crt" -u elastic \
    -H 'Content-Type: application/json' -X POST \
    'https://localhost:9200/_security/user/kibana_system/_password' --data-binary @-
unset KIBANA_PASSWORD
```

### 3. Provision the policy/templates and Filebeat API key

Use the administrator password only in this one-off setup container, not in
the running Filebeat service:

```bash
read -r -s -p 'ELASTIC_PASSWORD for one-time setup: ' ELASTICSEARCH_PASSWORD
printf '\n'
export ELASTICSEARCH_PASSWORD
dc run --rm --no-deps -e ELASTICSEARCH_API_KEY= \
  -e ELASTICSEARCH_USERNAME=elastic -e ELASTICSEARCH_PASSWORD \
  filebeat setup --index-management \
  -E setup.ilm.check_exists=true -E setup.ilm.overwrite=true \
  -E setup.template.enabled=true
unset ELASTICSEARCH_PASSWORD
```

The explicit overwrite updates an existing policy, rather than silently
retaining an older 14-day policy. Normal ingestion does not manage policies
or templates.

Create the restricted publishing key:

```bash
curl --fail --cacert "$HOME/.magnus-observability/ca.crt" -u elastic \
  -H 'Content-Type: application/json' -X POST \
  'https://localhost:9200/_security/api_key' --data '{
    "name": "magnus-filebeat-production",
    "role_descriptors": {
      "magnus_filebeat_writer": {
        "cluster": ["monitor"],
        "indices": [{
          "names": ["filebeat-*"],
          "privileges": ["auto_configure", "create_doc"]
        }]
      }
    }
  }'
```

Store the response's **`encoded`** value as `FILEBEAT_API_KEY` in `.env`.
It is a secret; do not share the response or commit it. Filebeat has no
permission to read business logs or delete indices. ILM deletion runs within
Elasticsearch using the administrator-provisioned policy. Rotate/revoke the
publishing key when needed.

### 4. Activate and verify

```bash
dc run --rm --no-deps filebeat test config && \
dc run --rm --no-deps filebeat test output && \
dc up -d --no-deps kibana filebeat web
dc ps elasticsearch kibana filebeat web
dc logs --tail=100 filebeat web

curl --fail --cacert "$HOME/.magnus-observability/ca.crt" -u elastic \
  'https://localhost:9200/_ilm/status'
curl --fail --cacert "$HOME/.magnus-observability/ca.crt" -u elastic \
  'https://localhost:9200/_ilm/policy/magnus-request-logs'
```

Do not continue activation if either Filebeat test fails.

Confirm ILM is `RUNNING`, the policy has `delete.min_age: "90d"`, and authenticated
location requests produce events. Then check actual index attachment:

```bash
curl --fail --cacert "$HOME/.magnus-observability/ca.crt" -u elastic \
  'https://localhost:9200/filebeat-*/_ilm/explain'
```

Indices must be managed by `magnus-request-logs`, not another policy.
Investigate errors rather than assuming policy existence guarantees deletion.

From your administrator computer, use an SSH tunnel rather than publishing
Kibana to the internet:

```bash
ssh -N -L 5601:127.0.0.1:5601 your-user@your-production-server
```

Open **https://localhost:5601**, trust/import the public CA through your
administrator computer's normal certificate-management process, and sign in
with the `elastic` account initially. Create individual authorized administrator
accounts instead of sharing that superuser. Create the `filebeat-*` data view
using `@timestamp`, and use the location filters above.

Always use the same three-file `dc` definition for subsequent deployments.
Using only the original two files can disable collection or revert the Elastic
services to development settings. Do not run `down -v` or delete the data,
certificate, log, or registry volumes to perform a routine restart.

## Focused tests

Using the existing backend image (no database required):

```powershell
docker compose run --rm --no-deps web python -m unittest discover -s backend/tests -p test_request_logging.py -v
```
