# Fresh start on one Linux host

Use a new checkout with Git, RTK, Python 3.11+ with assertions enabled,
Docker Engine, Compose and cgroup v2. The recorded run used Python 3.14.10,
Docker 29.10.1, Compose 5.7.1 and Go 1.27.5 on Linux amd64. Run from the
repository root with the local Docker daemon. Use a normal user who can
access Docker and the daemon's storage filesystem statistics. Run one
campaign at a time. The controllers check disk budgets and free space.

## Prepare the checkout

The six image digests in [Compose](../compose.yaml) pin the service, build
and probe images. If any are missing, acquire them with
`rtk proxy docker compose --profile checks --profile monitoring pull`.
The first module download needs network access. The later campaign build
uses local caches with networking disabled. Keep the Go cache directories
separate from the corpus. The empty `artifacts/day1` directory is required
for storage accounting even when there are no historical records.

Run these commands in Bash with `set -euo pipefail`. The generator requires
a new corpus path. For an existing corpus, omit the generate line and verify
before reuse. See the [fixture recipe](fixtures.md).

```sh
rtk proxy mkdir -p .cache/go-build .cache/go-mod artifacts/day1 artifacts/bin artifacts/fixtures
rtk proxy docker compose --profile checks --profile monitoring config --quiet
rtk proxy docker compose --profile checks --profile monitoring config --images | sort -u | xargs -n1 rtk proxy docker image inspect --format '{{.Id}}'
rtk proxy docker run --rm --pull=never --read-only --cap-drop=ALL \
  --security-opt=no-new-privileges --memory=1g --cpus=2 --pids-limit=128 \
  --user "$(id -u):$(id -g)" --tmpfs /tmp:rw,exec,nosuid,nodev,size=512m \
  -v "$PWD:/src:ro" -v "$PWD/.cache/go-build:/build" -v "$PWD/.cache/go-mod:/mod" \
  -v "$PWD/artifacts/fixtures:/fixtures" -w /src -e GOTOOLCHAIN=local \
  -e GOCACHE=/build -e GOMODCACHE=/mod -e CGO_ENABLED=0 \
  golang@sha256:8a75a689dd0c842764e6df05ff6d8a06fd2c2824f3668352f747bef28e6b39fa \
  sh -ec 'go version
go mod download
go mod verify
go run -mod=readonly ./cmd/fixtures generate /fixtures/corpus
go run -mod=readonly ./cmd/fixtures verify /fixtures/corpus'
```

Expect Go 1.27.5, verified modules and a verified 262-artifact corpus.
Keep the corpus immutable. Each gateway validates [the shared configuration](../config/gateway.json)
before listening. The controller checks placement, private networking, limits,
mounts and readiness. The [routing guide](routing.md) describes startup failures.

## Demonstrate failure and recovery

```sh
rtk proxy python3 tools/failure_checks.py --scenario origin-loss --repeat 1
```

This creates a unique disposable project with fresh Redis processes, two
gateways, a private controlled origin and NGINX. It uses the campaign build
and an ephemeral loopback port. The probe sends six separate GETs through
the proxy. Each successful body must match the manifest size and SHA-256.
The controller checks gateway event order, operation budgets, owner reads
and cleanup. Look for `PASS 1-origin-loss` and read the printed directory's
`evidence.json` and `1-origin-loss/evidence.json`.

| Step | Expected observation |
| --- | --- |
| Fetch manifest index 0 | 200, one origin request, verified 1 MiB |
| Stop the origin and repeat index 0 | 200, same digest, cache hit |
| Request index 258 twice while stopped | Two separate 502 responses with `origin_failure`, one attempted fetch per request |
| Restart the origin and wait for readiness | 200, one origin request for index 258, verified 1,024 bytes |
| Repeat index 258 | 200, one hit, zero new origin requests |

The first warm response uses a gateway hit event while the origin is down.
The final repeat also has an independent origin count. A null observation
during the outage means the origin observer was unavailable. Check
`boundaries` for two hits, four origin attempts and two successful dials,
`redis_reads` for all six reads on Redis B, and `remaining` for empty
inventories. The two failed GETs are independent client requests.
The [recorded result](evidence.md) includes the elapsed times.

## Run the ordinary origin and inspect Grafana

After the campaign exits, choose a fresh project name. Keep the same shell
for the commands below. The build writes the ordinary binaries to
`artifacts/bin`. Use [the proxy guide](proxy.md) for port overrides.

```sh
export COMPOSE_PROJECT_NAME="artifactrelay-demo-$(date +%s)-$$"
export ARTIFACTRELAY_UID="$(id -u)" ARTIFACTRELAY_GID="$(id -g)"
rtk proxy python3 tools/proxy_checks.py build
rtk proxy docker compose --profile monitoring up -d --pull never
rtk proxy docker compose --profile monitoring ps
```

Wait for the services to start. Open [ArtifactRelay retrieval](http://127.0.0.1:3000/d/retrieval)
as an anonymous viewer. Run a request twice and check the digest on each
response. Use a short time range and refresh after several five-second
scrapes. The cache results and origin panels show rates. Use the probe
evidence for exact counts and peaks between scrapes.

```sh
digest=$(rtk proxy python3 -c 'import json; print(json.load(open("artifacts/fixtures/corpus/manifest.json"))["artifacts"][0]["sha256"])')
for request in 1 2; do
  rtk proxy curl -fsS --max-time 10 "http://127.0.0.1:8080/artifacts/$digest" | sha256sum
done
```

Both hashes should equal the digest. The normal origin verifies the full
corpus at startup and serves files from the read-only mount. A startup
connection error calls for checking service logs before sending a new request.

## Inventory and cleanup

Campaigns remove their own temporary services, networks and disposable
volumes. For the manual stack, use the exact name chosen above. Inspect the
lists before stopping the stack. If the shell was closed, recover the name
from `rtk proxy docker compose ls -a` or the campaign record and set it
explicitly. Keep any evidence needed from the logs before teardown.

```sh
: "${COMPOSE_PROJECT_NAME:?Set the exact demo project name}"
label="label=com.docker.compose.project=$COMPOSE_PROJECT_NAME"
rtk proxy docker ps -a --filter "$label"
rtk proxy docker network ls --filter "$label"
rtk proxy docker volume ls --filter "$label"
rtk proxy docker compose --profile monitoring down
rtk proxy du -sh artifacts .cache
```

Repeat the inventory to verify cleanup. Manual `down` preserves the
Prometheus and Grafana volumes. For a disposable demo, after inspecting
the exact project and archiving anything needed, explicitly use
`rtk proxy docker compose --profile monitoring down --volumes` to remove
its volumes. Keep shared images, Go caches and the immutable corpus.
The evidence directory contains `day1` and `ticket*` records. Preserve
the latest accepted campaigns, their source runs and unresolved failures
until explicitly archived or deleted. Avoid global Docker cleanup.

The ten-GiB project budget includes 320 MiB for fixtures, 4,096 MiB for
images, 2,048 MiB for build/dependency caches, 512 MiB scratch, 256 MiB
evidence, 100 MiB logs, 1,024 MiB metrics and 64 MiB other state.
Keep two GiB free on the host in addition to planned use. These are
accounting limits. Check other checkouts and retained volumes separately.
