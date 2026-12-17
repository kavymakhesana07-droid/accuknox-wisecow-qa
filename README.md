# AccuKnox QA Trainee Practical Assessment (`accuknox-wisecow-qa`)

Complete implementation and QA verification suite for the **AccuKnox QA Trainee Practical Assessment**, covering:

1. **Problem Statement 1:** Containerization of `wisecow`, Kubernetes manifests (`Namespace`, `Deployment`, `ClusterIP` `Service`, and **TLS `Ingress` Challenge**), and **GitHub Actions CI/CD** pushing to GHCR (`ghcr.io`) and deploying to an ephemeral `kind` Kubernetes cluster (**Continuous Deployment Challenge**).
2. **Problem Statement 2 (Objectives 1 & 4):** Python CLI tools for **System Health Monitoring** (`scripts/system_health_monitor.py`) and **Application Health Checking** (`scripts/app_health_checker.py`), backed by deterministic `pytest` test suites.
3. **QA Deliverables:** Formal Test Plan (`qa/TEST_PLAN.md`) with Requirements Traceability Matrix and a 20-case RFC-4180 test matrix (`qa/test_cases.csv`).

---

## Repository Structure

```text
accuknox-wisecow-qa/
├── .github/
│   └── workflows/
│       └── ci-cd.yml                   # Test, GHCR build/push, and kind CD + TLS verification
├── k8s/
│   ├── namespace.yaml                  # Namespace: wisecow (PSS restricted)
│   ├── deployment.yaml                 # 2-replica non-root Deployment with TCP probes (4499)
│   ├── service.yaml                    # ClusterIP Service: wisecow-service (80 -> 4499)
│   ├── networkpolicy.yaml              # NetworkPolicy allowing TCP/4499 only from ingress-nginx
│   └── ingress-tls.yaml                # NGINX Ingress with TLS (wisecow.local / wisecow-tls)
├── qa/
│   ├── TEST_PLAN.md                    # QA strategy, environment, and RTM
│   └── test_cases.csv                  # 20 structured QA test cases (TC-001..TC-020)
├── scripts/
│   ├── __init__.py
│   ├── system_health_monitor.py        # Objective 1: CPU, memory, disk & process monitor
│   └── app_health_checker.py           # Objective 4: HTTP/HTTPS uptime & content checker
├── tests/
│   ├── test_k8s_and_docker.py          # Dockerfile & Kubernetes YAML validation tests
│   ├── test_system_health_monitor.py   # Unit tests for system_health_monitor.py
│   └── test_app_health_checker.py      # Unit & HTTP server integration tests
├── Dockerfile                          # ubuntu:24.04 non-root wisecow image (port 4499)
├── .dockerignore
├── wisecow.sh                          # Wisecow HTTP cowsay/fortune server script
├── requirements.txt                    # psutil, requests, PyYAML, pytest
└── README.md
```

---

## Architecture

```mermaid
flowchart LR
    GHA["GitHub Actions CI/CD"] -->|"Build & Push Image"| GHCR["GHCR (ghcr.io/kavymakhesana07-droid/accuknox-wisecow-qa)"]
    GHA -->|"Provision & Deploy"| KIND["Kubernetes kind Cluster"]
    GHCR -->|"Pull Image"| PODS["wisecow Pods (non-root, port 4499)"]
    KIND --> ING["ingress-nginx TLS (wisecow.local / wisecow-tls)"]
    ING -->|"HTTP/80 -> TargetPort/4499"| SVC["wisecow-service (ClusterIP)"]
    SVC --> PODS
    GHA -->|"Verify HTTPS Endpoint"| CHECK["scripts/app_health_checker.py"]
    CHECK -->|"HTTPS + Host: wisecow.local (--cacert)"| ING
```

---

## Problem Statement 1: Wisecow Docker, Kubernetes TLS & CI/CD

### 1. Local Docker Build & Run

The `Dockerfile` uses `ubuntu:24.04`, installs `fortune-mod`, `cowsay`, and `netcat-openbsd`, adds `/usr/games` to `PATH`, runs as non-root user `wisecow`, and exposes port `4499`:

```bash
docker build -t wisecow:local .
docker run -d --name wisecow-local -p 4499:4499 wisecow:local
curl -i http://127.0.0.1:4499
docker rm -f wisecow-local
```

### 2. Kubernetes Deployment with Ephemeral TLS (`openssl`)

No private TLS keys are committed to this repository. Generate an ephemeral self-signed certificate for `wisecow.local` at deploy time and create the `wisecow-tls` Secret before applying manifests:

```bash
kubectl apply -f k8s/namespace.yaml

openssl req -x509 -nodes -days 30 -newkey rsa:2048 \
  -keyout /tmp/wisecow.key -out /tmp/wisecow.crt \
  -subj "/CN=wisecow.local/O=AccuKnox-QA" \
  -addext "subjectAltName=DNS:wisecow.local"

kubectl -n wisecow create secret tls wisecow-tls \
  --cert=/tmp/wisecow.crt --key=/tmp/wisecow.key \
  --dry-run=client -o yaml | kubectl apply -f -

kubectl apply -f k8s/deployment.yaml -f k8s/service.yaml -f k8s/networkpolicy.yaml -f k8s/ingress-tls.yaml
kubectl -n wisecow rollout status deployment/wisecow
```

