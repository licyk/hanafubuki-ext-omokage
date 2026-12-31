/** One opening per activated backend. Concurrent requests coalesce; failure waits for an explicit retry. */
export function createLauncher(request, open, onState) {
  let active = false;
  let generation = 0;
  let pending = null;

  function launch() {
    if (!active) return Promise.resolve();
    if (pending) return pending;
    const current = generation;
    onState("opening");
    pending = Promise.resolve().then(async () => {
      try {
        const { serviceId, relativePath } = await request();
        if (generation !== current || !active) return;
        await open(serviceId, relativePath);
        if (generation === current && active) onState("ready");
      } catch {
        // The returned path carries a session credential. Never expose it or the bridge error.
        if (generation === current && active) onState("failed");
      } finally {
        if (generation === current) pending = null;
      }
    });
    return pending;
  }

  function setBackend(state) {
    const next = state === "active";
    if (next === active) return pending;
    generation++;
    active = next;
    pending = null;
    if (active) return launch();
    onState("unavailable");
  }

  return { launch, setBackend };
}
