import test from "node:test";
import assert from "node:assert/strict";
import { createLauncher } from "../ui/launch.js";

const path = "/#/inspect?group=a%2Fb";
const reply = { serviceId: "service", relativePath: path };

test("waits for activation, coalesces opening, and does not reopen on repeated state events", async () => {
  const calls = [];
  let requests = 0;
  let release;
  const launcher = createLauncher(
    async () => { requests++; return new Promise((resolve) => { release = resolve; }); },
    async (...args) => { calls.push(args); },
    () => {},
  );
  await launcher.launch();
  launcher.setBackend("starting");
  assert.equal(requests, 0);
  const first = launcher.setBackend("active");
  assert.equal(launcher.launch(), first);
  assert.equal(launcher.setBackend("active"), first);
  await Promise.resolve();
  assert.equal(requests, 1);
  release(reply);
  await first;
  await launcher.setBackend("active");
  assert.deepEqual(calls, [["service", path]]);
});

test("request and native bridge failures can be retried explicitly but not by redundant state events", async () => {
  const states = [];
  let attempt = 0;
  let opens = 0;
  const launcher = createLauncher(
    () => { if (!attempt++) throw new Error("offline"); return reply; },
    async () => { if (!opens++) throw new Error("failed"); },
    (state) => states.push(state),
  );
  await launcher.setBackend("active");
  await launcher.setBackend("active");
  assert.equal(attempt, 1);
  await launcher.launch();
  await launcher.launch();
  assert.deepEqual(states, ["opening", "failed", "opening", "failed", "opening", "ready"]);
});

test("a stopped backend cannot attach its late reply; new activation can open normally", async () => {
  const calls = [];
  let release;
  let count = 0;
  const launcher = createLauncher(
    () => count++ ? reply : new Promise((resolve) => { release = resolve; }),
    async (...args) => { calls.push(args); },
    () => {},
  );
  const first = launcher.setBackend("active");
  await Promise.resolve();
  launcher.setBackend("stopped");
  release(reply);
  await first;
  assert.deepEqual(calls, []);
  await launcher.setBackend("active");
  assert.deepEqual(calls, [["service", path]]);
});
