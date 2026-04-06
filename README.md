# Syncarr | Media Instance Synchronization

![Syncarr Logo](Syncarr_logo.png)

Syncarr is a modern web-based orchestrator designed to synchronize media instances like **Radarr**, **Sonarr**, and **Lidarr**. It ensures your movie, series, and music libraries are perfectly aligned across multiple nodes with a high-performance, responsive UI.

## ✨ Features
- **Modern Dashboard:** High-performance UI with glassmorphism design.
- **Instance Syncing:** Synchronize Radarr, Sonarr, and Lidarr instances effortlessly.
- **Silent Background Operation:** Run Syncarr as a service on Windows or in the background on Linux.
- **Optional Auth:** Toggle built-in authentication for use with external systems like Authelia or Nginx Auth.
- **Auto-Syncing:** Highly configurable sync intervals per job.

## 🚀 Installation

### 🐧 Linux
1. Clone the repository: `git clone https://github.com/[YOUR_USERNAME]/Syncarr.git`
2. Run the background script: `./run_background.sh`
3. Access the web interface at `http://your-ip:28245`.

### 🪟 Windows
1. Clone or download the repository.
2. Open PowerShell as Administrator.
3. Run the service manager: `.\service_manager.ps1 install`
4. Access the web interface at `http://localhost:28245`.

## ⚙️ Configuration
On first run, Syncarr generates:
- A random JWT signing secret
- A one-time admin password for the `admin` account

The generated bootstrap credentials are written to `initial_admin_credentials.txt`. Sign in with those credentials, then rotate them from the **Settings** tab. If you're using external authentication (e.g., Authelia), you can disable built-in auth to skip the login screen.

## 🤝 Support
If you enjoy using Syncarr and would like to support its development, you can buy me a coffee:
[![Buy Me A Coffee](https://img.shields.io/badge/Buy_Me_A_Coffee-Support-yellow?style=for-the-badge&logo=buy-me-a-coffee)](https://buymeacoffee.com/Nat20labs)

---
*Created with NextGen Interface V2. Powered by FastAPI & Alpine.js.*
