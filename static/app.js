const DEFAULT_JOB_CONFIG = {
    url_a: "",
    key_a: "",
    url_b: "",
    key_b: "",
    profile_b: "",
    path_b: "",
    profile_a: "",
    path_a: "",
    bidirectional: false,
    debug_logging: false,
    skip_ssl_verify: false,
    sync_missing: false,
    unmonitor_if_downloaded: false,
};

function blankJobForm() {
    return {
        id: null,
        name: "",
        type: "radarr",
        interval_minutes: 60,
        config: { ...DEFAULT_JOB_CONFIG },
    };
}

function formatApiError(payload, fallbackMessage) {
    if (payload && typeof payload.detail === "string") {
        return payload.detail;
    }
    if (payload && typeof payload.message === "string") {
        return payload.message;
    }
    return fallbackMessage;
}

async function parseApiResponse(response, fallbackMessage) {
    const payload = await response.json().catch(() => ({}));
    if (!response.ok) {
        throw new Error(formatApiError(payload, fallbackMessage));
    }
    return payload;
}

function app() {
    return {
        token: localStorage.getItem("syncarr_token") || null,
        loginForm: { username: "", password: "" },
        loginError: "",
        currentTab: "jobs",
        jobs: [],
        progressInterval: null,
        showJobModal: false,
        editingJob: null,
        jobForm: blankJobForm(),
        settingsForm: { username: "admin", password: "", auth_enabled: true },
        portForm: { port: 28245 },
        settingsStatus: "",
        settingsSuccess: false,
        updateStatus: "",
        updateMessage: "",
        adminPollTimer: null,
        adminStatus: { action: null, state: "idle", message: "" },
        logs: [],
        selectedJobLogId: null,
        profilesA: [],
        foldersA: [],
        profilesB: [],
        foldersB: [],

        authHeaders(extra = {}) {
            return this.token ? { ...extra, Authorization: `Bearer ${this.token}` } : extra;
        },

        resetJobMetadata() {
            this.profilesA = [];
            this.foldersA = [];
            this.profilesB = [];
            this.foldersB = [];
        },

        async fetchAdminStatus() {
            const response = await fetch("/api/admin/status", {
                headers: this.authHeaders(),
            });
            const status = await parseApiResponse(response, "Failed to read admin status");
            this.adminStatus = status;
            return status;
        },

        pollAdminAction(expectedAction, onSuccess) {
            if (this.adminPollTimer) {
                clearInterval(this.adminPollTimer);
            }

            this.adminPollTimer = setInterval(async () => {
                try {
                    const status = await this.fetchAdminStatus();
                    if (status.action !== expectedAction) {
                        return;
                    }
                    if (expectedAction === "update") {
                        this.updateStatus = status.state;
                        this.updateMessage = status.message;
                    }
                    if (status.state === "success") {
                        clearInterval(this.adminPollTimer);
                        this.adminPollTimer = null;
                        if (onSuccess) {
                            onSuccess();
                        }
                    }
                    if (status.state === "error") {
                        clearInterval(this.adminPollTimer);
                        this.adminPollTimer = null;
                        if (expectedAction === "update") {
                            this.updateStatus = "error";
                            this.updateMessage = status.message;
                        } else {
                            alert(status.message);
                        }
                    }
                } catch (error) {
                    if (expectedAction === "update") {
                        this.updateMessage = "Waiting for Syncarr to come back online...";
                    }
                }
            }, 2000);
        },

        async init() {
            try {
                const response = await fetch("/api/auth/status");
                const data = await parseApiResponse(response, "Failed to read auth status");
                this.settingsForm.auth_enabled = data.auth_enabled;
                if (!data.auth_enabled) {
                    this.token = "bypass_active";
                }
            } catch (error) {
                console.error("Auth status check failed", error);
            }

            if (this.token) {
                await this.fetchAdminStatus();
                await this.fetchSettings();
                await this.fetchJobs();
            }
        },

        async login() {
            this.loginError = "";
            try {
                const formData = new FormData();
                formData.append("username", this.loginForm.username.trim());
                formData.append("password", this.loginForm.password);
                const response = await fetch("/token", { method: "POST", body: formData });
                const data = await parseApiResponse(response, "Invalid credentials");
                this.token = data.access_token;
                localStorage.setItem("syncarr_token", this.token);
                await this.fetchSettings();
                await this.fetchJobs();
            } catch (error) {
                this.loginError = error.message;
            }
        },

        async fetchSettings() {
            if (!this.token) {
                return;
            }
            try {
                const response = await fetch("/api/auth/settings", {
                    headers: this.authHeaders(),
                });
                const data = await parseApiResponse(response, "Failed to load settings");
                this.portForm.port = data.port;
                this.settingsForm.username = data.username;
                this.settingsForm.auth_enabled = data.auth_enabled;
                this.loginForm.username = this.loginForm.username || data.username;
            } catch (error) {
                console.error("Fetch settings failed", error);
            }
        },

        logout() {
            this.token = null;
            this.jobs = [];
            this.loginForm.password = "";
            this.adminStatus = { action: null, state: "idle", message: "" };
            localStorage.removeItem("syncarr_token");
            if (this.progressInterval) {
                clearInterval(this.progressInterval);
                this.progressInterval = null;
            }
            if (this.adminPollTimer) {
                clearInterval(this.adminPollTimer);
                this.adminPollTimer = null;
            }
        },

        async fetchJobs() {
            if (!this.token) {
                return;
            }
            try {
                const response = await fetch("/api/jobs", { headers: this.authHeaders() });
                if (response.status === 401) {
                    this.logout();
                    return;
                }
                this.jobs = await parseApiResponse(response, "Failed to load jobs");

                for (const job of this.jobs) {
                    if (job.status === "Running") {
                        try {
                            const progressResponse = await fetch(`/api/jobs/${job.id}/progress`, {
                                headers: this.authHeaders(),
                            });
                            const progress = await parseApiResponse(progressResponse, "Failed to load progress");
                            job.progress = progress.has_progress ? progress : null;
                        } catch (error) {
                            job.progress = null;
                        }
                    } else {
                        job.progress = null;
                    }
                }

                const anyRunning = this.jobs.some((job) => job.status === "Running");
                if (anyRunning && !this.progressInterval) {
                    this.progressInterval = setInterval(() => this.fetchJobs(), 3000);
                } else if (!anyRunning && this.progressInterval) {
                    clearInterval(this.progressInterval);
                    this.progressInterval = null;
                }
            } catch (error) {
                console.error("Fetch jobs failed", error);
            }
        },

        openJobModal(job = null) {
            this.editingJob = job;
            this.jobForm = job
                ? {
                    ...JSON.parse(JSON.stringify(job)),
                    config: { ...DEFAULT_JOB_CONFIG, ...(job.config || {}) },
                }
                : blankJobForm();
            this.showJobModal = true;
            this.resetJobMetadata();
        },

        async saveJob() {
            if (!this.jobForm.name.trim()) {
                alert("Job name is required");
                return;
            }
            const url = this.editingJob ? `/api/jobs/${this.jobForm.id}` : "/api/jobs";
            const method = this.editingJob ? "PUT" : "POST";

            try {
                const response = await fetch(url, {
                    method,
                    headers: this.authHeaders({ "Content-Type": "application/json" }),
                    body: JSON.stringify({
                        ...this.jobForm,
                        name: this.jobForm.name.trim(),
                    }),
                });
                await parseApiResponse(response, "Failed to save configuration");
                this.showJobModal = false;
                await this.fetchJobs();
            } catch (error) {
                alert(error.message);
            }
        },

        async deleteJob(id) {
            if (!confirm("Confirm permanent deletion of this sync job?")) {
                return;
            }
            try {
                const response = await fetch(`/api/jobs/${id}`, {
                    method: "DELETE",
                    headers: this.authHeaders(),
                });
                await parseApiResponse(response, "Failed to delete job");
                await this.fetchJobs();
            } catch (error) {
                alert(error.message);
            }
        },

        async runJob(jobId) {
            try {
                const response = await fetch(`/api/jobs/${jobId}/run`, {
                    method: "POST",
                    headers: this.authHeaders(),
                });
                await parseApiResponse(response, "Execution trigger failed.");
                await this.fetchJobs();
            } catch (error) {
                alert(error.message);
            }
        },

        async viewJobLogs(jobId) {
            this.currentTab = "logs";
            this.selectedJobLogId = jobId;
            this.logs = [];
            await this.fetchJobLogs();
        },

        async fetchJobLogs() {
            if (!this.selectedJobLogId) {
                return;
            }
            try {
                const response = await fetch(`/api/jobs/${this.selectedJobLogId}/logs`, {
                    headers: this.authHeaders(),
                });
                const data = await parseApiResponse(response, "Failed to load logs");
                this.logs = data.logs.map((text, index) => ({ id: index + 1, text }));
                this.$nextTick(() => {
                    const container = document.getElementById("log-container");
                    if (container) {
                        container.scrollTop = container.scrollHeight;
                    }
                });
            } catch (error) {
                this.logs = [{ id: 0, text: "Terminal connectivity error. Check backend logs." }];
            }
        },

        clearLogs() {
            this.logs = [];
        },

        async testNode(node) {
            if (!this.jobForm.id && !this.editingJob) {
                alert("Save job configuration before testing node connectivity.");
                return;
            }
            const endpoint = node === "A"
                ? `/api/jobs/${this.jobForm.id}/test`
                : `/api/jobs/${this.jobForm.id}/test-b`;
            try {
                const response = await fetch(endpoint, {
                    method: "POST",
                    headers: this.authHeaders(),
                });
                const data = await parseApiResponse(response, "Node test failed");
                alert(data.message);
            } catch (error) {
                alert(error.message);
            }
        },

        testConnectionA() {
            this.testNode("A");
        },

        testConnectionB() {
            this.testNode("B");
        },

        async fetchMeta(type, node) {
            const config = this.jobForm.config;
            const url = node === "A" ? config.url_a : config.url_b;
            const key = node === "A" ? config.key_a : config.key_b;
            if (!url || !key) {
                alert(`Define Node ${node} URL and API Key first.`);
                return;
            }

            try {
                const endpoint = type === "profiles" ? "/api/fetch-profiles" : "/api/fetch-rootfolders";
                const response = await fetch(endpoint, {
                    method: "POST",
                    headers: this.authHeaders({ "Content-Type": "application/json" }),
                    body: JSON.stringify({
                        url,
                        key,
                        type: this.jobForm.type,
                        skip_ssl_verify: config.skip_ssl_verify,
                    }),
                });
                const data = await parseApiResponse(response, "Upstream communication error.");
                const field = type === "profiles"
                    ? (node === "A" ? "profilesA" : "profilesB")
                    : (node === "A" ? "foldersA" : "foldersB");
                this[field] = type === "profiles" ? data.profiles : data.folders;
                if (this[field].length === 0) {
                    alert(`No ${type} returned from Node ${node}.`);
                }
            } catch (error) {
                alert(error.message);
            }
        },

        fetchProfilesA() {
            this.fetchMeta("profiles", "A");
        },

        fetchFoldersA() {
            this.fetchMeta("folders", "A");
        },

        fetchProfilesB() {
            this.fetchMeta("profiles", "B");
        },

        fetchFoldersB() {
            this.fetchMeta("folders", "B");
        },

        async updateSettings() {
            try {
                const response = await fetch("/api/auth/update", {
                    method: "POST",
                    headers: this.authHeaders({ "Content-Type": "application/json" }),
                    body: JSON.stringify(this.settingsForm),
                });
                await parseApiResponse(response, "Authentication update failed");
                this.settingsStatus = "Credentials successfully rotated.";
                this.settingsSuccess = true;
                await this.fetchSettings();
            } catch (error) {
                this.settingsStatus = error.message;
                this.settingsSuccess = false;
            }
        },

        async updatePort() {
            try {
                const response = await fetch("/api/auth/port", {
                    method: "POST",
                    headers: this.authHeaders({ "Content-Type": "application/json" }),
                    body: JSON.stringify(this.portForm),
                });
                await parseApiResponse(response, "Port update failed");
                this.settingsStatus = "Port mapped. Restart required to apply changes.";
                this.settingsSuccess = true;
            } catch (error) {
                this.settingsStatus = error.message;
                this.settingsSuccess = false;
            }
        },

        async restartService() {
            if (!confirm("Initiate system restart? Active syncs will be interrupted.")) {
                return;
            }
            try {
                const response = await fetch("/api/restart", {
                    method: "POST",
                    headers: this.authHeaders(),
                });
                await parseApiResponse(response, "Restart failed");
                this.adminStatus = { action: "restart", state: "running", message: "Restarting Syncarr..." };
                alert("Restart signal sent. Dashboard will reconnect in 10s.");
                this.pollAdminAction("restart", () => setTimeout(() => location.reload(), 1000));
                setTimeout(() => location.reload(), 10000);
            } catch (error) {
                alert(error.message);
            }
        },

        async shutdownService() {
            if (!confirm("WARNING: Terminal shutdown will stop all services. Manual intervention required to restart.")) {
                return;
            }
            try {
                const response = await fetch("/api/shutdown", {
                    method: "POST",
                    headers: this.authHeaders(),
                });
                await parseApiResponse(response, "Shutdown failed");
                this.adminStatus = { action: "shutdown", state: "running", message: "Stopping Syncarr..." };
                alert("System offline.");
                this.pollAdminAction("shutdown");
            } catch (error) {
                alert(error.message);
            }
        },

        async updateSyncarr() {
            this.updateStatus = "updating";
            this.updateMessage = "Synchronizing with remote source repository...";
            try {
                const response = await fetch("/api/update", {
                    method: "POST",
                    headers: this.authHeaders(),
                });
                const data = await parseApiResponse(response, "Source synchronization failed.");
                if (data.status === "scheduled") {
                    this.updateStatus = "updating";
                    this.updateMessage = data.message;
                    this.adminStatus = { action: "update", state: "running", message: data.message };
                    this.pollAdminAction("update", () => setTimeout(() => location.reload(), 1000));
                } else {
                    this.updateStatus = "error";
                    this.updateMessage = data.message || "Source synchronization failed.";
                }
            } catch (error) {
                this.updateStatus = "error";
                this.updateMessage = error.message;
            }
        },
    };
}
