"""The standalone Recovery composer’s Brain markup and controller."""

BRAIN_STYLE = """
.brain { position: relative; flex: none; --context-ink: #d97757; }
.brain-trigger {
  width: 48px; height: 48px; border-radius: 50%; padding: 0;
  display: grid; place-items: center; flex-shrink: 0; cursor: pointer;
  border: 1px solid var(--border-light); color: var(--text);
  background: color-mix(in srgb, var(--surface) 60%, transparent);
  backdrop-filter: blur(16px) saturate(140%);
  transition: background .15s, border-color .15s, color .15s;
}
.brain-trigger:hover { background: color-mix(in srgb, var(--surface-2) 70%, transparent); }
.brain-trigger:focus { outline: none; }
.brain-trigger:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
.brain-trigger[aria-expanded="true"] {
  outline: none; border-color: var(--accent);
  background: color-mix(in srgb, var(--surface-2) 82%, transparent);
}
.brain-trigger:disabled { opacity: .5; cursor: not-allowed; }
.brain-panel {
  position: absolute; z-index: 50; left: 0; bottom: calc(100% + 8px);
  width: 296px; max-height: min(50dvh, 420px);
  overflow-y: auto; overscroll-behavior: contain; touch-action: pan-y; padding: 6px;
  border: 1px solid var(--border-light); border-radius: 14px; background: var(--surface);
  box-shadow: 0 12px 32px -8px rgba(0,0,0,.35); line-height: 1.4;
}
.brain-panel:focus { outline: none; }
.csp, .csp-rows { display: flex; flex-direction: column; gap: 1px; }
.csp-heading { padding: 4px 10px 8px; }
.csp-label { font-size: 12px; font-weight: 500; color: var(--muted); }
.csp-key {
  display: flex; flex-wrap: wrap; align-items: center; gap: 5px 14px; margin-top: 6px;
  color: var(--muted); font-size: 11px; line-height: 1.3;
}
.csp-key-item { display: inline-flex; align-items: center; gap: 6px; white-space: nowrap; }
.csp-key-line { width: 18px; height: 3px; border-radius: 999px; flex: 0 0 auto; background: var(--accent); }
.csp-key-line.reference { background: none; border: 1px solid var(--accent); opacity: .6; }
.csp-key-line.context { background: var(--context-ink); }
.csp-key-line.extra { background: #2b9e83; }
.csp-row {
  display: flex; align-items: center; width: 100%; color: var(--text); border-radius: 8px;
  transition: background .12s ease;
}
.csp-row.selected { background: color-mix(in srgb, var(--accent) 9%, var(--surface)); }
@media (hover: hover) and (pointer: fine) {
  .csp-row:hover, .brain-action:hover { background: var(--surface-2); }
  .csp-row.selected:hover { background: color-mix(in srgb, var(--accent) 12%, var(--surface)); }
}
.csp-row-slot, .csp-row-choice, .brain-action {
  display: flex; align-items: center; border: 0; background: none; color: inherit; font: inherit;
}
.csp-row-slot { flex: none; padding: 8px 0 8px 10px; }
.csp-row-choice { flex: 1; min-width: 0; padding: 8px 10px 8px 12px; gap: 12px; text-align: left; border-radius: 8px; cursor: pointer; }
.csp-row-choice:disabled { cursor: not-allowed; opacity: .55; }
.csp-icon, .brain-action-icon {
  width: 30px; height: 30px; flex: none; border-radius: 8px; background: var(--surface);
  border: 1px solid color-mix(in srgb, var(--text) 9%, transparent);
  display: grid; place-items: center; color: var(--text);
}
.csp-row.selected .csp-icon, .brain-action-icon { background: var(--surface-2); }
.csp-main { display: flex; flex-direction: column; gap: 1px; flex: 1; min-width: 0; }
.csp-title { overflow: hidden; text-overflow: ellipsis; font-size: 14px; font-weight: 500; line-height: 1.4; }
.csp-sub { color: var(--muted); font-size: 12px; line-height: 1.4; }
.csp-dot { position: relative; width: 16px; height: 16px; flex: none; border-radius: 50%; border: 1.5px solid var(--border); }
.csp-row.selected .csp-dot { border-color: var(--accent); background: var(--accent); }
.csp-row.selected .csp-dot::after {
  content: ''; position: absolute; left: 4px; top: 2px; width: 5px; height: 8px;
  border: 1.5px solid var(--accent-fg); border-top: 0; border-left: 0; transform: rotate(45deg);
}
.csp-effort { display: flex; align-items: center; gap: 12px; margin: 4px 12px 8px 52px; }
.csp-effort-track { position: relative; flex: 1; display: flex; align-items: center; justify-content: space-between; min-width: 0; height: 22px; }
.csp-effort-track::before {
  content: ''; position: absolute; left: 7px; right: 7px; top: 50%; height: 2px;
  background: var(--border); border-radius: 2px; transform: translateY(-50%);
}
.csp-effort-stop {
  position: relative; width: 13px; height: 13px; flex-shrink: 0; padding: 0; border-radius: 50%;
  border: 1.5px solid var(--border); background: var(--surface); cursor: pointer;
}
.csp-effort-stop.filled { background: var(--accent); border-color: var(--accent); }
.csp-effort-stop[aria-pressed="true"] { transform: scale(1.3); box-shadow: 0 0 0 3px var(--accent-dim); }
.csp-effort-stop:disabled { opacity: .55; cursor: not-allowed; }
.csp-effort-label { font-size: 12px; font-weight: 500; white-space: nowrap; min-width: 70px; text-align: right; }
.csp-status { margin: 0; padding: 4px 10px; min-height: 1em; color: var(--muted); font-size: 12px; }
.csp-status:empty { display: none; }
.csp-status[data-error] { color: var(--danger); }
.brain-action-section { margin-top: 6px; padding-top: 6px; border-top: 1px solid var(--border-light); }
.brain-action { gap: 12px; width: 100%; padding: 8px 10px; border-radius: 8px; text-align: left; cursor: pointer; }
.brain-action:disabled { opacity: .55; cursor: not-allowed; }
#brain-usage-dialog { width: min(680px, calc(100% - 36px)); padding: 0; border-radius: 18px; }
.brain-inspector-header { display: flex; justify-content: space-between; gap: 12px; align-items: flex-start; padding: 18px; border-bottom: 1px solid var(--border); }
.brain-inspector-header h2 { margin: 0; font-size: 18px; }
.brain-inspector-header p, .brain-inspector-body p { margin: 4px 0 0; font-size: 12px; color: var(--muted); }
.brain-inspector-close {
  width: 44px; height: 44px; margin: -7px -7px 0 0; padding: 0; border: 0; border-radius: 9px;
  background: none; color: var(--muted); font-size: 24px; cursor: pointer;
}
.brain-inspector-close:hover { background: var(--surface-2); color: var(--text); }
.brain-inspector-body { padding: 14px; }
.brain-inspector-totals { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 1px; border: 1px solid var(--border); border-radius: 12px; background: var(--border); overflow: hidden; }
.brain-inspector-totals[hidden] { display: none; }
.brain-inspector-totals div { display: grid; gap: 4px; padding: 12px 14px; background: var(--bg); }
.brain-inspector-totals span { color: var(--muted); font-size: 11px; }
.brain-inspector-totals strong { font-size: 17px; font-weight: 600; }
.brain-inspector-allowance { display: grid; gap: 6px; margin-top: 14px; }
@media (max-width: 480px) {
  .brain-panel { width: min(296px, calc(100vw - 18px)); padding: 4px; }
  .brain-action-section { margin-top: 3px; padding-top: 3px; }
  .brain-action { min-height: 44px; gap: 10px; padding: 7px 8px; }
  .brain-action-icon { width: 28px; height: 28px; }
}
"""

