export const JOULINA_PRODUCT_THEME = `
:host { display:block; width:100%; height:100dvh; min-height:100dvh; color:var(--primary-text-color); background:var(--primary-background-color); font-family:var(--ha-font-family,Roboto,"Noto Sans",sans-serif); letter-spacing:0; overflow:hidden; }
:host * { box-sizing:border-box; }
.joulina-shell { display:grid; grid-template-columns:240px minmax(0,1fr); height:100dvh; min-height:100dvh; }
.joulina-rail { position:sticky; top:0; height:100%; min-height:0; display:flex; flex-direction:column; padding:28px 20px; overflow:auto; border-right:1px solid var(--divider-color); background:var(--card-background-color); }
.joulina-brand { display:flex; align-items:center; gap:14px; min-width:0; margin:0 8px 22px; }
.joulina-brand-mark { width:48px; height:48px; flex:0 0 48px; display:block; object-fit:contain; }
.joulina-brand-copy { display:grid; gap:2px; min-width:0; }
.joulina-brand-copy strong { font-size:15px; }
.joulina-brand-copy span { color:var(--secondary-text-color); font-size:12px; }
.joulina-core-back { display:flex; align-items:center; gap:10px; width:100%; min-height:40px; margin:0 0 18px; padding:9px 10px; border:0; border-radius:4px; background:transparent; color:var(--secondary-text-color); font:inherit; font-size:12px; text-align:left; cursor:pointer; }
.joulina-core-back:hover { color:#087f8c; background:color-mix(in srgb,#087f8c 8%,transparent); }
.joulina-product-nav { display:grid; gap:6px; }
.joulina-product-nav > span, .joulina-product-nav button { display:flex; align-items:center; gap:12px; min-height:44px; width:100%; padding:10px 12px; border:0; border-radius:4px; background:transparent; color:var(--secondary-text-color); font:inherit; font-size:13px; text-align:left; }
.joulina-product-nav > span, .joulina-product-nav button.active { color:#087f8c; background:color-mix(in srgb,#087f8c 12%,transparent); font-weight:700; }
.joulina-product-nav button:hover { color:#087f8c; background:color-mix(in srgb,#087f8c 7%,transparent); }
.joulina-rail-footer { margin-top:auto; padding:18px 10px 0; border-top:1px solid var(--divider-color); color:var(--secondary-text-color); font-size:12px; line-height:1.5; }
.joulina-workspace { min-width:0; min-height:0; display:grid; grid-template-rows:auto minmax(0,1fr); overflow:hidden; }
.joulina-topbar { min-height:64px; display:flex; align-items:center; justify-content:space-between; gap:20px; padding:12px clamp(24px,4vw,64px); border-bottom:1px solid var(--divider-color); background:color-mix(in srgb,var(--card-background-color) 94%,transparent); }
.joulina-topbar strong { font-size:14px; }
.joulina-topbar-main { min-width:0; }
.joulina-topbar-main span { display:block; margin-top:2px; color:var(--secondary-text-color); font-size:11px; text-transform:uppercase; }
.joulina-topbar-aside { min-width:0; }
.joulina-content { width:min(1120px,100%); min-width:0; min-height:0; padding:48px clamp(24px,4vw,64px) 80px; overflow:auto; overscroll-behavior:contain; scrollbar-gutter:stable; }
.joulina-content > :first-child { margin-top:0; }
.joulina-shell button, .joulina-shell input, .joulina-shell select, .joulina-shell textarea { font:inherit; letter-spacing:0; }
.joulina-menu-button, .joulina-menu-close, .joulina-ha-menu, .joulina-menu-backdrop { display:none; }
@media(max-width:900px) {
  :host { height:auto; min-height:100%; overflow:visible; }
  .joulina-shell { grid-template-columns:minmax(0,1fr); height:auto; min-height:100dvh; }
  .joulina-workspace { display:block; overflow:visible; }
  .joulina-content { box-sizing:border-box; padding-top:32px; overflow:visible; }
  .joulina-topbar { position:sticky; top:0; z-index:20; box-sizing:border-box; justify-content:flex-start; gap:12px; min-height:56px; padding:calc(4px + var(--safe-area-inset-top,env(safe-area-inset-top))) 16px 4px 8px; background:var(--card-background-color); }
  .joulina-topbar-main { flex:1; }
  .joulina-menu-button, .joulina-menu-close { display:grid; place-items:center; flex:0 0 48px; width:48px; height:48px; padding:0; border:0; border-radius:4px; background:transparent; color:var(--primary-text-color); cursor:pointer; }
  .joulina-menu-close { margin-left:auto; }
  .joulina-rail { position:fixed; inset:0 auto 0 0; z-index:1800; box-sizing:border-box; width:min(320px,86vw); height:100dvh; padding:calc(16px + var(--safe-area-inset-top,env(safe-area-inset-top))) 16px calc(16px + var(--safe-area-inset-bottom,env(safe-area-inset-bottom))); border-bottom:0; box-shadow:0 0 40px rgba(0,0,0,.4); overscroll-behavior:contain; visibility:hidden; transform:translateX(-105%); transition:transform .2s ease,visibility .2s; }
  .joulina-menu-backdrop { position:fixed; inset:0; z-index:1790; background:rgba(8,12,16,.6); }
  .joulina-shell.menu-open .joulina-rail { visibility:visible; transform:none; transition:transform .2s ease; }
  .joulina-shell.menu-open .joulina-menu-backdrop { display:block; }
  .joulina-brand { margin:0 0 14px 8px; }
  .joulina-core-back, .joulina-ha-menu { box-sizing:border-box; min-height:48px; margin-bottom:8px; font-size:14px; }
  .joulina-ha-menu { display:flex; margin:12px 0; padding:0 12px; gap:12px; font-size:15px; }
  .joulina-product-nav { display:grid; grid-template-columns:minmax(0,1fr); overflow:visible; }
  .joulina-product-nav > span, .joulina-product-nav button { box-sizing:border-box; min-height:48px; font-size:15px; white-space:normal; }
  .joulina-menu-button:focus-visible, .joulina-rail button:focus-visible { outline:2px solid #087f8c; outline-offset:-2px; }
}
@media(max-width:520px) {
  .joulina-topbar-aside { display:none; }
  .joulina-content { padding:24px 16px calc(48px + var(--safe-area-inset-bottom,env(safe-area-inset-bottom))); }
}
@media(prefers-reduced-motion:reduce) {
  .joulina-rail { transition:none; }
}
`;

