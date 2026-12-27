class JoulinaAppStore extends HTMLElement {
  constructor() {
    super();
    this.view = "apps";
    this.state = { loading: true, busy: false, apps: [], connection: null };
  }

  set hass(value) {
    this._hass = value;
    if (!this._loaded && !this.loading) this.load();
  }

  set panel(value) {
    this._panel = value;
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

  async load({ quiet = false } = {}) {
    if (!quiet) this.loading = true;
    this.render();
    try {
      this.state = { ...(await this.call("get_store")), loading: false, busy: false };
      this._loaded = true;
    } catch (error) {
      this.state = {
        loading: false,
        busy: false,
        apps: [],
        connection: { connected: false, token_configured: false, error: error?.message || String(error) },
      };
    } finally {
      this.loading = false;
      this.render();
    }
  }

  escape(value) {
    return String(value ?? "")
      .replaceAll("&", "&amp;")
      .replaceAll("<", "&lt;")
      .replaceAll(">", "&gt;")
      .replaceAll('"', "&quot;");
  }

  status(app) {
    if (!app.installed) return { label: "Niet geïnstalleerd", className: "muted" };
    if (app.update_available) return { label: "Update beschikbaar", className: "ready" };
    return { label: "Actueel", className: "current" };
  }

  appRow(app) {
    const status = this.status(app);
    const canInstall = this.state.connection?.connected && this.state.connection?.token_configured;
    const installAction = !canInstall ? "access" : "install";
    const installLabel = !canInstall ? "Verbinden" : app.installed ? "Bijwerken" : "Installeren";
    const launchButton = app.installed
      ? `<button class="primary open" data-action="open" data-path="${this.escape(app.launch_path || "/joulina")}" ${this.state.busy ? "disabled" : ""}><ha-icon icon="mdi:open-in-app"></ha-icon> Openen</button>`
      : "";
    const storeButton = app.installed && !app.update_available
      ? ""
      : `<button class="${app.installed ? "secondary" : "primary"}" data-action="${installAction}" ${this.state.busy ? "disabled" : ""}><ha-icon icon="${installAction === "install" ? "mdi:download-outline" : "mdi:key-outline"}"></ha-icon> ${installLabel}</button>`;

    return `
      <article class="app-row">
        <div class="app-identity">
          <div class="app-mark" aria-hidden="true"><span>J</span><small>Tracking</small></div>
          <div>
            <div class="title-line">
              <h2>${this.escape(app.name)}</h2>
              <span class="status ${status.className}">${status.label}</span>
            </div>
            <p>${this.escape(app.description)}</p>
            <div class="metadata">
              <span>Geïnstalleerd <strong>${this.escape(app.installed ? app.installed_version : "—")}</strong></span>
              <span>Nieuwste <strong>${this.escape(app.latest_version || "—")}</strong></span>
              ${app.release_url ? `<a href="${this.escape(app.release_url)}" target="_blank" rel="noreferrer">Release <ha-icon icon="mdi:open-in-new"></ha-icon></a>` : ""}
            </div>
          </div>
        </div>
        <div class="app-actions">${launchButton}${storeButton}</div>
      </article>
    `;
  }

  renderApps() {
    const apps = this.state.apps || [];
    return `
      <section class="page-heading">
        <div>
          <span class="eyebrow">Private catalogus</span>
          <h1>Jouw Joulina-apps</h1>
        </div>
        <button class="icon-button" data-action="refresh" title="Vernieuwen" aria-label="Vernieuwen">
          <ha-icon icon="mdi:refresh"></ha-icon>
        </button>
      </section>
      <section class="catalog" aria-live="polite">
        ${apps.length ? apps.map((app) => this.appRow(app)).join("") : `
          <div class="empty-state">
            <ha-icon icon="mdi:package-variant"></ha-icon>
            <h2>Catalogus wordt geladen</h2>
            <p>Controleer de private GitHub-toegang in Toegang.</p>
          </div>
        `}
      </section>
    `;
  }

  renderAccess() {
    const connection = this.state.connection || {};
    return `
      <section class="page-heading">
        <div>
          <span class="eyebrow">GitHub-toegang</span>
          <h1>Private catalogus</h1>
        </div>
        <span class="connection ${connection.connected ? "connected" : "disconnected"}">
          <i></i>${connection.connected ? "Verbonden" : "Niet verbonden"}
        </span>
      </section>
      <form class="access-form">
        <div class="form-section">
          <div>
            <span class="step">01</span>
            <h2>Repository</h2>
            <p>De eigenaar en naam van de private GitHub-repository.</p>
          </div>
          <label>
            <span>Repository</span>
            <input name="repository" value="${this.escape(connection.repository || "cslopsma/Joulina-Tracking")}" autocomplete="off" required>
          </label>
        </div>
        <div class="form-section">
          <div>
            <span class="step">02</span>
            <h2>Fine-grained token</h2>
            <p>Alleen-lezenrecht op Contents voor deze ene repository.</p>
          </div>
          <label>
            <span>GitHub-token</span>
            <div class="secret-input">
              <input name="token" type="password" placeholder="${connection.token_configured ? "Ingesteld — leeg laten om te bewaren" : "Plak token hier"}" autocomplete="new-password">
              <button type="button" class="reveal" data-action="reveal" title="Token tonen" aria-label="Token tonen"><ha-icon icon="mdi:eye-outline"></ha-icon></button>
            </div>
          </label>
        </div>
        <div class="form-actions">
          ${connection.token_configured ? `<button type="button" class="text-button danger" data-action="disconnect">Toegang verwijderen</button>` : ""}
          <button class="primary" type="submit" ${this.state.busy ? "disabled" : ""}>
            <ha-icon icon="mdi:check"></ha-icon> Opslaan en controleren
          </button>
        </div>
      </form>
    `;
  }

  render() {
    const restart = this.state.restart_required;
    const error = this.state.connection?.error;
    this.innerHTML = `
      <style>
        joulina-app-store { display:block; min-height:100%; color:var(--primary-text-color); background:var(--primary-background-color); font-family:var(--ha-font-family,Roboto,"Noto Sans",sans-serif); letter-spacing:0; }
        joulina-app-store * { box-sizing:border-box; }
        button,input { font:inherit; letter-spacing:0; }
        button { cursor:pointer; }
        .shell { min-height:100vh; display:grid; grid-template-columns:232px minmax(0,1fr); }
        aside { border-right:1px solid var(--divider-color); background:var(--card-background-color); padding:28px 20px; position:sticky; top:0; height:100vh; }
        .brand { display:flex; align-items:center; gap:20px; margin:0 8px 40px; }
        .brand-mark { width:38px; height:38px; flex:0 0 38px; display:grid; place-items:center; background:#087f8c; color:white; font-weight:800; font-size:23px; }
        .brand strong { display:block; font-size:15px; }
        .brand span { color:var(--secondary-text-color); font-size:12px; }
        nav { display:grid; gap:6px; }
        nav button { border:0; background:transparent; color:var(--secondary-text-color); display:flex; align-items:center; gap:12px; padding:11px 12px; text-align:left; border-radius:4px; }
        nav button.active { background:color-mix(in srgb,#087f8c 12%,transparent); color:#087f8c; font-weight:700; }
        ha-icon { --mdc-icon-size:20px; }
        .secure-note { position:absolute; bottom:28px; left:28px; right:28px; color:var(--secondary-text-color); font-size:12px; line-height:1.45; }
        main { min-width:0; }
        .topbar { height:72px; border-bottom:1px solid var(--divider-color); display:flex; align-items:center; justify-content:space-between; padding:0 clamp(22px,4vw,64px); background:color-mix(in srgb,var(--card-background-color) 92%,transparent); }
        .topbar strong { font-size:15px; }
        .topbar span { color:var(--secondary-text-color); font-size:13px; }
        .content { width:min(1040px,100%); padding:48px clamp(22px,4vw,64px) 80px; }
        .page-heading { display:flex; justify-content:space-between; align-items:flex-end; gap:24px; margin-bottom:32px; }
        .eyebrow { display:block; color:#087f8c; font-size:12px; font-weight:800; text-transform:uppercase; margin-bottom:9px; }
        h1 { margin:0; font-size:34px; line-height:1.08; font-weight:730; }
        h2,p { margin-top:0; }
        .icon-button,.reveal { width:38px; height:38px; display:grid; place-items:center; border:1px solid var(--divider-color); background:var(--card-background-color); color:var(--primary-text-color); border-radius:4px; }
        .catalog { border-top:1px solid var(--divider-color); }
        .app-row { display:flex; justify-content:space-between; gap:32px; padding:30px 0; border-bottom:1px solid var(--divider-color); align-items:center; }
        .app-identity { display:grid; grid-template-columns:84px minmax(0,1fr); gap:24px; align-items:center; min-width:0; }
        .app-mark { width:84px; height:84px; background:#20262e; color:#fff; border:1px solid color-mix(in srgb,var(--primary-text-color) 12%,transparent); display:flex; flex-direction:column; align-items:center; justify-content:center; position:relative; overflow:hidden; }
        .app-mark:after { content:""; position:absolute; width:34px; height:5px; background:var(--accent-color,#ed6a5a); bottom:0; left:0; }
        .app-mark span { font-size:38px; line-height:1; font-weight:850; }
        .app-mark small { font-size:10px; text-transform:uppercase; margin-top:3px; color:#b9c0c7; }
        .title-line { display:flex; gap:12px; align-items:center; flex-wrap:wrap; }
        .title-line h2 { font-size:21px; margin:0; }
        .app-row p { color:var(--secondary-text-color); margin:7px 0 15px; line-height:1.5; max-width:620px; }
        .metadata { display:flex; gap:18px; flex-wrap:wrap; color:var(--secondary-text-color); font-size:12px; }
        .metadata strong { color:var(--primary-text-color); margin-left:3px; }
        .metadata a { color:#087f8c; display:inline-flex; gap:4px; align-items:center; text-decoration:none; }
        .status,.connection { font-size:12px; display:inline-flex; align-items:center; gap:7px; border-radius:99px; padding:4px 9px; font-weight:700; }
        .status.ready { background:color-mix(in srgb,var(--warning-color,#e0a11b) 18%,var(--card-background-color)); color:var(--warning-color,#b47700); }
        .status.current,.connection.connected { background:color-mix(in srgb,var(--success-color,#2e9c6a) 16%,var(--card-background-color)); color:var(--success-color,#248257); }
        .status.muted,.connection.disconnected { background:color-mix(in srgb,var(--secondary-text-color) 12%,transparent); color:var(--secondary-text-color); }
        .connection i { width:7px; height:7px; border-radius:50%; background:currentColor; }
        .app-actions { display:flex; align-items:center; gap:10px; flex:0 0 auto; }
        .primary,.secondary { min-height:42px; border-radius:4px; padding:0 18px; display:inline-flex; align-items:center; justify-content:center; gap:9px; font-weight:750; white-space:nowrap; }
        .primary { border:1px solid #087f8c; background:#087f8c; color:#fff; }
        .primary:hover { background:#076b76; }
        .secondary { border:1px solid var(--divider-color); background:var(--card-background-color); color:var(--primary-text-color); }
        .secondary:hover { border-color:#087f8c; color:#087f8c; }
        button:disabled { opacity:.55; cursor:wait; }
        .access-form { border-top:1px solid var(--divider-color); }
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
        .loading { min-height:360px; display:grid; place-items:center; color:var(--secondary-text-color); }
        @media(max-width:760px) { .shell { grid-template-columns:1fr; } aside { position:static; height:auto; padding:18px 20px 12px; border-right:0; border-bottom:1px solid var(--divider-color); } .brand { margin:0 0 14px; } nav { grid-template-columns:1fr 1fr; } .secure-note { display:none; } .topbar { height:56px; } .content { padding-top:30px; } h1 { font-size:28px; } .app-row { align-items:stretch; flex-direction:column; } .app-actions { align-self:flex-start; flex-wrap:wrap; } .form-section { grid-template-columns:1fr; gap:18px; } }
        @media(max-width:520px) { .app-identity { grid-template-columns:64px 1fr; gap:16px; } .app-mark { width:64px; height:64px; } .app-mark span { font-size:30px; } .metadata { display:grid; gap:7px; } .banner { align-items:stretch; flex-direction:column; } .form-actions { flex-direction:column-reverse; } .form-actions .primary { width:100%; } }
      </style>
      <div class="shell">
        <aside>
          <div class="brand"><div class="brand-mark">J</div><div><strong>Joulina</strong><span>Apps</span></div></div>
          <nav>
            <button class="${this.view === "apps" ? "active" : ""}" data-view="apps"><ha-icon icon="mdi:view-grid-outline"></ha-icon> Apps</button>
            <button class="${this.view === "access" ? "active" : ""}" data-view="access"><ha-icon icon="mdi:shield-key-outline"></ha-icon> Toegang</button>
          </nav>
          <div class="secure-note">Private tokens blijven in Home Assistant en worden nooit naar deze pagina teruggestuurd.</div>
        </aside>
        <main>
          <header class="topbar"><strong>Joulina Apps</strong><span>${this.escape(this._panel?.config?.title || "Privé apps, lokaal beheerd")}</span></header>
          <div class="content">
            ${restart ? `<div class="banner"><span><strong>Installatie gereed.</strong> Herstart Home Assistant om de nieuwe versie te laden.</span><button data-action="restart">Herstarten</button></div>` : ""}
            ${error && this.view === "access" ? `<div class="banner error"><span>${this.escape(error)}</span></div>` : ""}
            ${this.state.loading ? `<div class="loading"><ha-circular-progress active></ha-circular-progress></div>` : this.view === "apps" ? this.renderApps() : this.renderAccess()}
          </div>
        </main>
      </div>
    `;

    this.querySelectorAll("[data-view]").forEach((button) => {
      button.addEventListener("click", () => { this.view = button.dataset.view; this.render(); });
    });
    this.querySelector(".access-form")?.addEventListener("submit", (event) => this.save(event));
    this.querySelectorAll("[data-action]").forEach((button) => {
      button.addEventListener("click", () => this.action(button.dataset.action, button));
    });
  }

  async save(event) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    this.state.busy = true;
    this.render();
    try {
      await this.call("save_connection", { repository: form.get("repository"), token: form.get("token") || "" });
      await this.load({ quiet: true });
      this.view = "apps";
      this.render();
    } catch (error) {
      if (!this.state.connection) this.state.connection = {};
      this.state.connection.error = error?.message || String(error);
      this.state.busy = false;
      this.render();
    }
  }

  async action(name, button) {
    if (name === "open") {
      const path = button?.dataset.path || "/joulina";
      history.pushState(null, "", path);
      window.dispatchEvent(new CustomEvent("location-changed", { detail: { replace: false } }));
      return;
    }
    if (name === "access") { this.view = "access"; this.render(); return; }
    if (name === "reveal") { const input = this.querySelector('input[name="token"]'); if (input) input.type = input.type === "password" ? "text" : "password"; return; }
    if (name === "refresh") { await this.load({ quiet: true }); return; }
    if (name === "disconnect") {
      if (!confirm("Private GitHub-toegang verwijderen?")) return;
      const repository = this.querySelector('input[name="repository"]')?.value || "cslopsma/Joulina-Tracking";
      await this.call("save_connection", { repository, token: "", clear_token: true });
      await this.load({ quiet: true });
      return;
    }
    if (name === "restart") {
      if (confirm("Home Assistant nu herstarten?")) await this._hass.callService("homeassistant", "restart");
      return;
    }
    if (name === "install") {
      this.state.busy = true;
      this.render();
      try {
        const result = await this.call("install_app");
        this.state.restart_required = result.restart_required;
        this.state.connection.error = null;
      } catch (error) {
        this.state.connection.error = error?.message || String(error);
      } finally {
        this.state.busy = false;
        await this.load({ quiet: true });
      }
    }
  }
}

customElements.define("joulina-app-store", JoulinaAppStore);