_BRAIN_SILHOUETTE = (
  "M14.8974 2.29998C15.8303 2.29013 16.802 2.58194 17.5566 3.22577C18.1589 3.73967 18.5845 4.44"
  "761 18.7451 5.31073C20.0159 5.68745 21.0027 6.50113 21.4482 7.6037C21.8952 8.70995 21.7263 9"
  ".93091 20.9902 10.9914C21.5775 11.9456 21.7666 13.1257 21.6757 14.2189C21.6886 14.283 21.696"
  "2 14.3493 21.6962 14.4172C21.6961 16.0908 20.757 17.5402 19.3808 18.2785C18.7896 20.2128 17."
  "1855 21.4914 15.4599 21.6769C14.5141 21.7787 13.5339 21.5479 12.7128 20.9133C12.4502 20.7102"
  " 12.2116 20.4715 11.999 20.1994C11.7854 20.4727 11.5463 20.7126 11.2822 20.9162C10.4592 21.5"
  "506 9.47721 21.78 8.53022 21.676C6.80047 21.4857 5.19378 20.1976 4.6103 18.2521C3.32727 17.5"
  "234 2.6154 16.0905 2.38764 14.7404C2.18065 13.5132 2.32674 12.0996 3.00873 10.9914C2.2728 9."
  "93104 2.10389 8.7098 2.55073 7.6037C2.99615 6.50129 3.98328 5.68752 5.25385 5.31073C5.41438 "
  "4.44772 5.84013 3.73967 6.44233 3.22577C7.19688 2.58201 8.16873 2.2902 9.10151 2.29998C10.03"
  "48 2.30984 11.0025 2.62141 11.7509 3.2785C11.8376 3.35461 11.9199 3.43566 11.999 3.51971C12."
  "0783 3.43538 12.162 3.35484 12.249 3.2785C12.9972 2.62161 13.9643 2.3099 14.8974 2.29998Z"
)
_BRAIN_LOBES = (
  "M10.9999 6.17108C10.9998 5.5022 10.7533 5.06474 10.4306 4.78143C10.0884 4.48116 9.60157 4.30"
  "555 9.081 4.29998C8.55965 4.29448 8.07721 4.46058 7.74116 4.74725C7.42624 5.01593 7.18256 5."
  "43636 7.18256 6.09393V6.12225C7.18544 6.6218 6.81963 7.04734 6.32514 7.11834C5.22327 7.27654"
  " 4.61609 7.83085 4.40522 8.35272C4.26751 8.69354 4.25234 9.13509 4.5058 9.61639C5.13533 9.26"
  "679 5.86003 9.06662 6.6308 9.06659C7.18307 9.06659 7.63077 9.51433 7.6308 10.0666C7.6308 10."
  "6189 7.18309 11.0666 6.6308 11.0666C5.98117 11.0666 5.39367 11.3251 4.96284 11.7473C4.92842 "
  "11.781 4.89119 11.8103 4.85346 11.8381C4.39663 12.4129 4.18564 13.3773 4.35932 14.4074C4.550"
  "66 15.5418 5.13668 16.3609 5.82123 16.6213C6.14352 16.7438 6.38036 17.0242 6.44721 17.3625C6"
  ".7245 18.7647 7.77678 19.5806 8.74799 19.6877C9.2239 19.74 9.68087 19.6256 10.0615 19.3322C1"
  "0.4299 19.0481 10.794 18.5409 10.9999 17.6867V6.17108ZM12.9999 17.6877C13.2056 18.54 13.5688"
  " 19.047 13.9365 19.3312C14.3162 19.6246 14.7714 19.7397 15.246 19.6887C15.8221 19.6267 16.42"
  "53 19.3131 16.8808 18.7775C16.3687 18.7272 15.881 18.5901 15.4345 18.3781C14.9357 18.1411 14"
  ".7229 17.544 14.9599 17.0451C15.197 16.5466 15.7933 16.3347 16.2919 16.5715C16.6002 16.7179 "
  "16.9461 16.8 17.3134 16.8C17.5725 16.8 17.8193 16.7562 18.0507 16.6808C18.0914 16.6584 18.13"
  "36 16.6381 18.1777 16.6213C18.8623 16.3609 19.4482 15.5419 19.6396 14.4074C19.8303 13.2768 1"
  "9.5586 12.2249 19.0058 11.6808C18.8148 11.4929 18.707 11.236 18.707 10.968C18.707 10.7 18.81"
  "48 10.443 19.0058 10.2551C19.7383 9.53413 19.7916 8.84018 19.5947 8.35272C19.4539 8.00424 19"
  ".1357 7.64175 18.6122 7.39178C18.2868 8.40588 17.5605 9.23979 16.6191 9.70233C16.1235 9.9456"
  "6 15.5237 9.74089 15.2802 9.2453C15.0368 8.74965 15.2416 8.14994 15.7373 7.90643C16.3692 7.5"
  "9585 16.8006 6.94772 16.8007 6.20038C16.8007 6.148 16.8057 6.09628 16.8134 6.04608C16.802 5."
  "41578 16.5659 5.0094 16.2587 4.74725C15.9227 4.46055 15.4403 4.29449 14.9189 4.29998C14.398 "
  "4.30549 13.9106 4.48092 13.5683 4.78143C13.286 5.02931 13.0623 5.39527 13.0107 5.93084L12.99"
  "99 6.17108V17.6877Z"
)