Verify HTTPS access through `ingress-nginx` (and with `scripts/app_health_checker.py`):

```bash
kubectl port-forward svc/ingress-nginx-controller -n ingress-nginx 8443:443
curl -s --cacert /tmp/wisecow.crt --resolve wisecow.local:8443:127.0.0.1 https://wisecow.local:8443
python scripts/app_health_checker.py \
  --url https://127.0.0.1:8443 \
  --header "Host: wisecow.local" \
  --cacert /tmp/wisecow.crt \
  --contains "<pre>"
```

### 3. GitHub Actions CI/CD Pipeline (`.github/workflows/ci-cd.yml`)

- **`test`:** Installs `requirements.txt`, runs `pytest -v` and `ruff` checks.
- **`build-and-push`:** Builds the Docker image and pushes it to `ghcr.io/kavymakhesana07-droid/accuknox-wisecow-qa` (`latest` and commit SHA tags).
- **`deploy-and-verify`:** Creates a `kind` cluster, installs `ingress-nginx`, creates an ephemeral `wisecow-tls` secret with `openssl`, deploys `k8s/*.yaml`, verifies HTTPS responses and SSL redirect behavior, and runs `scripts/app_health_checker.py`.

---

## Problem Statement 2: Python Health Monitoring & Checking Scripts

Install dependencies first:

```bash
pip install -r requirements.txt
```

### Objective 1: System Health Monitor (`scripts/system_health_monitor.py`)

Monitors CPU %, memory %, disk %, and running process count against configurable thresholds, emitting console alerts, optional appended log entries, and JSON output.

**Supported CLI Flags:**
- `--cpu-threshold` — CPU utilization alert threshold %
- `--mem-threshold` — Memory utilization alert threshold %
- `--disk-threshold` — Disk utilization alert threshold %
- `--proc-threshold` — Running process count alert threshold
- `--disk-path` — Filesystem path to inspect for disk usage
- `--log-file` — Path to append timestamped monitoring/alert logs
- `--json` — Emit structured JSON output to stdout
- `--once` — Run a single check cycle and exit (`0` if healthy, `1` if any threshold is breached)
- `--interval` — Polling interval in seconds when running continuously

**Examples:**

```bash
# Single check with custom thresholds and JSON output
python scripts/system_health_monitor.py \
  --once \
  --cpu-threshold 80 \
  --mem-threshold 80 \
  --disk-threshold 85 \
  --proc-threshold 500 \
  --disk-path / \
  --log-file system_health.log \
  --json

# Continuous monitoring every 10 seconds
python scripts/system_health_monitor.py --interval 10 --log-file system_health.log
```

### Objective 4: Application Health Checker (`scripts/app_health_checker.py`)

Checks one or more HTTP/HTTPS endpoints, classifies each as `up` or `down` based on status code, reachability, timeout, and optional body substring matching, records latency in milliseconds, and logs results.

**Supported CLI Flags:**
- `--url` — Target URL(s) to check
- `--expected-status` — Expected HTTP status code(s)
- `--timeout` — Request timeout in seconds
- `--insecure` — Skip TLS certificate verification (when no CA bundle is provided)
- `--cacert` — Path to a CA/self-signed certificate file for strict TLS verification
- `--contains` — Required substring in the HTTP response body
- `--header` — Custom HTTP request header (e.g., `"Host: wisecow.local"`)
- `--log-file` — Path to append check results
- `--json` — Emit structured JSON output to stdout

**Examples:**

```bash
# Check local Wisecow container
python scripts/app_health_checker.py \
  --url http://127.0.0.1:4499/ \
  --expected-status 200 \
  --timeout 5 \
  --contains "<pre>" \
  --log-file app_health.log

# Check Kubernetes TLS Ingress with self-signed cert and JSON output
python scripts/app_health_checker.py \
  --url https://127.0.0.1/ \
  --header "Host: wisecow.local" \
  --insecure \
  --contains "<pre>" \
  --json
```

---

## QA & Testing

Run the full automated `pytest` suite:

```bash
pytest -v
```

Review QA documentation and test cases:
- **Test Plan & Requirements Traceability Matrix:** [qa/TEST_PLAN.md](qa/TEST_PLAN.md)
- **20-Case QA Test Matrix (RFC-4180 CSV):** [qa/test_cases.csv](qa/test_cases.csv)

Validate the CSV test matrix structure locally:

```bash
python -c "import csv; rows=list(csv.DictReader(open('qa/test_cases.csv', encoding='utf-8'))); assert len(rows)>=20; print('CSV rows:', len(rows))"
```
