export const JOULINA_PRODUCT_THEME = `
:host { display:block; width:100%; height:100%; min-height:calc(100dvh - 64px); color:var(--primary-text-color); background:var(--primary-background-color); font-family:var(--ha-font-family,Roboto,"Noto Sans",sans-serif); letter-spacing:0; overflow:hidden; }
:host * { box-sizing:border-box; }
.joulina-shell { display:grid; grid-template-columns:240px minmax(0,1fr); height:100%; min-height:calc(100dvh - 64px); }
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
@media(max-width:900px) {
  :host { height:auto; min-height:100%; overflow:visible; }
  .joulina-shell { grid-template-columns:1fr; height:auto; min-height:0; }
  .joulina-workspace { display:block; overflow:visible; }
  .joulina-rail { position:static; height:auto; padding:18px 20px 14px; border-right:0; border-bottom:1px solid var(--divider-color); }
  .joulina-brand { margin-bottom:14px; }
  .joulina-core-back { margin-bottom:0; }
  .joulina-product-nav { grid-template-columns:repeat(auto-fit,minmax(140px,1fr)); }
  .joulina-rail-footer { display:none; }
  .joulina-content { padding-top:32px; overflow:visible; }
}
@media(max-width:520px) {
  .joulina-topbar { align-items:flex-start; flex-direction:column; padding-block:14px; }
  .joulina-topbar-aside:empty { display:none; }
  .joulina-product-nav { display:none; }
  .joulina-content { padding:24px 16px 48px; }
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
      <aside class="joulina-rail">
        <div class="joulina-brand"><img class="joulina-brand-mark" src="/joulina_app_store/core-ui/brand/icon.png" alt="" aria-hidden="true"><div class="joulina-brand-copy"><strong>Joulina</strong><span>Apps</span></div></div>
        ${showBack ? `<button class="joulina-core-back" data-joulina-core-back data-back-path="${backPath}"><ha-icon icon="mdi:arrow-left"></ha-icon> Terug naar Joulina Core</button>` : ""}
        <nav class="joulina-product-nav">${productNavigation}</nav>
        ${productFooter ? `<div class="joulina-rail-footer">${productFooter}</div>` : ""}
      </aside>
      <section class="joulina-workspace">
        <header class="joulina-topbar"><div class="joulina-topbar-main"><strong>Joulina Apps</strong><span>${productName} · ${productKind}</span></div><div class="joulina-topbar-aside">${headerAside}</div></header>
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

export function bindJoulinaProductShell(host) {
  host.querySelector("[data-joulina-core-back]")?.addEventListener("click", (event) => {
    navigateJoulina(event.currentTarget.dataset.backPath || "/joulina-app-store");
  });
}