# Both colors sit behind the same eroded outline used by the shell's BrainUsageIcon.
# Recovery has a single composer, so the SVG resource ids are document-unique.
_BRAIN_ICON = f"""<svg width="38" height="38" viewBox="0 0 24 24" aria-hidden="true">
<defs>
<mask id="brain-fill-mask" maskUnits="userSpaceOnUse" x="0" y="0" width="24" height="24">
<path d="{_BRAIN_SILHOUETTE}" fill="white" stroke="black" stroke-width="3.5" stroke-linejoin="round"></path>
</mask>
<filter id="brain-outline" x="-1" y="-1" width="26" height="26" filterUnits="userSpaceOnUse">
<feMorphology in="SourceGraphic" operator="erode" radius=".25"></feMorphology>
</filter>
</defs>
<g mask="url(#brain-fill-mask)">
<rect id="brain-allowance-fill" x="0" y="19.95" width="12" height="0" fill="var(--accent)"></rect>
<rect id="brain-context-fill" x="12" y="19.95" width="12" height="0" fill="var(--context-ink)"></rect>
</g>
<path d="{_BRAIN_SILHOUETTE}{_BRAIN_LOBES}" fill="var(--muted)" filter="url(#brain-outline)"></path>
</svg>"""

# Model row marks and geometry mirror the shell’s provider registry and picker.
BRAIN_MARKUP = f"""<div class="brain" id="brain">
<button class="brain-trigger" id="brain-trigger" type="button" aria-label="Chat options" title="Chat options" aria-haspopup="dialog" aria-controls="brain-panel" aria-expanded="false">{_BRAIN_ICON}</button>
<div class="brain-panel" id="brain-panel" role="dialog" aria-label="Chat options" tabindex="-1" hidden>
  <div class="csp">
    <div class="csp-heading">
      <div class="csp-label">Model</div>
      <div class="csp-key" id="brain-key" aria-label="Brain fill shows provider allowance and context tokens consumed"></div>
    </div>
    <p class="csp-status" id="brain-model-state" role="status"></p>
    <div class="csp-rows" id="brain-models"></div>
  </div>
  <div class="brain-action-section">
    <button class="brain-action" type="button" id="brain-chat-usage">
      <span class="brain-action-icon" aria-hidden="true"><svg width="18" height="18" viewBox="0 0 24 24"><path d="{_BRAIN_SILHOUETTE}{_BRAIN_LOBES}" fill="currentColor"/></svg></span>
      <span class="csp-main"><span class="csp-title">Chat usage</span><span class="csp-sub" id="brain-chat-usage-row">No usage yet</span></span>
    </button>
  </div>
</div></div>
<template id="brain-icon-codex"><svg width="18" height="18" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><path d="M22.2819 9.8211a5.9847 5.9847 0 0 0-.5157-4.9108 6.0462 6.0462 0 0 0-6.5098-2.9A6.0651 6.0651 0 0 0 4.9807 4.1818a5.9847 5.9847 0 0 0-3.9977 2.9 6.0462 6.0462 0 0 0 .7427 7.0966 5.98 5.98 0 0 0 .511 4.9107 6.051 6.051 0 0 0 6.5146 2.9001A5.9847 5.9847 0 0 0 13.2599 24a6.0557 6.0557 0 0 0 5.7718-4.2058 5.9894 5.9894 0 0 0 3.9977-2.9001 6.0557 6.0557 0 0 0-.7475-7.0729zm-9.022 12.6081a4.4755 4.4755 0 0 1-2.8764-1.0408l.1419-.0804 4.7783-2.7582a.7948.7948 0 0 0 .3927-.6813v-6.7369l2.02 1.1686a.071.071 0 0 1 .038.052v5.5826a4.504 4.504 0 0 1-4.4945 4.4944zm-9.6607-4.1254a4.4708 4.4708 0 0 1-.5346-3.0137l.142.0852 4.783 2.7582a.7712.7712 0 0 0 .7806 0l5.8428-3.3685v2.3324a.0804.0804 0 0 1-.0332.0615L9.74 19.9502a4.4992 4.4992 0 0 1-6.1408-1.6464zM2.3408 7.8956a4.485 4.485 0 0 1 2.3655-1.9728V11.6a.7664.7664 0 0 0 .3879.6765l5.8144 3.3543-2.0201 1.1685a.0757.0757 0 0 1-.071 0l-4.8303-2.7865A4.504 4.504 0 0 1 2.3408 7.872zm16.5963 3.8558L13.1038 8.364 15.1192 7.2a.0757.0757 0 0 1 .071 0l4.8303 2.7913a4.4944 4.4944 0 0 1-.6765 8.1042v-5.6772a.79.79 0 0 0-.407-.667zm2.0107-3.0231l-.142-.0852-4.7735-2.7818a.7759.7759 0 0 0-.7854 0L9.409 9.2297V6.8974a.0662.0662 0 0 1 .0284-.0615l4.8303-2.7866a4.4992 4.4992 0 0 1 6.6802 4.66zM8.3065 12.863l-2.02-1.1638a.0804.0804 0 0 1-.038-.0567V6.0742a4.4992 4.4992 0 0 1 7.3757-3.4537l-.142.0805L8.704 5.459a.7948.7948 0 0 0-.3927.6813zm1.0976-2.3654l2.602-1.4998 2.6069 1.4998v2.9994l-2.5974 1.4997-2.6067-1.4997Z"></path></svg></template>
<template id="brain-icon-claude"><svg width="18" height="18" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><path d="m4.7144 15.9555 4.7174-2.6471.079-.2307-.079-.1275h-.2307l-.7893-.0486-2.6956-.0729-2.3375-.0971-2.2646-.1214-.5707-.1215-.5343-.7042.0546-.3522.4797-.3218.686.0608 1.5179.1032 2.2767.1578 1.6514.0972 2.4468.255h.3886l.0546-.1579-.1336-.0971-.1032-.0972L6.973 9.8356l-2.55-1.6879-1.3356-.9714-.7225-.4918-.3643-.4614-.1578-1.0078.6557-.7225.8803.0607.2246.0607.8925.686 1.9064 1.4754 2.4893 1.8336.3643.3035.1457-.1032.0182-.0728-.164-.2733-1.3539-2.4467-1.445-2.4893-.6435-1.032-.17-.6194c-.0607-.255-.1032-.4674-.1032-.7285L6.287.1335 6.6997 0l.9957.1336.419.3642.6192 1.4147 1.0018 2.2282 1.5543 3.0296.4553.8985.2429.8318.091.255h.1579v-.1457l.1275-1.706.2368-2.0947.2307-2.6957.0789-.7589.3764-.9107.7468-.4918.5828.2793.4797.686-.0668.4433-.2853 1.8517-.5586 2.9021-.3643 1.9429h.2125l.2429-.2429.9835-1.3053 1.6514-2.0643.7286-.8196.85-.9046.5464-.4311h1.0321l.759 1.1293-.34 1.1657-1.0625 1.3478-.8804 1.1414-1.2628 1.7-.7893 1.36.0729.1093.1882-.0183 2.8535-.607 1.5421-.2794 1.8396-.3157.8318.3886.091.3946-.3278.8075-1.967.4857-2.3072.4614-3.4364.8136-.0425.0304.0486.0607 1.5482.1457.6618.0364h1.621l3.0175.2247.7892.522.4736.6376-.079.4857-1.2142.6193-1.6393-.3886-3.825-.9107-1.3113-.3279h-.1822v.1093l1.0929 1.0686 2.0035 1.8092 2.5075 2.3314.1275.5768-.3218.4554-.34-.0486-2.2039-1.6575-.85-.7468-1.9246-1.621h-.1275v.17l.4432.6496 2.3436 3.5214.1214 1.0807-.17.3521-.6071.2125-.6679-.1214-1.3721-1.9246L14.38 17.959l-1.1414-1.9428-.1397.079-.674 7.2552-.3156.3703-.7286.2793-.6071-.4614-.3218-.7468.3218-1.4753.3886-1.9246.3157-1.53.2853-1.9004.17-.6314-.0121-.0425-.1397.0182-1.4328 1.9672-2.1796 2.9446-1.7243 1.8456-.4128.164-.7164-.3704.0667-.6618.4008-.5889 2.386-3.0357 1.4389-1.882.929-1.0868-.0062-.1579h-.0546l-6.3385 4.1164-1.1293.1457-.4857-.4554.0608-.7467.2307-.2429 1.9064-1.3114Z"></path></svg></template>"""

