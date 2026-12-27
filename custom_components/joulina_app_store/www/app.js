class JoulinaAppStore extends HTMLElement {
  constructor() {
    super();
    this.view = "apps";
    this.state = { loading: true, busy: false, apps: [], repositories: [], auth: {} };
    this._error = "";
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
      const store = await this.call("get_store");
      store.addons = await this.loadAddonStatus(store.addons || []);
      this.state = { ...store, loading: false, busy: false };
      this._loaded = true;
    } catch (error) {
      this.state = {
        loading: false,
        busy: false,
        apps: [],
        repositories: [],
        auth: { connected: false, token_configured: false },
      };
      this._error = error?.message || String(error);
    } finally {
      this.loading = false;
      this.render();
    }
  }

  async loadAddonStatus(definitions) {
    try {
      const result = await this._hass.callWS({type: "supervisor/api", endpoint: "/addons", method: "get"});
      const installed = result?.addons || result?.data?.addons || [];
      return definitions.map((definition) => {
        const addon = installed.find((item) => item.slug.endsWith(definition.slug_suffix));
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

  status(app) {
    if (!app.installed) return { label: "Niet geïnstalleerd", className: "muted" };
    if (app.update_available) return { label: "Update beschikbaar", className: "ready" };
    return { label: "Actueel", className: "current" };
  }

  appRow(app) {
    const status = this.status(app);
    const canInstall = app.token_configured && app.connected;
    const installAction = !canInstall ? "access" : "install";
    const installLabel = !canInstall ? "Verbinden" : app.installed ? "Bijwerken" : "Installeren";
    const launchButton = app.installed
      ? `<button class="primary open" data-action="open" data-path="${this.escape(app.launch_path || "/joulina")}" ${this.state.busy ? "disabled" : ""}><ha-icon icon="mdi:open-in-app"></ha-icon> Openen</button>`
      : "";
    const storeButton = app.installed && !app.update_available
      ? ""
      : `<button class="${app.installed ? "secondary" : "primary"}" data-action="${installAction}" data-repository="${this.escape(app.repository)}" ${this.state.busy ? "disabled" : ""}><ha-icon icon="${installAction === "install" ? "mdi:download-outline" : "mdi:key-outline"}"></ha-icon> ${installLabel}</button>`;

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

  addonRow(addon) {
    const status = addon.running
      ? { label: addon.update_available ? "Update beschikbaar" : "Actief", className: addon.update_available ? "ready" : "current" }
      : addon.installed
        ? { label: "Geïnstalleerd, gestopt", className: "muted" }
        : { label: "Niet geïnstalleerd", className: "muted" };
    const action = !addon.installed ? "add-addon-repository" : addon.update_available ? "update-addon" : addon.running ? "open-addon" : "start-addon";
    const label = !addon.installed ? "Installeren" : addon.update_available ? "Bijwerken" : addon.running ? "Openen" : "Starten";
    return `<article class="app-row"><div class="app-identity"><div class="app-mark addon-mark" aria-hidden="true"><ha-icon icon="mdi:google"></ha-icon></div><div><div class="title-line"><h2>${this.escape(addon.name)}</h2><span class="status ${status.className}">${status.label}</span></div><p>${this.escape(addon.description)}</p><div class="metadata"><span>Vereist voor <strong>${this.escape(addon.required_for || "Joulina-functie")}</strong></span><span>Versie <strong>${this.escape(addon.installed_version || addon.latest_version || "—")}</strong></span><a href="${this.escape(addon.repository_url)}" target="_blank" rel="noreferrer">Repository <ha-icon icon="mdi:open-in-new"></ha-icon></a></div></div></div><div class="app-actions"><button class="primary" data-action="${action}" data-addon="${this.escape(addon.id)}" ${this.state.busy ? "disabled" : ""}><ha-icon icon="${action === "open-addon" ? "mdi:open-in-app" : "mdi:download-outline"}"></ha-icon> ${label}</button></div></article>`;
  }

  renderApps() {
    const apps = this.state.apps || [];
    const addons = this.state.addons || [];
    const official = apps.filter((app) => app.official);
    const custom = apps.filter((app) => !app.official);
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
      <div class="catalog-section"><div class="section-title"><h2>Joulina apps</h2><span>Officieel</span></div>
        <section class="catalog" aria-live="polite">${official.map((app) => this.appRow(app)).join("")}</section>
      </div>
      ${custom.length ? `<div class="catalog-section"><div class="section-title"><h2>Custom apps</h2><span>${custom.length} private repo${custom.length === 1 ? "" : "’s"}</span></div><section class="catalog">${custom.map((app) => this.appRow(app)).join("")}</section></div>` : ""}
      ${addons.length ? `<div class="catalog-section"><div class="section-title"><h2>Joulina add-ons</h2><span>Home Assistant Supervisor</span></div><section class="catalog">${addons.map((addon) => this.addonRow(addon)).join("")}</section></div>` : ""}
    `;
  }

  renderAccess() {
    const auth = this.state.auth || {};
    const repositories = this.state.repositories || [];
    return `
      <section class="page-heading">
        <div><span class="eyebrow">Instellingen</span><h1>GitHub-toegang</h1></div>
        <span class="connection ${auth.expired ? "disconnected" : auth.token_configured ? "connected" : "disconnected"}"><i></i>${auth.expired ? "Sleutel verlopen" : auth.token_configured ? (auth.days_left === null ? "Sleutel opgeslagen" : `${auth.days_left} dagen geldig`) : "Geen sleutel"}</span>
      </section>
      <div class="access-actions">
        <button class="primary" data-action="get-key"><ha-icon icon="mdi:key-plus"></ha-icon> Sleutel ophalen</button>
        <button class="secondary" data-action="request-access"><ha-icon icon="mdi:account-key-outline"></ha-icon> Toegang aanvragen</button>
      </div>
      ${this._keyGuide ? `<section class="guide"><div><span class="step">GitHub</span><h2>Nieuwe fine-grained sleutel maken</h2><ol><li>Kies <strong>Only select repositories</strong> en selecteer de private Joulina-repositories die je gebruikt.</li><li>Geef alleen <strong>Contents: Read-only</strong> toegang.</li><li>Kies een einddatum, maak de sleutel aan en kopieer hem één keer.</li><li>Plak de sleutel hieronder en vul dezelfde einddatum in.</li></ol><button class="primary" data-action="open-key-page"><ha-icon icon="mdi:open-in-new"></ha-icon> Open GitHub</button></div></section>` : ""}
      <form class="access-form global-access">
        <div class="form-section">
          <div><span class="step">01</span><h2>GitHub-sleutel</h2><p>Fine-grained token met alleen-lezenrecht op Contents voor de Joulina-apps.</p></div>
          <div class="access-fields"><label><span>Toegangssleutel</span><div class="secret-input"><input name="token" type="password" placeholder="${auth.token_configured ? "Plak nieuwe sleutel om te vervangen" : "Plak sleutel hier"}" autocomplete="new-password"><button type="button" class="reveal" data-action="reveal" title="Sleutel tonen" aria-label="Sleutel tonen"><ha-icon icon="mdi:eye-outline"></ha-icon></button></div></label><label><span>Geldig tot</span><input name="expires_at" type="date" value="${this.escape(auth.expires_at || "")}"></label>${auth.expires_at ? `<small class="expiry-note ${auth.expired ? "expired" : auth.days_left <= 14 ? "soon" : ""}">${auth.expired ? "Verlopen" : `${auth.days_left} dagen resterend`} · ${this.escape(auth.expires_at)}</small>` : `<small class="expiry-note">Geen einddatum opgeslagen.</small>`}</div>
        </div>
        <div class="form-actions">${auth.token_configured ? `<button type="button" class="text-button danger" data-action="clear-key">Sleutel verwijderen</button>` : ""}<button class="primary" type="submit" ${this.state.busy ? "disabled" : ""}><ha-icon icon="mdi:check"></ha-icon> Sleutel opslaan</button></div>
      </form>
      <section class="repository-section">
        <div class="section-title"><div><h2>Custom private repositories</h2><p>Voeg extra Joulina-apps uit eigen private GitHub-repositories toe.</p></div><button class="secondary" data-action="toggle-repository" ${this.state.busy ? "disabled" : ""}><ha-icon icon="mdi:plus"></ha-icon> Repository toevoegen</button></div>
        ${this._repositoryForm ? this.renderRepositoryForm() : ""}
        <div class="repository-list">
          ${repositories.length ? repositories.map((repo) => `<article class="repository-row"><div><strong>${this.escape(repo.name)}</strong><span>${this.escape(repo.repository)}</span></div><div class="repository-actions"><span class="status ${repo.uses_global_token ? "current" : "ready"}">${repo.uses_global_token ? "Globale sleutel" : "Eigen sleutel"}</span><button class="icon-button" data-action="remove-repository" data-repository="${this.escape(repo.repository)}" title="Verwijderen" aria-label="Verwijderen"><ha-icon icon="mdi:trash-can-outline"></ha-icon></button></div></article>`).join("") : `<div class="empty-repositories">Nog geen custom repositories toegevoegd.</div>`}
        </div>
      </section>
    `;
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
        .shell { min-height:100vh; display:grid; grid-template-columns:232px minmax(0,1fr); }
        aside { border-right:1px solid var(--divider-color); background:var(--card-background-color); padding:28px 20px; position:sticky; top:0; height:100vh; }
        .brand { display:flex; align-items:center; gap:20px; margin:0 8px 40px; }
        .brand-mark { width:38px; height:38px; flex:0 0 38px; display:block; object-fit:contain; }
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
        .app-mark.addon-mark { background:#087f8c; color:#fff; }
        .app-mark.addon-mark ha-icon { --mdc-icon-size:36px; }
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
        .loading { min-height:360px; display:grid; place-items:center; color:var(--secondary-text-color); }
        @media(max-width:760px) { .shell { grid-template-columns:1fr; } aside { position:static; height:auto; padding:18px 20px 12px; border-right:0; border-bottom:1px solid var(--divider-color); } .brand { margin:0 0 14px; } nav { grid-template-columns:1fr 1fr; } .secure-note { display:none; } .topbar { height:56px; } .content { padding-top:30px; } h1 { font-size:28px; } .app-row { align-items:stretch; flex-direction:column; } .app-actions { align-self:flex-start; flex-wrap:wrap; } .form-section,.repository-form { grid-template-columns:1fr; gap:18px; } .section-title,.repository-row { align-items:flex-start; flex-direction:column; } .repository-actions { width:100%; justify-content:space-between; } }
        @media(max-width:520px) { .app-identity { grid-template-columns:64px 1fr; gap:16px; } .app-mark { width:64px; height:64px; } .app-mark span { font-size:30px; } .metadata { display:grid; gap:7px; } .banner { align-items:stretch; flex-direction:column; } .form-actions { flex-direction:column-reverse; } .form-actions .primary { width:100%; } }
      </style>
      <div class="shell">
        <aside>
          <div class="brand"><img class="brand-mark" src="/joulina_app_store/brand/icon.png" alt="" aria-hidden="true"><div><strong>Joulina</strong><span>Apps</span></div></div>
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
            ${((error && this.view === "apps") || this._error) ? `<div class="banner error"><span>${this.escape(this._error || error)}</span></div>` : ""}
            ${this.state.loading ? `<div class="loading"><ha-circular-progress active></ha-circular-progress></div>` : this.view === "apps" ? this.renderApps() : this.renderAccess()}
          </div>
        </main>
      </div>
    `;

    this.querySelectorAll("[data-view]").forEach((button) => {
      button.addEventListener("click", () => { this.view = button.dataset.view; this.render(); });
    });
    this.querySelector(".global-access")?.addEventListener("submit", (event) => this.saveAccess(event));
    this.querySelector(".repository-form")?.addEventListener("submit", (event) => this.saveRepository(event));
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

  async handleAddonAction(action, addonId) {
    const addon = (this.state.addons || []).find((item) => item.id === addonId);
    if (!addon) return;
    if (action === "add-addon-repository") {
      window.open(`https://my.home-assistant.io/redirect/supervisor_add_addon_repository/?repository_url=${encodeURIComponent(addon.repository_url)}`, "_blank", "noopener,noreferrer");
      this._error = `Voeg de repository toe en installeer ${addon.name} in de Home Assistant add-on store. Open daarna Joulina Apps opnieuw.`;
      this.render();
      return;
    }
    try {
      this.state.busy = true;
      this.render();
      if (action === "update-addon") {
        await this._hass.callWS({type: "supervisor/api", endpoint: `/addons/${addon.slug}/update`, method: "post"});
      } else if (action === "start-addon") {
        await this._hass.callWS({type: "supervisor/api", endpoint: `/addons/${addon.slug}/start`, method: "post"});
      }
      if (action === "open-addon" || action === "start-addon") {
        history.pushState(null, "", `/hassio/ingress/${addon.slug}`);
        window.dispatchEvent(new CustomEvent("location-changed", { detail: { replace: false } }));
      } else {
        await this.load({ quiet: true });
      }
    } catch (error) {
      this._error = error?.message || String(error);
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
    if (name === "get-key") { this._keyGuide = true; this.render(); return; }
    if (name === "open-key-page") { window.open(this.state.auth?.create_url, "_blank", "noopener,noreferrer"); return; }
    if (name === "request-access") { window.open(this.state.auth?.request_url, "_blank", "noopener,noreferrer"); return; }
    if (name === "reveal") { const input = this.querySelector('input[name="token"]'); if (input) input.type = input.type === "password" ? "text" : "password"; return; }
    if (name === "refresh") { await this.load({ quiet: true }); return; }
    if (name === "toggle-repository") { this._repositoryForm = !this._repositoryForm; this.render(); return; }
    if (name === "clear-key") {
      if (!confirm("Globale GitHub-toegangssleutel verwijderen?")) return;
      await this.call("save_access_key", { token: "", clear_token: true });
      await this.load({ quiet: true });
      return;
    }
    if (name === "remove-repository") {
      if (!confirm(`Custom repository ${button.dataset.repository} verwijderen?`)) return;
      await this.call("remove_connection", { repository: button.dataset.repository });
      await this.load({ quiet: true });
      return;
    }
    if (["add-addon-repository", "update-addon", "start-addon", "open-addon"].includes(name)) {
      await this.handleAddonAction(name, button.dataset.addon);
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
        const result = await this.call("install_app", { repository: button.dataset.repository });
        this.state.restart_required = result.restart_required;
        this._error = "";
      } catch (error) {
        this._error = error?.message || String(error);
      } finally {
        this.state.busy = false;
        await this.load({ quiet: true });
      }
    }
  }
}

customElements.define("joulina-app-store", JoulinaAppStore);
