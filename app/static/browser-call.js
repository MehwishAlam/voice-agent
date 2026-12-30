// Lets people who cannot dial a U.S. number talk to the same agent from the browser.
const SDK = "https://esm.sh/@vapi-ai/web@3.1.1";
const $ = (id) => document.getElementById(id);

export function setUpBrowserCalls(config, notify) {
  if (!config.vapi_public_key || !config.vapi_assistant_id) return;
  $("line").hidden = false;
  $("talk").hidden = false;

  let vapi = null;
  let timer = null;
  let muted = false;

  function show(status) {
    $("line").hidden = Boolean(status);
    $("call-controls").hidden = !status;
    $("call-status").textContent = status ?? "";
  }

  function ended() {
    clearInterval(timer);
    timer = null;
    show(null);
  }

  function failed(error) {
    console.error(error);
    ended();
    notify("The call couldn’t connect. Check that your browser can use the microphone, then try again.");
  }

  function started() {
    const start = Date.now();
    const tick = () => {
      const seconds = Math.floor((Date.now() - start) / 1000);
      $("call-status").textContent = `Talking to Clara ${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, "0")}`;
    };
    tick();
    timer = setInterval(tick, 1000);
  }

  async function connect() {
    const module = await import(SDK);
    const Vapi = module.default.default ?? module.default;
    const client = new Vapi(config.vapi_public_key);
    client.on("call-start", started);
    client.on("call-end", ended);
    client.on("error", failed);
    return client;
  }

  $("talk").addEventListener("click", async () => {
    notify(null);
    muted = false;
    $("mute").setAttribute("aria-pressed", "false");
    show("Connecting");
    try {
      vapi ??= await connect();
      await vapi.start(config.vapi_assistant_id);
    } catch (error) {
      failed(error);
    }
  });
  $("mute").addEventListener("click", () => {
    if (!timer) return;
    muted = !muted;
    vapi.setMuted(muted);
    $("mute").setAttribute("aria-pressed", String(muted));
  });
  $("hang-up").addEventListener("click", () => { vapi?.stop(); ended(); });
}
