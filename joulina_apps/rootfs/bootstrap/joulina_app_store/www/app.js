import {bindJoulinaProductShell, joulinaProductShell, navigateJoulina} from "./product-shell.js";

class JoulinaAppStore extends HTMLElement {
  static stateStorageKey = "joulina_app_store_state";

  constructor() {
    super();
    const requestedView = new URLSearchParams(window.location.search).get("view");
    this.view = ["apps", "addons", "access", "permissions", "logs", "settings"].includes(requestedView) ? requestedView : "apps";
    this.state = this.restoreState() || { loading: true, busy: false, apps: [], repositories: [], auth: {}, capabilities: {}, capability_grants: [], core_modules: [] };
    this._logs = [];
    this._logFilter = "all";
    this._logQuery = "";
    this._logErrorsOnly = false;
    this.loading = false;
    this._showAdminActions = false;
    this._error = "";
    this._loadSequence = 0;
    this._accessDraft = {token: "", expires_at: ""};
  }

  set hass(value) {
    this._hass = value;
    if (!this._loaded && !this.loading) {
      this.load();
      if (this.view === "settings") this.loadStorage();
    }
  }

  set panel(value) {
    this._panel = value;
  }

  restoreState() {
    try {
      const cached = JSON.parse(sessionStorage.getItem(JoulinaAppStore.stateStorageKey) || "null");
      if (!cached || Date.now() - Number(cached.savedAt || 0) > 24 * 60 * 60 * 1000) return null;
      return {...cached.state, loading: false, busy: false};
    } catch {
      return null;
    }
  }

  persistState() {
    const auth = this.state.auth || {};
    try {
      sessionStorage.setItem(JoulinaAppStore.stateStorageKey, JSON.stringify({
        savedAt: Date.now(),
        state: {
          ...this.state,
          loading: false,
          busy: false,
          auth: {
            connected: Boolean(auth.connected),
            token_configured: Boolean(auth.token_configured),
            checking: Boolean(auth.checking),
            expires_at: auth.expires_at || null,
            days_left: auth.days_left ?? null,
            expired: Boolean(auth.expired),
          },
        },
      }));
    } catch {
      sessionStorage.removeItem(JoulinaAppStore.stateStorageKey);
    }
  }

  async call(service, data = {}) {
    const response = await this._hass.callWS({
      type: "call_service",
      domain: "joulina_app_store",
      service,
      service_data: data,
      return_response: true,
    });
    return response?.response || response || {};
  }

  async load({ quiet = false, refresh = false } = {}) {
    const sequence = ++this._loadSequence;
    if (!quiet && !this._loaded) this.loading = true;
    if (refresh) {
      this.state.busy = true;
      this._refreshing = true;
    }
    this.render();
    try {
      if (!this._loaded) {
        const localStore = await this.call("get_store", {local_only: true});
        if (sequence !== this._loadSequence) return;
        this.state = {...localStore, loading: false, busy: false};
        this._accessDraft.expires_at = String(localStore.auth?.expires_at || "");
        this._loaded = true;
        this.loading = false;
        this.persistState();
        this.render();
      }
      const store = await this.call("get_store", {refresh});
      if (sequence !== this._loadSequence) return;
      store.addons = await this.loadAddonStatus(store.addons || []);
      const catalogAddonStatus = await this.loadAddonStatus(
        (store.apps || []).filter((app) => app.runtime === "home_assistant_addon")
      );
      const extensionVersion = document.documentElement.dataset.joulinaExtensionVersion;
      store.apps = (store.apps || []).map((app) => {
        const addonStatus = app.runtime === "home_assistant_addon"
          ? catalogAddonStatus.find((addon) => addon.id === app.id) || {}
          : {};
        return {
          ...app,
          ...addonStatus,
          ...(app.runtime === "browser_extension" && extensionVersion ? {
            installed: true,
            installed_version: extensionVersion,
            runtime_loaded: true,
          } : {}),
          dependencies_ready: (app.dependencies || []).every((dependency) =>
            store.addons.some((addon) => addon.id === dependency && addon.running)
          ),
        };
      });
      this.state = { ...store, loading: false, busy: false };
      this._accessDraft.expires_at ||= String(store.auth?.expires_at || "");
      this._loaded = true;
      this.persistState();
    } catch (error) {
      if (sequence !== this._loadSequence) return;
      if (this._loaded) {
        this.state = {
          ...this.state,
          loading: false,
          busy: false,
          catalog: {
            ...(this.state.catalog || {}),
            loading: false,
            offline: true,
            error: null,
          },
        };
        this._error = "";
      } else {
        this.state = {
          loading: false,
          busy: false,
          apps: [],
          repositories: [],
          auth: { connected: false, token_configured: false },
          capabilities: {},
          capability_grants: [],
          core_modules: [],
        };
        this._error = error?.message || String(error);
      }
    } finally {
      if (sequence === this._loadSequence) {
        this.loading = false;
        this.state.busy = false;
        this._refreshing = false;
        this.render();
      }
    }
  }

  async loadAddonStatus(definitions) {
    try {
      const result = await this._hass.callWS({type: "supervisor/api", endpoint: "/addons", method: "get"});
      const installed = result?.addons || result?.data?.addons || [];
      return definitions.map((definition) => {
        const suffix = definition.slug_suffix || definition.id;
        const addon = suffix
          ? installed.find((item) => item.slug.endsWith(suffix))
          : null;
        return {
          ...definition,
          slug: addon?.slug || null,
          installed: Boolean(addon),
          running: addon?.state === "started",
          installed_version: addon?.version || null,
          latest_version: addon?.version_latest || addon?.version || null,
          update_available: Boolean(addon?.update_available),
        };
      });
    } catch (error) {
      return definitions.map((definition) => ({...definition, installed: false, supervisor_error: error?.message || String(error)}));
    }
  }

  escape(value) {
    return String(value ?? "")
      .replaceAll("&", "&amp;")
      .replaceAll("<", "&lt;")
      .replaceAll(">", "&gt;")
      .replaceAll('"', "&quot;");
  }

  formatBytes(value) {
    const bytes = Number(value || 0);
    if (bytes < 1024) return `${bytes} B`;
    if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
    return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
  }

  appProgress(app) {
    return this._activeProgress?.[app.repository] || this.state.install_progress?.[app.repository] || null;
  }

  renderProgress(app) {
    const progress = this.appProgress(app);
    if (!progress) return "";
    const percent = Math.max(0, Math.min(100, Number(progress.percent || 0)));
    const size = progress.total ? `${this.formatBytes(progress.downloaded)} / ${this.formatBytes(progress.total)}` : this.formatBytes(progress.downloaded);
    return `<div class="install-progress ${progress.error ? "failed" : ""}"><div class="progress-copy"><span>${this.escape(progress.label || "Bezig met installeren")}</span><strong>${progress.error ? "Mislukt" : `${percent}% · ${size}`}</strong></div><div class="progress-track"><i style="width:${percent}%"></i></div>${progress.error ? `<small>${this.escape(progress.error)}</small>` : ""}</div>`;
  }

  status(app) {
    if (app.local_only && app.installed) {
      return { label: "Lokaal beschikbaar", className: "current" };
    }
    if (app.runtime === "browser_extension" && !app.installed) {
      return { label: "Installeren in browser", className: "ready" };
    }
    if (!app.installed) {
      if (app.repository_access === "denied") return { label: "Repo-rechten vereist", className: "ready" };
      if (app.repository_access === "unavailable") return { label: "Repository niet bereikbaar", className: "ready" };
      if (app.repository_access === "missing") return { label: "Toegangssleutel vereist", className: "ready" };
      return { label: "Niet geïnstalleerd", className: "muted" };
    }
    if (this.state.restart_required) return { label: "Herstart vereist", className: "ready" };
    if (app.runtime_loaded === false) return { label: "Runtime niet gestart", className: "ready" };
    if (app.contract_health?.healthy === false) return { label: "Service ontbreekt", className: "ready" };
    if (app.update_available) return { label: "Update beschikbaar", className: "ready" };
    return { label: "Geïnstalleerd en beschikbaar", className: "current" };
  }

