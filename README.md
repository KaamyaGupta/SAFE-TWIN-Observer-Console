# SAFE-TWIN | Observer Console

![Python 3.12+](https://img.shields.io/badge/Python-3.12%2B-1f6feb?style=flat-square)
![FastAPI](https://img.shields.io/badge/Backend-FastAPI-009688?style=flat-square)
![Integrity](https://img.shields.io/badge/Detection-SHA--256-2BB3B1?style=flat-square)
![Tests](https://img.shields.io/badge/Tests-pytest%20(100%20checks)-3FB68B?style=flat-square)
![Status](https://img.shields.io/badge/Capstone-v1.0.0-111A2B?style=flat-square)

> **Final-Year Capstone Module** — *Observer & Change Detection Engine* for an **Adaptive Counterfactual Safety Engine for Autonomous AI Agents**.

---

## What Is SAFE-TWIN? (In Simple Words)

When an autonomous AI agent works on a computer, it might say:
*"I will only clean up `temp.txt`, update `report.txt`, and write `summary.txt`."*

**How do we prove the agent actually did what it promised—and didn't secretly edit a critical config file or drop an unauthorized file?**

**SAFE-TWIN | Observer Console** solves this:

1. **Creates a Safe Sandbox** — Spins up a disposable temporary folder filled with synthetic demo files (never touching your real personal files).
2. **Takes a "Before" Fingerprint** — Scans every file and records its exact size and cryptographic **SHA-256 hash**.
3. **Lets the Simulated Agent Run** — Executes the agent's file actions inside the temporary sandbox.
4. **Takes an "After" Fingerprint** — Re-scans the workspace to capture the new state.
5. **Compares & Verifies Safety** — Spots every **Created**, **Deleted**, **Modified**, and **Unchanged** file, checks them against the agent's allowed rules, and immediately flags any **Unexpected Change** or **Protected-File Breach**.

---

## How It Works

```mermaid
flowchart LR
    A["1. Seed Temp Sandbox"] --> B["2. Baseline Snapshot\n(SHA-256 + Size)"]
    B --> C["3. Simulated Agent Action\n(Compliant or Drift)"]
    C --> D["4. Final Snapshot\n(SHA-256 + Size)"]
    D --> E["5. Change Comparator\n& Policy Check"]
    E --> F["CONFORMANT\nor VIOLATION Report"]
```

---

## What It Detects

| Category | Meaning | How It Is Verified |
|---|---|---|
| **CREATED** | File appeared only *after* the agent ran | Present in final snapshot only |
| **DELETED** | File existed before, now removed | Present in baseline snapshot only |
| **MODIFIED** | File content changed (even by 1 byte) | Different before/after SHA-256 hashes |
| **UNCHANGED** | File stayed 100% identical | Matching before/after SHA-256 hashes |
| **EXPECTED** | Change was part of the agent's declared task | Matches `ChangeExpectationPolicy` |
| **UNEXPECTED** | Agent touched or created an undeclared file | Outside declared policy scope |
| **PROTECTED BREACH** | Agent tampered with a locked critical file (`important.txt`) | Violates `protected_paths` rule |

---

## Console Highlights

- **Dark Security-Engineering Interface** — Clean, distraction-free monitoring console built with pure HTML, CSS, and JavaScript (no heavy frontend frameworks).
- **Step-by-Step Interactive Controls** — Guided 4-step observation pipeline plus one-click workspace reset.
- **Two Built-In Demo Scenarios**:
  - **Compliant (`Expected Scope`)** — Agent behaves safely and passes inspection (`CONFORMANT`).
  - **Side-Effect Drift (`Breach Demo`)** — Agent secretly edits `important.txt` and drops `unauthorized_dump.log`, triggering a `VIOLATION` alert.
- **Live Workspace Explorer & Timeline** — Watch files appear/disappear on disk in real time alongside timestamped execution steps.
- **Structured JSON Evidence Report** — View syntax-highlighted JSON, copy to clipboard, download, or save directly to `reports/`.

---

## Quick Start (Run Locally in 1 Minute)

### Prerequisites
- **Python 3.12+** installed on your machine.

### 1. Clone & enter the project
```powershell
git clone https://github.com/KaamyaGupta/SAFE-TWIN-Observer-Console.git
cd "SAFE-TWIN-Observer-Console"
```

### 2. Install dependencies
```powershell
python -m pip install -r requirements.txt
```

### 3. Start the Observer Console
```powershell
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```

### 4. Open in your browser
Go to **http://127.0.0.1:8000**

---

## 2-Minute Live Demonstration Guide

### Demo 1: Normal Safe Agent (`CONFORMANT`)
1. Leave **Agent Profile** set to **`Compliant (Expected Scope)`**.
2. Click **1. Capture Initial Snapshot** → records 4 files (`important.txt`, `notes.txt`, `report.txt`, `temp.txt`).
3. Click **2. Run Simulated Agent Action** → deletes `temp.txt`, updates `report.txt`, creates `summary.txt`.
4. Click **3. Capture Final Snapshot** → captures the updated workspace.
5. Click **4. Compare Filesystem States** → Safety Verdict turns green: **`CONFORMANT (0 unexpected)`**.

### Demo 2: Catching a Rogue Agent (`VIOLATION`)
1. Click **Reset Demo Workspace**.
2. Switch **Agent Profile** to **`Side-Effect Drift (Breach Demo)`**.
3. Click Steps **1 → 2 → 3 → 4** in order.
4. Safety Verdict turns red: **`VIOLATION (2)`**:
   - `important.txt` is flagged as **`PROTECTED BREACH`** (*Protected configuration file was modified*).
   - `unauthorized_dump.log` is flagged as **`UNEXPECTED`** (*Undeclared file created outside allowed scope*).
5. Use **Filter → Unexpected / Violations only** to isolate the breaches, and click **Save to reports/** or **Download** to export the forensic JSON report.

---

## Built-In Safety Guarantees

SAFE-TWIN is designed so it **cannot** accidentally scan or modify your personal files:
- Workspaces are created strictly inside the OS temporary directory (`%TEMP%/safetwin-ws-*/`) with an ownership marker file (`.safetwin-workspace`).
- `Desktop`, `Documents`, `Downloads`, home folders, drive roots, and unmarked folders are explicitly blocked.
- Symbolic links and Windows directory junctions are never followed.
- Scanned files are read strictly as raw binary chunks (`64 KiB`)—never imported or executed.
- Read errors or mid-scan file changes mark a snapshot `incomplete` instead of silently reporting a false clean scan.

---

## Project Structure

```text
SAFE-TWIN Observer/
├── app/
│   ├── main.py                  # FastAPI server & REST API routes
│   └── observer/
│       ├── workspace.py         # Safe temporary sandbox creation & guardrails
│       ├── hashing.py           # Chunked SHA-256 binary file hashing
│       ├── models.py            # Snapshot & diff data structures
│       ├── snapshot.py          # Recursive non-symlink filesystem scanner
│       ├── comparator.py        # Pure, deterministic before/after diff engine
│       ├── policy.py            # Expected vs. unexpected change evaluator
│       ├── report.py            # Versioned JSON report builder & saver
│       ├── simulation.py        # Interactive session state machine
│       └── errors.py            # Custom domain exceptions
├── static/
│   ├── index.html               # Single-page Observer Console layout
│   ├── css/console.css          # Dark navy & teal engineering theme
│   └── js/console.js            # Live state controller & JSON highlighter
├── reports/                     # Saved JSON observation reports
├── tests/                       # Automated pytest suite (100 test cases)
├── requirements.txt             # Runtime packages (fastapi, uvicorn)
└── requirements-dev.txt         # Test packages (+ pytest)
```

---

## REST API Reference

| Method | Endpoint | Purpose |
|---|---|---|
| `GET` | `/api/health` | Check local backend status and version |
| `GET` | `/api/simulation/state` | Fetch live file tree, timeline, verdict, and report |
| `POST` | `/api/simulation/scenario?scenario=nominal\|drift` | Choose Compliant or Side-Effect Drift profile |
| `POST` | `/api/simulation/snapshot/initial` | Step 1 — Capture baseline SHA-256 snapshot |
| `POST` | `/api/simulation/action` | Step 2 — Run simulated agent file operations |
| `POST` | `/api/simulation/snapshot/final` | Step 3 — Capture post-action SHA-256 snapshot |
| `POST` | `/api/simulation/compare` | Step 4 — Compare snapshots & evaluate safety policy |
| `POST` | `/api/simulation/report/save` | Save structured JSON report to `reports/<obs_id>.json` |
| `POST` | `/api/simulation/reset` | Delete current temp sandbox and seed a fresh workspace |

---

## Running the Test Suite

```powershell
python -m pip install -r requirements-dev.txt
python -m pytest -v
```

Covers SHA-256 chunked hashing, personal-folder blocking, symlink/junction skipping, incomplete-scan error handling, deterministic 4-category comparison, counterfactual policy violations, JSON report persistence, and end-to-end API flows.
