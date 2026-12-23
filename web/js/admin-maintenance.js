// Fork feature (Admin page, arakasi1/sm-elite#301): the Maintenance tabs, where the admin tools are on: Restart, Config
// files, Asterisk log and Backup. They were a popup's (Node & server, Config files, Asterisk log, Backup). What the root
// helper may do and what each route checks is the server's (smelite/admin.py).
//
// Loaded after js/pages.js, whose addPageTab lists the tabs. Uses app.js's globals (state, $, BASE, api, nodeName,
// bytesLabel, smallButton) and js/expiry.js's throwRefused only when called.
//
// A tab's elements go when another opens, and an answer can come after that. Writing it into elements that are gone does
// no harm; loading the open tab again would, so a save checks that its own is still there.

const ADMIN_CONFIRM = {
  reload: "Reload the Asterisk configuration?",
  rpt_restart: "Restart app_rpt? Every link drops for a few seconds.",
  asterisk_restart: "Restart Asterisk? Links will be down for about 20 seconds.",
  reboot: "Reboot the server? The node and this dashboard go offline for a minute or two.",
  poweroff: "Shut the server down? It will stay off until someone turns it back on by hand.",
};

const ADMIN_ACTIONS = [
  ["reload", "Reload Asterisk config", "Re-reads the config files. Links stay up."],
  ["rpt_restart", "Restart app_rpt", "Applies rpt.conf changes. All links drop and reconnect in a few seconds."],
  ["asterisk_restart", "Restart Asterisk", "Full restart. Links are down for about 20 seconds."],
  ["reboot", "Reboot the server", "The dashboard goes offline for a minute or two.", "danger"],
  ["poweroff", "Shut down the server", "It stays off until someone powers it back on by hand.", "danger"],
];

const FILE_HINTS = {
  "rpt.conf": "Changes take effect after Restart app_rpt.",
  "iax.conf": "Changes take effect after Reload Asterisk config.",
  "extensions.conf": "Changes take effect after Reload Asterisk config.",
  "asdb.txt": "Names for private nodes and nodes missing from the AllStar directory, one per line: node|callsign|description|location. They apply as soon as you save.",
  "node_info.ini": "Settings for the node status block: the nodes to update, weather code and location, temperature unit, and the alert source. A status update runs as soon as you save.",
};

const FILE_DISCARD = "Discard your unsaved changes?";
let configFiles = null; // the open Config files tab: load() and edited()

function addMaintenanceTab(tab) {
  addPageTab("admin", { role: "admin", available: () => Boolean(state.boot.admin_tools), ...tab });
}

addMaintenanceTab({ id: "restart", label: "Restart", build: buildRestart });
addMaintenanceTab({
  id: "files",
  label: "Config files",
  params: ["file"],
  build(panel) { configFiles = buildConfigFiles(panel); },
  load: (stale) => configFiles.load(stale),
  unsaved: () => (configFiles.edited() ? FILE_DISCARD : ""),
});
addMaintenanceTab({
  id: "log",
  label: "Asterisk log",
  build(panel) {
    const lines = maintenanceBox("admin-log", "log", "Asterisk log");
    panel.append(pageEl("p", { id: "admin-log-file", className: "hint" }), lines);
  },
  async load(stale) {
    const data = await api("/api/admin/log?lines=300");
    if (stale()) return;
    $("admin-log-file").textContent = `Last 300 lines of ${data.file}`;
    const lines = $("admin-log");
    lines.textContent = data.text;
    lines.scrollTop = lines.scrollHeight;
  },
});
addMaintenanceTab({ id: "backup", label: "Backup", build: buildBackup });

// Text that scrolls in a box of its own, by keyboard too.
function maintenanceBox(id, className, label) {
  const box = pageEl("pre", { id, className, tabIndex: 0 });
  box.setAttribute("role", "region");
  box.setAttribute("aria-label", label);
  return box;
}