  appRow(app) {
    const status = this.status(app);
    const accessBlocked = Boolean(app.blocked_permissions?.length);
    const incompatible = Boolean(app.dependency_error);
    const permissionMissing = !app.token_configured || ["denied", "missing"].includes(app.repository_access);
    const repositoryUnavailable = app.repository_access === "unavailable";
    const installAction = accessBlocked || permissionMissing ? "access" : repositoryUnavailable ? "refresh" : "install";
    const accessLabel = app.token_configured ? "Repo-rechten aanvullen" : "Sleutel toevoegen";
    const installLabel = incompatible
      ? "Niet compatibel"
      : accessBlocked
        ? "Toestemming regelen"
        : permissionMissing
          ? accessLabel
          : repositoryUnavailable
            ? "Vernieuwen"
            : app.installed
              ? "Bijwerken"
              : "Installeren";
    const launchButton = app.installed && app.runtime_loaded !== false
      ? `<button class="primary open" data-action="open" data-path="${this.escape(app.launch_path || "/joulina")}" ${this.state.busy ? "disabled" : ""}><ha-icon icon="mdi:open-in-app"></ha-icon> Openen</button>`
      : "";

    const rollbackButton = this._showAdminActions && app.installed && app.backups?.length
      ? `<button class="secondary" data-action="rollback" data-domain="${this.escape(app.id || app.domain)}" ${this.state.busy ? "disabled" : ""}><ha-icon icon="mdi:backup-restore"></ha-icon> Terugdraaien</button>`
      : "";
    const uninstallButton = this._showAdminActions && app.installed && !app.local_only
      ? `<button class="secondary danger-button" data-action="uninstall" data-domain="${this.escape(app.id || app.domain)}" data-name="${this.escape(app.name)}" ${this.state.busy ? "disabled" : ""}><ha-icon icon="mdi:trash-can-outline"></ha-icon> Verwijderen</button>`
      : "";
    const browserInstallButton = "";
    const storeButton = app.local_only || (app.installed && !app.update_available)
      ? browserInstallButton
      : `<button class="${app.installed ? "secondary" : "primary"}" data-action="${installAction}" data-repository="${this.escape(app.repository)}" ${this.state.busy || incompatible ? "disabled" : ""}><ha-icon icon="${incompatible ? "mdi:alert-circle-outline" : installAction === "install" ? "mdi:download-outline" : "mdi:key-outline"}"></ha-icon> ${installLabel}</button>`;

    return `
      <article class="app-row">
        <div class="app-identity">
          <div class="app-mark" aria-hidden="true"><span>J</span><small>Joulina</small></div>
          <div>
            <div class="title-line">
              <h2>${this.escape(app.name)}</h2>
              <span class="status ${status.className}">${status.label}</span>
            </div>
            <p>${this.escape(app.description)}</p>
            ${app.dependencies?.length ? `<div class="dependency-note ${app.dependencies_ready ? "ready" : "pending"}"><ha-icon icon="${app.dependencies_ready ? "mdi:check-circle-outline" : "mdi:puzzle-outline"}"></ha-icon><span>${app.dependencies_ready ? "Helper klaar" : "Helper wordt automatisch ingericht"}</span></div>` : ""}
            ${!app.installed && app.access_message ? `<div class="contract-note error"><ha-icon icon="mdi:lock-outline"></ha-icon><span>${this.escape(app.access_message)}</span></div>` : ""}
            ${app.dependency_error ? `<div class="contract-note error"><ha-icon icon="mdi:alert-circle-outline"></ha-icon><span>${this.escape(app.dependency_error)}</span></div>` : ""}
            ${this.renderProgress(app)}
            <details class="app-details"><summary>Details</summary><div class="app-details-body">
              <div class="metadata"><span>Geïnstalleerd <strong>${this.escape(app.installed ? app.installed_version : "—")}</strong></span><span>Nieuwste <strong>${this.escape(app.latest_version || "—")}</strong></span>${app.release_url ? `<a href="${this.escape(app.release_url)}" target="_blank" rel="noreferrer">Release <ha-icon icon="mdi:open-in-new"></ha-icon></a>` : ""}</div>
              ${app.contract?.provides?.length ? `<div class="contract-note"><ha-icon icon="mdi:api"></ha-icon><span>Biedt ${app.contract.provides.map((item) => `${this.escape(item.capability)} ${this.escape(item.version)}`).join(", ")}</span></div>` : ""}
              ${app.contract?.requires?.length ? `<div class="contract-note"><ha-icon icon="mdi:connection"></ha-icon><span>Kan gebruiken: ${app.contract.requires.map((item) => `${this.escape(item.capability)} ${this.escape(item.version)}${item.optional ? " (optioneel)" : ""}`).join(", ")}</span></div>` : ""}
              ${app.modules?.length ? `<div class="module-stack">${app.modules.map((module) => `<span class="module-state ${module.state === "running" ? "running" : ["standby", "pending", "restart_required"].includes(module.state) ? "pending" : "failed"}"><ha-icon icon="${module.state === "running" ? "mdi:cube-outline" : module.state === "pending" || module.state === "restart_required" ? "mdi:clock-outline" : "mdi:alert-circle-outline"}"></ha-icon>${this.escape(module.id)} v${this.escape(module.version || "?")} · ${module.state === "running" ? "Core actief" : module.state === "standby" ? "Stand-by" : module.state === "pending" ? "Wacht op Core" : module.state === "restart_required" ? "Herstart vereist" : this.escape(module.error || "module fout")}</span>`).join("")}</div>` : ""}
              ${app.contract_health?.missing_services?.length ? `<div class="contract-note error"><ha-icon icon="mdi:alert-circle-outline"></ha-icon><span>Ontbrekende services: ${this.escape(app.contract_health.missing_services.join(", "))}</span></div>` : ""}
            </div></details>
          </div>
        </div>
        <div class="app-actions">${launchButton}${rollbackButton}${storeButton}${uninstallButton}</div>
      </article>
    `;
  }

  renderApps() {
    const apps = (this.state.apps || []).filter((app) => app.category !== "addon");
    const official = apps.filter((app) => app.official);
    const custom = apps.filter((app) => !app.official);
    const catalogError = this.state.catalog?.error;
    return `
      <section class="page-heading">
        <div>
          <span class="eyebrow">Private catalogus</span>
          <h1>Jouw Joulina-apps</h1>
        </div>
        <div class="page-tools">
          <label class="admin-toggle" title="Toon herstel- en verwijderacties">
            <input type="checkbox" data-action="toggle-admin-actions" ${this._showAdminActions ? "checked" : ""}>
            <span class="toggle-track"><i></i></span>
            <span>Beheeracties</span>
          </label>
          <button class="icon-button" data-action="refresh" title="Vernieuwen" aria-label="Vernieuwen">
            <ha-icon icon="mdi:refresh"></ha-icon>
          </button>
        </div>
      </section>
      <div class="catalog-section"><div class="section-title"><h2>Joulina apps</h2><span>${this.state.catalog?.offline || !this.state.auth?.token_configured ? "Lokale bibliotheek" : "Private catalogus"}</span></div>
        ${this.state.catalog?.loading ? `<div class="notice"><strong>Updates worden gecontroleerd</strong><p>Geïnstalleerde apps zijn al beschikbaar; alleen nieuwere catalogusinformatie wordt op de achtergrond geladen.</p></div>` : this.state.catalog?.offline || !this.state.auth?.token_configured ? `<div class="notice offline-notice"><strong>Lokaal gebruik actief</strong><p>Alle geïnstalleerde apps blijven openen zonder internet of catalogussleutel. Verbinding is alleen nodig om nieuwe apps of updates te zoeken.</p>${this.state.auth?.token_configured ? `<button class="secondary" data-action="refresh"><ha-icon icon="mdi:refresh"></ha-icon> Opnieuw controleren</button>` : ""}</div>` : ""}
        <section class="catalog" aria-live="polite">${official.map((app) => this.appRow(app)).join("")}</section>
      </div>
      ${custom.length ? `<div class="catalog-section"><div class="section-title"><h2>Custom apps</h2><span>${custom.length} private repo${custom.length === 1 ? "" : "’s"}</span></div><section class="catalog">${custom.map((app) => this.appRow(app)).join("")}</section></div>` : ""}
    `;
  }

  renderAddons() {
    const addons = (this.state.apps || []).filter((app) => app.category === "addon");
    const legacyAddons = (this.state.addons || []).filter((addon) => !addons.some((app) => app.id === addon.id));
    const catalogError = this.state.catalog?.error;
    return `
      <section class="page-heading">
        <div><span class="eyebrow">Home Assistant</span><h1>Joulina-add-ons</h1></div>
        <div class="page-tools">
          <label class="admin-toggle" title="Toon herstel- en verwijderacties">
            <input type="checkbox" data-action="toggle-admin-actions" ${this._showAdminActions ? "checked" : ""}>
            <span class="toggle-track"><i></i></span>
            <span>Beheeracties</span>
          </label>
          <button class="icon-button" data-action="refresh" title="Vernieuwen" aria-label="Vernieuwen"><ha-icon icon="mdi:refresh"></ha-icon></button>
        </div>
      </section>
      <div class="catalog-section"><div class="section-title"><h2>Add-ons</h2><span>Private catalogus</span></div>
        ${catalogError && !this.state.auth?.token_configured ? `<div class="notice offline-notice"><strong>Lokale Add-ons beschikbaar</strong><p>Geïnstalleerde add-ons blijven openen zonder internet of catalogussleutel. Verbinding is alleen nodig voor nieuwe downloads en updates.</p></div>` : catalogError ? `<div class="notice offline-notice"><strong>Updates tijdelijk niet gecontroleerd</strong><p>${this.escape(catalogError)}</p></div>` : ""}
        <section class="catalog" aria-live="polite">
          ${addons.map((addon) => addon.runtime === "home_assistant_addon" ? `<article class="app-row"><div class="app-identity"><div class="app-mark addon-mark"><ha-icon icon="mdi:puzzle-outline"></ha-icon></div><div><div class="title-line"><h2>${this.escape(addon.name)}</h2><span class="status ${addon.repository_access === "available" ? addon.installed ? "current" : "muted" : "ready"}">${addon.repository_access === "denied" ? "Geen repository-toegang" : addon.repository_access === "unavailable" ? "Niet bereikbaar" : addon.installed ? addon.running ? "Actief" : "Geïnstalleerd" : "Niet geïnstalleerd"}</span></div><p>${this.escape(addon.description)}</p>${addon.access_message ? `<div class="contract-note error"><ha-icon icon="mdi:lock-outline"></ha-icon><span>${this.escape(addon.access_message)}</span></div>` : ""}<div class="metadata"><span>Geïnstalleerd <strong>${this.escape(addon.installed_version || "—")}</strong></span><span>Nieuwste <strong>${this.escape(addon.latest_version || "—")}</strong></span></div></div></div><div class="app-actions"><button class="primary" data-action="ensure-addon" data-addon-id="${this.escape(addon.id)}" ${addon.repository_access !== "available" || this.state.busy ? "disabled" : ""}><ha-icon icon="mdi:${addon.installed ? "refresh" : "download-outline"}"></ha-icon> ${addon.installed ? addon.update_available ? "Bijwerken" : "Starten" : "Installeren"}</button></div></article>` : this.appRow(addon)).join("")}
          ${legacyAddons.map((addon) => `<article class="app-row"><div class="app-identity"><div class="app-mark addon-mark"><ha-icon icon="mdi:puzzle-outline"></ha-icon></div><div><div class="title-line"><h2>${this.escape(addon.name)}</h2><span class="status ${addon.running ? "current" : "muted"}">${addon.running ? "Actief" : addon.installed ? "Geïnstalleerd" : "Niet geïnstalleerd"}</span></div><p>${this.escape(addon.description || "Home Assistant add-on voor Joulina.")}</p><div class="metadata"><span>Geïnstalleerd <strong>${this.escape(addon.installed_version || "—")}</strong></span><span>Nieuwste <strong>${this.escape(addon.latest_version || "—")}</strong></span></div></div></div><div class="app-actions"><button class="primary" data-action="ensure-addon-definition" data-addon-id="${this.escape(addon.id)}" ${this.state.busy ? "disabled" : ""}><ha-icon icon="mdi:download-outline"></ha-icon> ${addon.installed ? addon.update_available ? "Bijwerken" : "Starten" : "Installeren"}</button></div></article>`).join("")}
          ${!addons.length && !legacyAddons.length ? `<div class="empty-repositories">Er zijn nog geen Joulina-add-ons in de private catalogus gepubliceerd.</div>` : ""}
        </section>
      </div>`;
  }

