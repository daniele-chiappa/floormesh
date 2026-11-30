// An intranet page embedding FloorMesh (docs/embedding.md).
//
// The intranet signs the person in with its own identity service: here FloorMesh's
// development token service, which also serves this page (`POST /auth/login`, then
// `/auth/refresh`). FloorMesh trusts that service's tokens (ADR-0034) and this page's
// origin (ADR-0035), and its components ask the page for the token when they need it.

const params = new URLSearchParams(location.search);
const FLOORMESH = params.get("floormesh") ?? `${location.protocol}//${location.hostname}:5173`;
const MAP_VIEW = params.get("map") ?? "logistics-agv";
const ENTITY = params.get("entity") ?? "agv-03";
const ALARMS_VIEW = params.get("alarms") ?? "control-room";
// A card (ADR-0038) of a view, when the address names one: `?card=card-1&card-view=production`.
const CARD = params.get("card");
const CARD_VIEW = params.get("card-view") ?? "production";
const FLEET = ["agv-01", "agv-02", "agv-03", "agv-04", "agv-05"];

const $ = (selector) => document.querySelector(selector);

// --- the intranet's own sign-in -------------------------------------------------------

let session = null;

async function call(path, body) {
  const response = await fetch(path, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify(body),
  });
  const answer = response.status === 204 ? null : await response.json();
  if (!response.ok) throw new Error(answer?.detail ?? `HTTP ${response.status}`);
  return answer;
}

function keep(pair) {
  session = {
    access: pair.access_token,
    refresh: pair.refresh_token,
    expiresAt: Date.now() + pair.expires_in * 1000,
    name: pair.profile?.name ?? session?.name,
  };
}

/** What FloorMesh's components call for a token: a fresh one, refreshed if need be. */
async function accessToken() {
  if (!session) throw new Error("nobody is signed in to the intranet");
  if (session.expiresAt - Date.now() < 60_000) {
    keep(await call("/auth/refresh", { refresh_token: session.refresh }));
  }
  return session.access;
}

$("#sign-in").addEventListener("submit", async (event) => {
  event.preventDefault();
  const form = new FormData(event.target);
  try {
    keep(await call("/auth/login", Object.fromEntries(form)));
  } catch (error) {
    $("#sign-in-error").textContent = error.message;
    return;
  }
  $("#sign-in").hidden = true;
  $("#portal").hidden = false;
  $("#sign-out").hidden = false;
  $("#who").textContent = session.name;
  await openFloorMesh();
});

$("#sign-out").addEventListener("click", async () => {
  await call("/auth/logout", { refresh_token: session.refresh }).catch(() => {});
  location.reload();
});

// --- FloorMesh ------------------------------------------------------------------------

async function openFloorMesh() {
  const { FloorMesh } = await import(`${FLOORMESH}/embed/v1/floormesh.js`);
  FloorMesh.configure({ server: FLOORMESH, token: accessToken });

  const map = $("#map");
  map.setAttribute("view", MAP_VIEW);
  $("#search").setAttribute("view", MAP_VIEW); // what it picks shows on the map (map="map")
  map.addEventListener("floormesh-ready", () => ($("#map-status").textContent = "Live."));
  map.addEventListener("floormesh-error", ({ detail }) => {
    $("#map-status").textContent = `FloorMesh: ${detail.message}`;
  });
  map.addEventListener("floormesh-pick", ({ detail }) => {
    $("#picked").textContent = detail.entity
      ? `Picked on the map: ${detail.entity}.`
      : "Click a vehicle on the map.";
    if (detail.entity) showCard(detail.entity);
  });
  map.addEventListener("floormesh-selection", ({ detail }) => {
    for (const row of document.querySelectorAll("#fleet tbody tr")) {
      row.classList.toggle("selected", row.dataset.entity === detail.entity);
    }
  });
  $("#fit").addEventListener("click", () => map.fit());

  const rows = FLEET.map((id) => {
    const row = document.createElement("tr");
    row.dataset.entity = id;
    row.innerHTML = `<td>${id}</td><td>
      <button type="button" data-do="show">Show</button>
      <button type="button" data-do="follow">Follow</button></td>`;
    row.querySelector("[data-do=show]").addEventListener("click", () => {
      map.select(id, false);
      map.highlight({ entity: id }, { color: "#e5534b", durationMs: 4000 });
      showCard(id);
    });
    row.querySelector("[data-do=follow]").addEventListener("click", () => map.follow(id));
    return row;
  });
  $("#fleet tbody").replaceChildren(...rows);

  $("#entity").setAttribute("view", MAP_VIEW);
  showCard(ENTITY);

  if (CARD) {
    const card = $("#card");
    card.setAttribute("view", CARD_VIEW);
    card.setAttribute("card", CARD);
    card.addEventListener("floormesh-action", ({ detail }) => {
      $("#card-said").textContent = detail.error
        ? `${detail.action} on ${detail.entity}: ${detail.error}`
        : `${detail.action} on ${detail.entity}: ${detail.outcome.outcome}.`;
    });
    $("#card-panel").hidden = false;
  }

  const alarms = $("#alarms");
  alarms.setAttribute("view", ALARMS_VIEW);
  alarms.addEventListener("floormesh-alarm-select", ({ detail }) => {
    const { alarm } = detail;
    $("#alarm-picked").textContent = `${alarm.title}: ${alarm.subject} (${alarm.priority}).`;
  });
}

function showCard(entity) {
  $("#entity-title").textContent = entity;
  $("#entity").setAttribute("entity", entity);
}
