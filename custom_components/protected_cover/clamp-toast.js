// Correlate clamp feedback with this browser's own cover service request.
const { conn } = await window.hassConnection;
const send = conn.sendMessagePromise.bind(conn);
let lastInteraction = -Infinity;
for (const type of ["pointerdown", "keydown"]) {
  document.addEventListener(type, (event) => {
    if (event.isTrusted) lastInteraction = performance.now();
  }, { capture: true, passive: true });
}

conn.sendMessagePromise = async function (message, ...args) {
  if (message.type !== "call_service" || message.domain !== "cover" ||
      document.visibilityState !== "visible" || performance.now() - lastInteraction > 1500) {
    return send(message, ...args);
  }

  const events = [];
  let unsubscribe;
  try {
    unsubscribe = await conn.subscribeMessage(
      (event) => events.push(event),
      { type: "protected_cover/subscribe_clamps" },
    );
  } catch {
    // Feedback must never prevent the original action from reaching the cover.
    return send(message, ...args);
  }

  try {
    const result = await send(message, ...args);
    if (document.visibilityState === "visible") {
      const app = document.querySelector("home-assistant");
      for (const event of events) {
        if (event.context.id !== result.context?.id) continue;
        const data = event.data;
        const name = app?.hass?.states[data.entity_id]?.attributes.friendly_name ?? data.entity_id;
        const rules = data.active_restrictions.join(", ");
        const german = app?.hass?.language?.startsWith("de");
        const text = german
          ? `${name}: ${data.requested_position} % angefordert, auf ${data.applied_position} % begrenzt${rules ? ` (${rules})` : ""}.`
          : `${name}: requested ${data.requested_position}%, limited to ${data.applied_position}%${rules ? ` (${rules})` : ""}.`;
        app?.dispatchEvent(new CustomEvent("hass-notification", {
          detail: { message: text, duration: 6000 },
          bubbles: true,
          composed: true,
        }));
      }
    }
    return result;
  } finally {
    unsubscribe();
  }
};