  renderCapabilityAccess() {
    const capabilities = Object.values(this.state.capabilities || {});
    const grants = new Set(this.state.capability_grants || []);
    const requests = new Map();
    for (const app of this.state.apps || []) {
      for (const requirement of app.contract?.requires || []) {
        const provider = this.state.capabilities?.[requirement.capability]?.provider;
        if (!provider) continue;
        const providerId = this.state.capabilities[requirement.capability].app_id;
        const permissions = requirement.permissions?.length ? requirement.permissions : provider.permissions || [];
        for (const permission of permissions) {
          const grant = `${app.id}:${providerId}:${requirement.capability}:${permission}`;
          requests.set(grant, {
            grant,
            consumer: app.name,
            provider: this.state.capabilities[requirement.capability].name || providerId,
            capability: requirement.capability,
            permission,
          });
        }
      }
    }
    for (const grant of grants) {
      const parts = grant.split(":");
      if (parts.length === 4 && !requests.has(grant)) {
        requests.set(grant, {
          grant,
          consumer: parts[0],
          provider: parts[1],
          capability: parts[2],
          permission: parts[3],
        });
      }
    }

    return `
      <section class="capability-section">
        <div class="section-title"><div><h2>App-communicatie</h2><p>Versiebeheerde capabilities via Home Assistant-services en events.</p></div><span>${capabilities.length} geregistreerd</span></div>
        <div class="capability-list">
          ${capabilities.length ? capabilities.map((entry) => `<article class="capability-row"><div><strong>${this.escape(entry.provider.capability)} <small>v${this.escape(entry.provider.version)}</small></strong><span>${entry.conflict ? `${entry.providers.length} providers, conflicterend` : `${entry.available ? "Beschikbaar" : "Niet geïnstalleerd"} · ${this.escape(entry.provider.services?.join(", ") || "alleen events")}`}</span>${entry.provider.events?.length ? `<span>Events: ${this.escape(entry.provider.events.join(", "))}</span>` : ""}</div><span class="status ${entry.conflict ? "ready" : entry.available ? "current" : "muted"}">${entry.conflict ? "Conflict" : entry.available ? "Actief" : "Afwezig"}</span></article>`).join("") : `<div class="empty-repositories">Nog geen app heeft een Joulina capability gepubliceerd.</div>`}
        </div>
      </section>
      <form class="capability-form">
        <div class="section-title"><div><h2>Datatoestemming</h2><p>Dit stelt expliciet in welke app welke capability van een andere app mag gebruiken. Een GitHub-sleutel geeft geen runtime-toestemming.</p></div></div>
        ${requests.size ? [...requests.values()].map((request) => `<label class="permission-row"><input type="checkbox" name="grant" value="${this.escape(request.grant)}" ${grants.has(request.grant) ? "checked" : ""}><span><strong>${this.escape(request.consumer)} → ${this.escape(request.provider)}</strong><small>${this.escape(request.capability)} · ${this.escape(request.permission)}</small></span></label>`).join("") : `<div class="empty-repositories">Er zijn nog geen gegevensdelingstoestemmingen nodig.</div>`}
        ${requests.size ? `<div class="form-actions"><button class="primary" type="submit" ${this.state.busy ? "disabled" : ""}><ha-icon icon="mdi:shield-check-outline"></ha-icon> Toestemmingen opslaan</button></div>` : ""}
      </form>
    `;
  }

  renderPermissions() {
    return `<section class="page-heading"><div><span class="eyebrow">Toegang tussen apps</span><h1>Datatoestemming</h1><p>Beheer welke Joulina-app gegevens en services van een andere app mag gebruiken.</p></div></section>${this.renderCapabilityAccess()}`;
  }

  renderAccess() {
    const auth = this.state.auth || {};
    const repositories = this.state.repositories || [];
    return `
      <section class="page-heading">
        <div><span class="eyebrow">Updates en downloads</span><h1>Catalogusverbinding</h1></div>
        <span class="connection ${auth.connected ? "connected" : "disconnected"}"><i></i>${auth.expired ? "Verbindingssleutel verlopen" : auth.error ? "Cataloguscontrole tijdelijk uit" : auth.checking ? "Lokaal geladen" : auth.connected ? "Catalogus verbonden" : "Lokale modus"}</span>
      </section>
      <div class="access-actions">
        ${auth.token_configured ? `<button class="secondary" data-action="refresh"><ha-icon icon="mdi:refresh"></ha-icon> Verbinding controleren</button>` : `<button class="primary" data-action="get-key"><ha-icon icon="mdi:cloud-key-outline"></ha-icon> Catalogus verbinden</button>`}
        <button class="secondary" data-action="request-access"><ha-icon icon="mdi:account-key-outline"></ha-icon> Toegang aanvragen</button>
      </div>
      ${!auth.token_configured ? `<div class="notice offline-notice"><strong>Je kunt Joulina al lokaal gebruiken</strong><p>Geïnstalleerde apps en add-ons blijven volledig bereikbaar. Een catalogusverbinding is alleen nodig voor nieuwe producten en updates.</p></div>` : auth.error ? `<div class="notice offline-notice"><strong>Cataloguscontrole tijdelijk uit</strong><p>${this.escape(auth.error)}</p><p>Lokale apps en add-ons blijven beschikbaar.</p></div>` : ""}
      ${this._keyGuide ? `<section class="guide"><div><span class="step">GitHub</span><h2>Nieuwe fine-grained sleutel maken</h2><ol><li>Kies <strong>Only select repositories</strong> en selecteer minimaal <strong>Joulina-Catalog</strong> plus de private apps die je installeert.</li><li>Geef alleen <strong>Contents: Read-only</strong> toegang.</li><li>Kies een einddatum, maak de sleutel aan en kopieer hem één keer.</li><li>Plak de sleutel hieronder en vul dezelfde einddatum in.</li></ol><button class="primary" data-action="open-key-page"><ha-icon icon="mdi:open-in-new"></ha-icon> Open GitHub</button></div></section>` : ""}
      <form class="access-form global-access">
        <div class="form-section">
          <div><span class="step">01</span><h2>GitHub-sleutel</h2><p>Geven Joulina toestemming om de private catalogus en release-bestanden te lezen. Dit is geen app- of datatoegang binnen Home Assistant.</p></div>
          <div class="access-fields"><label><span>Toegangssleutel</span><div class="secret-input"><input name="token" type="password" value="${this.escape(this._accessDraft.token)}" placeholder="${auth.token_configured ? "Plak nieuwe sleutel om te vervangen" : "Plak sleutel hier"}" autocomplete="new-password"><button type="button" class="reveal" data-action="reveal" title="Sleutel tonen" aria-label="Sleutel tonen"><ha-icon icon="mdi:eye-outline"></ha-icon></button></div></label><label><span>Geldig tot</span><input name="expires_at" type="date" value="${this.escape(this._accessDraft.expires_at || auth.expires_at || "")}"></label>${auth.expires_at ? `<small class="expiry-note ${auth.expired ? "expired" : auth.days_left <= 14 ? "soon" : ""}">${auth.expired ? "Verlopen" : `${auth.days_left} dagen resterend`} · ${this.escape(auth.expires_at)}</small>` : `<small class="expiry-note">Geen einddatum opgeslagen.</small>`}</div>
        </div>
        <div class="form-actions">${auth.token_configured ? `<button type="button" class="text-button danger" data-action="clear-key">Sleutel verwijderen</button>` : ""}<button class="primary" type="submit" ${this.state.busy ? "disabled" : ""}><ha-icon icon="mdi:check"></ha-icon> Sleutel opslaan</button></div>
      </form>
      <section class="repository-section">
        <div class="section-title"><div><h2>Custom private repositories</h2><p>Alleen nodig voor extra apps buiten de officiële catalogus. De globale sleutel wordt gebruikt tenzij je hier een eigen sleutel opgeeft.</p></div><button class="secondary" data-action="toggle-repository" ${this.state.busy ? "disabled" : ""}><ha-icon icon="mdi:plus"></ha-icon> Repository toevoegen</button></div>
        ${this._repositoryForm ? this.renderRepositoryForm() : ""}
        <div class="repository-list">
          ${repositories.length ? repositories.map((repo) => `<article class="repository-row"><div><strong>${this.escape(repo.name)}</strong><span>${this.escape(repo.repository)}</span></div><div class="repository-actions"><span class="status ${repo.uses_global_token ? "current" : "ready"}">${repo.uses_global_token ? "Globale sleutel" : "Eigen sleutel"}</span><button class="icon-button" data-action="remove-repository" data-repository="${this.escape(repo.repository)}" title="Verwijderen" aria-label="Verwijderen"><ha-icon icon="mdi:trash-can-outline"></ha-icon></button></div></article>`).join("") : `<div class="empty-repositories">Nog geen custom repositories toegevoegd.</div>`}
        </div>
      </section>
    `;
  }

