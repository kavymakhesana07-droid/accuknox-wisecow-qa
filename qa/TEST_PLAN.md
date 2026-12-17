# QA Test Plan — AccuKnox QA Trainee Practical Assessment

**Project:** `kavymakhesana07-droid/accuknox-wisecow-qa`  
**Owner:** Kavy Makhesana  
**Assessment Scope:** Problem Statement 1 (Wisecow Containerization, Kubernetes Deployment, TLS Ingress Challenge, GitHub Actions CI/CD) & Problem Statement 2 (System Health Monitoring & Application Health Checker Python CLIs)

---

## 1. QA Strategy

Testing follows a shift-left, layered verification strategy combining static manifest/container validation, deterministic Python unit and local HTTP integration tests, and automated end-to-end Kubernetes cluster verification inside CI:

1. **Static & Configuration Validation (`tests/test_k8s_and_docker.py`):**
   - Validates `Dockerfile` instructions (`ubuntu:24.04`, `fortune-mod`, `cowsay`, `netcat-openbsd`, `/usr/games` on `PATH`, non-root user `wisecow`, port `4499`).
   - Parses all Kubernetes YAML manifests (`k8s/*.yaml`) using `yaml.safe_load_all` and asserts resource specifications, probes, non-root `securityContext`, `ClusterIP` mapping (`80 -> 4499`), and Ingress TLS configuration (`wisecow.local`, `wisecow-tls`).
2. **Unit & Local Integration Testing (`tests/test_system_health_monitor.py`, `tests/test_app_health_checker.py`):**
   - Uses `pytest` with mocked `psutil` metrics/exceptions (including `psutil.AccessDenied` resilience) for deterministic threshold and alert verification.
   - Uses an ephemeral local `http.server.ThreadingHTTPServer` bound to `127.0.0.1:0` to test HTTP `200` (`up`), `503` (`down`), connection refused, request timeouts, `--contains` body matching, custom `--header`, `--log-file`, and `--json` outputs.
3. **CI/CD & Ephemeral Cluster E2E Verification (`.github/workflows/ci-cd.yml`):**
   - Runs `pytest` and `ruff` linting on every push/PR.
   - Builds and pushes the container image to GitHub Container Registry (`ghcr.io/kavymakhesana07-droid/accuknox-wisecow-qa`).
   - Provisions a `kind` Kubernetes cluster with `ingress-nginx`, generates an ephemeral `openssl` TLS certificate into secret `wisecow-tls`, applies all manifests, and verifies end-to-end HTTPS (`https://wisecow.local`) using `curl` and `scripts/app_health_checker.py`.

---

## 2. Scope

### In Scope
- `wisecow.sh`, `Dockerfile`, `.dockerignore`
- `k8s/namespace.yaml`, `k8s/deployment.yaml`, `k8s/service.yaml`, `k8s/ingress-tls.yaml`
- `.github/workflows/ci-cd.yml`
- `scripts/system_health_monitor.py`, `scripts/app_health_checker.py`
- `tests/test_k8s_and_docker.py`, `tests/test_system_health_monitor.py`, `tests/test_app_health_checker.py`
- `qa/test_cases.csv` (`TC-001` through `TC-020`)

### Out of Scope
- Committing real private TLS keys, kubeconfigs, or cloud credentials into the public repository.
- Modifying upstream `wisecow.sh` application logic beyond container runtime packaging and non-root filesystem permissions.
- Load/performance benchmarking beyond functional latency capture and readiness verification.

---

## 3. Test Environment

| Component | Local / Developer Environment | CI/CD Environment (`ubuntu-latest`) |
|---|---|---|
| **OS / Runtime** | Windows / Linux, Python 3.11+ | Ubuntu (`ubuntu-latest`), Python 3.11+ |
| **Container Engine** | Docker Desktop / Docker Engine | Docker Engine + Buildx |
| **Kubernetes** | `kind` / `minikube` / `kubectl` | `kind` (`helm/kind-action`) + `ingress-nginx` |
| **TLS Certificates** | Ephemeral `openssl` self-signed cert | Ephemeral `openssl` self-signed cert (`wisecow-tls`) |
| **Python Dependencies** | `psutil`, `requests`, `PyYAML`, `pytest` | `psutil`, `requests`, `PyYAML`, `pytest`, `ruff` |

---

## 4. Requirements Traceability Matrix (RTM)

| Requirement ID | Assessment Requirement / Goal | Implementation Files | Automated Verification | QA Test Case IDs |
|---|---|---|---|---|
| **PS1-REQ-01** | Containerize `wisecow` (`fortune-mod`, `cowsay`, `netcat-openbsd`, `/usr/games` `PATH`, non-root user, port `4499`) | `wisecow.sh`, `Dockerfile`, `.dockerignore` | `tests/test_k8s_and_docker.py` | `TC-001`, `TC-002`, `TC-003`, `TC-004` |
| **PS1-REQ-02** | Deploy `wisecow` on Kubernetes with probes, non-root `securityContext`, and `ClusterIP` Service (`80 -> 4499`) | `k8s/namespace.yaml`, `k8s/deployment.yaml`, `k8s/service.yaml` | `tests/test_k8s_and_docker.py`, `.github/workflows/ci-cd.yml` | `TC-005`, `TC-006`, `TC-007`, `TC-008` |
| **PS1-CHAL-TLS** | **Challenge Goal (TLS):** Expose `wisecow` via Kubernetes TLS Ingress (`wisecow.local`, `wisecow-tls` secret, SSL redirect) | `k8s/ingress-tls.yaml`, `.github/workflows/ci-cd.yml` | `tests/test_k8s_and_docker.py`, CI `deploy-and-verify` job | `TC-009`, `TC-010`, `TC-011` |
| **PS1-CHAL-CICD** | **Challenge Goal (CI/CD):** Automate test, GHCR image build/push, and Continuous Deployment to `kind` cluster | `.github/workflows/ci-cd.yml` | GitHub Actions `test`, `build-and-push`, `deploy-and-verify` | `TC-012`, `TC-013` |
| **PS2-OBJ-01** | **Objective 1:** System Health Monitor checking CPU, memory, disk, and process count with threshold alerts & logging | `scripts/system_health_monitor.py` | `tests/test_system_health_monitor.py` | `TC-014`, `TC-015`, `TC-016` |
| **PS2-OBJ-04** | **Objective 4:** Application Health Checker classifying HTTP/HTTPS endpoints as `up`/`down`, checking body/headers/TLS, and logging | `scripts/app_health_checker.py` | `tests/test_app_health_checker.py`, CI `deploy-and-verify` job | `TC-017`, `TC-018`, `TC-019`, `TC-020` |

---

## 5. Entry & Exit Criteria

- **Entry Criteria:** All implementation files and unit test suites exist; Python dependencies (`requirements.txt`) are installed.
- **Exit Criteria:**
  1. `pytest -v` passes all tests in `tests/` with zero failures.
  2. `qa/test_cases.csv` passes RFC-4180 `csv.DictReader` schema validation with `>= 20` test cases (`TC-001`..`TC-020`).
  3. GitHub Actions workflow `.github/workflows/ci-cd.yml` completes `test`, `build-and-push`, and `deploy-and-verify` jobs cleanly on `main`.
