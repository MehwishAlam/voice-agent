// Registers only the Vivid components this page uses. Pinned, so an upstream release cannot change it.
const VIVID = "https://cdn.jsdelivr.net/npm/@vonage/vivid@5.34.0";
const COMPONENTS = [
  "accordion-item", "avatar", "badge", "button", "empty-state", "icon", "note", "progress",
  "tab", "tab-panel", "tabs", "text-field",
];
for (const name of COMPONENTS) import(`${VIVID}/${name}/index.js`).catch(console.error);