  renderCoreSettings() {
    const modules = this.state.core_modules || [];
    const running = modules.filter((module) => module.state === "running").length;
    const owners = [...new Set(modules.map((module) => module.owner))];
    return `
      <section class="capability-section core-overview">
        <div class="section-title"><div><h2>Joulina Core</h2><p>Het platform dat modules start, bewaakt, verbindt en bijwerkt.</p></div><span>Versie ${this.escape(this.state.store_version || "—")}</span></div>
        <div class="core-summary-grid">
          <article><span>Store</span><strong>Beschikbaar</strong><small>Installeert en opent Joulina-apps.</small></article>
          <article><span>Runtime</span><strong>${modules.length ? `${running}/${modules.length} actief` : "Stand-by"}</strong><small>Productmodules draaien alleen wanneer nodig.</small></article>
          <article><span>Producten</span><strong>${owners.length || 0}</strong><small>Apart beheerde eigenaars van runtimeprocessen.</small></article>
        </div>
      </section>
      <section class="capability-section">
        <div class="section-title"><div><h2>Runtimeprocessen</h2><p>Core is hier alleen de runtimehost. De module, businesslogica en configuratie blijven eigendom van het genoemde product.</p></div><span>${modules.length} module${modules.length === 1 ? "" : "s"}</span></div>
        <div class="capability-list">
          ${modules.length ? modules.map((module) => `<article class="capability-row"><div><strong>${this.escape(module.id)} <small>module v${this.escape(module.version || "?")}</small></strong><span>Eigendom van ${this.escape(module.owner)} · ${module.state === "running" ? "momenteel actief" : module.state === "standby" ? "start op aanvraag" : "controle vereist"}</span><span>${this.escape(module.description || "Productmodule die door zijn eigenaar wordt uitgevoerd op Joulina Core.")}</span>${module.error ? `<span class="contract-error-text">${this.escape(module.error)}</span>` : ""}<details class="technical-details"><summary>Technische gegevens</summary><span>Process ID: ${this.escape(module.pid || "—")}</span><span>Startmodus: ${module.autostart === false ? "op aanvraag" : "automatisch"}</span><span>Idle-stop: ${module.idle_stop_seconds ? `${this.escape(module.idle_stop_seconds)} seconden` : "niet ingesteld"}</span></details></div><span class="status ${module.state === "running" ? "current" : module.state === "standby" ? "muted" : "ready"}">${module.state === "running" ? "Actief" : module.state === "standby" ? "Stand-by" : "Controle"}</span></article>`).join("") : `<div class="empty-repositories">Er zijn geen extra modules gestart. Modules die op aanvraag werken verschijnen pas wanneer het product ze gebruikt.</div>`}
        </div>
      </section>
    `;
  }

  renderLogs() {
    const sources = ["all", ...new Set(this._logs.map((item) => item.source || item.owner || "unknown").filter(Boolean))];
    const query = this._logQuery.toLowerCase();
    const visible = this._logs.filter((item) =>
      (this._logFilter === "all" || (item.source || item.owner) === this._logFilter)
      && (!this._logErrorsOnly || item.level === "error")
      && (!query || JSON.stringify(item).toLowerCase().includes(query))
    );
    return `<section class="page-heading"><div><span class="eyebrow">Diagnostiek</span><h1>Joulina-logs</h1><p>Core, runtime-supervisor en app-eigen modulelogs. Exporteer alle beschikbare logs in één bestand voor ondersteuning.</p></div><div class="page-tools"><button class="primary" data-action="export-all-logs"><ha-icon icon="mdi:download-outline"></ha-icon> Alle logs exporteren</button><button class="icon-button" data-action="copy-logs" title="Gefilterde logs kopiëren"><ha-icon icon="mdi:content-copy"></ha-icon></button><button class="secondary" data-action="refresh-logs"><ha-icon icon="mdi:refresh"></ha-icon> Vernieuwen</button></div></section>
      <section class="log-toolbar"><label><span>Bron</span><select data-log-filter>${sources.map((source) => `<option value="${this.escape(source)}" ${this._logFilter === source ? "selected" : ""}>${source === "all" ? "Alle bronnen" : this.escape(source)}</option>`).join("")}</select></label><label class="log-search"><span>Zoeken</span><input data-log-query value="${this.escape(this._logQuery)}" placeholder="gebeurtenis, origin, fout…"></label><label class="log-errors"><input type="checkbox" data-log-errors ${this._logErrorsOnly ? "checked" : ""}><span>Alleen fouten</span></label></section>
      <section class="log-list" aria-live="polite">${visible.length ? visible.map((item) => `<article class="log-row ${item.level === "error" ? "error" : ""}"><div class="log-time">${new Date(Number(item.timestamp || 0) * (Number(item.timestamp || 0) < 100000000000 ? 1000 : 1)).toLocaleString("nl-NL")}</div><div class="log-level">${this.escape(item.level || "info")}</div><div class="log-copy"><strong>${this.escape(item.source || item.owner || "core")}</strong><span>${this.escape(item.event || "log")}</span>${item.message ? `<p>${this.escape(item.message)}</p>` : ""}${item.error ? `<p class="log-error">${this.escape(item.error)}</p>` : ""}<small>${item.correlation_id ? `id=${this.escape(item.correlation_id)}` : ""}${item.origin ? ` · ${this.escape(item.origin)}` : ""}${item.extension_version ? ` · plugin=v${this.escape(item.extension_version)}` : ""}</small></div></article>`).join("") : `<div class="empty-repositories">Geen logs voldoen aan deze filters.</div>`}</section>`;
  }

  renderSettings() {
    return `
      <section class="page-heading">
        <div><span class="eyebrow">Systeem</span><h1>Instellingen</h1></div>
      </section>
      ${this.renderCoreSettings()}
      ${this.renderStorage()}
    `;
  }

  renderStorage() {
    const size = (bytes) => bytes < 1048576 ? `${Math.max(1, Math.round(bytes / 1024))} kB` : `${(bytes / 1048576).toFixed(1).replace(".", ",")} MB`;
    const storage = this._storage;
    const names = Object.fromEntries([...(this.state.apps || []), ...(this.state.addons || [])].map((item) => [item.domain || item.id, item.name]));
    const parts = {program: "programma", data: "gegevens", backups: "herstelkopieën", logs: "logs"};
    return `
      <section class="capability-section">
        <div class="section-title"><div><h2>Opslag</h2><p>Joulina bewaart per product de laatste drie herstelkopieën en ruimt elke dag de rest op. Je eigen gegevens blijven altijd staan.</p></div><span>${storage?.products ? size(storage.total) : ""}</span></div>
        <div class="capability-list">
          ${!storage ? `<div class="empty-repositories">Opslag meten…</div>` : storage.error ? `<div class="empty-repositories">Opslag kon niet worden gemeten: ${this.escape(storage.error)}</div>` : storage.products.length ? storage.products.map((item) => `<article class="capability-row"><div><strong>${this.escape(names[item.domain] || item.domain)}</strong><span>${Object.entries(parts).filter(([key]) => item[key]).map(([key, label]) => `${label} ${size(item[key])}`).join(" · ")}</span>${item.installed ? "" : `<span>Dit product is verwijderd. Dit is wat ervan bewaard bleef.</span>`}</div>${item.installed ? `<span class="status muted">${size(item.total)}</span>` : `<button class="secondary danger" data-action="delete-app-data" data-domain="${this.escape(item.domain)}" data-name="${this.escape(names[item.domain] || item.domain)}">${size(item.total)} wissen</button>`}</article>`).join("") : `<div class="empty-repositories">Er is nog niets opgeslagen.</div>`}
        </div>
        <p class="storage-note">Python-pakketten van modules staan in de add-on Joulina Apps zelf en tellen hier niet mee.</p>
      </section>
    `;
  }

  async loadStorage() {
    try {
      this._storage = await this.call("get_storage");
    } catch (error) {
      this._storage = {error: error?.message || String(error)};
    }
    if (this.view === "settings") this.render();
  }

  renderRepositoryForm() {
    return `<form class="repository-form"><label><span>Private repository</span><input name="repository" placeholder="eigenaar/repository" autocomplete="off" required></label><label><span>Eigen sleutel (optioneel)</span><input name="token" type="password" placeholder="Leeg = globale sleutel" autocomplete="new-password"></label><div class="repository-form-actions"><button type="button" class="text-button" data-action="toggle-repository">Annuleren</button><button type="submit" class="primary"><ha-icon icon="mdi:plus"></ha-icon> Toevoegen</button></div></form>`;
  }