BRAIN_USAGE_DIALOG = """<dialog id="brain-usage-dialog" aria-labelledby="brain-usage-title">
<header class="brain-inspector-header">
  <div><h2 id="brain-usage-title">Usage</h2><p>Provider-reported usage for this Recovery chat.</p></div>
  <button class="brain-inspector-close" id="brain-usage-close" type="button" aria-label="Close usage">×</button>
</header>
<div class="brain-inspector-body">
  <div class="brain-inspector-totals" id="brain-usage-totals" hidden>
    <div><span>Cumulative input</span><strong id="brain-usage-input"></strong></div>
    <div><span>Output</span><strong id="brain-usage-output"></strong></div>
  </div>
  <p id="brain-usage-status" role="status"></p>
  <div class="brain-inspector-allowance" id="brain-usage-allowance"></div>
</div>
</dialog>"""

BRAIN_SCRIPT = r"""
const brainProviders = new Map();
const brainProviderOrder = ['codex', 'claude'];
const brainRecent = [];
const brain = $('#brain');
const brainTrigger = $('#brain-trigger');
const brainPanel = $('#brain-panel');
const brainUsageDialog = $('#brain-usage-dialog');
const selectedProvider = () => $('input[name=provider]:checked').value;
const providerName = provider => provider === 'claude' ? 'Claude Code' : 'OpenAI Codex';
const brainPath = provider => `/api/brain/${provider}`;
let brainWrite = null;
let brainKeepsInput = false;
let brainUsageRequest = null;
let brainUsage = null;

function brainFor(provider = selectedProvider()) {
  if (!brainProviders.has(provider)) brainProviders.set(provider, {});
  return brainProviders.get(provider);
}

function brainSettingsBusy() { return brainWrite !== null; }

function brainCompact(value) {
  if (!Number.isFinite(value)) return '';
  if (value < 500) return '0';
  if (value < 1000) return String(Math.round(value));
  for (const [size, symbol] of [[1e9, 'G'], [1e6, 'M'], [1e3, 'k']]) {
    if (value < size) continue;
    const scaled = value / size;
    const rounded = Number(scaled.toFixed(scaled < 10 ? 1 : 0));
    return rounded < 1000 || size === 1e9 ? `${rounded}${symbol}` : `1${size === 1e3 ? 'M' : 'G'}`;
  }
  return '';
}

function setBrainFill(id, percent) {
  const height = 15.9 * Math.min(100, Math.max(0, percent ?? 0)) / 100;
  const rect = $(id);
  rect.setAttribute('y', String(19.95 - height));
  rect.setAttribute('height', String(height));
}

function brainWindows(state) {
  const windows = state.data?.connected ? state.data.usage?.windows : null;
  return Array.isArray(windows)
    ? windows.filter(window => Number.isFinite(window?.used_percent) && window.used_percent >= 0)
    : [];
}

function brainUsageLabel(window) {
  const label = String(window.label || '');
  const kind = /extra/i.test(label) ? 'extra usage'
    : /weekly|7.day/i.test(label) ? '7-day usage'
    : /5.hour/i.test(label) ? '5-hour usage' : 'usage';
  return `${Math.round(window.used_percent)}% ${kind}`;
}

function brainReset(window) {
  const stamp = Date.parse(window.resets_at);
  return Number.isFinite(stamp)
    ? `Resets ${new Date(stamp).toLocaleString([], { dateStyle: 'medium', timeStyle: 'short' })}`
    : '';
}

function brainKey(text, kind, description = '') {
  const item = make('span', 'csp-key-item');
  const line = make('span', `csp-key-line ${kind}`);
  const copy = make('span');
  line.setAttribute('aria-hidden', 'true');
  copy.textContent = text;
  if (description) item.title = description;
  item.append(line, copy);
  return item;
}

function renderBrainGauges() {
  const provider = selectedProvider();
  const state = brainFor(provider);
  const windows = brainWindows(state);
  const context = state.context;
  const percent = context?.maximum ? 100 * context.used / context.maximum : null;
  setBrainFill('#brain-allowance-fill', windows[0]?.used_percent);
  setBrainFill('#brain-context-fill', percent);
  const contextLabel = context?.maximum
    ? `${brainCompact(context.used)}/${brainCompact(context.maximum)} context`
    : context ? `${brainCompact(context.used)} context · limit unknown` : 'Context';
  const contextDetail = context?.maximum
    ? `${context.used.toLocaleString()} of ${context.maximum.toLocaleString()} tokens used (${Math.round(percent)}%)`
    : context ? `${context.used.toLocaleString()} context tokens used · limit unknown` : '';
  const allowanceKey = windows.length ? windows.map((window, index) => brainKey(
    brainUsageLabel(window),
    /extra/i.test(window.label) ? 'extra' : index ? 'reference' : '',
    brainReset(window),
  )) : [brainKey('Usage', '', 'Provider allowance unavailable')];
  $('#brain-key').replaceChildren(...allowanceKey, brainKey(contextLabel, 'context', contextDetail));
  brainTrigger.setAttribute('aria-label', [
    'Chat options.',
    `${providerName(provider)} ${windows[0] ? brainUsageLabel(windows[0]) : 'usage: unknown'}.`,
    `Context: ${contextDetail || 'unknown'}`,
  ].join(' '));
}

function observedBrainContext(value) {
  if (!Number.isSafeInteger(value?.used) || value.used < 0) return null;
  return {
    used: value.used,
    maximum: Number.isSafeInteger(value.maximum) && value.maximum > 0 ? value.maximum : null,
    model: typeof value.model === 'string' ? value.model : null,
  };
}

function updateBrainContext(provider, value) {
  const observed = observedBrainContext(value);
  if (!observed || finishing) return;
  brainFor(provider).context = observed;
  if (provider === selectedProvider()) renderBrainGauges();
}

function brainButton(className, key) {
  const control = make('button', className);
  control.type = 'button';
  control.dataset.brainControl = key;
  return control;
}

function renderBrainModelState() {
  const error = brainFor().saveError || [...brainProviders.values()].some(state => state.saveError);
  const loading = [...brainProviders.values()].some(state => state.read);
  const hasModels = [...brainProviders.values()].some(state => state.data?.connected);
  const failed = [...brainProviders.values()].some(state => state.loadError);
  const status = $('#brain-model-state');
  status.toggleAttribute('data-error', Boolean(error || failed));
  status.textContent = error ? 'Could not save. Try again.'
    : failed ? 'Could not load models. Reopen to retry.'
    : !hasModels && loading ? 'Loading models…'
    : !hasModels ? 'Connect a provider to choose a model.'
    : brainFor().data?.connected === false ? 'Choose a connected provider.' : '';
  for (const control of brainPanel.querySelectorAll('[data-brain-control]')) {
    control.disabled = Boolean(busy || finishing || brainSettingsBusy());
  }
  $('#brain-chat-usage').disabled = finishing;
}

function effortRow(provider, model, state) {
  const data = state.data;
  const levels = model.efforts || (model.id === null ? data.efforts : null) || [];
  if (!levels.length) return null;
  const value = data.selected_effort || model.default_effort || (model.id === null ? data.default_effort : null);
  const active = levels.findIndex(level => level.id === value);
  const row = make('div', 'csp-effort');
  row.setAttribute('role', 'group');
  row.setAttribute('aria-label', 'Reasoning effort');
  const track = make('div', 'csp-effort-track');
  for (const [index, effort] of levels.entries()) {
    const stop = brainButton(`csp-effort-stop${index <= active ? ' filled' : ''}`, `effort:${effort.id}`);
    const label = effort.label || effort.id;
    stop.setAttribute('aria-label', label);
    stop.setAttribute('aria-pressed', String(index === active));
    stop.title = label;
    stop.addEventListener('click', () => saveBrainChoice(provider, { effort: effort.id }));
    track.append(stop);
  }
  const label = make('span', 'csp-effort-label');
  label.textContent = active < 0 ? 'Default' : levels[active].label;
  row.append(track, label);
  return row;
}

function modelRow(provider, model, chosen) {
  const item = make('div');
  const row = make('div', `csp-row${chosen ? ' selected' : ''}`);
  const slot = make('span', 'csp-row-slot');
  const icon = make('span', 'csp-icon');
  icon.append($(`#brain-icon-${provider}`).content.cloneNode(true));
  slot.append(icon);
  const choice = brainButton('csp-row-choice', `model:${provider}:${model.id ?? ''}`);
  choice.setAttribute('aria-pressed', String(chosen));
  const main = make('span', 'csp-main');
  const title = make('span', 'csp-title');
  title.textContent = model.label;
  const subtitle = make('span', 'csp-sub');
  subtitle.textContent = providerName(provider);
  main.append(title, subtitle);
  const dot = make('span', 'csp-dot');
  dot.setAttribute('aria-hidden', 'true');
  choice.append(main, dot);
  choice.addEventListener('click', () => saveBrainChoice(provider, { model: model.id }));
  row.append(slot, choice);
  item.append(row);
  if (chosen) {
    const effort = effortRow(provider, model, brainFor(provider));
    if (effort) item.append(effort);
  }
  return item;
}

function renderBrain() {
  const active = selectedProvider();
  const focused = document.activeElement?.dataset?.brainControl;
  const rows = brainProviderOrder.flatMap(provider => {
    const data = brainFor(provider).data;
    if (!data?.connected) return [];
    const models = data.models;
    const fallback = models.find(model => model.is_default);
    const selected = data.selected_model ?? fallback?.id ?? null;
    const list = fallback ? [...models] : [{ id: null, label: 'Default' }, ...models];
    if (selected !== null && !list.some(row => row.id === selected)) {
      list.unshift({ id: selected, label: selected });
    }
    return list.map(model => ({
      provider, model, chosen: provider === active && model.id === selected,
    }));
  });
  const rank = row => {
    if (row.chosen) return -1;
    const recent = brainRecent.indexOf(`${row.provider}:${row.model.id ?? ''}`);
    return recent < 0 ? Infinity : recent;
  };
  rows.sort((a, b) => rank(a) - rank(b));
  const modelList = $('#brain-models');
  modelList.replaceChildren(...rows.map(row => modelRow(row.provider, row.model, row.chosen)));
  renderBrainGauges();
  renderBrainUsage();
  renderBrainModelState();
  if (focused && !brainPanel.hidden && !brainKeepsInput) {
    const equivalent = [...brainPanel.querySelectorAll('[data-brain-control]')]
      .find(control => control.dataset.brainControl === focused && !control.disabled);
    equivalent?.focus({ preventScroll: true });
  }
}

async function readProviderBrain(provider) {
  const state = brainFor(provider);
  const contextAtStart = state.context;
  const read = state.read = {};
  state.loadError = false;
  try {
    const data = await api(brainPath(provider));
    if (state.read !== read || brainProviders.get(provider) !== state) return;
    if (typeof data?.connected !== 'boolean' || !Array.isArray(data.models)) throw new Error();
    state.data = data;
    if (!data.connected || state.context === contextAtStart) {
      state.context = data.connected ? observedBrainContext(data.context) : null;
    }
  } catch {
    if (state.read !== read || brainProviders.get(provider) !== state) return;
    state.data = null;
    state.loadError = true;
  } finally {
    if (state.read === read && brainProviders.get(provider) === state) state.read = null;
  }
}

async function refreshOpenBrain(all = false) {
  if (brainPanel.hidden || finishing || brainSettingsBusy()) return;
  const provider = selectedProvider();
  const others = all ? brainProviderOrder.filter(value => value !== provider) : [];
  const refresh = [provider, ...others].map(readProviderBrain);
  if (brainUsageRequest === null) refresh.push(loadBrainUsage());
  renderBrainModelState();
  await Promise.all(refresh);
  if (!finishing && !brainSettingsBusy()) renderBrain();
}

async function saveBrainChoice(provider, patch) {
  if (busy || finishing || brainSettingsBusy()) return;
  const state = brainFor(provider);
  if (!state.data?.connected) return;
  const focusKey = document.activeElement?.dataset?.brainControl;
  brainWrite = provider;
  for (const item of brainProviders.values()) item.saveError = false;
  state.read = null; // Do not let an older observation overwrite the saved selection.
  setBusy(busy);
  try {
    const saved = await api(brainPath(provider), { method: 'PUT', body: JSON.stringify(patch) });
    if (saved.selected_model !== null && typeof saved.selected_model !== 'string') throw new Error();
    if (saved.selected_model !== state.data.selected_model) state.context = null;
    state.data = { ...state.data, ...saved };
    if ('model' in patch) {
      const key = `${provider}:${patch.model ?? ''}`;
      const index = brainRecent.indexOf(key);
      if (index >= 0) brainRecent.splice(index, 1);
      brainRecent.unshift(key);
      const radio = $(`input[name=provider][value=${provider}]`);
      if (provider !== selectedProvider()) {
        radio.checked = true;
        providerReady = true; // This saved choice came from a connected provider.
        radio.dispatchEvent(new Event('change'));
      }
    }
  } catch {
    state.saveError = true;
  } finally {
    brainWrite = null;
    setBusy(busy);
    if (!finishing) renderBrain();
    if (focusKey && !brainPanel.hidden && !brainKeepsInput) {
      [...brainPanel.querySelectorAll('[data-brain-control]')]
        .find(control => control.dataset.brainControl === focusKey)?.focus({ preventScroll: true });
    }
  }
}

function renderBrainUsage() {
  const data = brainUsage;
  const reported = (data?.reported_turns || 0) > 0;
  const partial = reported && data.reported_turns < data.total_turns;
  $('#brain-chat-usage-row').textContent = reported
    ? `${brainCompact(data.input_tokens + data.output_tokens)} tokens${partial ? ' · partial' : ''}`
    : brainUsageRequest ? 'Checking this chat’s usage…'
    : data?.failed ? 'Usage unavailable'
    : data?.total_turns ? 'Usage not reported' : 'No usage yet';
  $('#brain-usage-totals').hidden = !reported;
  $('#brain-usage-input').textContent = reported ? data.input_tokens.toLocaleString() : '';
  $('#brain-usage-output').textContent = reported ? data.output_tokens.toLocaleString() : '';
  $('#brain-usage-status').textContent = reported ? (partial
    ? `${data.reported_turns} of ${data.total_turns} turns reported usage.`
    : 'Cumulative input includes cached context. Output includes reported reasoning.')
    : brainUsageRequest ? 'Checking this chat’s usage…'
    : data?.failed ? 'Could not load this chat’s usage.' : 'Usage appears after a provider reports tokens.';
  $('#brain-usage-allowance').replaceChildren(...brainWindows(brainFor()).map(window => {
    const line = make('p');
    line.textContent = [brainUsageLabel(window), brainReset(window)].filter(Boolean).join(' · ');
    return line;
  }));
}

async function loadBrainUsage() {
  const token = brainUsageRequest = {};
  renderBrainUsage();
  try {
    const result = await api('/api/brain-usage');
    if (brainUsageRequest === token) brainUsage = result;
  } catch {
    if (brainUsageRequest === token) brainUsage = { failed: true };
  } finally {
    if (brainUsageRequest === token) {
      brainUsageRequest = null;
      renderBrainUsage();
    }
  }
}

$('#brain-chat-usage').addEventListener('click', () => {
  closeBrain();
  renderBrainUsage();
  brainUsageDialog.showModal();
  if (!brainUsageRequest) loadBrainUsage();
});
$('#brain-usage-close').addEventListener('click', () => brainUsageDialog.close());
brainUsageDialog.addEventListener('click', event => {
  if (event.target === brainUsageDialog) brainUsageDialog.close();
});
brainUsageDialog.addEventListener('close', () => brainTrigger.focus({ preventScroll: true }));

function fitBrain() {
  if (brainPanel.hidden) return;
  const rect = brainTrigger.getBoundingClientRect();
  const viewport = window.visualViewport;
  const offset = viewport && rect.bottom > viewport.height ? viewport.offsetTop : 0;
  brainPanel.style.maxHeight = `${Math.min(420, Math.max(0, Math.floor(rect.top - offset - 16)))}px`;
}

function closeBrain(restoreFocus = false) {
  if (brainPanel.hidden) return;
  brainPanel.hidden = true;
  brainTrigger.setAttribute('aria-expanded', 'false');
  if (restoreFocus && !brainKeepsInput) brainTrigger.focus({ preventScroll: true });
  brainKeepsInput = false;
}

brainTrigger.addEventListener('pointerdown', event => event.preventDefault());
brainTrigger.addEventListener('click', () => {
  if (!brainPanel.hidden) {
    closeBrain(true);
    return;
  }
  if (finishing) return;
  brainKeepsInput = document.activeElement === $('#message');
  brainPanel.hidden = false;
  brainTrigger.setAttribute('aria-expanded', 'true');
  fitBrain();
  if (!brainKeepsInput) brainPanel.focus({ preventScroll: true });
  renderBrain();
  refreshOpenBrain(true);
});
brainPanel.addEventListener('pointerdown', event => {
  if (brainKeepsInput && event.target.closest('button')) event.preventDefault();
});
document.addEventListener('keydown', event => {
  if (event.key !== 'Escape' || event.defaultPrevented || brainPanel.hidden) return;
  event.preventDefault();
  closeBrain(true);
});
document.addEventListener('pointerdown', event => {
  if (!brain.contains(event.target)) closeBrain();
});
document.addEventListener('focusin', event => {
  if (!brain.contains(event.target) && !(brainKeepsInput && event.target === $('#message'))) closeBrain();
});
window.addEventListener('resize', fitBrain);
window.visualViewport?.addEventListener('resize', fitBrain);
window.visualViewport?.addEventListener('scroll', fitBrain);

function rememberBrainProvider() {
  try { sessionStorage.setItem('recovery-provider', selectedProvider()); } catch {}
}

function restoreBrainProvider() {
  try {
    const provider = sessionStorage.getItem('recovery-provider');
    if (brainProviderOrder.includes(provider)) {
      $(`input[name=provider][value=${provider}]`).checked = true;
    }
  } catch {}
}
"""
