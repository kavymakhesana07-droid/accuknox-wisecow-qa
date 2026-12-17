# AccuKnox QA Trainee Practical Assessment — Design Spec

**Date:** 2026-12-17  
**Author:** Kavy Makhesana  
**Target Repository:** Public GitHub repository `kavymakhesana07-droid/accuknox-wisecow-qa`  
**Source Assessment:** `Accuknox-QA-Trainee-Practical-Assessment_2024.pdf`

---

## 1. Goals & Scope
1. **Problem Statement 1 (Wisecow Containerization, Kubernetes, TLS, CI/CD):**
   - Package `nyrahul/wisecow` (`wisecow.sh`) into a reproducible Docker image (`ubuntu:24.04`, `fortune-mod`, `cowsay`, `netcat-openbsd`, `/usr/games` on `PATH`, non-root user, port `4499`).
   - Provide Kubernetes manifests (`Namespace`, `Deployment`, `Service`, `Ingress` with TLS) for deployment and exposure.
   - Implement a GitHub Actions CI/CD workflow that:
     - Runs unit/manifest tests (`pytest`, YAML validation).
     - Builds and pushes the Docker image to GitHub Container Registry (`ghcr.io`).
     - **[Challenge Goal — CD]:** Spins up an ephemeral `kind` Kubernetes cluster in CI, deploys the manifests + `ingress-nginx`, creates an ephemeral TLS certificate secret (`wisecow-tls`), and verifies HTTPS access end-to-end (plus optional external cluster deploy via `KUBECONFIG_B64` secret).
     - **[Challenge Goal — TLS]:** Terminates TLS at the Kubernetes `Ingress` (`wisecow.local` over HTTPS).
2. **Problem Statement 2 (Python Automation — Objectives 1 & 4):**
   - **Objective 1 (`scripts/system_health_monitor.py`):** Monitors CPU %, memory %, disk %, and running process count against configurable thresholds; emits alerts to console and log file.
   - **Objective 4 (`scripts/app_health_checker.py`):** Checks HTTP/HTTPS endpoints, classifies status as `up` or `down` from status codes/reachability, records latency, and logs results.
3. **QA Deliverables:**
   - Deterministic `pytest` suite (`tests/`) covering both Python scripts and Kubernetes/Dockerfile validation.
   - Structured QA Test Case suite (`qa/test_cases.csv` + `qa/TEST_PLAN.md`) ready for Google Sheets sharing.

## 2. Non-Goals & Security Constraints
- Never commit private TLS keys, kubeconfigs, or tokens to the public repository; generate ephemeral TLS certificates dynamically during CI/deploy.
- Run the Wisecow container as a non-root user (`wisecow`) with a writable `/app` directory for the `response` named pipe (`mkfifo`).
- Keep scripts dependency-light (`psutil`, `requests`, `PyYAML`, `pytest`).

## 3. Approaches Considered
- **Selected:** Multi-stage/clean Ubuntu container + Kubernetes `Ingress` (`ingress-nginx`) TLS termination + GitHub Actions CI/CD with `ghcr.io` and `kind` E2E verification + Python 3 scripts (`psutil` + `requests`).
- **Rejected:** Baking TLS/stunnel inside `wisecow.sh` (tightly couples TLS certs to container image) or Bash-only scripts (less portable across Windows/Linux and harder to unit-test cleanly with `pytest`).
