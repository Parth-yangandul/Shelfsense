const $ = (id) => document.getElementById(id);
const say = (text) => { $("message").textContent = text; };
let token = sessionStorage.getItem("token");

const recent = [];
let told = 0;
function note(method, path, status) {
  recent.push(`${method} ${path.split("?")[0].replace(/\/[0-9a-f-]{36}/g, "/{id}")} ${status}`);
  recent.splice(0, recent.length - 5);
}
// best effort: reporting an error must never cause another
async function tell(type, message, file) {
  if (!token || told >= 5) return;
  told += 1;
  try {
    await fetch(CONFIG.apiUrl + "/client-errors", {
      method: "POST",
      headers: { Authorization: token, "Content-Type": "application/json" },
      body: JSON.stringify({ type, message: String(message), file, recent }),
    });
  } catch {}
}
// a plain Error is a message we meant to show; anything else is a bug
function crashed(error) {
  if (error && error.name !== "Error") {
    tell(error.name, error.message, /([\w-]+\.js):\d+/.exec(error.stack || "")?.[1] || "");
  }
}
window.onerror = (message, source, line, column, error) => crashed(error);
window.onunhandledrejection = (event) => crashed(event.reason);

async function cognito(action, body) {
  const res = await fetch("https://cognito-idp.ap-south-1.amazonaws.com/", {
    method: "POST",
    headers: {
      "Content-Type": "application/x-amz-json-1.1",
      "X-Amz-Target": `AWSCognitoIdentityProviderService.${action}`,
    },
    body: JSON.stringify({ ClientId: CONFIG.clientId, ...body }),
  });
  const data = await res.json();
  if (!res.ok) throw new Error(data.message);
  return data;
}

async function api(method, path, body) {
  const res = await fetch(CONFIG.apiUrl + path, {
    method,
    headers: { Authorization: token, ...(body && { "Content-Type": "application/json" }) },
    body: body && JSON.stringify(body),
  }).catch(() => { throw new Error("Could not reach the server"); });  // a network blip is not a bug
  note(method, path, res.status);
  if (res.status >= 500) tell("HttpError", `${method} ${path} ${res.status}`, "app.js");
  if (res.status === 401) { signOut(); throw new Error("Please sign in again"); }
  const data = await res.json();
  if (!res.ok) throw new Error(data.message || "Something went wrong");
  return data;
}

// run an action, show any error, then redraw
const act = (work) => async (event) => {
  event.preventDefault();
  say("");
  try { await work(event); if (token) await draw(); } catch (error) { crashed(error); say(error.message); }
};

function row(text, buttons) {
  const li = document.createElement("li");
  li.append(text + " ");
  for (const [label, work] of buttons) {
    const button = document.createElement("button");
    button.textContent = label;
    button.onclick = act(work);
    li.append(button);
  }
  return li;
}

async function draw() {
  const [items, shopping, home, report] = await Promise.all(
    ["/items", "/shopping", "/household", "/report"].map((path) => api("GET", path)));
  const today = new Date().toLocaleDateString("en-CA");
  items.sort((a, b) => a.expiry_date.localeCompare(b.expiry_date));
  $("items").replaceChildren(...items.map((item) => {
    const done = (outcome) => () => api("DELETE", `/items/${item.item_id}?outcome=${outcome}`);
    const days = (new Date(item.expiry_date) - new Date(today)) / 86400000;
    const state = days < 0 ? "expired" : days <= 3 ? "use soon" : "fresh";
    return row(`${item.item_name} ${item.quantity} · ${item.expiry_date} · ${state}`, [
      ["Used", done("used")],
      ["Wasted", done("wasted")],
      ["Delete", () => api("DELETE", `/items/${item.item_id}`)],
      ["To shopping list", () => api("POST", "/shopping", { name: item.name.trim() })],
    ]);
  }));
  $("shopping").replaceChildren(...shopping.map((entry) =>
    row(entry.name, [["Bought", () => api("DELETE", `/shopping/${entry.id}`)]])));
  $("members").textContent = "Members: " + home.members.join(", ");
  $("leave").hidden = home.own;
  const top = report.top_wasted.map(([name, n]) => `${name} (${n})`).join(", ");
  $("report").textContent = `Used ${report.used}, wasted ${report.wasted}.` + (top ? ` Most wasted: ${top}` : "");
}

function show() {
  $("auth").hidden = Boolean(token);
  $("app").hidden = !token;
}

function signOut() {
  token = null;
  sessionStorage.removeItem("token");
  show();
}

$("auth").onsubmit = act(async (event) => {
  const { email, password, code } = Object.fromEntries(new FormData(event.target));
  const action = event.submitter.value;
  if (action === "signup") {
    await cognito("SignUp", { Username: email, Password: password });
    say("Check your email for a code, then press Confirm email.");
  } else if (action === "confirm") {
    await cognito("ConfirmSignUp", { Username: email, ConfirmationCode: code });
    say("Confirmed. You can sign in.");
  } else {
    const data = await cognito("InitiateAuth", {
      AuthFlow: "USER_PASSWORD_AUTH",
      AuthParameters: { USERNAME: email, PASSWORD: password },
    });
    token = data.AuthenticationResult.IdToken;
    sessionStorage.setItem("token", token);
    show();
  }
});

$("signout").onclick = signOut;

$("problem").onsubmit = act(async (event) => {
  const { reference } = await api("POST", "/reports", { text: new FormData(event.target).get("text"), recent });
  event.target.reset();
  say(`Thank you. Your reference is ${reference}. What you wrote stays private.`);
});

for (const [id, path] of [["add", "/items"], ["shop", "/shopping"], ["join", "/household/join"]]) {
  $(id).onsubmit = act(async (event) => {
    await api("POST", path, Object.fromEntries(new FormData(event.target)));
    event.target.reset();
  });
}

$("invite").onclick = act(async () => {
  const { code } = await api("POST", "/household/invite");
  say(`Invite code (works once, for 24 hours): ${code}`);
});
$("leave").onclick = act(() => api("POST", "/household/leave"));

$("suggest").onclick = act(async () => {
  say("Thinking…");
  const { recipes } = await api("POST", "/recipes");
  say("");
  $("recipes").replaceChildren(...recipes.map((recipe) => {
    const box = document.createElement("article");
    const title = document.createElement("h3");
    const uses = document.createElement("p");
    const steps = document.createElement("ol");
    title.textContent = recipe.title;
    uses.textContent = "Uses: " + recipe.uses.join(", ");
    steps.append(...recipe.steps.map((step) => Object.assign(document.createElement("li"), { textContent: step })));
    box.append(title, uses, steps);
    return box;
  }));
});

show();
if (token) draw().catch((error) => { crashed(error); say(error.message); });
