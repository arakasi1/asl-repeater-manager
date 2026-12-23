// Fork feature (Admin page's Users tab, arakasi1/sm-elite#307): the accounts in a table, each with its last login, and
// one small form in a dialog to add one or to edit one. It took over the Users popup.
//
// Loaded after js/pages.js, whose addPageTab lists it, and js/popups.js. Uses app.js's globals (state, $, api, nodeName,
// smallButton) and js/network.js's plural only when called.

// data: the server's last answer. editing: the account in the form, or null for a new one. dirty: the form was changed
// since it opened.
const usersTab = { data: null, editing: null, dirty: false };

addPageTab("admin", {
  id: "users",
  label: "Users",
  role: "admin",
  build(panel) {
    Object.assign(usersTab, { data: null, editing: null, dirty: false });
    const add = pageEl("button", { type: "button", id: "user-add", textContent: "Add user", disabled: true });
    add.addEventListener("click", () => openUserForm(null));
    panel.append(add, pageEl("div", { id: "users-table", className: "page-table" }), userDialog());
  },
  async load(stale) {
    const data = await api("/api/users");
    if (stale()) return;
    usersTab.data = data;
    $("user-add").disabled = false; // the form needs the nodes that came with it
    renderUsers();
  },
  // The form goes with the tab, so leaving asks first.
  unsaved: () => (usersTab.dirty ? PAGE_DISCARD : ""),
});

// ---- The table ----

// A limit can name a node that is gone from nodes.ini since.
function userNodeName(id) {
  return usersTab.data.nodes.includes(id) ? nodeName(id) : `${id} (no longer on this site)`;
}

function lastLoginLabel(user) {
  if (!user.last_login) return `none in ${plural(usersTab.data.login_days, "day")}`;
  const date = new Date(user.last_login * 1000);
  const year = date.getFullYear() === new Date().getFullYear() ? {} : { year: "numeric" };
  return date.toLocaleString([], { month: "short", day: "numeric", ...year, hour: "numeric", minute: "2-digit" });
}

function renderUsers() {
  const { users, login_days: loginDays } = usersTab.data;
  const logins = loginDays !== undefined; // without an action log there is nothing to go by
  const table = pageTable("Name", "Role", "Nodes", ...(logins ? ["Last login"] : []),
    pageEl("span", { className: "visually-hidden", textContent: "Edit or remove" }));
  const body = table.createTBody();
  for (const user of users) {
    const row = body.insertRow();
    row.append(
      pageEl("td", { className: "user-name", textContent: user.name }),
      pageEl("td", { className: "user-role", textContent: user.role }),
      pageEl("td", { className: "user-nodes", textContent: user.nodes ? user.nodes.map(userNodeName).join(", ") : "all nodes" }),
    );
    if (logins) row.append(pageEl("td", { className: `user-login${user.last_login ? "" : " muted"}`, textContent: lastLoginLabel(user) }));
    row.append(pageEl("td", { className: "row-actions" },
      userButton("Edit", user, () => openUserForm(user)), userButton("Remove", user, () => removeUser(user))));
  }
  // The buttons are new ones: the keyboard stays on the one it was on, or goes to Add when its account is gone.
  const focused = document.activeElement.closest("#users-table button")?.getAttribute("aria-label");
  $("users-table").replaceChildren(table);
  if (focused) ([...table.querySelectorAll("button")].find((button) => button.getAttribute("aria-label") === focused) ?? $("user-add")).focus();
}

function userButton(label, user, onClick) {
  const button = smallButton(label, onClick);
  button.setAttribute("aria-label", `${label} ${user.name}`);
  return button;
}

function removeUser(user) {
  if (!confirm(`Remove ${user.name}? Their scheduled actions stop running.`)) return;
  pageLoad(async (stale) => {
    await api(`/api/users/${encodeURIComponent(user.name)}`, { method: "DELETE" });
    if (!stale()) pageLoad();
  });
}

// ---- The form ----