// What the tabs that change something share: a password, asked for by the server with every change, a note when the root
// helper can't do its part, and a line that says how it went.
function maintenanceParts() {
  const password = pageEl("input", { id: "admin-password", type: "password", autocomplete: "current-password" });
  const helper = pageEl("p", { id: "admin-helper", className: "form-error", hidden: true });
  const status = pageEl("p", { id: "admin-status", className: "hint" });
  status.setAttribute("role", "status");
  const say = (text, isError = false) => {
    status.replaceChildren(...[text].flat());
    status.classList.toggle("form-error", isError);
    // On a phone the button can be a screen below it.
    if (text) status.scrollIntoView({ block: "nearest" });
  };
  return {
    field: pageEl("label", { className: "admin-pass" }, "Your password (needed for anything that changes the node)", password),
    helper,
    status,
    say,
    open: () => status.isConnected,
    password() {
      if (!password.value) {
        say("Enter your password first.", true);
        password.focus();
      }
      return password.value;
    },
    forget() { password.value = ""; },
    // `writes` is what is turned off when a setting points where the helper doesn't write, or "" for a tab that writes nothing.
    checkHelper(info, writes) {
      const problems = writes ? info.path_problems || [] : [];
      helper.hidden = info.helper_ok && !problems.length;
      helper.textContent = info.helper_ok
        ? `${writes} here is turned off: ${problems.join("; ")}.`
        : "The root helper is not installed, so saving files, reboot, and shutdown will fail. See deploy/smelite-admin.";
    },
  };
}

function buildRestart(panel) {
  const parts = maintenanceParts();
  const node = pageEl("select", { id: "admin-node" });
  const offer = (ids) => {
    const chosen = node.value || state.local;
    node.replaceChildren(...ids.map((id) => new Option(nodeName(id), id, false, id === chosen))); // Fork feature (node roles)
  };
  offer(state.boot.nodes.map((item) => item.id));
  const run = async (action) => {
    const password = parts.password();
    if (!password || !confirm(ADMIN_CONFIRM[action])) return;
    parts.say("Working…");
    try {
      const result = await api("/api/admin/action", { method: "POST", body: { action, password, node: node.value } });
      parts.say(result.detail || "Done.");
    } catch (error) {
      parts.say(error.message, true);
    }
  };
  const actions = ADMIN_ACTIONS.map(([action, label, hint, className = ""]) => {
    const button = pageEl("button", { type: "button", className, textContent: label });
    button.dataset.action = action;
    button.addEventListener("click", () => run(action));
    return pageEl("div", {}, button, pageEl("p", { className: "hint", textContent: hint }));
  });
  panel.append(parts.helper, parts.field, pageEl("label", { className: "page-inline" }, "Node ", node), parts.status,
    pageEl("div", { className: "admin-actions" }, ...actions));
  // Not the tab's load: beside restarts, a Refresh would only raise the question of what it refreshes.
  pageLoad(async (stale) => {
    const info = await api("/api/admin");
    if (stale()) return;
    parts.checkHelper(info, "");
    offer(info.nodes); // the server's list also has the nodes that are kept out of the menus
  });
}

