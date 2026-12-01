import test, { after, beforeEach } from "node:test";
import assert from "node:assert/strict";
import { React, alerts, assertAccessible, button, click, close, fail, load, mockFetch, mount, ok, settle, submit, type } from "./helpers/ui.mjs";

after(close);
const { AuthScreen } = await load("/src/pages/AuthScreen.jsx");
const { GarminConnectionCard } = await load("/src/components/GarminConnectionCard.jsx");
const { ActiveSessionsCard } = await load("/src/components/AccountSettings.jsx");
const { AssistantPanel } = await load("/src/components/AssistantPanel.jsx");
const NETWORK = "Nem értük el a szervert. Ellenőrizd a netkapcsolatot, és próbáld újra.";
const offline = () => { throw new TypeError("Failed to fetch"); };
const noRawText = host => assert.doesNotMatch(host.textContent, /Failed to fetch|NetworkError|Load failed/);
beforeEach(() => window.history.replaceState(null, "", "/"));

test("sign-in without network: Hungarian text, the form stays usable", async () => {
  mockFetch({ "/api/auth": offline });
  const page = await mount(React.createElement(AuthScreen, { onAuthenticated: () => assert.fail("nem léphet be") }));
  const [email, password] = page.host.querySelectorAll("input");
  await type(email, "teszt@example.test"); await type(password, "jelszo-123456");
  await submit(page.host.querySelector("form"));
  assert.deepEqual(alerts(page.host), [NETWORK]);
  noRawText(page.host);
  assert.equal(button(page.host, "Bejelentkezés").disabled, false);
  await assertAccessible(page.host);
  await page.unmount();
});
test("sign-in: the server's own message is unchanged", async () => {
  mockFetch({ "/api/auth": () => fail(401, { error: "Hibás e-mail-cím vagy jelszó." }) });
  const page = await mount(React.createElement(AuthScreen, { onAuthenticated: () => {} }));
  const [email, password] = page.host.querySelectorAll("input");
  await type(email, "teszt@example.test"); await type(password, "rossz-jelszo");
  await submit(page.host.querySelector("form"));
  assert.deepEqual(alerts(page.host), ["Hibás e-mail-cím vagy jelszó."]);
  await page.unmount();
});
test("e-mail confirmation without network keeps the follow-up sentence", async () => {
  window.history.replaceState(null, "", "/?auth=verify&token=teszt-token");
  mockFetch({ "/api/auth": offline });
  const page = await mount(React.createElement(AuthScreen, { onAuthenticated: () => assert.fail("nem léphet be") }));
  await settle();
  assert.deepEqual(alerts(page.host), [`${NETWORK} Jelentkezz be, és kérj újat.`]);
  noRawText(page.host);
  await page.unmount();
});
test("Garmin card: status and connect without network show the Hungarian text", async () => {
  let down = true;
  mockFetch({ "/api/garmin": options => down || options.method ? offline() : ok({ status: "disconnected" }) });
  const page = await mount(React.createElement(GarminConnectionCard, { onStatus: () => {} }));
  assert.deepEqual(alerts(page.host), [NETWORK]);
  noRawText(page.host);
  await page.unmount();
  down = false;
  const again = await mount(React.createElement(GarminConnectionCard, { onStatus: () => {} }));
  assert.deepEqual(alerts(again.host), []);
  const form = again.host.querySelector("form");
  const inputs = form.querySelectorAll("input");
  await type(inputs[0], "teszt@example.test"); await type(inputs[1], "jelszo-123456");
  await submit(form);
  assert.deepEqual(alerts(again.host), [NETWORK]);
  noRawText(again.host);
  await assertAccessible(again.host);
  await again.unmount();
});
test("signed-in devices without network: Hungarian text instead of the browser's", async () => {
  mockFetch({ "/api/sessions": offline });
  const page = await mount(React.createElement(ActiveSessionsCard));
  assert.deepEqual(alerts(page.host), [NETWORK]);
  noRawText(page.host);
  await page.unmount();
});
test("Edzőtárs without network: Hungarian text when it opens", async () => {
  mockFetch({ "/api/assistant": offline });
  const page = await mount(React.createElement(AssistantPanel));
  await click(page.host.querySelector(".assistant-launcher"));
  assert.deepEqual(alerts(page.host), [NETWORK]);
  noRawText(page.host);
  await page.unmount();
});