export function joulinaProductShell({
  productName,
  productKind = "Joulina-product",
  backPath = "/joulina-app-store?view=apps",
  showBack = true,
  productNavigation = "",
  productFooter = "",
  headerAside = "",
  content = "",
}) {
  return `<style>${JOULINA_PRODUCT_THEME}</style>
    <div class="joulina-shell">
      <aside class="joulina-rail" id="joulina-menu" aria-label="Menu">
        <div class="joulina-brand"><img class="joulina-brand-mark" src="/joulina_app_store/core-ui/brand/icon.png" alt="" aria-hidden="true"><div class="joulina-brand-copy"><strong>Joulina</strong><span>Apps</span></div><button class="joulina-menu-close" data-joulina-menu-close aria-label="Menu sluiten"><ha-icon icon="mdi:close"></ha-icon></button></div>
        ${showBack ? `<button class="joulina-core-back" data-joulina-core-back data-back-path="${backPath}"><ha-icon icon="mdi:arrow-left"></ha-icon> Terug naar Joulina Core</button>` : ""}
        <nav class="joulina-product-nav">${productNavigation}</nav>
        <button class="joulina-core-back joulina-ha-menu" data-joulina-ha-menu><ha-icon icon="mdi:home-assistant"></ha-icon> Home Assistant-menu</button>
        ${productFooter ? `<div class="joulina-rail-footer">${productFooter}</div>` : ""}
      </aside>
      <div class="joulina-menu-backdrop" data-joulina-menu-close></div>
      <section class="joulina-workspace">
        <header class="joulina-topbar"><button class="joulina-menu-button" data-joulina-menu-open aria-label="Menu" aria-controls="joulina-menu" aria-expanded="false"><ha-icon icon="mdi:menu"></ha-icon></button><div class="joulina-topbar-main"><strong>Joulina Apps</strong><span>${productName} · ${productKind}</span></div><div class="joulina-topbar-aside">${headerAside}</div></header>
        <main class="joulina-content">${content}</main>
      </section>
    </div>`;
}