  render() {
    const restart = this.state.restart_required;
    const error = this._error;
    this.innerHTML = `
      <style>
        joulina-app-store { display:block; min-height:100%; color:var(--primary-text-color); background:var(--primary-background-color); font-family:var(--ha-font-family,Roboto,"Noto Sans",sans-serif); letter-spacing:0; }
        joulina-app-store * { box-sizing:border-box; }
        button,input { font:inherit; letter-spacing:0; }
        button { cursor:pointer; }
        ha-icon { --mdc-icon-size:20px; }
        .page-heading { display:flex; justify-content:space-between; align-items:flex-end; gap:24px; margin-bottom:32px; }
        .page-tools { display:flex; align-items:center; gap:12px; }
        .admin-toggle { display:inline-flex; align-items:center; gap:8px; min-height:38px; color:var(--secondary-text-color); font-size:12px; font-weight:700; cursor:pointer; }
        .admin-toggle input { position:absolute; width:1px; height:1px; min-height:1px; opacity:0; }
        .toggle-track { width:38px; height:22px; border-radius:11px; background:color-mix(in srgb,var(--secondary-text-color) 30%,transparent); padding:3px; transition:background .16s ease; }
        .toggle-track i { display:block; width:16px; height:16px; border-radius:50%; background:var(--card-background-color,#fff); box-shadow:0 1px 3px rgba(0,0,0,.35); transition:transform .16s ease; }
        .admin-toggle input:checked + .toggle-track { background:#087f8c; }
        .admin-toggle input:checked + .toggle-track i { transform:translateX(16px); }
        .admin-toggle input:focus-visible + .toggle-track { outline:2px solid #087f8c; outline-offset:2px; }
        .eyebrow { display:block; color:#087f8c; font-size:12px; font-weight:800; text-transform:uppercase; margin-bottom:9px; }
        h1 { margin:0; font-size:34px; line-height:1.08; font-weight:730; }
        h2,p { margin-top:0; }
        .icon-button,.reveal { width:38px; height:38px; display:grid; place-items:center; border:1px solid var(--divider-color); background:var(--card-background-color); color:var(--primary-text-color); border-radius:4px; }
        .catalog-section { margin-bottom:42px; }
        .section-title { display:flex; align-items:center; justify-content:space-between; gap:20px; margin-bottom:14px; }
        .section-title h2 { font-size:16px; margin:0; }
        .section-title > span { color:var(--secondary-text-color); font-size:12px; }
        .section-title p { color:var(--secondary-text-color); font-size:12px; margin:5px 0 0; }
        .catalog { border-top:1px solid var(--divider-color); }
        .app-row { display:flex; justify-content:space-between; gap:32px; padding:30px 0; border-bottom:1px solid var(--divider-color); align-items:center; }
        .app-identity { display:grid; grid-template-columns:84px minmax(0,1fr); gap:24px; align-items:center; min-width:0; }
        .app-mark { width:84px; height:84px; background:#20262e; color:#fff; border:1px solid color-mix(in srgb,var(--primary-text-color) 12%,transparent); display:flex; flex-direction:column; align-items:center; justify-content:center; position:relative; overflow:hidden; }
        .app-mark:after { content:""; position:absolute; width:34px; height:5px; background:var(--accent-color,#ed6a5a); bottom:0; left:0; }
        .app-mark span { font-size:38px; line-height:1; font-weight:850; }
        .app-mark small { font-size:10px; text-transform:uppercase; margin-top:3px; color:#b9c0c7; }
        .dependency-note { display:inline-flex; align-items:center; gap:6px; margin:0 0 12px; color:var(--secondary-text-color); font-size:12px; }
        .dependency-note ha-icon { --mdc-icon-size:17px; color:#087f8c; }
        .dependency-note.ready { color:var(--success-color,#248257); }
        .dependency-note.ready ha-icon { color:var(--success-color,#248257); }
        .app-mark.addon-mark { background:#087f8c; color:#fff; }
        .app-mark.addon-mark ha-icon { --mdc-icon-size:36px; }
        .title-line { display:flex; gap:12px; align-items:center; flex-wrap:wrap; }
        .title-line h2 { font-size:21px; margin:0; }
        .app-row p { color:var(--secondary-text-color); margin:7px 0 15px; line-height:1.5; max-width:620px; }
        .install-progress { width:min(560px,100%); margin:0 0 14px; }
        .progress-copy { display:flex; align-items:center; justify-content:space-between; gap:12px; margin-bottom:6px; color:var(--secondary-text-color); font-size:12px; }
        .progress-copy strong { color:var(--primary-text-color); font-variant-numeric:tabular-nums; }
        .progress-track { height:6px; overflow:hidden; background:color-mix(in srgb,var(--secondary-text-color) 16%,transparent); border-radius:3px; }
        .progress-track i { display:block; height:100%; background:#087f8c; border-radius:3px; transition:width .18s ease; }
        .install-progress.failed .progress-track i { background:var(--error-color,#c83d3d); }
        .install-progress small { display:block; color:var(--error-color,#c83d3d); margin-top:6px; }
        .metadata { display:flex; gap:18px; flex-wrap:wrap; color:var(--secondary-text-color); font-size:12px; }
        .metadata strong { color:var(--primary-text-color); margin-left:3px; }
        .metadata a { color:#087f8c; display:inline-flex; gap:4px; align-items:center; text-decoration:none; }
        .status,.connection { font-size:12px; display:inline-flex; align-items:center; gap:7px; border-radius:99px; padding:4px 9px; font-weight:700; }
        .status.ready { background:color-mix(in srgb,var(--warning-color,#e0a11b) 18%,var(--card-background-color)); color:var(--warning-color,#b47700); }
        .status.current,.connection.connected { background:color-mix(in srgb,var(--success-color,#2e9c6a) 16%,var(--card-background-color)); color:var(--success-color,#248257); }
        .status.muted,.connection.disconnected { background:color-mix(in srgb,var(--secondary-text-color) 12%,transparent); color:var(--secondary-text-color); }
        .connection i { width:7px; height:7px; border-radius:50%; background:currentColor; }
        .app-actions { display:flex; align-items:center; gap:10px; flex:0 0 auto; flex-wrap:wrap; justify-content:flex-end; }
        .primary,.secondary { min-height:42px; border-radius:4px; padding:0 18px; display:inline-flex; align-items:center; justify-content:center; gap:9px; font-weight:750; white-space:nowrap; }
        .primary { border:1px solid #087f8c; background:#087f8c; color:#fff; }
        .primary:hover { background:#076b76; }
        .secondary { border:1px solid var(--divider-color); background:var(--card-background-color); color:var(--primary-text-color); }
        .secondary:hover { border-color:#087f8c; color:#087f8c; }
        .danger-button { color:var(--error-color,#c83d3d); border-color:color-mix(in srgb,var(--error-color,#c83d3d) 45%,var(--divider-color)); }
        .danger-button:hover { color:var(--error-color,#c83d3d); border-color:var(--error-color,#c83d3d); background:color-mix(in srgb,var(--error-color,#c83d3d) 8%,var(--card-background-color)); }
        button:disabled { opacity:.55; cursor:wait; }
        .access-actions { display:flex; flex-wrap:wrap; gap:10px; margin:-10px 0 26px; }
        .guide { margin:0 0 26px; padding:24px; background:var(--card-background-color); border:1px solid var(--divider-color); border-left:4px solid #087f8c; }
        .guide h2 { margin:5px 0 14px; font-size:20px; }
        .guide ol { margin:0 0 20px; padding-left:22px; color:var(--secondary-text-color); line-height:1.6; }
        .guide strong { color:var(--primary-text-color); }
        .access-form { border-top:1px solid var(--divider-color); }
        .access-fields { display:grid; gap:14px; }
        .expiry-note { color:var(--secondary-text-color); font-size:12px; }
        .expiry-note.soon { color:var(--warning-color,#d08a00); }
        .expiry-note.expired { color:var(--error-color,#c83d3d); }
        .repository-section { margin-top:48px; }
        .capability-section { margin-top:0; margin-bottom:48px; }
        .notice { padding:16px 0; color:var(--secondary-text-color); border-top:1px solid var(--divider-color); border-bottom:1px solid var(--divider-color); }
        .offline-notice { display:flex; align-items:center; gap:18px; margin-bottom:18px; padding:16px 18px; background:color-mix(in srgb,#087f8c 7%,var(--card-background-color)); border:1px solid var(--divider-color); border-left:4px solid #087f8c; border-radius:4px; }
        .offline-notice strong { flex:none; color:var(--primary-text-color); }
        .offline-notice p { flex:1; margin:0; }
        .offline-notice .secondary { flex:none; }
        .contract-error-text { color:var(--error-color,#c83d3d) !important; }
        .capability-list { border-top:1px solid var(--divider-color); }
        .core-summary-grid { display:grid; grid-template-columns:repeat(3,minmax(0,1fr)); gap:1px; background:var(--divider-color); border:1px solid var(--divider-color); }
        .core-summary-grid article { display:grid; gap:5px; padding:18px; background:var(--card-background-color); }
        .core-summary-grid span,.core-summary-grid small { color:var(--secondary-text-color); font-size:11px; }
        .core-summary-grid strong { font-size:16px; }
        .storage-note { margin:12px 0 0; color:var(--secondary-text-color); font-size:12px; line-height:1.5; }
        .technical-details { margin-top:8px; }
        .technical-details summary { width:fit-content; color:#087f8c; cursor:pointer; font-size:11px; }
        .technical-details span { display:block; margin-top:5px; }
        .capability-row,.permission-row { display:flex; align-items:center; justify-content:space-between; gap:18px; min-height:76px; padding:16px 0; border-bottom:1px solid var(--divider-color); }
        .capability-row > div:first-child { display:grid; gap:5px; }
        .capability-row small { color:var(--secondary-text-color); font-size:11px; font-weight:600; }
        .capability-row span { color:var(--secondary-text-color); font-size:12px; }
        .capability-form { margin-top:34px; }
        .permission-row { justify-content:flex-start; cursor:pointer; }
        .permission-row input { width:18px; min-height:18px; accent-color:#087f8c; }
        .permission-row > span { display:grid; gap:4px; }
        .permission-row small { color:var(--secondary-text-color); font-size:12px; }
        .contract-note { display:flex; align-items:flex-start; gap:6px; margin:0 0 8px; color:var(--secondary-text-color); font-size:12px; line-height:1.35; }
        .contract-note ha-icon { --mdc-icon-size:17px; color:#087f8c; }
        .contract-note.error,.contract-note.error ha-icon { color:var(--error-color,#c83d3d); }
        .optional-dependencies { display:grid; gap:8px; max-width:620px; margin:10px 0 14px; }
        .optional-title { color:var(--primary-text-color); font-size:12px; font-weight:800; }
        .optional-dependency { display:flex; align-items:center; justify-content:space-between; gap:14px; padding:12px; border:1px solid var(--divider-color); border-radius:4px; }
        .optional-dependency > div:first-child { display:grid; gap:3px; }
        .optional-dependency span { color:var(--secondary-text-color); font-size:12px; }
        .optional-actions { display:flex; align-items:center; gap:8px; }
        .optional-actions .secondary { min-height:34px; padding:0 12px; font-size:12px; }
        .app-details { margin-top:8px; max-width:620px; }
        .app-details summary { width:fit-content; color:var(--secondary-text-color); font-size:12px; cursor:pointer; }
        .app-details-body { display:grid; gap:10px; padding-top:10px; }
        .module-stack { display:grid; gap:6px; margin:2px 0 10px; }
        .module-state { display:inline-flex; align-items:center; gap:6px; width:fit-content; padding:4px 8px; border-radius:4px; font-size:12px; }
        .module-state ha-icon { --mdc-icon-size:16px; }
        .module-state.running { color:var(--success-color,#248257); background:color-mix(in srgb,var(--success-color,#248257) 12%,transparent); }
        .module-state.pending { color:var(--warning-color,#b47700); background:color-mix(in srgb,var(--warning-color,#e0a11b) 12%,transparent); }
        .module-state.failed { color:var(--error-color,#c83d3d); background:color-mix(in srgb,var(--error-color,#c83d3d) 12%,transparent); }
        .log-toolbar { display:grid; grid-template-columns:minmax(180px,240px) minmax(260px,1fr) auto; gap:14px; align-items:end; padding:16px; margin-bottom:18px; border:1px solid var(--divider-color); background:var(--card-background-color); }
        .log-toolbar select { width:100%; min-height:42px; padding:9px 10px; border:1px solid var(--divider-color); border-radius:4px; background:var(--primary-background-color); color:var(--primary-text-color); }
        .log-errors { display:flex; align-items:center; gap:8px; min-height:42px; white-space:nowrap; }
        .log-errors input { width:18px; min-height:18px; accent-color:#087f8c; }
        .log-errors span { margin:0; }
        .log-list { border-top:1px solid var(--divider-color); }
        .log-row { display:grid; grid-template-columns:150px 64px minmax(0,1fr); gap:16px; padding:14px 0; border-bottom:1px solid var(--divider-color); font-size:12px; }
        .log-row.error { box-shadow:inset 3px 0 var(--error-color,#c83d3d); padding-left:12px; }
        .log-time,.log-copy small { color:var(--secondary-text-color); }
        .log-level { text-transform:uppercase; font-weight:800; color:#087f8c; }
        .log-row.error .log-level { color:var(--error-color,#c83d3d); }
        .log-copy { display:grid; gap:4px; min-width:0; }
        .log-copy p { margin:0; line-height:1.45; overflow-wrap:anywhere; }
        .log-copy .log-error { color:var(--error-color,#c83d3d); }
        .log-copy small { font-family:ui-monospace,SFMono-Regular,Consolas,monospace; overflow-wrap:anywhere; }
        .repository-list { border-top:1px solid var(--divider-color); }
        .repository-row { display:flex; align-items:center; justify-content:space-between; gap:18px; min-height:76px; padding:15px 0; border-bottom:1px solid var(--divider-color); }
        .repository-row > div:first-child { display:grid; gap:4px; min-width:0; }
        .repository-row strong { overflow:hidden; text-overflow:ellipsis; }
        .repository-row span { color:var(--secondary-text-color); font-size:12px; }
        .repository-actions { display:flex; align-items:center; gap:12px; }
        .repository-form { display:grid; grid-template-columns:1fr 1fr auto; gap:14px; align-items:end; padding:20px 0; border-top:1px solid var(--divider-color); }
        .repository-form-actions { display:flex; gap:10px; align-items:center; }
        .empty-repositories { padding:28px 0; color:var(--secondary-text-color); font-size:13px; border-bottom:1px solid var(--divider-color); }
        .form-section { display:grid; grid-template-columns:minmax(220px,1fr) minmax(280px,1.15fr); gap:52px; align-items:center; padding:28px 0; border-bottom:1px solid var(--divider-color); }
        .form-section h2 { margin:5px 0 7px; font-size:18px; }
        .form-section p { color:var(--secondary-text-color); line-height:1.5; margin:0; font-size:13px; }
        .step { color:#ed6a5a; font-weight:800; font-size:12px; }
        label > span { display:block; font-size:12px; font-weight:700; margin-bottom:8px; }
        input { width:100%; min-height:44px; border:1px solid var(--divider-color); background:var(--card-background-color); color:var(--primary-text-color); border-radius:4px; padding:10px 12px; outline:none; }
        input:focus { border-color:#087f8c; box-shadow:0 0 0 2px color-mix(in srgb,#087f8c 18%,transparent); }
        .secret-input { display:flex; }
        .secret-input input { border-radius:4px 0 0 4px; }
        .secret-input .reveal { border-left:0; border-radius:0 4px 4px 0; height:44px; }
        .form-actions { display:flex; justify-content:flex-end; gap:18px; padding-top:26px; }
        .text-button { border:0; background:transparent; padding:0 8px; }
        .danger { color:#c83d3d; }
        .banner { display:flex; align-items:center; justify-content:space-between; gap:20px; padding:16px 20px; margin-bottom:26px; background:color-mix(in srgb,var(--warning-color,#e0a11b) 14%,var(--card-background-color)); color:var(--primary-text-color); border-left:4px solid var(--warning-color,#e0a11b); }
        .banner button { background:var(--warning-color,#a76b00); color:var(--primary-inverse-color,#fff); border:0; padding:8px 14px; border-radius:4px; font-weight:700; }
        .banner.error { background:color-mix(in srgb,var(--error-color,#c83d3d) 14%,var(--card-background-color)); color:var(--error-color,#c83d3d); border-color:var(--error-color,#c83d3d); }
        .empty-state { padding:64px 0; text-align:center; color:var(--secondary-text-color); }
        .empty-state ha-icon { --mdc-icon-size:42px; }
        .confirm-backdrop { position:fixed; inset:0; z-index:1000; display:grid; place-items:center; padding:24px; background:rgba(9,13,17,.72); }
        .confirm-dialog { width:min(460px,100%); padding:26px; background:var(--card-background-color); border:1px solid var(--divider-color); border-radius:6px; box-shadow:0 20px 60px rgba(0,0,0,.45); }
        .confirm-dialog h2 { font-size:20px; margin:0 0 10px; }
        .confirm-dialog p { color:var(--secondary-text-color); line-height:1.55; margin:0; }
        .confirm-notes { max-height:220px; margin-top:18px; overflow:auto; white-space:pre-wrap; word-break:break-word; padding:14px; border:1px solid var(--divider-color); background:var(--primary-background-color); color:var(--primary-text-color); font-size:12px; line-height:1.5; }
        .confirm-options { display:grid; gap:9px; margin-top:18px; }
        .confirm-options > strong { font-size:13px; }
        .confirm-options label { display:flex; align-items:flex-start; gap:10px; padding:10px; border:1px solid var(--divider-color); border-radius:4px; cursor:pointer; }
        .confirm-options input { width:18px; min-height:18px; accent-color:#087f8c; }
        .confirm-options span { display:grid; gap:3px; margin:0; }
        .confirm-options small { color:var(--secondary-text-color); line-height:1.4; }
        .confirm-actions { display:flex; justify-content:flex-end; gap:10px; margin-top:24px; }
        .confirm-actions .primary.danger { background:var(--error-color,#c83d3d); border-color:var(--error-color,#c83d3d); color:#fff; }
        .toast { position:fixed; right:24px; bottom:24px; z-index:1200; display:flex; align-items:center; gap:9px; padding:12px 16px; border-radius:4px; background:#087f8c; color:#fff; box-shadow:0 10px 30px rgba(0,0,0,.3); font-size:13px; font-weight:700; }
        .loading { min-height:360px; display:grid; place-items:center; color:var(--secondary-text-color); }
        @media(max-width:760px) { h1 { font-size:28px; } .page-heading { align-items:flex-start; flex-direction:column; } .page-tools { width:100%; justify-content:space-between; } .app-row { align-items:stretch; flex-direction:column; } .app-actions { align-self:flex-start; flex-wrap:wrap; } .form-section,.repository-form { grid-template-columns:1fr; gap:18px; } .section-title,.repository-row { align-items:flex-start; flex-direction:column; } .repository-actions { width:100%; justify-content:space-between; } }
        @media(max-width:520px) { .app-identity { grid-template-columns:64px 1fr; gap:16px; } .app-mark { width:64px; height:64px; } .app-mark span { font-size:30px; } .metadata { display:grid; gap:7px; } .banner { align-items:stretch; flex-direction:column; } .form-actions { flex-direction:column-reverse; } .form-actions .primary { width:100%; } }
      </style>
      ${joulinaProductShell({
        productName: "Store",
        productKind: "Joulina Core",
        showBack: false,
        productNavigation: `<button class="${this.view === "apps" ? "active" : ""}" data-view="apps"><ha-icon icon="mdi:view-grid-outline"></ha-icon> Apps</button><button class="${this.view === "addons" ? "active" : ""}" data-view="addons"><ha-icon icon="mdi:puzzle-outline"></ha-icon> Add-ons</button><button class="${this.view === "access" ? "active" : ""}" data-view="access"><ha-icon icon="mdi:shield-key-outline"></ha-icon> Toegang</button><button class="${this.view === "permissions" ? "active" : ""}" data-view="permissions"><ha-icon icon="mdi:shield-check-outline"></ha-icon> Datatoestemming</button><button class="${this.view === "logs" ? "active" : ""}" data-view="logs"><ha-icon icon="mdi:text-box-search-outline"></ha-icon> Logs</button><button class="${this.view === "settings" ? "active" : ""}" data-view="settings"><ha-icon icon="mdi:cog-outline"></ha-icon> Instellingen</button>`,
        productFooter: "Apps en add-ons blijven lokaal beschikbaar, ook zonder internet.",
        headerAside: `Store ${this.escape(this.state.store_version || "—")} · Lokaal beheerd`,
        content: `${this._toast ? `<div class="toast" role="status"><ha-icon icon="mdi:check-circle-outline"></ha-icon>${this.escape(this._toast)}</div>` : ""}${this._error ? `<div class="banner error"><span><strong>Actie niet voltooid.</strong> ${this.escape(this._error)}</span><button data-action="refresh"><ha-icon icon="mdi:refresh"></ha-icon> Opnieuw</button></div>` : ""}${this._refreshing ? `<div class="notice offline-notice"><strong>Catalogus controleren</strong><p>Lokale apps blijven beschikbaar terwijl updates op de achtergrond worden opgehaald.</p></div>` : ""}${this._confirmation ? `<div class="confirm-backdrop" data-confirm-backdrop><section class="confirm-dialog" role="dialog" aria-modal="true" aria-labelledby="confirm-title"><h2 id="confirm-title">${this.escape(this._confirmation.title)}</h2><p>${this.escape(this._confirmation.message)}</p>${this._confirmation.releaseSummary ? `<div class="confirm-notes"><strong>Wijzigingen in deze versie</strong>\n\n${this.escape(this._confirmation.releaseSummary)}</div>` : ""}${this._confirmation.optionalDependencies?.length ? `<div class="confirm-options"><strong>Optionele uitbreidingen</strong>${this._confirmation.optionalDependencies.map((item) => `<label><input type="checkbox" data-optional-repository="${this.escape(item.repository)}"><span><b>${this.escape(item.provider_name)}</b><small>${this.escape(item.reason || item.capability)}</small></span></label>`).join("")}</div>` : ""}<div class="confirm-actions"><button class="secondary" data-action="confirm-cancel">Annuleren</button><button class="primary ${this._confirmation.danger ? "danger" : ""}" data-confirm-accept data-action="confirm-accept">${this.escape(this._confirmation.confirmLabel || "Doorgaan")}</button></div></section></div>` : ""}${restart ? `<div class="banner"><span><strong>Herstart nodig.</strong> ${this.escape(this._restartReason || "Home Assistant moet de gewijzigde adapter laden.")}</span><button data-action="restart">Herstarten</button></div>` : ""}${this.state.loading ? `<div class="loading"><ha-circular-progress active></ha-circular-progress></div>` : this.view === "apps" ? this.renderApps() : this.view === "addons" ? this.renderAddons() : this.view === "access" ? this.renderAccess() : this.view === "permissions" ? this.renderPermissions() : this.view === "logs" ? this.renderLogs() : this.renderSettings()}`,
      })}
    `;
    bindJoulinaProductShell(this);

    this.querySelectorAll("[data-view]").forEach((button) => {
      button.addEventListener("click", () => {
        this.view = button.dataset.view;
        this.render();
        if (this.view === "logs") this.loadLogs();
        if (this.view === "settings") this.loadStorage();
      });
    });
    this.querySelector("[data-log-filter]")?.addEventListener("change", (event) => {
      this._logFilter = event.target.value;
      this.render();
    });
    this.querySelector("[data-log-query]")?.addEventListener("input", (event) => {
      this._logQuery = event.target.value;
      this.render();
      this.querySelector("[data-log-query]")?.focus();
    });
    this.querySelector("[data-log-errors]")?.addEventListener("change", (event) => {
      this._logErrorsOnly = event.target.checked;
      this.render();
    });
    this.querySelectorAll("[data-optional-repository]").forEach((checkbox) => {
      checkbox.addEventListener("change", () => {
        const repository = checkbox.dataset.optionalRepository;
        if (checkbox.checked) this._confirmation.selectedOptional.add(repository);
        else this._confirmation.selectedOptional.delete(repository);
      });
    });
    this.querySelector("[data-confirm-backdrop]")?.addEventListener("click", (event) => {
      if (event.target?.hasAttribute("data-confirm-backdrop")) {
        this._confirmation = null;
        this.render();
      }
    });
    this.onkeydown = (event) => {
      if (event.key === "Escape" && this._confirmation) {
        this._confirmation = null;
        this.render();
      }
    };
    const accessForm = this.querySelector(".global-access");
    accessForm?.querySelectorAll("input[name=token], input[name=expires_at]").forEach((input) => {
      input.addEventListener("input", () => {
        this._accessDraft[input.name] = input.value;
      });
    });
    accessForm?.addEventListener("submit", (event) => this.saveAccess(event));
    this.querySelector(".repository-form")?.addEventListener("submit", (event) => this.saveRepository(event));
    this.querySelector(".capability-form")?.addEventListener("submit", (event) => this.saveCapabilityGrants(event));
    this.querySelectorAll("[data-action]").forEach((button) => {
      button.addEventListener("click", () => this.action(button.dataset.action, button));
    });
  }