function buildConfigFiles(panel) {
  const parts = maintenanceParts();
  let file = null; // as last loaded or saved: { name, text, sha256 }, or null while another one is on its way
  let clean = ""; // what the editor held then. Not file.text: an editor turns CRLF into LF, which is no edit.
  let writing = false;
  const pick = pageEl("select", { id: "admin-file" });
  pick.setAttribute("aria-label", "Config file");
  const save = pageEl("button", { id: "admin-file-save", type: "button", textContent: "Save", disabled: true });
  const backupsButton = pageEl("button", { id: "admin-file-backups", type: "button", className: "ghost", textContent: "Backups" });
  const list = pageEl("div", { id: "admin-backup-list" });
  const diff = maintenanceBox("admin-diff", "log diff", "What restoring would change");
  const backups = pageEl("div", { id: "admin-backups", hidden: true }, list, diff);
  const text = pageEl("textarea", { id: "admin-text", spellcheck: false, wrap: "off", readOnly: true });
  text.setAttribute("aria-label", "File contents");
  const hint = pageEl("p", { id: "admin-file-hint", className: "hint" });
  panel.append(parts.helper, parts.field, pageEl("div", { className: "file-bar" }, pick, backupsButton, save),
    parts.status, backups, text, hint);

  const edited = () => text.value !== clean;
  const show = (loaded) => {
    file = loaded;
    // Written only when it differs, so a save or a Refresh leaves the cursor and the scroll where they are.
    if (text.value !== (file?.text ?? "")) text.value = file?.text ?? "";
    clean = text.value;
    save.disabled = !file;
    if (!file) {
      hint.textContent = "";
      list.replaceChildren();
      diff.hidden = true;
    }
  };

  const load = async (stale) => {
    text.readOnly = true; // the answer replaces what is typed
    try {
      const info = await api("/api/admin");
      if (stale()) return;
      parts.checkHelper(info, "Saving");
      const names = info.files.map((item) => item.name);
      if (pageParam("file") && !names.includes(pageParam("file"))) setPageParams({ file: "" }, { load: false });
      const name = pageParam("file") || names[0];
      pick.replaceChildren(...[["asterisk", "Asterisk"], ["sm-elite", "SM-Elite"]].flatMap(([group, label]) => {
        const members = info.files.filter((item) => (item.group || "asterisk") === group);
        return members.length ? [pageEl("optgroup", { label }, ...members.map((item) => new Option(item.name, item.name)))] : [];
      }));
      if (!name) return;
      pick.value = name;
      const loaded = await api(`/api/admin/file?name=${encodeURIComponent(name)}`);
      if (stale()) return;
      show(loaded);
      hint.textContent = `${FILE_HINTS[name] || ""} Saving keeps a backup of the previous version in /var/backups/smelite.`.trim();
      if (!backups.hidden) await loadBackups();
    } finally {
      if (!stale()) text.readOnly = !file;
    }
  };

  pick.addEventListener("change", () => {
    if (writing || (edited() && !confirm(FILE_DISCARD))) {
      pick.value = file.name;
      return;
    }
    // Emptied first, so a file that can't be read isn't taken for the one before it.
    show(null);
    parts.say("");
    setPageParams({ file: pick.value });
  });

  // One change to the file at a time. Its answer holds the file as it is now, and a fresh load brings the rest.
  const write = async (path, body, said) => {
    writing = true;
    text.readOnly = true;
    parts.say("Working…");
    try {
      const saved = await api(path, { method: "POST", body });
      if (!parts.open()) return;
      show(saved);
      parts.say([`${said(saved)} `, ...fileNextStep(saved.name, saved.applied)]);
      pageLoad();
    } catch (error) {
      text.readOnly = false;
      parts.say(error.message, true);
    } finally {
      writing = false;
    }
  };

  save.addEventListener("click", () => {
    if (writing || !file) return;
    if (!edited()) {
      parts.say("No changes to save.");
      return;
    }
    const password = parts.password();
    if (!password || !confirm(`Save ${file.name}? The current version is backed up first.`)) return;
    const { name, sha256 } = file;
    write("/api/admin/file", { name, text: text.value, sha256, password },
      (saved) => `Saved ${name}. The old version was backed up to ${saved.backup}.`);
  });

  const restore = (backup) => {
    if (writing || !file) return;
    if (edited()) {
      parts.say("Save your edits, or drop them with Refresh, before restoring a backup.", true);
      return;
    }
    const password = parts.password();
    const when = new Date(backup.when).toLocaleString();
    if (!password || !confirm(`Restore ${file.name} to the version from ${when}? The current version is backed up first.`)) return;
    const { name, sha256 } = file;
    write("/api/admin/restore", { name, stamp: backup.stamp, sha256, password }, () => `Restored ${name} from ${when}.`);
  };

  const compare = async (backup) => {
    const { name } = file;
    try {
      const data = await api(`/api/admin/backup?name=${encodeURIComponent(name)}&stamp=${encodeURIComponent(backup.stamp)}`);
      if (file?.name !== name) return;
      diff.hidden = false;
      if (data.same) {
        diff.textContent = "This backup is identical to the file as it is now.";
        parts.say("");
        return;
      }
      diff.replaceChildren(...data.diff.split("\n").map((line) => {
        const span = pageEl("span", { textContent: `${line}\n` });
        if (line.startsWith("+") && !line.startsWith("+++")) span.className = "add";
        else if (line.startsWith("-") && !line.startsWith("---")) span.className = "del";
        else if (line.startsWith("@@")) span.className = "hunk";
        return span;
      }));
      parts.say(`Lines marked + are in the backup from ${new Date(backup.when).toLocaleString()}; lines marked - are in the file now.`);
    } catch (error) {
      parts.say(error.message, true);
    }
  };

  async function loadBackups() {
    if (!file) return;
    const { name } = file;
    diff.hidden = true;
    try {
      const data = await api(`/api/admin/backups?name=${encodeURIComponent(name)}`);
      if (file?.name !== name) return;
      if (!data.backups.length) {
        list.replaceChildren(pageEl("p", { className: "hint", textContent: `No backups of ${name} yet. One is made every time it is saved here.` }));
        return;
      }
      const table = pageEl("table", { className: "heard" });
      for (const backup of data.backups) {
        const row = table.insertRow();
        row.insertCell().textContent = new Date(backup.when).toLocaleString();
        row.insertCell().textContent = bytesLabel(backup.size);
        const actions = row.insertCell();
        actions.className = "row-actions";
        actions.append(smallButton("Compare", () => compare(backup)), smallButton("Restore", () => restore(backup)));
      }
      list.replaceChildren(table);
    } catch (error) {
      parts.say(error.message, true);
    }
  }

  backupsButton.setAttribute("aria-expanded", "false");
  backupsButton.addEventListener("click", () => {
    backups.hidden = !backups.hidden;
    backupsButton.setAttribute("aria-expanded", String(!backups.hidden));
    if (!backups.hidden) loadBackups();
  });

  return { load, edited };
}