export function navigateJoulina(path) {
  const navigate = () => {
    history.pushState(null, "", path);
    window.dispatchEvent(new CustomEvent("location-changed", {detail: {replace: false}}));
  };
  if (document.startViewTransition) {
    document.startViewTransition(navigate);
  } else {
    navigate();
  }
}

// On narrow screens the rail is a drawer. Products render their whole page again at any
// moment, so the open state lives on the host and is applied to every new shell.
function setJoulinaMenu(host, open, {focus = true} = {}) {
  host._joulinaMenuOpen = open;
  const shell = host.querySelector(".joulina-shell");
  if (!shell) return;
  shell.classList.toggle("menu-open", open);
  shell.querySelector(".joulina-workspace").inert = open;
  const button = shell.querySelector("[data-joulina-menu-open]");
  button.setAttribute("aria-expanded", String(open));
  if (!focus) return;
  if (open) (shell.querySelectorAll(".joulina-rail button")[host._joulinaMenuFocus] || shell.querySelector(".joulina-product-nav .active") || shell.querySelector(".joulina-rail button")).focus();
  else button.focus();
}

export function bindJoulinaProductShell(host) {
  host.querySelector("[data-joulina-core-back]")?.addEventListener("click", (event) => {
    host._joulinaMenuOpen = false;
    navigateJoulina(event.currentTarget.dataset.backPath || "/joulina-app-store");
  });
  host.querySelector("[data-joulina-menu-open]")?.addEventListener("click", () => {
    host._joulinaMenuFocus = null;
    setJoulinaMenu(host, true);
  });
  host.querySelector(".joulina-rail")?.addEventListener("focusin", (event) => {
    host._joulinaMenuFocus = [...event.currentTarget.querySelectorAll("button")].indexOf(event.target);
  });
  host.querySelectorAll("[data-joulina-menu-close]").forEach((element) => element.addEventListener("click", () => setJoulinaMenu(host, false)));
  host.querySelector("[data-joulina-ha-menu]")?.addEventListener("click", () => {
    setJoulinaMenu(host, false, {focus: false});
    host.dispatchEvent(new CustomEvent("hass-toggle-menu", {detail: {open: true}, bubbles: true, composed: true}));
  });
  // Capture: the product's own handler renders a new page, which must start closed.
  host.querySelector(".joulina-product-nav")?.addEventListener("click", (event) => {
    if (host._joulinaMenuOpen && event.target.closest("button")) setJoulinaMenu(host, false, {focus: false});
  }, true);
  if (!host._joulinaMenuBound) {
    host._joulinaMenuBound = true;
    host.addEventListener("keydown", (event) => {
      if (event.key === "Escape" && host._joulinaMenuOpen) {
        event.stopImmediatePropagation();
        setJoulinaMenu(host, false);
      }
    });
    matchMedia("(max-width:900px)").addEventListener("change", (query) => {
      if (!query.matches && host._joulinaMenuOpen) setJoulinaMenu(host, false, {focus: false});
    });
  }
  if (host._joulinaMenuOpen) {
    const inMenu = !document.activeElement || document.activeElement === document.body;
    setJoulinaMenu(host, true, {focus: inMenu});
  }
}