  async saveAccess(event) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    this.state.busy = true;
    this.render();
    try {
      const token = form.get("token") || "";
      if (!token) throw new Error("Plak de nieuwe GitHub-toegangssleutel; bestaande sleutels worden nooit getoond");
      await this.call("save_access_key", { token, token_expires_at: form.get("expires_at") || "" });
      this._accessDraft = {token: "", expires_at: String(form.get("expires_at") || "")};
      this._error = "";
      await this.load({ quiet: true });
    } catch (error) {
      this._error = error?.message || String(error);
      this.state.busy = false;
      this.render();
    }
  }

  async saveCapabilityGrants(event) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    this.state.busy = true;
    this.render();
    try {
      await this.call("save_capability_grants", { grants: form.getAll("grant") });
      this._error = "";
      await this.load({ quiet: true });
    } catch (error) {
      this._error = error?.message || String(error);
      this.state.busy = false;
      this.render();
    }
  }

  async saveRepository(event) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    this.state.busy = true;
    this.render();
    try {
      await this.call("save_connection", { repository: form.get("repository"), token: form.get("token") || "" });
      this._repositoryForm = false;
      this._error = "";
      await this.load({ quiet: true });
    } catch (error) {
      this._error = error?.message || String(error);
      this.state.busy = false;
      this.render();
    }
  }

  async supervisor(endpoint, method, data) {
    return this._hass.callWS({
      type: "supervisor/api",
      endpoint,
      method,
      ...(data ? {data} : {}),
    });
  }

  async ensureAddon(definition) {
    const installed = await this.supervisor("/addons", "get");
    let addon = (installed?.addons || installed?.data?.addons || []).find(
      (item) => item.slug.endsWith(definition.slug_suffix)
    );
    if (!addon) {
      if (definition.bundled) {
        throw new Error(`${definition.name} is ingebouwd in Joulina Apps; start Joulina Apps opnieuw`);
      }
      try {
        await this.supervisor("/store/repositories", "post", {
          repository: definition.repository_url,
        });
      } catch (error) {
        const message = String(error?.message || error);
        if (!message.toLowerCase().includes("already")) throw error;
      }
      const store = await this.supervisor("/store", "get");
      addon = (store?.addons || store?.data?.addons || []).find(
        (item) => item.slug.endsWith(definition.slug_suffix)
      );
      if (!addon?.slug) {
        throw new Error(`De ${definition.name} helper is nog niet beschikbaar in de Home Assistant store`);
      }
      await this.supervisor(`/store/addons/${addon.slug}/install`, "post");
    }
    if (addon.update_available) {
      await this.supervisor(`/store/addons/${addon.slug}/update`, "post");
    }
    const info = await this.supervisor(`/addons/${addon.slug}/info`, "get");
    if ((info?.state || addon.state) !== "started") {
      await this.supervisor(`/addons/${addon.slug}/start`, "post");
    }
    return addon.slug;
  }

  async ensureAppDependencies(app) {
    for (const dependencyId of app.dependencies || []) {
      const dependency = (this.state.addons || []).find((item) => item.id === dependencyId);
      if (dependency) await this.ensureAddon(dependency);
    }
  }

  confirmAction(options) {
    this._confirmation = options;
    this.render();
    queueMicrotask(() => this.querySelector("[data-confirm-accept]")?.focus());
  }

  async action(name, button) {
    if (name === "confirm-cancel") {
      this._confirmation = null;
      this.render();
      return;
    }
    if (name === "confirm-accept") {
      const confirmation = this._confirmation;
      this._confirmation = null;
      this.render();
      if (confirmation?.onConfirm) await confirmation.onConfirm(confirmation);
      return;
    }
    if (name === "toggle-admin-actions") {
      this._showAdminActions = Boolean(button?.checked);
      this.render();
      return;
    }
    if (name === "download-addon-package") {
      this.state.busy = true;
      this.render();
      try {
        const packageResult = await this.call("download_addon_package", {
          repository: button.dataset.repository,
        });
        const binary = atob(packageResult.data);
        const bytes = new Uint8Array(binary.length);
        for (let index = 0; index < binary.length; index += 1) bytes[index] = binary.charCodeAt(index);
        const url = URL.createObjectURL(new Blob([bytes], {type: "application/zip"}));
        const link = document.createElement("a");
        link.href = url;
        link.download = packageResult.filename;
        document.body.append(link);
        link.click();
        link.remove();
        URL.revokeObjectURL(url);
        this._error = "";
      } catch (error) {
        this._error = error?.message || String(error);
      } finally {
        this.state.busy = false;
        this.render();
      }
      return;
    }
    if (name === "ensure-addon" || name === "ensure-addon-definition") {
      const addon = name === "ensure-addon"
        ? (this.state.apps || []).find((item) => item.id === button.dataset.addonId)
        : (this.state.addons || []).find((item) => item.id === button.dataset.addonId);
      if (!addon) return;
      this.state.busy = true;
      this.render();
      try {
        await this.ensureAddon({
          ...addon,
          repository_url: addon.repository_url || `https://github.com/${addon.repository}`,
          slug_suffix: addon.slug_suffix || addon.slugSuffix || addon.id,
        });
        this._error = "";
        await this.load({quiet: true, refresh: true});
      } catch (error) {
        this._error = error?.message || String(error);
        this.state.busy = false;
        this.render();
      }
      return;
    }
    if (name === "open") {
      const path = button?.dataset.path || "/joulina";
      const app = (this.state.apps || []).find((item) => item.launch_path === path);
      try {
        if (app) await this.ensureAppDependencies(app);
        navigateJoulina(path);
      } catch (error) {
        this._error = error?.message || String(error);
        this.render();
      }
      return;
    }
    if (name === "access") { this.view = "access"; this.render(); return; }
    if (name === "get-key") { this._keyGuide = true; this.render(); return; }
    if (name === "open-key-page") { window.open(this.state.auth?.create_url, "_blank", "noopener,noreferrer"); return; }
    if (name === "request-access") { window.open(this.state.auth?.request_url, "_blank", "noopener,noreferrer"); return; }
    if (name === "reveal") { const input = this.querySelector('input[name="token"]'); if (input) input.type = input.type === "password" ? "text" : "password"; return; }
    if (name === "export-all-logs") {
      this.state.busy = true;
      this.render();
      try {
        await this.loadLogs(false);
        const exportData = {
          schema: "joulina-diagnostics/v1",
          exported_at: new Date().toISOString(),
          store_version: this.state.store_version || null,
          catalog: {
            version: this.state.catalog?.version || null,
            offline: Boolean(this.state.catalog?.offline),
          },
          modules: (this.state.core_modules || []).map((module) => ({
            key: module.key,
            owner: module.owner,
            id: module.id,
            version: module.version,
            state: module.state,
            autostart: module.autostart,
            idle_stop_seconds: module.idle_stop_seconds,
            error: module.error,
          })),
          apps: (this.state.apps || []).map((app) => ({
            id: app.id,
            name: app.name,
            category: app.category,
            runtime: app.runtime,
            installed: Boolean(app.installed),
            installed_version: app.installed_version || null,
            runtime_loaded: app.runtime_loaded ?? null,
          })),
          logs: this._logs,
          filters_applied: false,
        };
        const blob = new Blob([JSON.stringify(exportData, null, 2) + "\n"], {type: "application/json"});
        const url = URL.createObjectURL(blob);
        const link = document.createElement("a");
        link.href = url;
        link.download = `joulina-diagnostics-${new Date().toISOString().slice(0, 19).replaceAll(":", "-")}.json`;
        document.body.append(link);
        link.click();
        link.remove();
        URL.revokeObjectURL(url);
        this._toast = `Alle ${this._logs.length} logregels geëxporteerd`;
      } catch (error) {
        this._error = error?.message || "Logexport is mislukt.";
      } finally {
        this.state.busy = false;
        this.render();
      }
      clearTimeout(this._toastTimer);
      this._toastTimer = setTimeout(() => { this._toast = ""; this.render(); }, 3000);
      return;
    }
    if (name === "refresh-logs") {
      await this.loadLogs();
      this._toast = "Logs vernieuwd";
      this.render();
      clearTimeout(this._toastTimer);
      this._toastTimer = setTimeout(() => { this._toast = ""; this.render(); }, 2000);
      return;
    }
    if (name === "copy-logs") {
      const text = JSON.stringify(this._logs, null, 2);
      await navigator.clipboard.writeText(text);
      this._toast = "Logs gekopieerd";
      this.render();
      clearTimeout(this._toastTimer);
      this._toastTimer = setTimeout(() => { this._toast = ""; this.render(); }, 2000);
      return;
    }
    if (name === "refresh") {
      this._error = "";
      await this.load({ quiet: true, refresh: true });
      if (!this._error && !this.state.catalog?.offline) {
        this._toast = "Catalogus bijgewerkt";
        this.render();
        clearTimeout(this._toastTimer);
        this._toastTimer = setTimeout(() => { this._toast = ""; this.render(); }, 2500);
      }
      return;
    }
    if (name === "toggle-repository") { this._repositoryForm = !this._repositoryForm; this.render(); return; }
    if (name === "clear-key") {
      this.confirmAction({
        title: "Toegangssleutel verwijderen?",
        message: "De private catalogus en niet-gelogde apps zijn daarna niet meer toegankelijk.",
        confirmLabel: "Sleutel verwijderen",
        danger: true,
        onConfirm: async () => {
          await this.call("save_access_key", { token: "", clear_token: true });
          this._accessDraft = {token: "", expires_at: ""};
          await this.load({ quiet: true });
        },
      });
      return;
    }
    if (name === "remove-repository") {
      const repository = button.dataset.repository;
      this.confirmAction({
        title: "Custom repository verwijderen?",
        message: `${repository} verdwijnt uit de catalogusweergave. Geïnstalleerde bestanden worden niet automatisch verwijderd.`,
        confirmLabel: "Repository verwijderen",
        danger: true,
        onConfirm: async () => {
          await this.call("remove_connection", { repository });
          await this.load({ quiet: true });
        },
      });
      return;
    }
    if (name === "delete-app-data") {
      const {domain, name: appName} = button.dataset;
      this.confirmAction({
        title: `Alles van ${appName} wissen?`,
        message: "Bewaarde gegevens, herstelkopieën en logs van dit verwijderde product worden definitief gewist.",
        confirmLabel: "Definitief wissen",
        danger: true,
        onConfirm: async () => {
          try {
            await this.call("delete_app_data", {domain});
            this._error = "";
          } catch (error) {
            this._error = error?.message || String(error);
          }
          await this.loadStorage();
        },
      });
      return;
    }
    if (name === "uninstall") {
      const domain = button.dataset.domain;
      const appName = button.dataset.name;
      this.confirmAction({
        title: `${appName} verwijderen?`,
        message: "Een herstelkopie en je eigen gegevens blijven bewaard; je kunt ze wissen bij Instellingen, Opslag. Core-runtime modules en add-ons stoppen zonder Home Assistant of Joulina Core opnieuw te starten.",
        confirmLabel: "Verwijderen",
        danger: true,
        onConfirm: async () => {
          this.state.busy = true;
          this.render();
          try {
            const result = await this.call("uninstall_app", { domain });
            this.state.restart_required = result.restart_required;
            this._restartReason = result.restart_required
              ? `${appName} is verwijderd van schijf, maar de legacy Home Assistant-adapter blijft geladen tot een herstart.`
              : "";
            this._error = "";
            await this.refreshRuntimeStatus();
          } catch (error) {
            this._error = error?.message || String(error);
          } finally {
            this.state.busy = false;
            await this.load({ quiet: true });
          }
        },
      });
      return;
    }
    if (name === "rollback") {
      const domain = button.dataset.domain;
      this.confirmAction({
        title: "Vorige versie herstellen?",
        message: "Core-runtime apps herstellen direct. Alleen een legacy Home Assistant-adapter kan een herstart verlangen.",
        confirmLabel: "Herstellen",
        onConfirm: async () => {
          this.state.busy = true;
          this.render();
          try {
            const result = await this.call("rollback_app", { domain });
            this.state.restart_required = result.restart_required;
            this._restartReason = result.restart_required
              ? "De herstelde legacy-adapter moet opnieuw door Home Assistant worden geladen."
              : "";
            this._error = "";
          } catch (error) {
            this._error = error?.message || String(error);
          } finally {
            this.state.busy = false;
            await this.load({ quiet: true });
          }
        },
      });
      return;
    }
    if (name === "restart") {
      this.confirmAction({
        title: "Home Assistant herstarten?",
        message: "Gebruik dit alleen wanneer een legacy adapter na installatie expliciet een herstart vraagt.",
        confirmLabel: "Herstarten",
        onConfirm: async () => this._hass.callService("homeassistant", "restart"),
      });
      return;
    }
    if (name === "install") {
      const repository = button.dataset.repository;
      const app = (this.state.apps || []).find((item) => item.repository === repository);
      if (!app) return;
      const required = app.required_dependencies || [];
      const optional = app.optional_dependencies || [];
      const requiredText = required.length
        ? `Vereist en wordt automatisch meegenomen: ${required.map((item) => item.name).join(", ")}.`
        : "Geen extra vereisten.";
      this._confirmation = {
        title: app.installed ? `${app.name} bijwerken?` : `${app.name} installeren?`,
        message: app.installed
          ? `Versie ${app.installed_version || "onbekend"} wordt bijgewerkt naar ${app.latest_version || "de nieuwste versie"}. ${requiredText}`
          : requiredText,
        confirmLabel: app.installed ? "Bijwerken" : "Installeren",
        releaseSummary: app.release_summary || "",
        optionalDependencies: optional.filter((item) => !item.installed),
        selectedOptional: new Set(),
        onConfirm: async (confirmation) => {
          const selected = [...(confirmation.selectedOptional || [])];
          await this.installSelectedApp(repository, selected);
        },
      };
      this.render();
      return;
    }
  }

  async loadLogs(render = true) {
    try {
      const result = await this.call("get_logs", {limit: 300});
      this._logs = result.logs || [];
      this._error = "";
    } catch (error) {
      this._error = error?.message || "Logs laden is mislukt.";
    }
    if (render) this.render();
  }

  async refreshRuntimeStatus() {
    for (let attempt = 0; attempt < 5; attempt += 1) {
      await new Promise((resolve) => setTimeout(resolve, 750));
      await this.load({ quiet: true, refresh: true });
      const running = (this.state.core_modules || []).some((module) => module.state === "running");
      const failed = (this.state.core_modules || []).some((module) => module.state === "error");
      if (running || failed) return;
    }
  }

  async installSelectedApp(repository, selectedOptionalRepositories) {
      for (const optionalRepository of selectedOptionalRepositories) {
        const optionalResult = await this.call("install_app", { repository: optionalRepository });
        this.state.restart_required = this.state.restart_required || optionalResult.restart_required;
      }
      this.state.busy = true;
      this._activeProgress ||= {};
      this._activeProgress[repository] = {
        phase: "starting",
        label: "Installatie voorbereiden",
        percent: 1,
        downloaded: 0,
        total: 0,
        running: true,
      };
      this.render();
      this._progressPoller = window.setInterval(async () => {
        try {
          const response = await this.call("get_install_progress", { repository });
          const progress = response?.progress || {};
          if (Object.keys(progress).length) {
            this._activeProgress[repository] = progress;
            this.render();
          }
          if (progress.phase === "complete" || progress.phase === "error") {
            window.clearInterval(this._progressPoller);
            this._progressPoller = null;
          }
        } catch (_error) {}
      }, 400);
      try {
        const app = (this.state.apps || []).find((item) => item.repository === repository);
        if (app) await this.ensureAppDependencies(app);
        const result = await this.call("install_app", { repository });
        this.state.restart_required = result.restart_required;
        if (result.restart_required) this._restartReason = "De geïnstalleerde legacy-adapter moet opnieuw worden geladen.";
        else this._restartReason = "";
        this._toast = app?.installed ? `Bijgewerkt naar ${result.version}` : `Installatie ${result.version} afgerond`;
        this._error = "";
        clearTimeout(this._toastTimer);
        this._toastTimer = setTimeout(() => {
          this._toast = "";
          this.render();
        }, 3500);
      } catch (error) {
        this._error = error?.message || String(error);
      } finally {
        if (this._progressPoller) window.clearInterval(this._progressPoller);
        this._progressPoller = null;
        this.state.busy = false;
        const actionError = this._error;
        await this.load({ quiet: true, refresh: !actionError });
        if (actionError) this._error = actionError;
        this._activeProgress = {};
        if (this.state.install_progress?.[repository]?.phase === "complete") {
          delete this.state.install_progress[repository];
        }
        this.render();
      }
  }
}

customElements.define("joulina-app-store", JoulinaAppStore);