function userDialog() {
  const dialog = pageEl("dialog", { id: "user-dialog" });
  dialog.setAttribute("aria-labelledby", "user-title");
  dialog.innerHTML = `
    <form id="user-form">
      <h2 id="user-title"></h2>
      <label>Username <input name="username" autocomplete="off" required></label>
      <label>Password <input name="password" type="password" minlength="8" autocomplete="new-password"></label>
      <label>Role
        <select name="role">
          <option value="operator">Operator</option>
          <option value="viewer">Viewer</option>
          <option value="admin">Admin</option>
        </select>
      </label>
      <fieldset class="scope">
        <legend>Nodes they may control</legend>
        <label class="check"><input type="radio" name="limit" value="all"> All nodes</label>
        <label class="check"><input type="radio" name="limit" value="some"> Only these nodes</label>
        <div id="user-nodes"></div>
      </fieldset>
      <p id="user-error" class="form-error" role="alert"></p>
      <div class="dialog-actions"><button type="submit"></button></div>
    </form>`;
  const form = dialog.querySelector("form");
  form.addEventListener("input", () => {
    usersTab.dirty = true;
    $("user-error").textContent = "";
    showUserNodes();
  });
  form.addEventListener("submit", saveUser);
  // Ticks count as unsaved work here, not only typing. A closed form holds none, however it closed.
  popup(dialog, { unsaved: () => usersTab.dirty });
  dialog.addEventListener("close", () => { usersTab.dirty = false; });
  return dialog;
}

function showUserNodes() {
  $("user-nodes").hidden = $("user-form").limit.value !== "some";
}

function openUserForm(user) {
  const form = $("user-form");
  usersTab.editing = user;
  form.reset();
  $("user-title").textContent = user ? `Edit ${user.name}` : "Add user";
  form.username.disabled = form.username.parentElement.hidden = Boolean(user);
  form.password.required = !user;
  form.password.placeholder = user ? "leave blank to keep the current one" : "";
  form.role.value = user?.role ?? "operator";
  form.limit.value = user?.nodes ? "some" : "all";
  const limit = user?.nodes ?? [];
  const nodes = [...usersTab.data.nodes, ...limit.filter((id) => !usersTab.data.nodes.includes(id))];
  $("user-nodes").replaceChildren(...nodes.map((id) => pageEl("label", { className: "check" },
    pageEl("input", { type: "checkbox", name: "node", value: id, checked: limit.includes(id) }), ` ${userNodeName(id)}`)));
  showUserNodes();
  $("user-error").textContent = "";
  form.querySelector("[type=submit]").textContent = user ? "Save changes" : "Add user";
  $("user-dialog").showModal();
  if (user) form.role.focus();
}

async function saveUser(event) {
  event.preventDefault();
  const form = event.target;
  const dialog = form.closest("dialog");
  const { editing } = usersTab;
  const limited = form.limit.value === "some";
  const nodes = limited ? [...form.querySelectorAll("[name=node]:checked")].map((box) => box.value) : [];
  // The server takes an empty limit as all nodes, the opposite of what an empty list of ticks says.
  if (limited && !nodes.length) {
    $("user-error").textContent = "Tick at least one node, or pick All nodes.";
    return;
  }
  const body = { role: form.role.value, nodes, password: form.password.value };
  if (editing && body.password && !confirm(`Set a new password for ${editing.name}? They are logged out everywhere.`)) return;
  const submit = form.querySelector("[type=submit]");
  submit.disabled = true;
  try {
    if (editing) await api(`/api/users/${encodeURIComponent(editing.name)}`, { method: "POST", body });
    else await api("/api/users", { method: "POST", body: { username: form.username.value, ...body } });
  } catch (error) {
    form.querySelector("#user-error").textContent = error.message;
    return;
  } finally {
    submit.disabled = false;
  }
  if (!dialog.isConnected) return; // another tab was opened meanwhile
  dialog.close();
  // Your own role and nodes decide what the whole page shows, this tab included.
  if (editing?.name === state.boot.user.name) location.reload();
  else pageLoad();
}
