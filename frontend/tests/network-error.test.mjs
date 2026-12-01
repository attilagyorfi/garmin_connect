import test from "node:test";
import assert from "node:assert/strict";
import { NETWORK_ERROR_MESSAGE, errorMessage, isNetworkError } from "../src/lib/api.js";

const FALLBACK = "Nem sikerült betölteni az adatokat.";
const abort = () => Object.assign(new Error("The user aborted a request."), { name: "AbortError" });

test("the shared text is plain Hungarian", () => {
  assert.equal(NETWORK_ERROR_MESSAGE, "Nem értük el a szervert. Ellenőrizd a netkapcsolatot, és próbáld újra.");
});
test("a TypeError from fetch is a network error", () => {
  assert.equal(isNetworkError(new TypeError("Failed to fetch")), true);
  assert.equal(isNetworkError(new TypeError("")), true);
  assert.equal(errorMessage(new TypeError("fetch failed"), FALLBACK), NETWORK_ERROR_MESSAGE);
  assert.equal(errorMessage(new TypeError("")), NETWORK_ERROR_MESSAGE);
});
test("the three browser texts become the shared Hungarian text", () => {
  for (const text of ["Failed to fetch", "NetworkError when attempting to fetch resource.", "Load failed"]) {
    assert.equal(isNetworkError(new Error(text)), true, text);
    assert.equal(errorMessage(new Error(text), FALLBACK), NETWORK_ERROR_MESSAGE, text);
    assert.equal(errorMessage(new Error(text)), NETWORK_ERROR_MESSAGE, text);
  }
});
test("the server's own message passes through unchanged", () => {
  const server = "Hibás e-mail-cím vagy jelszó.";
  assert.equal(isNetworkError(new Error(server)), false);
  assert.equal(errorMessage(new Error(server), FALLBACK), server);
  assert.equal(errorMessage(new Error(server)), server);
  assert.equal(errorMessage(new Error("Másik hiba."), FALLBACK), "Másik hiba.");
});
test("a JSON parse error is not turned into a network error", () => {
  const reason = new SyntaxError("Unexpected token < in JSON at position 0");
  assert.equal(isNetworkError(reason), false);
  assert.equal(errorMessage(reason, FALLBACK), reason.message);
});
test("an aborted request is not a network error", () => {
  assert.equal(isNetworkError(abort()), false);
  assert.equal(errorMessage(abort()), "The user aborted a request.");
  assert.equal(isNetworkError(Object.assign(new Error("Failed to fetch"), { name: "AbortError" })), false);
});
test("an empty or missing message gives the fallback", () => {
  assert.equal(errorMessage(new Error(""), FALLBACK), FALLBACK);
  assert.equal(errorMessage({}, FALLBACK), FALLBACK);
  assert.equal(errorMessage(undefined, FALLBACK), FALLBACK);
  assert.equal(errorMessage(null, FALLBACK), FALLBACK);
});
test("without a fallback the old empty result stays", () => {
  assert.equal(errorMessage(new Error("")), "");
  assert.equal(errorMessage({}), undefined);
  assert.equal(isNetworkError(undefined), false);
  assert.equal(isNetworkError(null), false);
});