// What to do for a saved file to count, with a link to where.
function fileNextStep(name, applied) {
  if (applied) return [applied];
  const action = name === "rpt.conf" ? "Restart app_rpt" : "Reload Asterisk config";
  return [`Use "${action}" on the `, pageEl("a", { href: pageHref("admin", "restart"), textContent: "Restart tab" }), " to apply it."];
}

function buildBackup(panel) {
  const parts = maintenanceParts();
  const download = pageEl("button", { id: "settings-download", type: "button", textContent: "Download backup" });
  const upload = pageEl("input", { id: "settings-file", type: "file", accept: ".gz,.tgz,application/gzip" });
  upload.setAttribute("aria-label", "Backup file");
  const summary = pageEl("p", { id: "settings-summary" });
  const choices = pageEl("div", { id: "settings-parts", className: "settings-parts" });
  const restore = pageEl("button", { id: "settings-restore", type: "button", className: "danger", textContent: "Restore" });
  const preview = pageEl("div", { id: "settings-preview", hidden: true }, summary, choices,
    pageEl("p", { className: "hint", textContent: "Restoring config files restarts SM-Elite. Restoring users logs everyone out, you included. Every config file it replaces is copied to /var/backups/smelite first." }),
    restore);
  panel.append(parts.helper, parts.field, parts.status,
    pageEl("h3", { textContent: "Download a backup" }),
    pageEl("p", { className: "hint", textContent: "One file with SM-Elite's config folder (nodes, favorites, DVSwitch, node names), the users and scheduled actions, and the last heard list and action log. It holds the AMI and hotspot passwords and the login password hashes, so keep it somewhere private." }),
    download, pageEl("h3", { textContent: "Restore from a backup" }), upload, preview);

  const form = (fields) => {
    const body = new FormData();
    for (const [key, value] of Object.entries(fields)) body.append(key, value);
    body.append("file", upload.files[0]);
    return body;
  };

  download.addEventListener("click", async () => {
    const password = parts.password();
    if (!password) return;
    parts.say("Building the backup…");
    try {
      const response = await fetch(BASE + "/api/admin/settings-backup", {
        method: "POST",
        credentials: "same-origin",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ password }),
      });
      if (!response.ok) await throwRefused(response); // Fork fix (login expiry): js/expiry.js
      const blob = await response.blob();
      const name = /filename="([^"]+)"/.exec(response.headers.get("Content-Disposition") || "")?.[1] || "sm-elite-settings.tar.gz";
      const link = pageEl("a", { href: URL.createObjectURL(blob), download: name });
      document.body.append(link);
      link.click();
      link.remove();
      setTimeout(() => URL.revokeObjectURL(link.href), 10000);
      parts.say(`Downloaded ${name}. It holds passwords, so keep it private.`);
    } catch (error) {
      parts.say(error.message, true);
    }
  });

  upload.addEventListener("change", async () => {
    preview.hidden = true;
    const chosen = upload.files[0];
    if (!chosen) return;
    parts.say("Reading the backup…");
    try {
      const info = await api("/api/admin/settings-inspect", { method: "POST", body: form({}) });
      if (upload.files[0] !== chosen) return;
      const when = info.created ? new Date(info.created).toLocaleString() : "an unknown date";
      summary.textContent = `Made on ${info.host || "an unknown host"} by SM-Elite ${info.version || "(unknown version)"}, ${when}.`;
      choices.replaceChildren(...info.groups.map((group) => {
        const box = pageEl("input", { type: "checkbox", value: group.id, checked: group.id !== "history" });
        box.dataset.label = group.label;
        return pageEl("label", {}, box,
          pageEl("span", {}, group.label, pageEl("span", { className: "muted", textContent: ` (${backupPartDetail(info, group.id)})` })));
      }));
      preview.hidden = false;
      parts.say("");
    } catch (error) {
      if (upload.files[0] === chosen) parts.say(error.message, true);
    }
  });

  restore.addEventListener("click", async () => {
    const boxes = [...choices.querySelectorAll("input:checked")];
    if (!boxes.length) {
      parts.say("Pick what to restore.", true);
      return;
    }
    const password = parts.password();
    const labels = boxes.map((box) => box.dataset.label.toLowerCase());
    if (!password || !confirm(`Replace the ${labels.join(", ")} on this node with the copies from the backup?`)) return;
    parts.say("Restoring…");
    try {
      const result = await api("/api/admin/settings-restore", {
        method: "POST",
        body: form({ password, parts: boxes.map((box) => box.value).join(",") }),
      });
      let message = `Restored ${result.restored.join(", ")}.`;
      if (result.restart) message += ` ${result.restart}. This page reloads when SM-Elite is back.`;
      else if (result.logged_out) message += " Everyone was logged out; log in with an account from the backup.";
      parts.say(message);
      parts.forget();
      if (result.restart) waitForRestart();
      else if (result.logged_out) setTimeout(() => location.reload(), 4000);
    } catch (error) {
      parts.say(error.message, true);
    }
  });

  pageLoad(async (stale) => { // for the helper only, so no Refresh: see buildRestart
    const info = await api("/api/admin");
    if (!stale()) parts.checkHelper(info, "Restoring config files");
  });
}

function backupPartDetail(info, id) {
  if (id === "config") return info.config.join(", ");
  if (id === "accounts") return `${info.users} users (${info.admins} admin), ${info.jobs} scheduled actions`
    + (info.links ? `, ${info.links} scheduled links` : "") // Fork feature (scheduled links)
    + (info.messages ? `, ${info.messages} saved messages` : ""); // Fork feature (saved messages)
  return info.data.filter((name) => name === "history.db" || name === "actions.db").join(", ");
}

async function waitForRestart() {
  await new Promise((resolve) => setTimeout(resolve, 5000));
  for (let tries = 0; tries < 60; tries += 1) {
    try {
      if ((await fetch(BASE + "/api/health", { cache: "no-store" })).ok) break;
    } catch {
      // still restarting
    }
    await new Promise((resolve) => setTimeout(resolve, 1000));
  }
  location.reload();
}
